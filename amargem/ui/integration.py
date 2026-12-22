"""Linha com o estado da extensão do GNOME, usada nas configurações e na apresentação."""

from typing import TYPE_CHECKING

from gi.repository import Adw, Gtk

from .. import shell
from ..i18n import _

if TYPE_CHECKING:
    from ..app import Application

ACTIONS = {
    "missing": _("Instalar"), "disabled": _("Ativar"), "waiting": _("Ativar"),
    "update": _("Atualizar"),
}


class ExtensionRow(Adw.ActionRow):
    def __init__(self, app: "Application"):
        super().__init__(title=_("Extensão do GNOME Shell"), subtitle=_("Verificando…"))
        self.set_subtitle_lines(3)
        self._app = app
        self._state = ""
        self._button = Gtk.Button(valign=Gtk.Align.CENTER, visible=False)
        self._button.connect("clicked", self._act)
        self.add_suffix(self._button)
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
        elif state == "relogin" and not shell.enabled_on_login():
            state, label = "waiting", _("Instalada: ative para usar a partir da próxima sessão")
        self._state = state
        self.set_subtitle(label)
        self._button.set_visible(state in ACTIONS)
        self._button.set_label(ACTIONS.get(state, ""))

    def _act(self, _button: Gtk.Button) -> None:
        if self._state == "disabled":
            self._app.extension.enable(self._enabled)
            return
        if self._state == "waiting":
            shell.enable_on_login()
            self.refresh()
            return
        updating = self._state == "update"
        try:
            shell.install()
        except (shell.ExtensionError, OSError) as error:
            self.set_subtitle(str(error) if isinstance(error, shell.ExtensionError)
                              else _("Não foi possível copiar a extensão."))
            return
        shell.enable_on_login()
        if updating:
            self._button.set_visible(False)
            self.set_subtitle(_("Atualizada: saia da sessão e entre de novo para concluir"))
        else:
            self.refresh()

    def _enabled(self, accepted: bool) -> None:
        if accepted:
            self.refresh()
        else:
            self.set_subtitle(_("O GNOME recusou a ativação. Verifique o aplicativo Extensões."))
