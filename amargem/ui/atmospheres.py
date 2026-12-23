"""Escolha entre as seis atmosferas, cada uma com uma prévia nas próprias cores."""

from gi.repository import Gdk, Gtk

from ..atmosphere import ATMOSPHERES, SYSTEM, resolve, spectrum_bands
from ..config import Config
from ..i18n import _

_previews: Gtk.CssProvider | None = None


def _preview_classes() -> None:
    global _previews
    if _previews is None:
        rules = []
        for look in ATMOSPHERES.values():
            # A Pride leva a mesma linha em arco-íris da prévia do Entrelinhas.
            line = f"linear-gradient(90deg, {spectrum_bands()})" if look.name == "pride" else "none"
            rules.append(
                f".atmosphere-{look.name} {{ background: {look.bg}; border-color: {look.border};"
                f" background-image: {line}; background-size: 36px 2px;"
                " background-position: calc(100% - 8px) calc(100% - 6px);"
                " background-repeat: no-repeat; }"
                f" .atmosphere-{look.name} .line {{ background: {look.text}; }}"
                f" .atmosphere-{look.name} .caret {{ background-color: {look.accent}; }}")
        _previews = Gtk.CssProvider()
        _previews.load_from_string("\n".join(rules))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), _previews, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)


class AtmospherePicker(Gtk.FlowBox):
    """Acompanha a configuração: a escolha também pode vir do Entrelinhas."""

    def __init__(self, config: Config, owner: Gtk.Widget):
        super().__init__(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
            max_children_per_line=3, column_spacing=8, row_spacing=8, hexpand=True)
        _preview_classes()
        self._config = config
        self.buttons: dict[str, Gtk.ToggleButton] = {}
        group = None
        for look in ATMOSPHERES.values():
            button = Gtk.ToggleButton(group=group, css_classes=["atmosphere-card"],
                                      child=self._preview(look.name, look.label))
            group = group or button
            button.update_property([Gtk.AccessibleProperty.LABEL], [look.label])
            button.connect("toggled", self._chosen, look.name)
            self.buttons[look.name] = button
            # Um só ponto de foco por atmosfera: o botão, e não a célula em volta dele.
            self.append(Gtk.FlowBoxChild(child=button, focusable=False))
        self._show(config["theme"])
        stop = config.connect(
            lambda name: name == "theme" and self._show(config["theme"]))
        # Em uma página nunca aberta, este componente não chega a ter o próprio `unrealize`.
        owner.connect("unrealize", lambda _window: stop())

    @staticmethod
    def _preview(name: str, label: str) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       css_classes=["atmosphere-preview", f"atmosphere-{name}"])
        for _line in range(2):
            page.append(Gtk.Box(css_classes=["line"]))
        last = Gtk.Box(spacing=8)
        last.append(Gtk.Box(css_classes=["line", "third"], valign=Gtk.Align.START))
        last.append(Gtk.Box(css_classes=["caret"]))
        page.append(last)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(page)
        caption = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, margin_top=2)
        caption.append(Gtk.Image(icon_name=f"a-margem-{name}-symbolic"))
        caption.append(Gtk.Label(label=label, ellipsize=3))
        box.append(caption)
        return box

    def _show(self, theme: str) -> None:
        for name, button in self.buttons.items():
            button.set_active(name == theme)

    def _chosen(self, button: Gtk.ToggleButton, name: str) -> None:
        if button.get_active():
            self._config["theme"] = name


def follow_system(config: Config, dark: bool, enabled: bool) -> None:
    """Liga ou desliga o acompanhamento do GNOME, sem trocar as cores do momento."""
    if enabled:
        config["theme"] = SYSTEM
    elif config["theme"] == SYSTEM:
        config["theme"] = resolve(SYSTEM, dark)


FOLLOW_SYSTEM = _("Acompanhar o sistema")
FOLLOW_SYSTEM_HINT = _("Alterna entre Claro e Escuro com o GNOME")
