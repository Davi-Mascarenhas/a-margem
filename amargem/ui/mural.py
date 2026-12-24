"""O mural: cartões quase quadrados que crescem com o texto, para baixo e para o lado."""

from typing import Any, NamedTuple

from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from ..models import Note
from .cards import NoteCard, NoteItem

GAP = 14
# Largura de uma coluna. Só uma janela com coluna única chega ao máximo.
CARD_MIN, CARD_MAX = 220, 300
MAX_COLUMNS = 12
# Um quadrado exato com pouco texto parece alto; um pouco mais baixo, ele parece quadrado.
RATIO = 0.92
# Mais comprido que isso, o cartão passa a ocupar duas colunas.
TALLEST = 1.3
MAX_HEIGHT = 400
# Margens internas e bordas do cartão, em `style.css`.
INSET = 28
# Antes de aparecer na tela, o mural ainda não sabe a própria largura.
FIRST_WIDTH, FIRST_HEIGHT = 1060, 720
# Ao redimensionar a janela, o texto só é medido de novo a cada passo destes.
MEASURE_STEP = 8
TEXT_KINDS = ("text", "reminder", "markdown", "code")
ENTER = (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter, Gdk.KEY_space)
ARROWS = {
    Gdk.KEY_Left: (-1, 0), Gdk.KEY_KP_Left: (-1, 0), Gdk.KEY_Right: (1, 0),
    Gdk.KEY_KP_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_KP_Up: (0, -1),
    Gdk.KEY_Down: (0, 1), Gdk.KEY_KP_Down: (0, 1),
}


class Place(NamedTuple):
    column: int
    span: int
    x: int
    y: int
    width: int
    height: int


class Plan(NamedTuple):
    columns: int
    places: list[Place]
    height: int


class Text:
    """O texto da prévia de uma nota, com as alturas já medidas."""

    def __init__(self, note: Note, layout: Pango.Layout | None, around: int):
        self.note = note
        self._layout, self._around = layout, around
        self._heights: dict[int, int] = {}

    def height(self, width: int) -> int:
        """Altura do cartão para mostrar o texto inteiro."""
        if self._layout is None:
            return 0
        width = (width - INSET) // MEASURE_STEP * MEASURE_STEP
        if width not in self._heights:
            self._layout.set_width(width * Pango.SCALE)
            self._heights[width] = self._around + self._layout.get_pixel_size()[1]
        return self._heights[width]

    def fits(self, width: int) -> bool:
        """Se nenhuma linha precisa ser partida."""
        if self._layout is None:
            return True
        self._layout.set_width(-1)
        return self._layout.get_pixel_size()[0] <= width - INSET


class MuralLayout(Gtk.LayoutManager):
    def do_get_request_mode(self, _widget: Gtk.Widget) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget: "Mural", orientation: Gtk.Orientation,
                   for_size: int) -> tuple[int, int, int, int]:
        if orientation == Gtk.Orientation.HORIZONTAL:
            return CARD_MIN + GAP, CARD_MIN + GAP, -1, -1
        height = widget.plan(for_size if for_size > 0 else CARD_MIN + GAP).height
        return height, height, -1, -1

    def do_allocate(self, widget: "Mural", width: int, _height: int, _baseline: int) -> None:
        widget.place_cards(width)


class Mural(Gtk.Box):
    """Só existem os cartões perto do trecho visível; os outros são apenas medidos."""

    __gsignals__ = {"activate": (GObject.SignalFlags.RUN_LAST, None, (int,))}

    def __init__(self, model: Gio.ListModel, actions: Any):
        super().__init__(css_classes=["notes-grid"], accessible_role=Gtk.AccessibleRole.LIST)
        self.set_layout_manager(MuralLayout())
        self.cards: dict[str, NoteCard] = {}
        self._spare: list[NoteCard] = []
        self._model, self._actions = model, actions
        self._sample = NoteCard(actions)
        self._texts: dict[str, Text] = {}
        self._plans: dict[int, Plan] = {}
        self._held: tuple[int, dict[str, tuple[int, int]]] | None = None
        self._finished = ""
        self._width = 0
        self._source = 0
        self._scroll: Gtk.Adjustment | None = None
        model.connect("items-changed", lambda *_change: self.update())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.connect("unrealize", lambda _widget: self._cancel())

    def follow(self, scroll: Gtk.Adjustment) -> None:
        """Rolagem que decide quais cartões precisam existir."""
        self._scroll = scroll
        for signal in ("changed", "value-changed"):
            scroll.connect(signal, lambda _adjustment: self._queue())

    # Medidas

    def _text(self, note: Note) -> Text:
        text = self._texts.get(note.id)
        if text is None or text.note is not note:
            text = self._texts[note.id] = Text(note, *self._sample.measure_text(note))
        return text

    def _shape(self, note: Note, narrow: int, wide: int, span: int) -> tuple[int, int]:
        """Colunas ocupadas e altura. `span` fixa as colunas de quem já tem lugar guardado."""
        text, lowest = self._text(note), round(narrow * RATIO)
        if not span:
            # Uma linha de código partida perde o sentido; se couber em duas colunas, melhor.
            grows = (text.height(narrow) > min(narrow * TALLEST, MAX_HEIGHT)
                     or note.kind == "code" and not text.fits(narrow))
            span = 2 if wide > narrow and grows else 1
        needed = text.height(wide if span == 2 else narrow)
        if self._actions.edits(note.id, NoteCard.LAYOUT) and note.kind not in TEXT_KINDS:
            lowest = narrow  # Listas, datas e imagens têm botões além do texto.
        return span, min(max(lowest, needed), MAX_HEIGHT)

    def plan(self, width: int) -> Plan:
        """Cada nota, na ordem, vai para o ponto mais alto em que cabe."""
        if width in self._plans:
            return self._plans[width]
        columns = max(1, min(width // (CARD_MIN + GAP), MAX_COLUMNS))
        step = width / columns
        single = round(step) - GAP
        narrow = min(single, CARD_MAX) if columns == 1 else single
        wide = single if columns == 1 else round(2 * step) - GAP
        held = self._held[1] if self._held and self._held[0] == columns else {}
        bottoms, places = [0] * columns, []
        for item in self._model:
            column, span = held.get(item.note.id, (-1, 0))
            span, height = self._shape(item.note, narrow, wide, span)
            taken = min(span, columns)
            if column < 0:
                column = min(range(columns - taken + 1),
                             key=lambda start: max(bottoms[start:start + taken]))
            y = max(bottoms[column:column + taken])
            card = wide if span == 2 else narrow
            x = round(column * step) + (round(taken * step) - card) // 2
            places.append(Place(column, span, x, y + GAP // 2, card, height))
            bottoms[column:column + taken] = [y + height + GAP] * taken
        if len(self._plans) >= 4:
            self._plans.clear()
        self._plans[width] = result = Plan(columns, places, max(bottoms))
        return result

    def _current(self) -> Plan:
        return self.plan(self._width or FIRST_WIDTH)

    def update(self) -> None:
        """Recalcula tudo depois de uma mudança nas notas; o que já foi medido é reaproveitado."""
        self._plans.clear()
        kept = {item.note.id for item in self._model}
        self._texts = {key: text for key, text in self._texts.items() if key in kept}
        self._show_cards()
        self.queue_resize()
        finished, self._finished = self._finished, ""
        if finished in kept and self._held is None:
            order = [item.note.id for item in self._model]
            self.scroll_to(order.index(finished), Gtk.ListScrollFlags.NONE)

    def hold(self) -> None:
        """Durante a edição nada troca de coluna: os cartões de baixo só descem ou sobem."""
        plan = self._current()
        self._held = plan.columns, {
            item.note.id: place[:2] for item, place in zip(self._model, plan.places)}

    def release(self, finished: str = "") -> None:
        """Os cartões se rearrumam na próxima atualização, junto com a nova ordem.

        `finished` é a nota que continua com o foco e por isso precisa seguir à vista.
        """
        self._held, self._finished = None, finished
        self._plans.clear()

    # Cartões

    def place_cards(self, width: int) -> None:
        if width != self._width:
            self._width = width
            self._queue()
        area = Gdk.Rectangle()
        for item, place in zip(self._model, self.plan(width).places):
            if card := self.cards.get(item.note.id):
                card.measure(Gtk.Orientation.HORIZONTAL, -1)
                area.x, area.y, area.width, area.height = place[2:]
                card.size_allocate(area, -1)

    def _queue(self) -> None:
        """Criar cartões durante a distribuição do espaço pediria outra; por isso, logo depois."""
        if not self._source:
            self._source = GLib.idle_add(self._run, priority=GLib.PRIORITY_HIGH)

    def _run(self) -> bool:
        self._source = 0
        self._show_cards()
        return GLib.SOURCE_REMOVE

    def _cancel(self) -> None:
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0

    def _focused(self) -> NoteCard | None:
        root = self.get_root()
        focus = root.get_focus() if root else None
        card = focus and (focus if isinstance(focus, NoteCard) else focus.get_ancestor(NoteCard))
        return card if card and card.get_parent() is self else None

    def _show_cards(self) -> None:
        """Cria os cartões do trecho visível e de uma tela para cada lado; recolhe os demais."""
        page = (self._scroll and self._scroll.get_page_size()) or FIRST_HEIGHT
        top = (self._scroll.get_value() if self._scroll else 0) - page
        bottom = top + 3 * page
        focused = self._focused()
        wanted: dict[str, NoteItem] = {}
        for item, place in zip(self._model, self._current().places):
            if (place.y < bottom and place.y + place.height > top
                    or focused and focused.item is item
                    or self._actions.edits(item.note.id, NoteCard.LAYOUT)):
                wanted[item.note.id] = item
        for note_id in [key for key, card in self.cards.items()
                        if wanted.get(key) is not card.item]:
            card = self.cards.pop(note_id)
            card.unbind()
            self.remove(card)
            self._spare.append(card)
        previous = None
        for note_id, item in wanted.items():
            card = self.cards.get(note_id)
            if card is None:
                card = self.cards[note_id] = self._spare.pop() if self._spare else self._new_card()
                card.bind(item)
                self.insert_child_after(card, previous)
            elif card.get_prev_sibling() is not previous:
                self.reorder_child_after(card, previous)
            previous = card

    def _new_card(self) -> NoteCard:
        card = NoteCard(self._actions)
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("released", lambda _g, _count, _x, _y: self._activate(card))
        card.add_controller(click)
        return card

    def _activate(self, card: NoteCard) -> None:
        if card.item and not self._actions.edits(card.item.note.id, NoteCard.LAYOUT):
            card.grab_focus()
            self.emit("activate", list(self._model).index(card.item))

    # Rolagem e teclado

    def scroll_to(self, position: int, flags: Gtk.ListScrollFlags, _info: None = None) -> None:
        """Mesma chamada do `GtkListView`: traz a nota para a tela e, se pedido, o foco."""
        place = self._current().places[position]
        if self._scroll:
            value, page = self._scroll.get_value(), self._scroll.get_page_size()
            lowest = place.y + place.height + GAP - page
            self._scroll.set_value(min(max(value, lowest), place.y - GAP // 2))
        self._show_cards()
        if flags & Gtk.ListScrollFlags.FOCUS:
            self.cards[self._model.get_item(position).note.id].grab_focus()

    def _on_key(self, _controller: Gtk.EventControllerKey, value: int, _code: int,
                state: Gdk.ModifierType) -> bool:
        card = self._focused()
        if card is None or self._actions.edits(card.item.note.id, NoteCard.LAYOUT):
            return False
        if value in ENTER:
            if not card.is_focus():
                return False
            self._activate(card)
            return True
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        position, last = list(self._model).index(card.item), self._model.get_n_items() - 1
        if value in (Gdk.KEY_Home, Gdk.KEY_KP_Home):
            target = 0
        elif value in (Gdk.KEY_End, Gdk.KEY_KP_End):
            target = last
        elif value in ARROWS:
            target = self._neighbor(position, *ARROWS[value])
        else:
            return False
        self.scroll_to(target, Gtk.ListScrollFlags.FOCUS)
        return True

    def _neighbor(self, position: int, right: int, down: int) -> int:
        """O cartão mais próximo naquela direção; desalinhar pesa mais do que se afastar."""
        places = self._current().places
        here = places[position]

        def distance(index: int) -> float:
            there = places[index]
            if right:
                along = there.x - here.x - here.width if right > 0 \
                    else here.x - there.x - there.width
                aside = abs(there.y - here.y)
            else:
                along = there.y - here.y - here.height if down > 0 \
                    else here.y - there.y - there.height
                aside = max(0, there.x - here.x - here.width, here.x - there.x - there.width)
            return along + 2 * aside if along >= 0 else float("inf")

        best = min(range(len(places)), key=distance)
        return best if distance(best) < float("inf") else position
