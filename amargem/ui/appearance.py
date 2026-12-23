"""Painel de aparência de uma nota."""

from collections.abc import Callable

from gi.repository import Gtk

from .. import highlight
from ..i18n import _
from ..models import ALIGNMENTS, FONTS, MAX_FONT, MIN_FONT, MIN_OPACITY, STYLE_LABELS, STYLES, Note, painted
from ..palette import TERMINAL_FOREGROUND
from .pickers import ColorPicker, choose_color

FONT_LABELS = {"sans": _("Sem serifa"), "serif": _("Com serifa"), "mono": _("Monoespaçada")}
ALIGN_ICONS = {
    "left": ("format-justify-left-symbolic", _("À esquerda")),
    "center": ("format-justify-center-symbolic", _("Ao centro")),
    "right": ("format-justify-right-symbolic", _("À direita")),
}


COLOR_HINTS = {
    "atmosphere": _("O estilo Atmosfera usa as cores do tema."),
    "free": _("O estilo Livre não tem cor de fundo."),
    "terminal": _("O estilo Terminal usa só fundos escuros."),
}


class Choice(Gtk.Box):
    """Botões ligados em que apenas um fica ativo."""

    def __init__(self, options: list[tuple[str, dict]], chosen: Callable[[str], None]):
        super().__init__(css_classes=["linked"])
        self._buttons: dict[str, Gtk.ToggleButton] = {}
        self._handlers: dict[str, int] = {}
        group = None
        for value, properties in options:
            button = Gtk.ToggleButton(hexpand=True, group=group, **properties)
            group = group or button
            self._handlers[value] = button.connect(
                "toggled", lambda b, value=value: b.get_active() and chosen(value)
            )
            self._buttons[value] = button
            self.append(button)

    def select(self, value: str) -> None:
        for name, button in self._buttons.items():
            button.handler_block(self._handlers[name])
        self._buttons[value].set_active(True)
        for name, button in self._buttons.items():
            button.handler_unblock(self._handlers[name])


class AppearancePopover(Gtk.Popover):
    def __init__(self, update: Callable[..., None], set_data: Callable[..., None]):
        super().__init__()
        self._update = update
        self._set_data = set_data
        self._loading = False
        self._note: Note | None = None
        self._colors = ColorPicker(lambda color: update(**painted(self._note, color)))
        self._styles = Choice(
            [(style, {"label": STYLE_LABELS[style]}) for style in STYLES],
            lambda style: update(style=style),
        )
        self._fonts = Gtk.DropDown.new_from_strings([FONT_LABELS[font] for font in FONTS])
        self._fonts.connect("notify::selected", self._font_chosen)
        self._size = Gtk.SpinButton.new_with_range(MIN_FONT, MAX_FONT, 1)
        self._size.connect(
            "value-changed", lambda spin: self._emit(font_size=spin.get_value_as_int())
        )
        self._align = Choice(
            [(value, {"icon_name": ALIGN_ICONS[value][0], "tooltip_text": ALIGN_ICONS[value][1]})
             for value in ALIGNMENTS],
            lambda align: update(align=align),
        )
        self._opacity = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, round(MIN_OPACITY * 100), 100, 5
        )
        self._opacity.set_hexpand(True)
        self._opacity.connect(
            "value-changed", lambda scale: self._emit(opacity=scale.get_value() / 100)
        )
        self._ink = Gtk.CheckButton(label=_("Texto escuro"))
        self._ink.connect("toggled", lambda b: self._emit_data(
            free_ink="dark" if b.get_active() else "light"))
        self._backing = Gtk.CheckButton(label=_("Fundo suave para leitura"))
        self._backing.connect("toggled", lambda b: self._emit_data(free_backing=b.get_active()))
        self._cursor = Gtk.CheckButton(label=_("Cursor em bloco"))
        self._cursor.connect("toggled", lambda b: self._emit_data(block_cursor=b.get_active()))
        self._terminal = Gtk.Button(label=_("Cor do texto…"))
        self._terminal.connect("clicked", self._choose_terminal_color)
        self._language = Gtk.DropDown.new_from_strings(list(highlight.LANGUAGES.values()))
        self._language.connect("notify::selected", self._language_chosen)
        self.set_child(self._layout())

    def _layout(self) -> Gtk.Widget:
        self._opacity_row = self._row(_("Opacidade"), self._opacity)
        self._language_row = self._row(_("Linguagem"), self._language)
        fonts = Gtk.Box(spacing=6)
        self._fonts.set_hexpand(True)
        fonts.append(self._fonts)
        fonts.append(self._size)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=10,
                      margin_bottom=10, margin_start=10, margin_end=10)
        for widget in (self._colors, self._styles, self._ink, self._backing, self._cursor,
                       self._terminal, fonts, self._align, self._opacity_row, self._language_row):
            box.append(widget)
        return box

    @staticmethod
    def _row(label: str, widget: Gtk.Widget) -> Gtk.Box:
        row = Gtk.Box(spacing=12)
        row.append(Gtk.Label(label=label, xalign=0))
        widget.set_hexpand(True)
        row.append(widget)
        return row

    def _emit(self, **changes: object) -> None:
        if not self._loading:
            self._update(**changes)

    def _emit_data(self, **changes: object) -> None:
        if not self._loading:
            self._set_data(**changes)

    def _font_chosen(self, dropdown: Gtk.DropDown, _property: object) -> None:
        self._emit(font_family=FONTS[dropdown.get_selected()])

    def _language_chosen(self, dropdown: Gtk.DropDown, _property: object) -> None:
        self._emit_data(language=list(highlight.LANGUAGES)[dropdown.get_selected()])

    def _choose_terminal_color(self, _button: Gtk.Button) -> None:
        self.popdown()
        current = self._note.data.get("terminal_color") or TERMINAL_FOREGROUND
        choose_color(self.get_parent(), current,
                     lambda color: self._set_data(terminal_color=color))

    def show_note(self, note: Note) -> None:
        self._note = note
        self._loading = True
        free, terminal = note.style == "free", note.style == "terminal"
        # A atmosfera define a própria cor; escolher uma leva a nota ao estilo Papel.
        self._colors.select("" if note.style == "atmosphere" else note.color)
        self._colors.set_visible(not free)
        self._colors.set_style("paper" if note.style == "atmosphere" else note.style)
        self._styles.select(note.style)
        self._fonts.set_selected(FONTS.index(note.font_family))
        self._fonts.set_sensitive(not terminal)
        self._size.set_value(note.font_size)
        self._align.select(note.align)
        self._align.set_visible(note.kind in ("text", "reminder", "markdown"))
        self._opacity.set_value(note.opacity * 100)
        self._opacity_row.set_visible(not free)
        for widget in (self._ink, self._backing):
            widget.set_visible(free)
        self._ink.set_active(note.data.get("free_ink") == "dark")
        self._backing.set_active(bool(note.data.get("free_backing")))
        for widget in (self._cursor, self._terminal):
            widget.set_visible(terminal)
        self._cursor.set_active(note.data.get("block_cursor", True))
        self._language_row.set_visible(note.kind == "code")
        languages = list(highlight.LANGUAGES)
        language = note.data.get("language", "auto")
        self._language.set_selected(languages.index(language) if language in languages else 0)
        self._loading = False
