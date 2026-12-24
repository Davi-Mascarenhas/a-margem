"""Editores baseados em texto: simples, código e Markdown."""

from collections.abc import Callable

from gi.repository import Gdk, GLib, Graphene, Gtk, Pango

from .. import highlight
from ..content import markdown_markup
from ..i18n import _
from ..models import Note
from ..palette import appearance, luminance

JUSTIFICATION = {
    "left": Gtk.Justification.LEFT,
    "center": Gtk.Justification.CENTER,
    "right": Gtk.Justification.RIGHT,
}


class NoteTextView(Gtk.TextView):
    """Área de texto com dica discreta e cursor em bloco opcional."""

    __gtype_name__ = "AMargemTextView"

    def __init__(self, placeholder: str = ""):
        super().__init__(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, hexpand=True, vexpand=True
        )
        self.placeholder = placeholder
        self.block_cursor = False
        # O histórico da nota é único e fica no banco; o do GTK entraria em conflito.
        self.get_buffer().set_enable_undo(False)
        self.get_buffer().connect("notify::cursor-position", lambda *_args: self.queue_draw())

    def set_block_cursor(self, enabled: bool) -> None:
        self.block_cursor = enabled
        (self.add_css_class if enabled else self.remove_css_class)("block-cursor")
        self.queue_draw()

    def do_snapshot_layer(self, layer: Gtk.TextViewLayer, snapshot: Gtk.Snapshot) -> None:
        if layer != Gtk.TextViewLayer.BELOW_TEXT:
            return
        buffer = self.get_buffer()
        if self.block_cursor and self.has_focus() and not buffer.get_has_selection():
            position = buffer.get_iter_at_mark(buffer.get_insert())
            strong, _weak = self.get_cursor_locations(position)
            width = self.create_pango_layout("0").get_pixel_size()[0]
            color = self.get_color()
            color.alpha = 0.45
            area = Graphene.Rect().init(strong.x, strong.y, max(width, 6), strong.height)
            snapshot.append_color(color, area)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        Gtk.TextView.do_snapshot(self, snapshot)
        if self.placeholder and self.get_buffer().get_char_count() == 0:
            layout = self.create_pango_layout(self.placeholder)
            color = self.get_color()
            color.alpha = 0.5
            snapshot.save()
            snapshot.translate(Graphene.Point().init(self.get_left_margin(), self.get_top_margin()))
            snapshot.append_layout(layout, color)
            snapshot.restore()


class TextEditor(Gtk.ScrolledWindow):
    def __init__(self, changed: Callable[..., None], placeholder: str = "",
                 block_cursor: Callable[[Note], bool] = lambda _note: False):
        super().__init__(
            hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True,
            propagate_natural_height=False,
        )
        self.view = NoteTextView(placeholder or _("Escreva algo…"))
        self.buffer = self.view.get_buffer()
        self._changed = changed
        self._block_cursor = block_cursor
        self._handler = self.buffer.connect("changed", self._on_changed)
        self.set_child(self.view)

    @property
    def text(self) -> str:
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    def _on_changed(self, _buffer: Gtk.TextBuffer) -> None:
        self._changed(body=self.text)

    def update(self, note: Note) -> None:
        self.view.set_justification(JUSTIFICATION[note.align])
        self.view.set_block_cursor(self._block_cursor(note))
        if note.body == self.text:
            return
        cursor = self.buffer.get_property("cursor-position")
        if cursor == self.buffer.get_char_count():
            cursor = len(note.body)  # Quem escrevia no fim continua no fim.
        with self.buffer.handler_block(self._handler):
            self.buffer.set_text(note.body)
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(min(cursor, len(note.body))))

    def focus(self) -> None:
        self.view.grab_focus()

    def focus_end(self) -> None:
        self.buffer.place_cursor(self.buffer.get_end_iter())
        self.view.grab_focus()


class CodeEditor(TextEditor):
    """Texto monoespaçado com indentação e realce refeito em repouso."""

    def __init__(self, changed: Callable[..., None], block_cursor: Callable[[Note], bool]):
        super().__init__(changed, _("Cole ou escreva código…"), block_cursor)
        self.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.view.set_wrap_mode(Gtk.WrapMode.NONE)
        self.view.set_monospace(True)
        self._language = "auto"
        self._dark = False
        self._source = 0
        self._tags = {
            (tone, token): self.buffer.create_tag(None, foreground=color)
            for tone, colors in highlight.COLORS.items()
            for token, color in colors.items()
        }
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.view.add_controller(keys)
        self.connect("unrealize", lambda _widget: self._cancel())

    def _on_changed(self, buffer: Gtk.TextBuffer) -> None:
        super()._on_changed(buffer)
        self._schedule()

    def update(self, note: Note) -> None:
        super().update(note)
        self._language = note.data.get("language", "auto")
        look = appearance(note.color, note.style, note.opacity, note.data)
        self._dark = luminance(look["ink"]) > 0.4
        self._schedule()

    def _schedule(self) -> None:
        self._cancel()
        self._source = GLib.timeout_add(120, self._highlight)

    def _cancel(self) -> None:
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0

    def _highlight(self) -> bool:
        self._source = 0
        start, end = self.buffer.get_bounds()
        for tag in self._tags.values():
            self.buffer.remove_tag(tag, start, end)
        tone = "dark" if self._dark else "light"
        for first, last, token in highlight.spans(self.text, self._language):
            self.buffer.apply_tag(
                self._tags[tone, token],
                self.buffer.get_iter_at_offset(first), self.buffer.get_iter_at_offset(last),
            )
        return GLib.SOURCE_REMOVE

    def _on_key(self, _controller, value: int, _code: int, state: Gdk.ModifierType) -> bool:
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        if value == Gdk.KEY_Return:
            return self._new_line()
        if value == Gdk.KEY_Tab:
            return self._indent()
        if value == Gdk.KEY_ISO_Left_Tab:
            return self._outdent()
        return False

    def _new_line(self) -> bool:
        """Continua com a mesma indentação da linha atual."""
        position = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        start = position.copy()
        start.set_line_offset(0)
        line = self.buffer.get_text(start, position, True)
        self.buffer.delete_selection(True, True)
        self.buffer.insert_at_cursor("\n" + line[: len(line) - len(line.lstrip(" \t"))])
        self.view.scroll_mark_onscreen(self.buffer.get_insert())
        return True

    def _selected_lines(self) -> range:
        if self.buffer.get_has_selection():
            start, end = self.buffer.get_selection_bounds()
            return range(start.get_line(), end.get_line() + 1)
        line = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_line()
        return range(line, line + 1)

    def _indent(self) -> bool:
        lines = self._selected_lines()
        if len(lines) == 1:
            self.buffer.delete_selection(True, True)
            self.buffer.insert_at_cursor("    ")
            return True
        for line in lines:
            self.buffer.insert(self.buffer.get_iter_at_line(line)[1], "    ")
        return True

    def _outdent(self) -> bool:
        for line in self._selected_lines():
            start = self.buffer.get_iter_at_line(line)[1]
            end = start.copy()
            while end.get_line_offset() < 4 and end.get_char() == " ":
                end.forward_char()
            self.buffer.delete(start, end)
        return True


class MarkdownEditor(Gtk.Stack):
    """Texto simples para escrever e, quando pedido, a leitura formatada."""

    def __init__(self, changed: Callable[..., None], edit_requested: Callable[[], None],
                 block_cursor: Callable[[Note], bool]):
        super().__init__(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE,
                         transition_duration=120)
        self.editor = TextEditor(changed, _("Escreva em Markdown…"), block_cursor)
        self._label = Gtk.Label(
            wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, xalign=0, yalign=0, selectable=True,
            use_markup=True, valign=Gtk.Align.START,
        )
        clicks = Gtk.GestureClick()
        clicks.connect("pressed", lambda _g, count, _x, _y: count == 2 and edit_requested())
        self._label.add_controller(clicks)
        # Ao ganhar foco, um rótulo selecionável marcaria o texto inteiro.
        self._label.connect(
            "notify::has-focus", lambda label, _p: GLib.idle_add(label.select_region, 0, 0)
        )
        self.add_named(self.editor, "edit")
        self.add_named(
            Gtk.ScrolledWindow(child=self._label, hscrollbar_policy=Gtk.PolicyType.NEVER), "preview"
        )

    def update(self, note: Note) -> None:
        self.editor.update(note)
        preview = bool(note.data.get("preview"))
        if preview:
            self._label.set_markup(markdown_markup(note.body))
        self.set_visible_child_name("preview" if preview else "edit")

    def focus(self) -> None:
        if self.get_visible_child_name() == "edit":
            self.editor.focus()
