"""Cores das notas e contraste conforme a WCAG 2."""

import re

from .i18n import _

COLORS = (
    ("#FFF0B8", _("Amarelo manteiga")),
    ("#DCEBD5", _("Verde sálvia")),
    ("#DCE9F7", _("Azul névoa")),
    ("#F7DDE4", _("Rosa antigo")),
    ("#E7DFF5", _("Lilás")),
    ("#F9DFC9", _("Pêssego")),
    ("#F1E9DA", _("Bege")),
    ("#FAFAFA", _("Branco")),
    ("#E7E8EB", _("Cinza")),
    ("#27292D", _("Grafite")),
)
COLOR_NAMES = dict(COLORS)

# Tons próximos do Sépia Noturno do Entrelinhas.
TERMINAL_BACKGROUND = "#29251F"
TERMINAL_FOREGROUND = "#E6D4B7"

INK, PAPER = "#2B2A27", "#F6F2E9"
MINIMUM_CONTRAST = 4.5


def normalize_color(value: str) -> str:
    text = str(value).strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
        text = "#" + "".join(character * 2 for character in text[1:])
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        raise ValueError("a cor deve estar no formato #RRGGBB")
    return text.upper()


def rgb(color: str) -> tuple[int, int, int]:
    color = normalize_color(color)
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def luminance(color: str) -> float:
    def channel(value: int) -> float:
        part = value / 255
        return part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in rgb(color))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def is_dark(color: str) -> bool:
    """Escura o bastante para servir de fundo ao estilo Terminal."""
    return luminance(color) < 0.12


def contrast(first: str, second: str) -> float:
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def text_color(background: str) -> str:
    """Tinta mais legível para um fundo; recorre a preto ou branco em tons médios."""
    best = max((INK, PAPER), key=lambda ink: contrast(ink, background))
    if contrast(best, background) >= MINIMUM_CONTRAST:
        return best
    return max(("#000000", "#FFFFFF"), key=lambda ink: contrast(ink, background))


def mix(first: str, second: str, amount: float) -> str:
    pairs = zip(rgb(first), rgb(second), strict=True)
    return "#" + "".join(f"{round(a + (b - a) * amount):02X}" for a, b in pairs)


def secondary_color(background: str, ink: str) -> str:
    """Suaviza a tinta para textos secundários sem perder a legibilidade."""
    for amount in (0.35, 0.25, 0.15):
        candidate = mix(ink, background, amount)
        if contrast(candidate, background) >= MINIMUM_CONTRAST:
            return candidate
    return ink


def rgba(color: str, alpha: float) -> str:
    red, green, blue = rgb(color)
    return f"rgba({red}, {green}, {blue}, {alpha:.2f})"


def appearance(color: str, style: str, opacity: float, data: dict | None = None) -> dict[str, str]:
    """Cores finais de uma nota, compartilhadas pelo GTK e pela extensão."""
    data = data or {}
    if style == "atmosphere":
        # Acompanha a atmosfera do aplicativo; a cor da nota fica guardada para os outros estilos.
        from .atmosphere import current

        look = current()
        return {
            "background": look.surface, "background_css": rgba(look.surface, opacity),
            "ink": look.text, "secondary": look.muted, "border_css": rgba(look.border, 1),
            "shadow_css": rgba("#000000", 0.75),
        }
    if style == "terminal":
        # A cor da nota só vira o fundo do terminal quando for escura.
        background = color if is_dark(color) else TERMINAL_BACKGROUND
        ink = data.get("terminal_color") or TERMINAL_FOREGROUND
        if contrast(ink, background) < MINIMUM_CONTRAST:
            ink = text_color(background)
        alpha = opacity
    elif style == "glass":
        background, ink = color, text_color(color)
        alpha = opacity * 0.72
    elif style == "free":
        # Sem fundo: a tinta clara ou escura é uma escolha de contraste do usuário.
        dark = data.get("free_ink") == "dark"
        background, ink = ("#FFFFFF", INK) if dark else ("#000000", "#FFFFFF")
        alpha = 0.0
        if data.get("free_backing"):
            alpha = 0.55
    else:
        background, ink, alpha = color, text_color(color), opacity
    return {
        "background": background,
        "background_css": rgba(background, alpha),
        "ink": ink,
        "secondary": secondary_color(background, ink) if style != "free" else ink,
        "border_css": rgba(ink, 0.18 if style == "glass" else 0.09),
        "shadow_css": rgba("#FFFFFF" if ink == INK else "#000000", 0.75),
    }
