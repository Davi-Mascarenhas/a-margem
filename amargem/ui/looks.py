"""Folha de estilo gerada para as cores e fontes de cada nota."""

from collections import OrderedDict
from importlib import resources

from gi.repository import Gdk, Gtk

from ..models import Note
from ..palette import appearance

FONT_FAMILIES = {
    "sans": '"Ubuntu Sans", "Adwaita Sans", "Cantarell", sans-serif',
    "serif": '"Literata", "Noto Serif", "Liberation Serif", serif',
    "mono": '"Ubuntu Sans Mono", "Adwaita Mono", monospace',
}
STYLE_CLASSES = ("paper", "glass", "free", "terminal")
# Suficiente para todas as notas visíveis; combinações antigas são descartadas.
MAX_LOOKS = 400


class LookSheet:
    """Cada combinação visual vira uma classe CSS reutilizada por notas iguais."""

    def __init__(self) -> None:
        self._rules: OrderedDict[tuple, tuple[str, str]] = OrderedDict()
        self._next = 0
        self._provider = Gtk.CssProvider()
        display = Gdk.Display.get_default()
        base = Gtk.CssProvider()
        base.load_from_string(resources.files(__package__).joinpath("style.css").read_text("utf-8"))
        for provider in (base, self._provider):
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
            )

    def class_for(self, note: Note, *, card: bool = False) -> str:
        look = appearance(note.color, note.style, note.opacity, note.data)
        if card and note.style == "free":
            # Sem papel de parede por trás, a prévia usa a superfície e a tinta do tema.
            look |= {"background_css": "var(--card-bg-color)", "ink": "var(--card-fg-color)",
                     "secondary": "alpha(currentColor, 0.7)"}
        family = "mono" if note.style == "terminal" else note.font_family
        size = min(note.font_size, 15) if card else note.font_size
        key = (*look.values(), family, size)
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
        if note.style == "glass":
            rule += f" .{name} {{ border: 1px solid {look['border_css']}; }}"
        elif card and note.style == "free":
            rule += f" .{name} {{ border: 1px dashed alpha(currentColor, 0.35); }}"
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


def apply_look(widget: Gtk.Widget, note: Note, *, card: bool = False) -> None:
    """Troca as classes visuais do componente pelas da nota."""
    current = look_sheet().class_for(note, card=card)
    for name in widget.get_css_classes():
        if (name.startswith("look-") and name != current) or name in STYLE_CLASSES:
            widget.remove_css_class(name)
    widget.add_css_class(current)
    widget.add_css_class(note.style)
