"""Boas-vindas da primeira execução e convite para sincronizar com o Entrelinhas."""

from typing import TYPE_CHECKING

from gi.repository import Adw, GLib, GObject, Gtk

from .. import APP_ID, APP_NAME, autostart, entrelinhas
from ..atmosphere import ATMOSPHERES, SYSTEM
from ..i18n import _
from ..models import STYLE_LABELS, STYLES, Note
from ..sync import to_local
from .appearance import FONT_LABELS, Choice
from .atmospheres import FOLLOW_SYSTEM, FOLLOW_SYSTEM_HINT, AtmospherePicker, follow_system
from .integration import ExtensionRow, set_sync
from .looks import apply_look
from .modal import AuxiliaryWindow

if TYPE_CHECKING:
    from .main_window import MainWindow

PAGE_WIDTH = 540
CURSOR_LABELS = {"block": _("Cursor em bloco"), "thin": _("Cursor fino")}


class NoteSample(Gtk.Box):
    """Uma nota sobre um pedaço de papel de parede, com a aparência escolhida."""

    def __init__(self) -> None:
        super().__init__(css_classes=["sample-desk"])
        self._title = Gtk.Label(label=_("À margem do livro"), xalign=0, css_classes=["card-title"])
        text = Gtk.Label(
            label=_("Voltar ao capítulo dois.\nQuem escreveu esta anotação?"), xalign=0)
        self._note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True,
                             halign=Gtk.Align.CENTER, width_request=250,
                             css_classes=["note-card", "sample-note"])
        self._note.append(self._title)
        self._note.append(text)
        self.append(self._note)

    def show(self, color: str, style: str) -> None:
        # A opacidade do Vidro nas notas novas também deixa o fundo aparecer.
        apply_look(self._note, Note(color=color, style=style))


class OnboardingWindow(AuxiliaryWindow):
    """Quatro etapas; para quem já usava o À Margem, só a do Entrelinhas (`invite`)."""

    def __init__(self, central: "MainWindow", *, invite: bool = False):
        super().__init__(
            central, title=APP_NAME if invite else _("Boas-vindas ao À Margem"),
            default_width=640, default_height=560 if invite else 700, width_request=400,
            height_request=360)
        self.app, self.config = central.app, central.config
        self._invite = invite
        self._found = entrelinhas.detect()
        # Lido uma vez: o que aparece na página é exatamente o que será importado.
        self._theirs = entrelinhas.visual_preferences() if self._found else {}
        self._options: dict[str, Gtk.ToggleButton] = {}
        steps = [(_("Boas-vindas"), self._intro), (_("Seu tema"), self._look),
                 (_("Área de trabalho"), self._desktop), ("Entrelinhas", self._companion)]
        if invite:
            steps = steps[-1:]
        self._pages = [build() for _label, build in steps]
        self._position = 0
        self._stack = Gtk.Stack(
            vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
            transition_duration=180 if self.config["animations"] else 0,
            vhomogeneous=False, hhomogeneous=False,
        )
        for index, page in enumerate(self._pages):
            self._stack.add_named(page, str(index))
        self._steps = self._build_steps([label for label, _build in steps])
        self._steps.set_visible(not invite)
        self._count = Gtk.Label(css_classes=["dim-label"], hexpand=True, xalign=0)
        self._back = Gtk.Button(label=_("Voltar"))
        self._back.connect("clicked", lambda _button: self._go(-1))
        self._next = Gtk.Button(css_classes=["suggested-action"])
        self._next.connect("clicked", lambda _button: self._go(1))
        footer = Gtk.Box(spacing=8, css_classes=["welcome-foot"])
        for widget in (self._count, self._back, self._next):
            footer.append(widget)
        self.toasts = Adw.ToastOverlay(child=self._stack)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for widget in (self._steps, self.toasts):
            content.append(widget)
        view = Adw.ToolbarView(content=content)
        view.add_top_bar(Adw.HeaderBar(css_classes=["central-bar"]))
        view.add_bottom_bar(footer)
        self.set_content(view)
        self.set_default_widget(self._next)
        self.connect("close-request", self._remember)
        self._go(0)

    def _remember(self, _window: Gtk.Window) -> bool:
        # Fechar de qualquer maneira conta como visto: nada disto volta sozinho.
        self.config.update({"onboarding_done": True,
                            **({"sync_offered": True} if self._found else {})})
        return False

    @staticmethod
    def _build_steps(labels: list[str]) -> Gtk.Widget:
        steps = Adw.WrapBox(child_spacing=6, line_spacing=4, css_classes=["steps"])
        for index, label in enumerate(labels, 1):
            step = Gtk.Box(spacing=6, css_classes=["step"])
            step.append(Gtk.Label(label=str(index), css_classes=["number"],
                                  valign=Gtk.Align.CENTER))
            step.append(Gtk.Label(label=label))
            steps.append(step)
        return steps

    def _go(self, step: int) -> None:
        if self._position + step >= len(self._pages):
            if self._apply_companion():
                self.close()
            return
        self._position = max(0, self._position + step)
        last = self._position == len(self._pages) - 1
        self._stack.set_visible_child_name(str(self._position))
        child, index = self._steps.get_first_child(), 0
        while child:
            (child.add_css_class if index == self._position else child.remove_css_class)("current")
            child, index = child.get_next_sibling(), index + 1
        self._count.set_label("" if self._invite else _("Etapa {current} de {total}").format(
            current=self._position + 1, total=len(self._pages)))
        self._back.set_visible(self._position > 0)
        self._next.set_label(_("Concluir") if last else _("Continuar"))
        self._next.grab_focus()

    @staticmethod
    def _page(title: str, text: str, *widgets: Gtk.Widget,
              icon: Gtk.Image | None = None) -> Gtk.ScrolledWindow:
        """Rola quando a janela é baixa demais, em vez de cortar o conteúdo."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=20,
                       margin_end=20, margin_top=20, margin_bottom=20)
        if icon:
            page.append(icon)
            page.set_valign(Gtk.Align.CENTER)
        centered = icon is not None
        page.append(Gtk.Label(
            label=title, css_classes=["serif-title", "title-1"], wrap=True, xalign=0.5 if centered
            else 0, justify=Gtk.Justification.CENTER if centered else Gtk.Justification.LEFT))
        page.append(Gtk.Label(
            label=text, wrap=True, css_classes=["dim-label"], xalign=0.5 if centered else 0,
            max_width_chars=48 if centered else -1, margin_bottom=4,
            justify=Gtk.Justification.CENTER if centered else Gtk.Justification.LEFT))
        for widget in widgets:
            page.append(widget)
        return Gtk.ScrolledWindow(
            child=Adw.Clamp(child=page, maximum_size=PAGE_WIDTH + 40),
            hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, vexpand=True,
        )

    def _intro(self) -> Gtk.Widget:
        return self._page(
            _("Pequenas anotações para grandes ideias."),
            _("Escreva uma nota, deixe-a sobre a área de trabalho e volte a ela quando precisar. "
              "Tudo é salvo sozinho, só neste computador."),
            icon=Gtk.Image(icon_name=APP_ID, pixel_size=112, halign=Gtk.Align.CENTER),
        )

    @staticmethod
    def _field(label: str, *widgets: Gtk.Widget) -> Gtk.Box:
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        field.append(Gtk.Label(label=label, xalign=0, css_classes=["heading"]))
        for widget in widgets:
            field.append(widget)
        return field

    def _look(self) -> Gtk.Widget:
        self._sample = NoteSample()
        manager = Adw.StyleManager.get_default()
        system = Adw.SwitchRow(title=FOLLOW_SYSTEM, subtitle=FOLLOW_SYSTEM_HINT,
                               active=self.config["theme"] == SYSTEM)
        system.connect("notify::active", lambda row, _p: follow_system(
            self.config, manager.get_dark(), row.get_active()))

        def changed(name: str) -> None:
            if name == "theme":
                system.set_active(self.config["theme"] == SYSTEM)
                self._show_sample()

        stop = self.config.connect(changed)
        self.connect("unrealize", lambda _window: stop())
        group = Adw.PreferencesGroup()
        group.add(system)
        self._styles = Choice([(name, {"label": STYLE_LABELS[name]}) for name in STYLES],
                              self._choose_style)
        self._styles.select(self.config["default_style"])
        handler = manager.connect("notify::dark", self._show_dark)
        self.connect("unrealize", lambda _window: manager.disconnect(handler))
        self._show_dark(manager)
        self._show_sample()
        return self._page(
            _("Seu espaço, sua luz."),
            _("Escolha a atmosfera das suas anotações e o ponto de partida das novas notas. Cada "
              "uma pode mudar depois."),
            AtmospherePicker(self.config, self), group,
            self._field(_("Estilo das novas notas"), self._styles, self._sample),
        )

    def _show_dark(self, manager: Adw.StyleManager, _property: GObject.ParamSpec | None = None) -> None:
        (self._sample.add_css_class if manager.get_dark()
         else self._sample.remove_css_class)("dark")

    def _choose_style(self, style: str) -> None:
        self.config["default_style"] = style
        self._show_sample()

    def _show_sample(self) -> None:
        self._sample.show(self.config["default_color"], self.config["default_style"])

    def _desktop(self) -> Gtk.Widget:
        start = Adw.SwitchRow(title=_("Iniciar com o sistema"), active=autostart.is_enabled(),
                              subtitle=_("As notas voltam ao lugar e os lembretes chegam na hora"))
        start.connect("notify::active", lambda row, _p: autostart.set_enabled(row.get_active()))
        group = Adw.PreferencesGroup()
        group.add(ExtensionRow(self.app))
        group.add(start)
        return self._page(
            _("À vista, sem atrapalhar."),
            _("Uma pequena extensão do GNOME mantém as notas sobre o papel de parede, abaixo das "
              "janelas. Sem ela, as notas abrem em janelas comuns."), group,
        )

    # Entrelinhas

    def _companion(self) -> Gtk.Widget:
        if not self._found:
            visit = Gtk.Button(label=_("Conhecer o Entrelinhas"), halign=Gtk.Align.START)
            visit.connect("clicked", lambda _button: Gtk.UriLauncher.new(
                entrelinhas.WEBSITE).launch(self, None, None))
            return self._page(
                _("Conheça também o Entrelinhas."),
                _("Algumas ideias precisam de um pouco mais de espaço. O Entrelinhas é um editor "
                  "de textos feito para acompanhar seus pensamentos."), visit)
        if self.app.sync.enabled:
            return self._page(
                _("O Entrelinhas já está por perto."),
                _("A sincronização está ligada: a aparência acompanha os dois aplicativos e a seta "
                  "de cada nota abre uma cópia dela no Entrelinhas."))
        badges = Adw.WrapBox(child_spacing=6, line_spacing=6)
        for text in self._badges():
            badges.append(Gtk.Label(label=text, css_classes=["badge"]))
        badges.set_visible(bool(self._theirs))
        choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for name, title, text in self._choices():
            choices.append(self._option(name, title, text))
        self._options["sync"].set_active(True)
        return self._page(
            _("Encontramos o Entrelinhas neste computador."),
            _("Quer trazer sua atmosfera de escrita e ligar a passagem de notas entre os dois "
              "aplicativos? Tudo pode ser mudado depois nas configurações."),
            badges, choices)

    def _badges(self) -> list[str]:
        values = to_local(self._theirs)
        labels = []
        if "theme" in values:
            labels.append(_("Atmosfera: {name}").format(name=ATMOSPHERES[values["theme"]].label))
        if "default_font" in values:
            labels.append(_("Fonte: {name}").format(name=FONT_LABELS[values["default_font"]]))
        if "default_font_size" in values:
            labels.append(_("Tamanho proporcional: {size}").format(
                size=values["default_font_size"]))
        if "cursor" in values:
            labels.append(CURSOR_LABELS[values["cursor"]])
        if labels and self._restyles:
            labels.append(_("Novas notas: Atmosfera"))
        return labels

    @property
    def _restyles(self) -> bool:
        """Quem atualiza passa a criar notas na atmosfera importada; as existentes não mudam."""
        return self._invite and self.config["default_style"] != "atmosphere"

    def _choices(self) -> list[tuple[str, str, str]]:
        both = _("Os dois acompanham o mesmo tema, fonte e cursor, e cada nota ganha uma seta que "
                 "abre uma cópia no Entrelinhas. Versões antigas do Entrelinhas ainda não "
                 "acompanham as mudanças de aparência.")
        choices = [("sync", _("Importar e sincronizar") if self._theirs
                    else _("Sincronizar"), both)]
        if self._theirs:
            choices.append((
                "import", _("Apenas importar aparência agora"),
                _("Copia o tema e a fonte uma única vez. Depois, cada aplicativo segue por si.")))
        choices.append(("none", _("Começar separado"),
                        _("Nada muda agora. A sincronização pode ser ligada nas configurações.")))
        return choices

    def _option(self, name: str, title: str, text: str) -> Gtk.ToggleButton:
        heading = Gtk.Box(spacing=8)
        heading.append(Gtk.Label(label=title, xalign=0, wrap=True, css_classes=["option-title"]))
        if name == "sync":
            heading.append(Gtk.Label(label=_("Recomendado"), css_classes=["badge", "strong"],
                                     valign=Gtk.Align.CENTER))
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        labels.append(heading)
        labels.append(Gtk.Label(label=text, xalign=0, wrap=True, css_classes=["dim-label"]))
        content = Gtk.Box(spacing=11)
        content.append(Gtk.Box(css_classes=["dot"], valign=Gtk.Align.START))
        content.append(labels)
        option = Gtk.ToggleButton(child=content, css_classes=["option"],
                                  group=self._options.get("sync"),
                                  accessible_role=Gtk.AccessibleRole.RADIO)
        option.update_property(
            [Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION], [title, text])
        self._options[name] = option
        return option

    def _apply_companion(self) -> bool:
        """Só a conclusão aplica a escolha; fechar a janela não muda nada."""
        chosen = next((name for name, option in self._options.items() if option.get_active()),
                      "none")
        if chosen == "none":
            return True
        if chosen == "sync" and not set_sync(self.app, self._theirs, self._warn):
            return False
        if chosen == "import":
            self.config.update(to_local(self._theirs))
        if self._theirs and self._restyles:
            self.config["default_style"] = "atmosphere"
        return True

    def _warn(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=5))
