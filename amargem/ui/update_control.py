"""Seção Atualizações da aba Sobre, com os passos e avisos do Entrelinhas."""

from typing import TYPE_CHECKING

from gi.repository import Adw, Gtk

from .. import updates
from ..i18n import _
from .modal import AskDialog

if TYPE_CHECKING:
    from ..app import Application


def _label(text: str = "", *classes: str) -> Gtk.Label:
    return Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=2, css_classes=list(classes))


class UpdateControl(Gtk.Box):
    def __init__(self, app: "Application"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["updates"])
        self.updater = app.updater
        self._shown = ""
        self._status = _label()
        self._version = _label("", "update-version")
        self._notes = _label("", "update-notes")
        self._notes.set_selectable(True)
        self._notes_view = Gtk.ScrolledWindow(
            child=self._notes, hscrollbar_policy=Gtk.PolicyType.NEVER, max_content_height=130,
            propagate_natural_height=True, overlay_scrolling=False)
        self._warning = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                                css_classes=["update-warning"])
        heading = Gtk.Box(spacing=8)
        heading.append(Gtk.Image(icon_name="dialog-warning-symbolic", pixel_size=16))
        heading.append(_label(_("Esta atualização é uma pré-release."), "heading"))
        self._warning.append(heading)
        self._warning.append(_label(_("Esta versão ainda está em avaliação.")))
        self._bar = Gtk.ProgressBar()
        self._bar.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Download da atualização")])
        self._hint = _label("", "small")
        self._check = self._button(self._ask_to_check)
        self._wait = self._button(self.updater.wait_for_stable, "primary")
        self._wait.set_label(_("Esperar versão estável"))
        self._apply = self._button(self._ask_to_apply)
        actions = Adw.WrapBox(child_spacing=8, line_spacing=8, css_classes=["update-actions"])
        for button in (self._check, self._wait, self._apply):
            actions.append(button)
        for widget in (self._version, self._notes_view, self._warning, self._status, self._bar,
                       self._hint, actions):
            self.append(widget)
        stop = self.updater.connect(self._show)
        self.connect("unrealize", lambda _widget: stop())
        self._show()

    @staticmethod
    def _button(clicked, *classes: str) -> Gtk.Button:
        button = Gtk.Button(css_classes=["boxed", *classes])
        button.connect("clicked", lambda _button: clicked())
        return button

    def _status_text(self) -> str:
        phase, message = self.updater.phase, self.updater.message
        if message:
            return message
        return {
            "checking": _("Procurando atualização…"),
            "current": _("Não encontramos uma atualização mais recente."),
            "waiting": _("Você escolheu esperar a versão estável. O aplicativo não foi alterado."),
            "downloading": _("Baixando atualização · {percent}%").format(
                percent=round(self.updater.progress * 100)),
            "installing": _("Instalando atualização. O sistema pode pedir sua senha."),
            "installed": _("Atualização instalada. Reinicie o À Margem para usá-la."),
        }.get(phase, "")

    def _show(self) -> None:
        phase, release = self.updater.phase, self.updater.release
        busy, preview = self.updater.busy, bool(release and release.prerelease)
        possible = updates.can_install()
        text = self._status_text()
        self._status.set_label(text)
        self._status.set_visible(bool(text))
        self._status.set_css_classes(["error"] if phase == "error" else [])
        self._version.set_visible(release is not None)
        self._notes_view.set_visible(bool(release and release.notes))
        if release:
            self._version.set_label(_("Versão {version} disponível").format(version=release.version))
            self._notes.set_label(release.notes)
        self._warning.set_visible(preview and phase != "installed")
        self._bar.set_visible(phase == "downloading")
        self._bar.set_fraction(self.updater.progress)
        self._hint.set_visible(release is not None and phase != "installed")
        self._hint.set_label(
            _("A instalação pede sua senha, fecha e reabre o À Margem. O que você escreveu é salvo "
              "antes.") if possible
            else _("Esta cópia não veio do pacote .deb. Atualize do mesmo jeito que a instalou."))
        self._check.set_label(_("Tentar novamente") if phase == "error" and not release
                              else _("Procurar atualização"))
        offering = release is not None and phase != "installed"
        self._wait.set_visible(offering and preview)
        self._apply.set_visible(offering and possible)
        self._apply.set_label(_("Atualizar para pré-release") if preview
                              else _("Instalar e reiniciar") if phase == "ready"
                              else _("Baixar e instalar"))
        self._apply.set_css_classes(["boxed", "quiet" if preview else "primary"])
        for button in (self._check, self._wait, self._apply):
            button.set_sensitive(not busy)
        if phase != self._shown:
            self._shown = phase
            spoken = text or (self._version.get_label() if release else "")
            if spoken and self.get_mapped():
                self.announce(spoken, Gtk.AccessibleAnnouncementPriority.MEDIUM)
            if phase == "available" and self.get_mapped():
                # O botão usado ficou desligado durante a consulta; o foco segue para a escolha.
                (self._wait if preview else self._apply if possible else self._check).grab_focus()

    def _ask_to_check(self) -> None:
        AskDialog(
            _("Permitir acesso à internet para procurar atualizações?"),
            _("O À Margem consultará versões estáveis e pré-releases no GitHub. Nenhuma nota será "
              "enviada. A autorização vale para esta consulta e para o download que você "
              "solicitar em seguida."),
            [("cancel", _("Cancelar")), ("allow", _("Permitir consulta"))], "allow",
        ).ask(self, lambda answer: answer == "allow" and self.updater.check())

    def _ask_to_apply(self) -> None:
        release = self.updater.release
        if self.updater.phase == "ready":  # Já confirmada; faltou só a senha.
            self.updater.apply()
            return
        # A janela da senha é do sistema, por segurança; aqui ela pelo menos é anunciada.
        password = _("Depois do download, o sistema pedirá sua senha em uma janela própria. O que "
                     "você escreveu é salvo, e o À Margem reabre sozinho.")
        if not release.prerelease:
            AskDialog(
                _("Instalar a versão {version}?").format(version=release.version), password,
                [("cancel", _("Cancelar")), ("apply", _("Baixar e instalar"))], "apply",
            ).ask(self, lambda answer: answer == "apply" and self.updater.apply())
            return
        actions = {"wait": self.updater.wait_for_stable, "apply": self.updater.apply}
        AskDialog(
            _("Tem certeza de que deseja instalar esta pré-release?"),
            _("A versão {version} ainda está em avaliação e pode ter falhas. Se preferir, espere a "
              "versão estável: nada muda no aplicativo.").format(version=release.version)
            + "\n\n" + password,
            [("apply", _("Atualizar para pré-release")), ("wait", _("Esperar versão estável"))],
            "wait",
        ).ask(self, lambda answer: actions[answer]())
