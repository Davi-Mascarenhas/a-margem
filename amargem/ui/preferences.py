"""Configurações em sete categorias. Cada mudança é gravada na hora."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gtk

from .. import APP_ID, APP_NAME, REPOSITORY, __version__, autostart, entrelinhas, exchange, shell
from ..atmosphere import SYSTEM
from ..i18n import _, ngettext
from ..models import (
    DISPLAY_MODES, FONTS, KIND_LABELS, KINDS, MAX_FONT, MIN_FONT, MIN_OPACITY, MODE_LABELS,
    STYLE_LABELS, STYLES,
)
from . import dialogs
from .appearance import COLOR_HINTS, FONT_LABELS
from .atmospheres import FOLLOW_SYSTEM, FOLLOW_SYSTEM_HINT, AtmospherePicker, follow_system
from .integration import ExtensionRow, SyncRow, import_look, sync_status
from .pickers import ColorPicker
from .setting_rows import (
    SettingRow, SettingsPage, SwitchRow, boxed_select, group, shortcut_box, slider,
)

if TYPE_CHECKING:
    from .main_window import MainWindow

WINDOW_SHORTCUTS = (
    (_("Nova nota"), "Ctrl+N"), (_("Pesquisar"), "Ctrl+F"), (_("Duplicar"), "Ctrl+D"),
    (_("Desfazer"), "Ctrl+Z"), (_("Refazer"), "Ctrl+Shift+Z"), (_("Selecionar notas"), "Ctrl+E"),
    (_("Configurações"), "Ctrl+,"), (_("Barra lateral"), "F9"), (_("Fechar janela"), "Ctrl+W"),
    (_("Mover item da lista"), "Alt+↑ ↓"), (_("Cancelar ou sair da edição"), "Esc"),
)
GLOBAL_SHORTCUTS = (
    ("new-note", _("Nota rápida")),
    ("new-note-from-clipboard", _("Nota com o conteúdo copiado")),
    ("toggle-notes", _("Mostrar ou ocultar todas")),
    ("open-central", _("Abrir a central")),
)


def accelerator_label(accelerator: str) -> str:
    valid, key, modifiers = Gtk.accelerator_parse(accelerator)
    return Gtk.accelerator_get_label(key, modifiers) if valid else _("Nenhum")


class ShortcutDialog(Adw.AlertDialog):
    """Espera uma combinação e recusa as que o GNOME já usa."""

    def __init__(self, title: str, chosen: Callable[[str], None]):
        super().__init__(heading=title, body=_("Pressione a nova combinação. Backspace remove o "
                                               "atalho e Esc cancela."))
        self._chosen = chosen
        self.add_response("cancel", _("Cancelar"))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.connect("map", self._hold_shortcuts, True)
        self.connect("unmap", self._hold_shortcuts, False)

    def _hold_shortcuts(self, _dialog: Gtk.Widget, hold: bool) -> None:
        """Pede ao compositor que entregue também as combinações do sistema."""
        surface = self.get_native().get_surface() if self.get_native() else None
        if isinstance(surface, Gdk.Toplevel):
            if hold:
                surface.inhibit_system_shortcuts(None)
            else:
                surface.restore_system_shortcuts()

    def _on_key(self, _controller, value: int, _code: int, state: Gdk.ModifierType) -> bool:
        modifiers = state & Gtk.accelerator_get_default_mod_mask()
        if value == Gdk.KEY_Escape and not modifiers:
            return False
        if value == Gdk.KEY_BackSpace and not modifiers:
            self._finish("")
            return True
        value = Gdk.keyval_to_lower(value)
        if not Gtk.accelerator_valid(value, modifiers):
            return True
        strong = modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
                              | Gdk.ModifierType.SUPER_MASK)
        if not strong:
            self.set_body(_("Use Ctrl, Alt ou Super junto com outra tecla."))
            return True
        accelerator = Gtk.accelerator_name(value, modifiers)
        used = shell.shortcut_in_use(accelerator, lambda text: tuple(Gtk.accelerator_parse(text)))
        if used:
            self.set_body(_("{shortcut} já pertence ao GNOME: {action}.").format(
                shortcut=accelerator_label(accelerator), action=used))
            return True
        self._finish(accelerator)
        return True

    def _finish(self, accelerator: str) -> None:
        self._chosen(accelerator)
        self.close()


class PreferencesDialog(Adw.Dialog):
    """A caixa de configurações do Entrelinhas: fixa sobre a janela, com as categorias ao lado."""

    def __init__(self, central: "MainWindow"):
        super().__init__(
            title=_("Configurações"), content_width=780, content_height=550,
            width_request=340,
            height_request=240, presentation_mode=Adw.DialogPresentationMode.FLOATING, css_classes=["settings"])
        self.central = central
        self.app, self.config, self.notebook = central.app, central.config, central.notebook
        self._build()
        # `can_close` desligado leva todo fechamento a `close-attempt`, que o faz sem animação.
        self.set_can_close(False)
        self.connect("close-attempt", self._vanish)
        for page in (self._appearance(), self._notes(), self._desktop(), self._entrelinhas(),
                     self._shortcuts(), self._data(), self._about()):
            self._add(page)
        self.show_page("appearance")

    def appear(self) -> None:
        """Abre na hora, como no Entrelinhas; o Libadwaita só anima se o GTK permitir."""
        self._hold_animations()
        # A animação começaria quando a caixa aparece na tela, e não aqui.
        self._frames = 0
        self.add_tick_callback(self._opened)
        self.present(self.central)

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

    def _build(self) -> None:
        self._stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE, hexpand=True,
            transition_duration=120 if self.config["animations"] else 0,
        )
        self._categories = Gtk.ListBox()
        self._names: list[Gtk.Label] = []
        self._categories.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Categorias de configurações")])
        self._categories.connect("row-selected", self._category_selected)
        navigation = Gtk.ScrolledWindow(
            child=self._categories, css_classes=["settings-nav"], width_request=165,
            hscrollbar_policy=Gtk.PolicyType.NEVER)
        close = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat"],
                           tooltip_text=_("Fechar"))
        close.connect("clicked", lambda _button: self.close())
        header = Gtk.Box(css_classes=["settings-header"])
        header.append(Gtk.Label(label=self.get_title(), xalign=0, hexpand=True))
        header.append(close)
        self._toasts = Adw.ToastOverlay(child=self._stack)
        columns = Gtk.Box(vexpand=True)
        columns.append(navigation)
        columns.append(self._toasts)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(header)
        box.append(columns)
        self.set_child(box)
        outside = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        outside.connect("released", self._clicked)
        self.add_controller(outside)
        # Com um diálogo aberto, os atalhos da janela não chegam a ela.
        shortcuts = Gtk.ShortcutController()
        shortcuts.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Control>w"),
            Gtk.CallbackAction.new(lambda *_args: self.close() or True)))
        self.add_controller(shortcuts)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640px"))
        narrow.add_setter(navigation, "width-request", 145)
        narrow.connect("apply", lambda _b: self._narrow(True))
        narrow.connect("unapply", lambda _b: self._narrow(False))
        self.add_breakpoint(narrow)
        # No menor tamanho da janela, só os ícones deixam espaço para o conteúdo.
        compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 440px"))
        compact.add_setter(navigation, "width-request", 0)
        compact.connect("apply", lambda _b: (self._narrow(True), self._compact(True)))
        compact.connect("unapply", lambda _b: (self._narrow(False), self._compact(False)))
        self.add_breakpoint(compact)

    def _narrow(self, narrow: bool) -> None:
        (self.add_css_class if narrow else self.remove_css_class)("narrow")
        pending = [self._stack]
        while pending:
            widget = pending.pop()
            if isinstance(widget, SettingRow):
                widget.stack(narrow)
                continue
            child = widget.get_first_child()
            while child:
                pending.append(child)
                child = child.get_next_sibling()

    def _compact(self, compact: bool) -> None:
        (self.add_css_class if compact else self.remove_css_class)("compact")
        for label in self._names:
            label.set_visible(not compact)

    def _clicked(self, _gesture: Gtk.GestureClick, _times: int, x: float, y: float) -> None:
        """Clicar no fundo escurecido fecha a caixa."""
        inside, area = self.get_child().compute_bounds(self)
        if inside and not area.contains_point(Graphene.Point().init(x, y)):
            self.close()

    def _add(self, page: SettingsPage) -> None:
        self._stack.add_named(page, page.get_name())
        label = Gtk.Box(spacing=9)
        label.append(Gtk.Image(icon_name=page.icon))
        name = Gtk.Label(label=page.title, xalign=0, hexpand=True, wrap=True)
        label.append(name)
        self._names.append(name)
        row = Gtk.ListBoxRow(child=label, name=page.get_name(), tooltip_text=page.title)
        row.update_property([Gtk.AccessibleProperty.LABEL], [page.title])
        self._categories.append(row)

    def _category_selected(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row:
            self._stack.set_visible_child_name(row.get_name())

    def show_page(self, name: str) -> None:
        index = 0
        while row := self._categories.get_row_at_index(index):
            if row.get_name() == name:
                self._categories.select_row(row)
                self.set_focus(row)
            index += 1

    # Peças

    def _follow(self, name: str, show: Callable[[], object]) -> None:
        """A central, os atalhos e o Entrelinhas também mudam opções com esta janela aberta."""
        stop = self.config.connect(lambda changed: changed == name and show())
        self.connect("unrealize", lambda _window: stop())

    def _switch(self, name: str, title: str, subtitle: str = "") -> SwitchRow:
        row = SwitchRow(title, subtitle, self.config[name])
        row.switch.connect("notify::active", lambda switch, _p: self.config.update(
            {name: switch.get_active()}))
        self._follow(name, lambda: row.set_active(self.config[name]))
        return row

    def _choice(self, name: str, title: str, options: dict[str, str],
                subtitle: str = "") -> SettingRow:
        keys = list(options)
        select = boxed_select(list(options.values()))
        select.set_selected(keys.index(self.config[name]) if self.config[name] in keys else 0)
        select.connect("notify::selected", lambda select, _p: self.config.update(
            {name: keys[select.get_selected()]}))
        self._follow(name, lambda: select.set_selected(keys.index(self.config[name])))
        return SettingRow(title, subtitle, select)

    def _range(self, name: str, title: str, low: int, high: int, unit: str, *, step: int = 1,
               scale: int = 1) -> SettingRow:
        """`scale` converte frações guardadas, como a opacidade, para a unidade mostrada."""
        control = slider(low, high, step)
        row = SettingRow(title, " ", control)

        def show() -> None:
            value = round(self.config[name] * scale)
            row.set_subtitle(f"{value}{unit}")
            if round(control.get_value()) != value:
                control.set_value(value)

        def store(_control: Gtk.Scale) -> None:
            value = round(control.get_value())
            self.config.update({name: value if scale == 1 else value / scale})

        show()
        control.connect("value-changed", store)
        self._follow(name, show)
        return row

    @staticmethod
    def _button_row(title: str, subtitle: str, label: str, callback: Callable[[], None],
                    *classes: str) -> SettingRow:
        button = Gtk.Button(label=label, css_classes=["boxed", *classes])
        button.connect("clicked", lambda _button: callback())
        return SettingRow(title, subtitle, button)

    def _link_row(self, title: str, subtitle: str, url: str) -> SettingRow:
        button = Gtk.Button(icon_name="adw-external-link-symbolic", css_classes=["boxed"],
                            tooltip_text=_("Abrir no navegador"))
        button.connect("clicked", lambda _button: self._open(url))
        return SettingRow(title, subtitle, button)

    def _open(self, url: str) -> None:
        Gtk.UriLauncher.new(url).launch(self.get_root(), None, None)

    def toast(self, message: str) -> None:
        self._toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=4))

    # Notas e fonte

    def _notes(self) -> SettingsPage:
        return SettingsPage(
            "notes", _("Notas & Fonte"), "document-edit-symbolic",
            group(
                _("Aparência das novas notas"),
                self._choice("default_style", _("Estilo"), {s: STYLE_LABELS[s] for s in STYLES}),
                self._color_row(),
                self._switch("rotate_colors", _("Alternar cores"),
                             _("Cada nota nova recebe a próxima cor da paleta")),
                self._range("default_opacity", _("Opacidade"), round(MIN_OPACITY * 100), 100, "%",
                            step=5, scale=100),
                description=_("As notas existentes não mudam."),
            ),
            group(
                _("Texto"),
                self._choice("default_font", _("Fonte"), {f: FONT_LABELS[f] for f in FONTS}),
                self._range("default_font_size", _("Tamanho"), MIN_FONT, MAX_FONT, " px"),
                self._choice("cursor", _("Cursor"),
                             {"thin": _("Linha fina"), "block": _("Bloco")},
                             _("Nas notas com o estilo Atmosfera")),
            ),
            group(
                _("Ao criar"),
                self._choice("default_kind", _("Tipo"), {k: KIND_LABELS[k] for k in KINDS}),
                self._choice("default_mode", _("Onde aparecem"),
                             {mode: MODE_LABELS[mode] for mode in DISPLAY_MODES}),
            ),
            *self._template_group(),
            heading=_("Toda ideia começa pequena."),
            text=_("Com que aparência cada nota nasce. Depois, cada uma pode ter a sua."),
        )

    # Atalhos

    def _shortcuts(self) -> SettingsPage:
        return SettingsPage(
            "shortcuts", _("Atalhos"), "input-keyboard-symbolic", self._shortcut_group(),
            group(_("Nas janelas"), *(
                self._shortcut_row(title, keys) for title, keys in WINDOW_SHORTCUTS)),
            heading=_("Sem tirar as mãos do teclado."),
        )

    def _set_autostart(self, switch: Gtk.Switch, _property: object) -> None:
        try:
            autostart.set_enabled(switch.get_active())
        except OSError:
            self.toast(_("Não foi possível alterar o início automático."))

    def _template_group(self) -> list[Gtk.Box]:
        templates = self.notebook.storage.templates()
        if not templates:
            return []
        box = group(_("Seus modelos"))
        for template in templates:
            remove = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["boxed"],
                                tooltip_text=_("Excluir modelo"))
            row = SettingRow(template["name"], KIND_LABELS[template["kind"]], remove)
            remove.connect("clicked", self._remove_template, box, row, template["id"])
            box.append(row)
        return [box]

    def _remove_template(self, _button: Gtk.Button, box: Gtk.Box,
                         row: SettingRow, template_id: str) -> None:
        self.notebook.storage.delete_template(template_id)
        box.remove(row)
        box.set_visible(bool(self.notebook.storage.templates()))
        self.central.queue_refresh()

    @staticmethod
    def _shortcut_row(title: str, keys: str) -> SettingRow:
        return SettingRow(title, control=Gtk.Label(label=keys, css_classes=["keys"]))

    def _shortcut_group(self) -> Gtk.Box:
        settings = shell.shortcut_settings()
        if settings is None:
            return group(_("Atalhos globais"), SettingRow(
                _("Disponíveis com a extensão do GNOME"),
                _("No Wayland, só o GNOME Shell pode registrar atalhos em todo o "
                  "sistema."),
            ))
        return group(
            _("Atalhos globais"),
            *(self._global_shortcut(settings, key, title) for key, title in GLOBAL_SHORTCUTS),
            description=_("Funcionam em qualquer aplicativo."))

    def _global_shortcut(self, settings: Gio.Settings, key: str, title: str) -> SettingRow:
        def current() -> str:
            return next(iter(settings.get_strv(key)), "")

        def store(accelerator: str) -> None:
            for other, other_title in GLOBAL_SHORTCUTS:
                if other != key and accelerator and accelerator in settings.get_strv(other):
                    self.toast(_("Já em uso por “{name}”").format(name=other_title))
                    return
            settings.set_strv(key, [accelerator] if accelerator else [])
            button.set_label(accelerator_label(accelerator))

        button = shortcut_box(accelerator_label(current()),
                              lambda: ShortcutDialog(title, store).present(self))
        return SettingRow(title, control=button)

    # Aparência

    def _appearance(self) -> SettingsPage:
        style = Adw.StyleManager.get_default()
        system = SwitchRow(FOLLOW_SYSTEM, FOLLOW_SYSTEM_HINT, self.config["theme"] == SYSTEM)
        system.switch.connect("notify::active", lambda switch, _p: follow_system(
            self.config, style.get_dark(), switch.get_active()))
        self._follow("theme", lambda: system.set_active(self.config["theme"] == SYSTEM))
        atmospheres = AtmospherePicker(self.config, self)
        atmospheres.set_column_spacing(12)
        atmospheres.set_row_spacing(12)
        return SettingsPage(
            "appearance", _("Aparência"), "applications-graphics-symbolic", atmospheres,
            group(
                _("Interface"), system, *self._sync_summary(),
                self._switch("animations", _("Animações"), _("Transições curtas nas notas")),
                self._switch("blur", _("Desfoque no estilo Vidro"),
                             _("Desligue em computadores com vídeo mais simples")),
            ),
            heading=_("Seu espaço, sua luz."),
            text=_("Escolha a atmosfera que acompanha suas anotações. São as mesmas seis do "
                   "Entrelinhas."),
        )

    def _sync_summary(self) -> list[SettingRow]:
        if not entrelinhas.detect():
            return []
        badge = Gtk.Button(css_classes=["boxed"], tooltip_text=_("Ver a sincronização"))
        badge.connect("clicked", lambda _button: self.show_page("entrelinhas"))
        row = SettingRow(_("Sincronização com o Entrelinhas"), control=badge)

        def show() -> None:
            state, text = sync_status(self.app)
            badge.set_label(state)
            row.set_subtitle(text)

        show()
        stop = self.app.sync.connect(show)
        self.connect("unrealize", lambda _window: stop())
        return [row]

    def _color_row(self) -> SettingRow:
        colors = ColorPicker(lambda color: self.config.update({"default_color": color}))
        row = SettingRow(_("Cor inicial"), control=colors)

        def show(name: str) -> None:
            if name in ("default_color", "default_style"):
                style = self.config["default_style"]
                colors.select(self.config["default_color"])
                colors.set_style(style)
                row.set_subtitle(COLOR_HINTS.get(style, ""))

        show("default_color")
        stop = self.config.connect(show)
        self.connect("unrealize", lambda _window: stop())
        return row

    # Área de trabalho

    def _desktop(self) -> SettingsPage:
        monitors = {"": _("O do ponteiro")}
        available = self.central.get_display().get_monitors()
        for monitor in (available.get_item(i) for i in range(available.get_n_items())):
            connector = monitor.get_connector() or ""
            monitors[connector] = f"{monitor.get_model() or _('Monitor')} ({connector})"
        saved = self.config["default_monitor"]
        monitors.setdefault(saved, _("{name} (desconectado)").format(name=saved))
        start = SwitchRow(_("Iniciar com o sistema"),
                          _("Notas e lembretes prontos ao entrar na sessão"),
                          autostart.is_enabled())
        start.switch.connect("notify::active", self._set_autostart)
        language = SettingRow(_("Idioma"), _("Português (Brasil)"))
        language.set_tooltip_text(_("Acompanha o sistema quando houver tradução."))
        # A linha da extensão é a mesma da apresentação e só funciona dentro de uma lista.
        extension = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["bare"])
        extension.append(ExtensionRow(self.app))
        return SettingsPage(
            "desktop", _("Área de trabalho"), "video-display-symbolic",
            group("", extension, *self._indicator_row()),
            group(
                _("Posição"),
                self._choice("default_monitor", _("Monitor das novas notas"), monitors),
                self._choice("new_note_workspace", _("Espaços de trabalho"), {
                    "all": _("Mostrar em todos"), "current": _("Só no espaço em que foi criada"),
                }),
                self._switch("snap_to_notes", _("Alinhar às outras notas"),
                             _("Aproxima as bordas ao mover e redimensionar")),
                self._switch("snap_to_grid", _("Ajustar a uma grade")),
                self._range("grid_size", _("Tamanho da grade"), 8, 80, " px"),
                self._button_row(
                    _("Trazer notas para a tela"),
                    _("Reorganiza as que ficaram fora de vista"), _("Reorganizar"),
                    self._rearrange),
            ),
            group(
                _("Privacidade"),
                self._switch("notes_hidden", _("Modo apresentação"),
                             _("Oculta todas as notas até você desligar")),
            ),
            group(
                _("Aplicativo"), start,
                self._choice("close_behavior", _("Ao fechar a janela principal"), {
                    "background": _("Manter as notas ativas"), "quit": _("Encerrar o aplicativo"),
                }),
                language,
            ),
            heading=_("À vista, sem atrapalhar."),
            text=_("A extensão mantém as notas sobre o papel de parede, abaixo das janelas. Sem "
                   "ela, as notas abrem em janelas comuns."),
        )

    def _indicator_row(self) -> list[SwitchRow]:
        settings = shell.shortcut_settings()
        if settings is None:
            return []
        row = SwitchRow(_("Indicador na barra superior"))
        settings.bind("show-indicator", row.switch, "active", Gio.SettingsBindFlags.DEFAULT)
        return [row]

    def _rearrange(self) -> None:
        self.notebook.rearrange()
        self.toast(_("As notas voltaram para a tela"))

    # Entrelinhas

    def _entrelinhas(self) -> SettingsPage:
        found = entrelinhas.detect()
        if found:
            rows: list[Gtk.Widget] = [SyncRow(self.app, self.toast, self)]
            if entrelinhas.visual_preferences():
                rows.append(self._button_row(
                    _("Importar aparência"),
                    _("Copia uma vez o tema, a fonte, o tamanho e o cursor"),
                    _("Importar"), self._import_look))
            rows += [
                SettingRow(
                    _("Levar uma nota"),
                    _("Com a sincronização ligada, a seta de cada nota abre uma cópia no "
                      "Entrelinhas. A nota continua aqui.")),
                SettingRow(
                    _("Continuar escrevendo"),
                    _("No menu de uma nota, “Continuar no Entrelinhas” cria um documento "
                      "vinculado: o que mudar em um aparece no outro.")),
                SettingRow(_("Instalado em"), str(found.executable)),
            ]
        else:
            rows = [self._link_row(
                _("Conheça também o Entrelinhas"),
                _("Um editor de textos feito para acompanhar seus pensamentos."),
                entrelinhas.WEBSITE)]
        opens_files = any(
            info.get_id() == f"{APP_ID}.desktop"
            for info in Gio.AppInfo.get_recommended_for_type("text/markdown")
        )
        return SettingsPage(
            "entrelinhas", "Entrelinhas", "a-margem-sync-symbolic",
            group("", *rows),
            group(
                _("Arquivos"),
                SettingRow(
                    _("Texto e Markdown"),
                    _("“Abrir com” no gerenciador de arquivos cria uma nota vinculada a "
                      "um .txt ou .md.") if opens_files
                    else _("“Abrir com” fica disponível depois de instalar o pacote.")),
                SettingRow(
                    _("Imagens"),
                    _("Arraste, cole ou escolha uma imagem em uma nota desse tipo.")),
            ),
            group(
                _("Outros programas"),
                SettingRow(
                    _("Linha de comando"), "echo 'uma ideia' | a-margem --import-stdin",
                    selectable=True),
                self._link_row(_("Documentação da integração"), _("Comandos e interface D-Bus"),
                               f"{REPOSITORY}/blob/main/docs/integracao-entrelinhas.md"),
            ),
            heading=_("Da margem para a página."),
            text=_("Os dois aplicativos trocam só preferências e as notas que você enviar, sempre "
                   "neste computador."),
        )

    def _import_look(self) -> None:
        self.toast(_("Aparência importada") if import_look(self.app)
                   else _("Não há preferências para importar."))

    # Dados

    def _data(self) -> SettingsPage:
        self._trash_row = self._button_row(
            _("Lixeira"), "", _("Esvaziar…"), self._empty_trash, "danger")
        self._show_trash()
        handler = self.notebook.connect("note-removed", lambda *_args: self._show_trash())
        self.connect("unrealize", lambda _window: self.notebook.disconnect(handler))
        return SettingsPage(
            "data", _("Dados & Backup"), "drive-harddisk-symbolic",
            group(
                _("Backup"),
                self._button_row(_("Criar backup"), _("Notas, imagens, histórico e configurações"),
                                 _("Salvar…"), self._create_backup),
                self._button_row(_("Restaurar backup"), _("Substitui as notas atuais"),
                                 _("Escolher…"), self._choose_backup),
                description=_("Tudo fica neste computador. Nada é enviado para a internet."),
            ),
            group(
                _("Importar e exportar"),
                self._button_row(_("Importar"), _("Arquivos .txt, .md ou .json"), _("Escolher…"),
                                 self._import),
                self._button_row(_("Exportar em um arquivo"), _("Todas em Markdown, texto ou JSON"),
                                 _("Exportar…"), self._export_file),
                self._button_row(_("Exportar para uma pasta"), _("Um arquivo Markdown por nota"),
                                 _("Escolher…"), self._export_folder),
            ),
            group("", self._trash_row),
            heading=_("Suas palavras ficam com você."),
        )

    def _show_trash(self) -> None:
        count = len(self.notebook.query("trash"))
        self._trash_row.set_subtitle(
            ngettext("{count} nota", "{count} notas", count).format(count=count) if count
            else _("Vazia"))
        self._trash_row.set_sensitive(count > 0)

    def _empty_trash(self) -> None:
        dialogs.confirm_purge(self, self.notebook,
                              [note.id for note in self.notebook.query("trash")])

    def _create_backup(self) -> None:
        def write(path: Path) -> None:
            try:
                exchange.create_backup(self.notebook, path)
            except OSError:
                self.toast(_("Não foi possível criar o backup nesta pasta."))
            else:
                self.toast(_("Backup salvo em {name}").format(name=path.name))

        dialogs.save_file(self, _("Criar backup"), exchange.default_backup_name(),
                          [dialogs.file_filter(_("Backup do À Margem"), "zip")], write)

    def _choose_backup(self) -> None:
        dialogs.open_files(self, _("Restaurar backup"),
                           [dialogs.file_filter(_("Backup do À Margem"), "zip")],
                           lambda files: self.confirm_restore(files[0]))

    def confirm_restore(self, path: Path) -> None:
        try:
            manifest = exchange.read_manifest(path)
        except ValueError as error:
            self.toast(str(error))
            return
        count = int(manifest.get("notes", 0))
        dialog = Adw.AlertDialog(
            heading=_("Restaurar este backup?"),
            body=ngettext(
                "Ele contém {count} nota e substituirá as atuais. Antes disso, uma cópia de "
                "segurança do que existe agora será guardada.",
                "Ele contém {count} notas e substituirá as atuais. Antes disso, uma cópia de "
                "segurança do que existe agora será guardada.", count).format(count=count),
        )
        dialog.add_response("cancel", _("Cancelar"))
        dialog.add_response("restore", _("Restaurar"))
        dialog.set_response_appearance("restore", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, answer: answer == "restore" and self._restore(path))
        dialog.present(self)

    def _restore(self, path: Path) -> None:
        try:
            exchange.restore_backup(self.notebook, path)
        except (OSError, ValueError) as error:
            self.toast(str(error) if isinstance(error, ValueError)
                       else _("Não foi possível restaurar o backup."))
            return
        self._show_trash()
        self.toast(_("Backup restaurado"))

    def _import(self) -> None:
        dialogs.open_files(self, _("Importar"), [
            dialogs.file_filter(_("Texto, Markdown ou JSON"), "txt", "md", "markdown", "json"),
        ], self._import_files, multiple=True)

    def _import_files(self, files: list[Path]) -> None:
        self.close()
        self.central.import_files(files)

    def _export_file(self) -> None:
        notes = self.notebook.query("all")
        if notes:
            dialogs.export_notes(self, notes, self.toast)
        else:
            self.toast(_("Não há notas para exportar."))

    def _export_folder(self) -> None:
        dialog = Gtk.FileDialog(title=_("Exportar para uma pasta"))

        def finished(_dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                folder = Path(dialog.select_folder_finish(result).get_path())
            except GLib.Error:
                return  # Cancelado pelo usuário.
            try:
                files = exchange.export_folder(self.notebook.query("all"), folder, "md")
            except OSError:
                self.toast(_("Não foi possível exportar para esta pasta."))
                return
            self.toast(ngettext("{count} arquivo criado", "{count} arquivos criados", len(files))
                       .format(count=len(files)))

        dialog.select_folder(self.get_root(), None, finished)

    # Sobre

    def _about(self) -> SettingsPage:
        about = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["about"])
        for widget in (
            Gtk.Image(icon_name=APP_ID, pixel_size=64),
            Gtk.Label(label=APP_NAME, css_classes=["serif-title", "title-1"]),
            Gtk.Label(label=_("Pequenas anotações para grandes ideias."), wrap=True),
            Gtk.Label(label=_("Versão {version}").format(version=__version__), selectable=True,
                      halign=Gtk.Align.CENTER, css_classes=["version-pill"]),
            Gtk.Label(label=_("Por Davi Mascarenhas · Licença MIT"), css_classes=["small"]),
        ):
            about.append(widget)
        return SettingsPage(
            "about", _("Sobre"), "help-about-symbolic", about,
            group(
                "",
                self._link_row(_("Repositório no GitHub"), REPOSITORY.removeprefix("https://"),
                               REPOSITORY),
                self._link_row(_("Histórico de versões"), _("O que mudou em cada uma"),
                               f"{REPOSITORY}/blob/main/CHANGELOG.md"),
                self._link_row(_("Licença"), "MIT", f"{REPOSITORY}/blob/main/LICENSE"),
                self._link_row(_("Relatar um problema"), _("Nenhuma nota é incluída no relato"),
                               f"{REPOSITORY}/issues/new"),
            ),
        )
