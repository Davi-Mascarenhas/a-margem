"""Prévia de uma nota na central, em cartão ou em linha."""

from collections.abc import Callable
from datetime import datetime
from html import escape
from typing import Any

from gi.repository import GdkPixbuf, Gdk, GLib, GObject, Gtk, Pango

from .. import images
from ..content import (
    countdown_finished, countdown_parts, display_title, format_datetime, markdown_markup,
    plain_text,
)
from ..i18n import _, ngettext
from ..models import KIND_LABELS, Note, progress
from ..reminders import parse
from .looks import apply_look
from .send_button import SendButton

PREVIEW_LINES = 7
THUMBNAIL = 480
_thumbnails: dict[str, Gdk.Texture] = {}


class NoteItem(GObject.Object):
    """Item do modelo da central. `changed` pede para o componente ser redesenhado."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, note: Note):
        super().__init__()
        self.note = note
        self.selected = False


def display_state(note: Note, hidden: bool) -> tuple[str, str]:
    """Ícone e descrição de onde a nota aparece agora."""
    if note.is_deleted:
        return "user-trash-symbolic", _("Na lixeira")
    if note.is_archived:
        return "a-margem-archive-symbolic", _("Arquivada")
    if not note.is_open:
        return "", _("Fechada")
    if hidden:
        return "view-conceal-symbolic", _("Oculta temporariamente")
    return {
        "desktop": ("video-display-symbolic", _("Na área de trabalho")),
        "floating": ("view-restore-symbolic", _("Janela flutuante")),
        "above": ("go-top-symbolic", _("Sempre visível")),
    }[note.display_mode]


def thumbnail(name: str) -> Gdk.Texture | None:
    """Miniatura reduzida: a central nunca mantém imagens inteiras na memória."""
    path = images.path_of(name)
    if path is None:
        return None
    if name not in _thumbnails:
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), THUMBNAIL, THUMBNAIL, True)
        except GLib.Error:
            return None
        while len(_thumbnails) >= 40:
            _thumbnails.pop(next(iter(_thumbnails)))
        _thumbnails[name] = Gdk.Texture.new_for_pixbuf(pixbuf)
    return _thumbnails[name]


def preview_markup(note: Note) -> str:
    if note.kind == "checklist":
        items = sorted(note.data.get("items", []), key=lambda item: item["done"])
        lines = [
            f"☑ <s>{escape(item['text'])}</s>" if item["done"] else f"☐ {escape(item['text'])}"
            for item in items[:PREVIEW_LINES]
        ]
        return "\n".join(lines)
    if note.kind == "links":
        return "\n".join(
            escape(link["title"] or link["url"].split("://", 1)[-1])
            for link in note.data.get("links", [])[:PREVIEW_LINES]
        )
    if note.kind == "countdown":
        if countdown_finished(note):
            left = _("Chegou o momento")
        else:
            left = " ".join(f"{amount} {label}" for amount, label in countdown_parts(note))
        return f'<span size="140%">{escape(left or _("Sem data"))}</span>\n{escape(note.body)}'
    body = "\n".join(note.body.split("\n")[: PREVIEW_LINES * 2])[:900]
    if note.kind == "markdown":
        return markdown_markup(body, links=False)
    if note.kind == "code":
        return f"<tt>{escape(body)}</tt>"
    return escape(body)


def describe(note: Note) -> str:
    """Resumo de uma linha para o modo de lista."""
    if note.kind == "checklist":
        done, total = progress(note)
        return _("{done} de {total} concluídos").format(done=done, total=total)
    if note.kind == "links":
        count = len(note.data.get("links", []))
        return ngettext("{count} link", "{count} links", count).format(count=count)
    source = plain_text(note)
    if note.kind == "markdown":
        source = Pango.parse_markup(markdown_markup(source[:600], links=False), -1, "\0")[2]
    text = " ".join(source.split())
    return text[:160] if text != display_title(note) else KIND_LABELS[note.kind]


def footer_detail(note: Note) -> str:
    """O que mais ajuda a reconhecer a nota: lembrete, progresso ou etiquetas."""
    if note.reminder_due:
        return format_datetime(parse(note.reminder_due))
    if note.kind == "checklist" and note.data.get("items"):
        done, total = progress(note)
        return _("{done} de {total}").format(done=done, total=total)
    return ", ".join(note.tags)


class NoteView(Gtk.Box):
    """Base comum: gestos, seleção e atualização a partir do item do modelo."""

    def __init__(self, actions: Any, **properties: Any):
        super().__init__(**properties)
        self.actions = actions
        self.item: NoteItem | None = None
        self._handler = 0
        self.check = Gtk.CheckButton(valign=Gtk.Align.CENTER, tooltip_text=_("Selecionar"))
        self._check_handler = self.check.connect(
            "toggled", lambda _button: actions.toggle_selection(self.item)
        )
        self.favorite = self._button("non-starred-symbolic", _("Favorita"),
                                     lambda: actions.toggle_favorite(self.item))
        self.more = self._button("view-more-symbolic", _("Ações"),
                                 lambda: actions.show_menu(self.item, self.more))
        self.send = SendButton(lambda: actions.send(self.item))
        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect("pressed", self._on_secondary)
        self.add_controller(click)

    @staticmethod
    def _button(icon: str, label: str, callback: Callable[[], None]) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon, css_classes=["flat"], tooltip_text=label,
                            valign=Gtk.Align.CENTER)
        button.connect("clicked", lambda _button: callback())
        return button

    def _on_secondary(self, gesture: Gtk.GestureClick, _count: int, x: float, y: float) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        area = Gdk.Rectangle()
        area.x, area.y, area.width, area.height = int(x), int(y), 1, 1
        self.actions.show_menu(self.item, self, area)

    def bind(self, item: NoteItem) -> None:
        self.item = item
        self._handler = item.connect("changed", lambda _item: self.refresh())
        self.refresh()

    def unbind(self) -> None:
        if self.item:
            self.item.disconnect(self._handler)
        self.item = None

    def refresh(self) -> None:
        note, selecting = self.item.note, self.actions.selecting
        with self.check.handler_block(self._check_handler):
            self.check.set_active(self.item.selected)
        self.check.set_visible(selecting)
        for name, active in (("selected", self.item.selected), ("selecting", selecting)):
            (self.add_css_class if active else self.remove_css_class)(name)
        self.favorite.set_icon_name(
            "starred-symbolic" if note.is_favorite else "non-starred-symbolic"
        )
        self.favorite.set_tooltip_text(
            _("Remover das favoritas") if note.is_favorite else _("Marcar como favorita")
        )
        for button in (self.favorite, self.more):
            button.set_visible(not selecting)
        self.send.set_visible(
            self.actions.can_send and not selecting and not note.is_deleted)
        self.send.show_state(self.actions.send_state(note.id), animated=self.actions.animated)
        self.update_property([Gtk.AccessibleProperty.LABEL], [display_title(note)])

    def _edited(self) -> str:
        return format_datetime(datetime.fromtimestamp(self.item.note.updated_at))


class NoteCard(NoteView):
    def __init__(self, actions: Any):
        super().__init__(
            actions, orientation=Gtk.Orientation.VERTICAL, spacing=5, css_classes=["note-card"],
            height_request=140, width_request=260,
        )
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self._title = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                                css_classes=["card-title"])
        self._close = self._button("window-close-symbolic", _("Fechar sem excluir"),
                                   lambda: actions.close_note(self.item))
        controls = Gtk.Box(spacing=2, css_classes=["card-actions"])
        for widget in (self.send, self.more, self._close):
            controls.append(widget)
        header = Gtk.Box(spacing=6, height_request=26)
        for widget in (self._title, controls, self.check):
            header.append(widget)
        self._text = Gtk.Label(
            xalign=0, yalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, vexpand=True,
            hexpand=True,
            lines=PREVIEW_LINES, ellipsize=Pango.EllipsizeMode.END, valign=Gtk.Align.START,
        )
        self._picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True, vexpand=True,
                                    hexpand=True)
        self._picture.add_css_class("card-picture")
        self._alarm = Gtk.Image(icon_name="alarm-symbolic", pixel_size=13, tooltip_text=_("Lembrete"))
        self._detail = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self._pin = Gtk.Image(icon_name="view-pin-symbolic", pixel_size=13,
                              tooltip_text=_("Fixada no início"))
        self._star = Gtk.Image(icon_name="starred-symbolic", pixel_size=13,
                               tooltip_text=_("Favorita"))
        self._icon = Gtk.Image(pixel_size=13)
        self._date = Gtk.Label(xalign=1)
        footer = Gtk.Box(spacing=7, css_classes=["card-meta"])
        for widget in (self._alarm, self._detail, self._pin, self._star, self._icon, self._date):
            footer.append(widget)
        body = Gtk.Box(vexpand=True)
        body.append(self._text)
        body.append(self._picture)
        for widget in (header, body, footer):
            self.append(widget)

    def refresh(self) -> None:
        super().refresh()
        note = self.item.note
        apply_look(self, note, card=True)
        title = display_title(note)
        self._title.set_label(title)
        texture = thumbnail(note.data.get("image", "")) if note.kind == "image" else None
        self._picture.set_paintable(texture)
        self._picture.set_visible(texture is not None)
        self._text.set_visible(texture is None)
        markup = preview_markup(note)
        # Sem título próprio, a primeira linha já aparece no cabeçalho.
        if note.kind in ("text", "reminder") and note.body.strip() == title:
            markup = ""
        # Palavras longas quebram sem ganhar um hífen que não existe no texto.
        self._text.set_markup(f'<span insert_hyphens="false">{markup}</span>')
        icon, state = display_state(note, self.actions.notes_hidden)
        # Na área de trabalho é o caso comum; só o que foge dele merece um sinal.
        self._icon.set_visible(bool(icon) and icon != "video-display-symbolic")
        self._icon.set_from_icon_name(icon or None)
        self._icon.set_tooltip_text(state)
        self._pin.set_visible(note.is_pinned)
        self._star.set_visible(note.is_favorite)
        self._close.set_visible(
            note.is_open and not (note.is_deleted or note.is_archived or self.actions.selecting))
        self._alarm.set_visible(bool(note.reminder_due))
        self._detail.set_label(footer_detail(note))
        self._date.set_label(self._edited())


class NoteRow(NoteView):
    def __init__(self, actions: Any):
        super().__init__(actions, spacing=12, css_classes=["note-row"])
        self._dot = Gtk.Box(css_classes=["note-dot"], valign=Gtk.Align.CENTER)
        self._title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                css_classes=["card-title"])
        self._text = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                               css_classes=["card-meta"])
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=1)
        labels.append(self._title)
        labels.append(self._text)
        self._state = Gtk.Image(pixel_size=14, css_classes=["card-meta"])
        self._date = Gtk.Label(css_classes=["card-meta"])
        for widget in (self.check, self._dot, labels, self._state, self._date, self.send,
                       self.favorite, self.more):
            self.append(widget)

    def refresh(self) -> None:
        super().refresh()
        note = self.item.note
        apply_look(self._dot, note, card=True)
        self._title.set_label(display_title(note))
        self._text.set_label(describe(note))
        icon, state = display_state(note, self.actions.notes_hidden)
        self._state.set_visible(bool(icon))
        self._state.set_from_icon_name(icon or None)
        self._state.set_tooltip_text(state)
        self._date.set_label(self._edited())
