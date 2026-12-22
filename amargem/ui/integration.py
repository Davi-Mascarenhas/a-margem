"""Linha com o estado da extensão do GNOME, usada nas configurações e na apresentação."""

from typing import TYPE_CHECKING

from gi.repository import Adw, Gtk

from .. import shell
from ..i18n import _

if TYPE_CHECKING:
    from ..app import Application

ACTIONS = {
    "missing": _("Instalar"), "disabled": _("Ativar"), "waiting": _("Ativar"),
    "user_disabled": _("Ativar"), "update": _("Atualizar"), "relogin": _("Encerrar sessão…"),
}
ENABLE_STATES = ("disabled", "waiting", "user_disabled")


class ExtensionRow(Adw.PreferencesRow):
    """O botão fica abaixo do texto, que assim nunca disputa a largura com ele."""

    def __init__(self, app: "Application"):
        super().__init__(title=_("Extensão do GNOME Shell"), activatable=False)
        self._app = app
        self._state = ""
        self._refused = False
        self._subtitle = Gtk.Label(label=_("Verificando…"), xalign=0, wrap=True,
                                   css_classes=["caption", "dim-label"])
        self._button = Gtk.Button(halign=Gtk.Align.START, visible=False, margin_top=8)
        self._button.connect("clicked", self._act)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_top=12,
                      margin_bottom=12, margin_start=12, margin_end=12)
        for widget in (Gtk.Label(label=self.get_title(), xalign=0, wrap=True), self._subtitle,
                       self._button):
            box.append(widget)
        self.set_child(box)
        self._stop = None
        self.connect("map", self._start)
        self.connect("unmap", self._pause)

    def _start(self, _row: Gtk.Widget) -> None:
        self._stop = self._app.watch_shell(self.refresh)
        self.refresh()

    def _pause(self, _row: Gtk.Widget) -> None:
        if self._stop:
            self._stop()
            self._stop = None

    def refresh(self) -> None:
        self._app.extension.status(self._app.shell_active, self._show)

    def _show(self, state: str) -> None:
        label = shell.STATUS_LABELS[state]
        if state != "missing" and shell.needs_update():
            state, label = "update", _("Há uma versão nova da extensão")
        elif state in ENABLE_STATES and self._refused:
            label = _("O GNOME recusou a ativação. Verifique o aplicativo Extensões.")
        self._display(state, label)

    def _display(self, state: str, label: str) -> None:
        self._state = state
        self._subtitle.set_label(label)
        self._button.set_visible(state in ACTIONS)
        self._button.set_label(ACTIONS.get(state, ""))
        # Encerrar a sessão é um passo opcional; não deve chamar mais atenção do que o resto.
        (self._button.remove_css_class if state == "relogin" else self._button.add_css_class)(
            "suggested-action")

    def _act(self, _button: Gtk.Button) -> None:
        if self._state == "relogin":
            self._app.extension.log_out(self._logging_out)
            return
        if self._state in ENABLE_STATES:
            self._app.extension.enable(self._enabled)
            return
        updating = self._state == "update"
        try:
            shell.install()
        except (shell.ExtensionError, OSError) as error:
            self._subtitle.set_label(str(error) if isinstance(error, shell.ExtensionError)
                                     else _("Não foi possível copiar a extensão."))
            return
        if updating:
            shell.enable_on_login()
            self._display("relogin", _("Atualizada: saia da sessão e entre de novo para concluir"))
        else:
            self._app.extension.enable(self._enabled)

    def _enabled(self, accepted: bool) -> None:
        self._refused = not accepted
        self.refresh()

    def _logging_out(self, accepted: bool) -> None:
        if not accepted:
            self._subtitle.set_label(
                _("Encerre a sessão pelo menu do sistema, no canto superior direito."))
