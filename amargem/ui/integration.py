"""Extensão do GNOME e Entrelinhas, nas configurações e na apresentação."""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from gi.repository import Adw, Gtk

from .. import __version__, entrelinhas, shell
from ..atmosphere import resolve
from ..i18n import _
from ..sync import SyncError, to_local

if TYPE_CHECKING:
    from ..app import Application

ACTIONS = {
    "missing": _("Instalar"), "disabled": _("Ativar"), "waiting": _("Ativar"),
    "user_disabled": _("Ativar"), "update": _("Atualizar"), "relogin": _("Encerrar sessão…"),
    "outdated": _("Encerrar sessão…"),
}
ENABLE_STATES = ("disabled", "waiting", "user_disabled")
LOGIN_STATES = ("relogin", "outdated")


SYNC_ERRORS = {
    "newer": _("O arquivo de sincronização veio de uma versão mais nova. Atualize o À Margem."),
    "busy": _("O Entrelinhas está usando o arquivo de sincronização. Tente de novo."),
}


def sync_status(app: "Application") -> tuple[str, str]:
    """Estado curto e explicação, sem prometer o que o Entrelinhas instalado ainda não faz."""
    sync = app.sync
    if sync.problem == "newer":
        return _("Indisponível"), SYNC_ERRORS["newer"]
    if sync.problem == "invalid" and not sync.enabled:
        return _("Desligada"), _("O arquivo em comum está ilegível. Ligar cria um novo e guarda "
                                 "uma cópia do atual.")
    if not sync.enabled:
        return _("Desligada"), _("Mantém tema, fonte, tamanho e cursor iguais nos dois e mostra a "
                                 "seta de envio nas notas.")
    if not sync.peer:
        return _("Ligada aqui"), _("O Entrelinhas instalado ainda não acompanha as mudanças de "
                                   "aparência. A seta de envio já funciona.")
    return _("Sincronizado"), _("Tema, fonte, tamanho e cursor acompanham os dois aplicativos.")


def set_sync(app: "Application", imported: dict[str, Any] | None, warn: Callable[[str], None],
             *, enabled: bool = True) -> bool:
    try:
        if enabled:
            app.sync.enable(imported)
        else:
            app.sync.disable()
    except SyncError as error:
        warn(SYNC_ERRORS.get(error.reason, _("Não foi possível gravar a sincronização.")))
        return False
    return True


class SyncRow(Adw.ActionRow):
    """Liga e desliga nos dois aplicativos; a mudança também pode vir do outro lado."""

    def __init__(self, app: "Application", warn: Callable[[str], None], owner: Gtk.Window):
        super().__init__(title=_("Sincronizar com o Entrelinhas"), subtitle_lines=4)
        self._app, self._warn = app, warn
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._handler = self.switch.connect("notify::active", self._toggled)
        self.add_suffix(self.switch)
        self.set_activatable_widget(self.switch)
        self._show()
        stop = app.sync.connect(self._show)
        owner.connect("unrealize", lambda _window: stop())

    def _show(self) -> None:
        with self.switch.handler_block(self._handler):
            self.switch.set_active(self._app.sync.enabled)
        self.set_subtitle(sync_status(self._app)[1])
        self.set_sensitive(self._app.sync.problem != "newer")

    def _toggled(self, *_args: object) -> None:
        if not self.switch.get_active():
            self._set(None, enabled=False)
            return
        theirs = entrelinhas.visual_preferences()
        config, dark = self._app.config, Adw.StyleManager.get_default().get_dark()
        ours = {**config.values, "theme": resolve(config["theme"], dark)}
        if all(ours[name] == value for name, value in to_local(theirs).items()):
            self._set(None)
            return
        dialog = Adw.AlertDialog(
            heading=_("Qual aparência deve valer?"),
            body=_("O À Margem e o Entrelinhas estão com temas ou fontes diferentes. Escolha a "
                   "que vai para a sincronização."))
        dialog.add_response("cancel", _("Cancelar"))
        dialog.add_response("ours", _("A do À Margem"))
        dialog.add_response("theirs", _("A do Entrelinhas"))
        dialog.set_response_appearance("theirs", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", lambda _d, answer: self._show() if answer == "cancel"
                       else self._set(theirs if answer == "theirs" else None))
        dialog.present(self)

    def _set(self, imported: dict[str, Any] | None, *, enabled: bool = True) -> None:
        set_sync(self._app, imported, self._warn, enabled=enabled)
        self._show()


def import_look(app: "Application") -> bool:
    """Copia a aparência uma vez, sem ligar a sincronização."""
    values = to_local(entrelinhas.visual_preferences())
    app.config.update(values)
    return bool(values)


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
                      margin_bottom=12, css_classes=["extension-row"])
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
        running = self._app.service.shell_info.get("version", "") if state == "active" else ""
        if state != "missing" and shell.needs_update():
            state, label = "update", _("Há uma versão nova da extensão")
        elif state in ENABLE_STATES and self._refused:
            label = _("O GNOME recusou a ativação. Verifique o aplicativo Extensões.")
        elif running and running != __version__:
            state, label = "outdated", _("Ativa na versão {version}. Saia da sessão e entre "
                                         "novamente para concluir a atualização.").format(
                                             version=running)
        self._display(state, label)

    def _display(self, state: str, label: str) -> None:
        self._state = state
        self._subtitle.set_label(label)
        self._button.set_visible(state in ACTIONS)
        self._button.set_label(ACTIONS.get(state, ""))
        # Encerrar a sessão é um passo opcional; não deve chamar mais atenção do que o resto.
        (self._button.remove_css_class if state in LOGIN_STATES else self._button.add_css_class)(
            "suggested-action")

    def _act(self, _button: Gtk.Button) -> None:
        if self._state in LOGIN_STATES:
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
