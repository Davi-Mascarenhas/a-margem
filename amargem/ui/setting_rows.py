"""Peças das configurações, nos moldes das do Entrelinhas."""

from collections.abc import Callable
from typing import Any

from gi.repository import Gtk

from ..i18n import _


def _text(label: str, *classes: str, **properties: Any) -> Gtk.Label:
    return Gtk.Label(label=label, xalign=0, wrap=True, css_classes=list(classes), **properties)


class SettingRow(Gtk.Box):
    """Título e explicação de um lado, o controle do outro e uma linha embaixo."""

    def __init__(self, title: str, subtitle: str = "", control: Gtk.Widget | None = None,
                 *, selectable: bool = False):
        super().__init__(spacing=20, css_classes=["setting-row"])
        self._title = _text(title)
        self._subtitle = _text(subtitle, "small", selectable=selectable, visible=bool(subtitle))
        self.control = control
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True,
                        valign=Gtk.Align.CENTER)
        texts.append(self._title)
        texts.append(self._subtitle)
        self.append(texts)
        if control:
            control.set_valign(Gtk.Align.CENTER)
            self._describe()
            self.append(control)

    def _describe(self) -> None:
        """Um botão com texto já tem nome; nele, o título da linha entra como descrição."""
        named = isinstance(self.control, Gtk.Button) and self.control.get_label()
        title, subtitle = self.get_title(), self.get_subtitle().strip()
        self.control.update_property(
            [Gtk.AccessibleProperty.DESCRIPTION], [title if named else subtitle])
        if not named:
            self.control.update_property([Gtk.AccessibleProperty.LABEL], [title])

    def get_title(self) -> str:
        return self._title.get_label()

    def get_subtitle(self) -> str:
        return self._subtitle.get_label()

    def set_subtitle(self, text: str) -> None:
        self._subtitle.set_label(text)
        self._subtitle.set_visible(bool(text))
        if self.control:
            self._describe()

    def stack(self, stacked: bool) -> None:
        """Em telas estreitas, um controle largo passa para baixo do texto."""
        if self.control and not isinstance(self.control, Gtk.Switch):
            self.set_orientation(
                Gtk.Orientation.VERTICAL if stacked else Gtk.Orientation.HORIZONTAL)
            self.set_spacing(8 if stacked else 20)
            self.control.set_halign(Gtk.Align.START if stacked else Gtk.Align.END)


class SwitchRow(SettingRow):
    """O texto também liga e desliga, como o rótulo de um campo."""

    def __init__(self, title: str, subtitle: str = "", active: bool = False):
        self.switch = Gtk.Switch(active=active)
        super().__init__(title, subtitle, self.switch)
        clicks = Gtk.GestureClick()
        clicks.connect("released", self._clicked)
        self.get_first_child().add_controller(clicks)

    def _clicked(self, _gesture: Gtk.GestureClick, _times: int, _x: float, _y: float) -> None:
        self.switch.set_active(not self.switch.get_active())

    def get_active(self) -> bool:
        return self.switch.get_active()

    def set_active(self, active: bool) -> None:
        self.switch.set_active(active)


def boxed_select(options: list[str]) -> Gtk.DropDown:
    select = Gtk.DropDown(model=Gtk.StringList.new(options), css_classes=["select"])
    # A lista mostra os nomes inteiros; só a caixa, de largura limitada, os abrevia.
    select.set_list_factory(select.get_factory())
    short = Gtk.SignalListItemFactory()
    short.connect("setup", lambda _f, item: item.set_child(
        Gtk.Label(xalign=0, ellipsize=3, max_width_chars=20)))
    short.connect("bind", lambda _f, item: item.get_child().set_label(
        item.get_item().get_string()))
    select.set_factory(short)
    return select


def slider(low: float, high: float, step: float) -> Gtk.Scale:
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
    scale.set_size_request(170, -1)
    # Rolar a página com o ponteiro sobre a régua não pode mudar a opção.
    controllers = scale.observe_controllers()
    for controller in [controllers.get_item(i) for i in range(controllers.get_n_items())]:
        if isinstance(controller, Gtk.EventControllerScroll):
            scale.remove_controller(controller)
    return scale


def poetic_heading(title: str) -> Gtk.Widget:
    line = Gtk.Overlay(child=_text(title, "serif-title", "title-1", "poetic"))
    line.add_overlay(Gtk.Box(css_classes=["poetic-line"], halign=Gtk.Align.END,
                             valign=Gtk.Align.END, can_target=False))
    return line


def group(title: str, *rows: Gtk.Widget, description: str = "") -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    if title:
        box.append(_text(title, "group-title"))
    if description:
        box.append(_text(description, "small", "group-text"))
    for row in rows:
        box.append(row)
    return box


class SettingsPage(Gtk.ScrolledWindow):
    def __init__(self, name: str, title: str, icon: str, *groups: Gtk.Widget, heading: str = "",
                 text: str = ""):
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["settings-content"])
        super().__init__(name=name, child=content, hscrollbar_policy=Gtk.PolicyType.NEVER,
                         overlay_scrolling=False)
        # Sem isto, uma área rolável dentro da página ficaria reduzida à altura mínima.
        content.get_parent().set_vscroll_policy(Gtk.ScrollablePolicy.NATURAL)
        self.title, self.icon = title, icon
        if heading:
            content.append(poetic_heading(heading))
        if text:
            content.append(_text(text, "lead"))
        for widget in groups:
            content.append(widget)


def shortcut_box(label: str, clicked: Callable[[], None]) -> Gtk.Button:
    button = Gtk.Button(label=label, css_classes=["boxed", "shortcut"],
                        tooltip_text=_("Alterar atalho"))
    button.connect("clicked", lambda _button: clicked())
    return button
