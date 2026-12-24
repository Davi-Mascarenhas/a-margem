"""Bases das janelas auxiliares e das caixas embutidas, iguais às do Entrelinhas."""

from collections.abc import Callable
from typing import Any

from gi.repository import Adw, Gdk, GLib, Graphene, Gtk, Pango

from ..i18n import _


class AuxiliaryWindow(Adw.Window):
    """Um diálogo embutido encolheria junto com a central; uma janela própria aparece inteira.

    Para soltar o que foi conectado, use `unrealize`: o `destroy` só chega quando mais nada
    referencia a janela, e os próprios ouvintes a seguram.
    """

    def __init__(self, parent: Gtk.Widget, *, modal: bool = True, **properties: Any):
        super().__init__(
            transient_for=parent.get_root(), modal=modal, destroy_with_parent=True, **properties)
        shortcuts = Gtk.ShortcutController()
        shortcuts.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("Escape|<Control>w"),
            Gtk.CallbackAction.new(lambda *_args: self.close() or True),
        ))
        self.add_controller(shortcuts)


class InstantDialog(Adw.Dialog):
    """Caixa fixa sobre a janela, que abre e fecha na hora, sem animação."""

    def __init__(self, **properties: Any):
        super().__init__(presentation_mode=Adw.DialogPresentationMode.FLOATING, **properties)
        # `can_close` desligado leva todo fechamento a `close-attempt`, que o faz sem animação.
        self.set_can_close(False)
        self.connect("close-attempt", self._vanish)
        outside = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        outside.connect("released", self._clicked)
        self.add_controller(outside)
        # Com um diálogo aberto, os atalhos da janela não chegam a ela.
        shortcuts = Gtk.ShortcutController()
        shortcuts.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Control>w"),
            Gtk.CallbackAction.new(lambda *_args: self.close() or True)))
        self.add_controller(shortcuts)

    def appear(self, parent: Gtk.Widget) -> None:
        """Abre na hora, como no Entrelinhas; o Libadwaita só anima se o GTK permitir."""
        self._hold_animations()
        # A animação começaria quando a caixa aparece na tela, e não aqui.
        self._frames = 0
        self.add_tick_callback(self._opened)
        self.present(parent)

    def _opened(self, _dialog: Gtk.Widget, _clock: Gdk.FrameClock) -> bool:
        self._frames += 1
        if self._frames < 3:
            return GLib.SOURCE_CONTINUE
        self._release_animations()
        return GLib.SOURCE_REMOVE

    def _vanish(self, _dialog: Adw.Dialog) -> None:
        self._hold_animations()
        self.force_close()
        self._release_animations()

    @staticmethod
    def _hold_animations() -> None:
        Gtk.Settings.get_default().set_property("gtk-enable-animations", False)

    @staticmethod
    def _release_animations() -> None:
        # Desfaz a troca, em vez de fixar um valor: a preferência do sistema volta a valer.
        Gtk.Settings.get_default().reset_property("gtk-enable-animations")

    def _clicked(self, _gesture: Gtk.GestureClick, _times: int, x: float, y: float) -> None:
        """Clicar no fundo escurecido fecha a caixa."""
        inside, area = self.get_child().compute_bounds(self)
        if inside and not area.contains_point(Graphene.Point().init(x, y)):
            self.close()

    def _header(self, title: str) -> Gtk.Box:
        close = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat"],
                           valign=Gtk.Align.CENTER, tooltip_text=_("Fechar"))
        close.connect("clicked", lambda _button: self.close())
        header = Gtk.Box(spacing=12, css_classes=["settings-header"])
        header.append(Gtk.Label(label=title, xalign=0, hexpand=True, wrap=True,
                                wrap_mode=Pango.WrapMode.WORD_CHAR))
        header.append(close)
        return header


class AskDialog(InstantDialog):
    """Pergunta com as medidas e a ordem das caixas do Entrelinhas."""

    WIDTH = 440

    def __init__(self, title: str, message: str, choices: list[tuple[str, str]], main: str):
        super().__init__(title=title, content_width=self.WIDTH, css_classes=["settings", "ask"])
        self._answered: Callable[[str], None] | None = None
        self._behind: Gtk.Widget | None = None
        self.buttons: dict[str, Gtk.Button] = {}
        actions = Adw.WrapBox(child_spacing=8, line_spacing=8, align=1, css_classes=["ask-actions"])
        for name, label in choices:
            button = Gtk.Button(label=label, css_classes=["boxed", "primary" if name == main else "plain"])
            button.connect("clicked", lambda _button, name=name: self.answer(name))
            actions.append(button)
            self.buttons[name] = button
        text = Gtk.Label(label=message, xalign=0, yalign=0, wrap=True, css_classes=["ask-message"],
                         wrap_mode=Pango.WrapMode.WORD_CHAR)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(self._header(title))
        # Em uma janela baixa, só o texto rola; os botões continuam à vista.
        box.append(Gtk.ScrolledWindow(child=text, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      propagate_natural_height=True, vexpand=True))
        box.append(actions)
        self.set_child(box)
        self.set_focus(self.buttons[main])
        self.connect("closed", lambda _dialog: self._leave())

    def ask(self, parent: Gtk.Widget, answered: Callable[[str], None]) -> None:
        """Fechar sem escolher não responde nada."""
        self._answered = answered
        below = parent.get_ancestor(Adw.Dialog)
        if below:
            self._behind = below.get_child()
            self._behind.add_css_class("behind")
        self.appear(parent)

    def answer(self, name: str) -> None:
        answered, self._answered = self._answered, None
        self.close()
        if answered:
            answered(name)

    def _leave(self) -> None:
        if self._behind:
            self._behind.remove_css_class("behind")
            self._behind = None
