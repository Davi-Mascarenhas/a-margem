"""As seis atmosferas, com as mesmas cores do Entrelinhas (`src/styles.css`)."""

from dataclasses import dataclass, replace

from .i18n import _
from .palette import MINIMUM_CONTRAST, contrast, mix

SPECTRUM = ("#F0647B", "#F5A052", "#EFD052", "#63C58C", "#60A9E9", "#B18AED")
SYSTEM = "system"
# Sombra das caixas que flutuam sobre a janela.
LIFTS = {"light": "#262D2426", "dark": "#00000088", "sepia": "#17130F99", "carmine": "#12080C99",
         "pride": "#100B1799", "tide": "#25434B26"}


@dataclass(frozen=True)
class Atmosphere:
    name: str
    label: str
    dark: bool
    bg: str
    surface: str
    sidebar: str
    text: str
    muted: str
    border: str
    hover: str
    accent: str
    accent_text: str
    accent_soft: str
    danger: str

    @property
    def mural(self) -> str:
        """Canto mais fechado do degradê que fica atrás das notas."""
        return mix(self.sidebar, self.bg, 0.4)

    @property
    def lift(self) -> str:
        return LIFTS[self.name]

    @property
    def glow(self) -> float:
        """Força do brilho de destaque que se soma ao mural."""
        return 0.09 if self.dark else 0.07

    @property
    def accent_ink(self) -> str:
        """Destaque usado como texto, legível também sobre a seleção."""
        return _readable(self.accent, self.text, (self.bg, self.surface, self.sidebar,
                                                  self.accent_soft))


def _readable(color: str, ink: str, backgrounds: tuple[str, ...]) -> str:
    """Aproxima a cor da tinta só o necessário para o contraste mínimo em todos os fundos."""
    for step in range(21):
        candidate = mix(color, ink, step / 20)
        if all(contrast(candidate, background) >= MINIMUM_CONTRAST for background in backgrounds):
            return candidate
    return ink


def _build(*values: object) -> Atmosphere:
    look = Atmosphere(*values)
    grounds = (look.bg, look.surface, look.sidebar)
    # No pior ponto do mural, os dois brilhos se encontram.
    peaks = tuple(mix(mix(ground, look.accent, look.glow), look.accent, look.glow)
                  for ground in (look.bg, look.mural))
    return replace(look, muted=_readable(look.muted, look.text, (*grounds, look.hover, *peaks)),
                   danger=_readable(look.danger, look.text, grounds))


# nome, rótulo, escura, bg, surface, sidebar, text, muted, border, hover, accent, accent-text,
# accent-soft e danger
ATMOSPHERES: dict[str, Atmosphere] = {
    look.name: look
    for look in (
        _build("light", _("Claro"), False, "#F7F7F5", "#FFFFFF", "#EFEFEB", "#292C27", "#74786F",
               "#E1E3DC", "#E6E9DF", "#607653", "#FFFFFF", "#E3E9DA", "#B45149"),
        _build("dark", _("Escuro"), True, "#1B1C1F", "#24262A", "#202125", "#F1F1ED", "#A0A0A5",
               "#36383C", "#303338", "#A7BB99", "#1D2719", "#303A2D", "#E68F84"),
        _build("sepia", _("Sépia Noturno"), True, "#29251F", "#332E27", "#2E2922", "#E6D4B7",
               "#AA9A83", "#494034", "#40382D", "#BE9A69", "#29251F", "#493D2B", "#E29A7F"),
        _build("carmine", _("Carmim"), True, "#211619", "#302126", "#291B20", "#F1DFE1", "#B99AA2",
               "#53343F", "#432B34", "#E7A0AE", "#30151D", "#50303B", "#FFC18B"),
        _build("pride", _("Pride"), True, "#201C26", "#2B2533", "#25202D", "#EEE5F3", "#B0A0BD",
               "#493C55", "#3B3046", "#C5A5E8", "#281A37", "#453251", "#F3A09D"),
        _build("tide", _("Maré"), False, "#E6F0F9", "#F3F8FD", "#D7E5F2", "#233C49", "#4D6675",
               "#B9CFDF", "#C9DDEC", "#2C677D", "#FFFFFF", "#C8DFEF", "#A43E42"),
    )
}
THEMES = (SYSTEM, *ATMOSPHERES)

_current = ATMOSPHERES["light"]


def spectrum_bands() -> str:
    """Faixas nítidas, como no Entrelinhas, e não um degradê entre as cores."""
    step = 100 / len(SPECTRUM)
    return ", ".join(f"{color} {index * step:.2f}% {(index + 1) * step:.2f}%"
                     for index, color in enumerate(SPECTRUM))


def resolve(theme: str, system_dark: bool) -> str:
    """Nome da atmosfera de um tema; “system” acompanha a preferência do GNOME."""
    if theme == SYSTEM:
        return "dark" if system_dark else "light"
    return theme


def current() -> Atmosphere:
    """Atmosfera em uso. É global, como a folha de estilo do GTK que depende dela."""
    return _current


def set_current(name: str) -> bool:
    global _current
    changed = _current.name != name
    _current = ATMOSPHERES[name]
    return changed
