"""Seletores compartilhados: cor e data com horário."""

from collections.abc import Callable
from datetime import datetime, timedelta

from gi.repository import Gdk, Gio, GLib, Gtk

from ..i18n import _
from ..palette import COLORS, is_dark

_swatches: Gtk.CssProvider | None = None


def _swatch_classes() -> None:
    global _swatches
    if _swatches is None:
        _swatches = Gtk.CssProvider()
        _swatches.load_from_string(
            "\n".join(f".swatch.c{code[1:]} {{ background: {code}; }}" for code, _name in COLORS)
        )
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), _swatches, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2
        )


def hex_color(value: Gdk.RGBA) -> str:
    channels = (value.red, value.green, value.blue)
    return "#" + "".join(f"{round(channel * 255):02X}" for channel in channels)


def choose_color(parent: Gtk.Widget, current: str, chosen: Callable[[str], None]) -> None:
    dialog = Gtk.ColorDialog(title=_("Escolher cor"), with_alpha=False)
    initial = Gdk.RGBA()
    initial.parse(current)

    def finished(_dialog: Gtk.ColorDialog, result: Gio.AsyncResult) -> None:
        try:
            chosen(hex_color(dialog.choose_rgba_finish(result)))
        except GLib.Error:
            pass  # Cancelado pelo usuário.

    dialog.choose_rgba(parent.get_root(), initial, None, finished)


class ColorPicker(Gtk.Box):
    """As dez cores da paleta em duas linhas, mais uma cor livre."""

    def __init__(self, chosen: Callable[[str], None], columns: int = 6):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        _swatch_classes()
        self._chosen = chosen
        self._current = COLORS[0][0]
        self._buttons: dict[str, Gtk.Button] = {}
        # A margem guarda o anel da cor escolhida, desenhado fora do botão.
        grid = Gtk.Grid(row_spacing=10, column_spacing=10 if columns <= 6 else 8,
                        halign=Gtk.Align.CENTER, margin_top=5, margin_bottom=5, margin_start=5,
                        margin_end=5)
        for index, (code, name) in enumerate(COLORS):
            button = Gtk.Button(
                css_classes=["swatch", f"c{code[1:]}"], tooltip_text=name,
                halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
            )
            button.update_property([Gtk.AccessibleProperty.LABEL], [name])
            button.connect("clicked", lambda _button, code=code: self._chosen(code))
            grid.attach(button, index % columns, index // columns, 1, 1)
            self._buttons[code] = button
        custom = Gtk.Button(
            icon_name="color-select-symbolic", css_classes=["swatch", "flat"],
            tooltip_text=_("Outra cor…"), halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
        )
        custom.connect("clicked", self._choose_custom)
        self._custom = custom
        grid.attach(custom, len(COLORS) % columns, len(COLORS) // columns, 1, 1)
        self.append(grid)

    def _choose_custom(self, _button: Gtk.Button) -> None:
        popover = self.get_ancestor(Gtk.Popover)
        parent = popover.get_parent() if popover else self
        if popover:
            popover.popdown()
        choose_color(parent, self._current, self._chosen)

    def select(self, color: str) -> None:
        self._current = color
        for code, button in self._buttons.items():
            (button.add_css_class if code == color else button.remove_css_class)("selected")
        known = not color or color in self._buttons
        (self._custom.remove_css_class if known else self._custom.add_css_class)("selected")

    def set_style(self, style: str) -> None:
        """Desliga as cores que o estilo não usa, para nenhuma parecer sem efeito."""
        colored = style not in ("free", "atmosphere")
        for code, button in self._buttons.items():
            button.set_sensitive(colored and (style != "terminal" or is_dark(code)))
        self._custom.set_sensitive(colored)


class DateTimePicker(Gtk.Box):
    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._calendar = Gtk.Calendar()
        self._hour = self._spin(23, _("Hora"))
        self._minute = self._spin(59, _("Minuto"))
        clock = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        for widget in (self._hour, Gtk.Label(label=":"), self._minute):
            clock.append(widget)
        self.append(self._calendar)
        self.append(clock)
        self.value = datetime.now().replace(second=0) + timedelta(hours=1)

    @staticmethod
    def _spin(maximum: int, label: str) -> Gtk.SpinButton:
        spin = Gtk.SpinButton.new_with_range(0, maximum, 1)
        spin.set_orientation(Gtk.Orientation.HORIZONTAL)
        spin.set_wrap(True)
        spin.set_width_chars(2)
        spin.set_tooltip_text(label)
        spin.connect("output", lambda button: button.set_text(f"{int(button.get_value()):02d}") or True)
        return spin

    @property
    def value(self) -> datetime:
        date = self._calendar.get_date()
        return datetime(
            date.get_year(), date.get_month(), date.get_day_of_month(),
            self._hour.get_value_as_int(), self._minute.get_value_as_int(),
        )

    @value.setter
    def value(self, moment: datetime) -> None:
        date = GLib.DateTime.new_local(moment.year, moment.month, moment.day, 0, 0, 0)
        if hasattr(self._calendar, "set_date"):
            self._calendar.set_date(date)
        else:
            self._calendar.select_day(date)
        self._hour.set_value(moment.hour)
        self._minute.set_value(moment.minute)
