"""Folha de estilo gerada para as cores e fontes de cada nota."""

from collections import OrderedDict
from importlib import resources

from gi.repository import Gdk, Gtk

from ..atmosphere import Atmosphere, current, spectrum_bands
from ..models import STYLES, Note
from ..palette import appearance, rgba

FONT_FAMILIES = {
    "sans": '"Ubuntu Sans", "Adwaita Sans", "Cantarell", sans-serif',
    "serif": '"Literata", "Noto Serif", "Liberation Serif", serif',
    "mono": '"Ubuntu Sans Mono", "Adwaita Mono", monospace',
}
# Suficiente para todas as notas visíveis; combinações antigas são descartadas.
MAX_LOOKS = 400
# No mural, uma nota muito translúcida perderia o contraste sobre a atmosfera.
MIN_CARD_ALPHA = 0.88


def atmosphere_css(look: Atmosphere) -> str:
    """Cores do Libadwaita e do aplicativo na atmosfera em uso."""
    shade = rgba("#000000", 0.24 if look.dark else 0.09)
    on_danger = look.bg if look.dark else "#FFFFFF"
    grounds = {
        "window": look.bg, "view": look.surface, "headerbar": look.sidebar,
        "sidebar": look.sidebar, "secondary-sidebar": look.sidebar, "card": look.surface,
        "dialog": look.bg, "popover": look.surface, "thumbnail": look.surface,
    }
    variables = {f"{name}-bg-color": color for name, color in grounds.items()}
    variables |= {f"{name}-fg-color": look.text for name in grounds}
    variables |= {f"{name}-shade-color": shade for name in grounds}
    variables |= {f"{name}-backdrop-color": color for name, color in grounds.items()}
    variables |= {
        "headerbar-border-color": look.border, "sidebar-border-color": look.border,
        "secondary-sidebar-border-color": look.border, "headerbar-darker-shade-color": look.border,
        "accent-bg-color": look.accent, "accent-fg-color": look.accent_text,
        "accent-color": look.accent_ink,
        "destructive-bg-color": look.danger, "destructive-fg-color": on_danger,
        "destructive-color": look.danger,
        "error-bg-color": look.danger, "error-fg-color": on_danger, "error-color": look.danger,
        "am-muted": look.muted, "am-border": look.border, "am-hover": look.hover,
        "am-soft": look.accent_soft, "am-surface": look.surface, "am-sidebar": look.sidebar,
        "am-glow": rgba(look.accent, look.glow),
        "am-shadow": rgba("#000000", 0.3 if look.dark else 0.1),
        "am-lift": look.lift,
        "am-mural": look.mural,
        "am-rule": look.border if look.name == "pride" else "transparent",
        "am-spectrum": spectrum_bands() if look.name == "pride" else "transparent, transparent",
    }
    return ":root { " + " ".join(f"--{key}: {value};" for key, value in variables.items()) + " }"


class LookSheet:
    """Cada combinação visual vira uma classe CSS reutilizada por notas iguais."""

    def __init__(self) -> None:
        self._rules: OrderedDict[tuple, tuple[str, str]] = OrderedDict()
        self._next = 0
        self._provider = Gtk.CssProvider()
        display = Gdk.Display.get_default()
        self._atmosphere = Gtk.CssProvider()
        self.refresh()
        base = Gtk.CssProvider()
        base.load_from_string(resources.files(__package__).joinpath("style.css").read_text("utf-8"))
        for provider in (self._atmosphere, base, self._provider):
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
            )

    def refresh(self) -> None:
        self._atmosphere.load_from_string(atmosphere_css(current()))

    def class_for(self, note: Note, *, card: bool = False) -> str:
        look = appearance(note.color, note.style, note.opacity, note.data)
        if card and note.style != "free":
            alpha = max(MIN_CARD_ALPHA, note.opacity)
            look["background_css"] = rgba(look["background"], alpha)
        if card and note.style == "free":
            # Sem papel de parede por trás, a prévia usa a superfície e a tinta do tema.
            look |= {"background_css": "transparent", "ink": "var(--window-fg-color)",
                     "secondary": "var(--am-muted)"}
        family = "mono" if note.style == "terminal" else note.font_family
        size = min(note.font_size, 15) if card else note.font_size
        bordered = note.style in ("glass", "atmosphere") or card and note.style != "free"
        key = (*look.values(), family, size, bordered)
        if key in self._rules:
            self._rules.move_to_end(key)
            return self._rules[key][0]
        name = f"look-{self._next}"
        self._next += 1
        rule = (
            f".{name} {{ background: {look['background_css']}; color: {look['ink']};"
            f" --note-secondary: {look['secondary']}; --note-background: {look['background']};"
            f" --note-shadow: {look['shadow_css']};"
            f" font-family: {FONT_FAMILIES[family]}; font-size: {size}px; }}"
        )
        if bordered:
            rule += f" .{name} {{ border: 1px solid {look['border_css']}; }}"
        self._rules[key] = (name, rule)
        while len(self._rules) > MAX_LOOKS:
            self._rules.popitem(last=False)
        self._provider.load_from_string("\n".join(rule for _name, rule in self._rules.values()))
        return name


_sheet: LookSheet | None = None


def look_sheet() -> LookSheet:
    global _sheet
    if _sheet is None:
        _sheet = LookSheet()
    return _sheet


def refresh_looks() -> None:
    """Repinta a interface depois de uma troca de atmosfera."""
    if _sheet:
        _sheet.refresh()


def apply_look(widget: Gtk.Widget, note: Note, *, card: bool = False) -> None:
    """Troca as classes visuais do componente pelas da nota."""
    current = look_sheet().class_for(note, card=card)
    for name in widget.get_css_classes():
        if (name.startswith("look-") and name != current) or name in STYLES:
            widget.remove_css_class(name)
    widget.add_css_class(current)
    widget.add_css_class(note.style)
