"""Base das janelas auxiliares, independentes do tamanho da janela que as abriu."""

from typing import Any

from gi.repository import Adw, Gtk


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
