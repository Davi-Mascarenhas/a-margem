"""Configurações em sete categorias. Cada mudança é gravada na hora."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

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
from .modal import AuxiliaryWindow
from .pickers import ColorPicker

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


def poetic_heading(title: str, text: str = "") -> Gtk.Widget:
    line = Gtk.Overlay(child=Gtk.Label(
        label=title, xalign=0, wrap=True, css_classes=["serif-title", "title-1", "poetic"]))
    line.add_overlay(Gtk.Box(css_classes=["poetic-line"], halign=Gtk.Align.END,
                             valign=Gtk.Align.END, can_target=False))
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
    box.append(line)
    if text:
        box.append(Gtk.Label(label=text, xalign=0, wrap=True, css_classes=["dim-label"]))
    return box


class PreferencesWindow(AuxiliaryWindow):
    """Categorias ao lado, como no Entrelinhas; em janelas estreitas, uma de cada vez."""

    def __init__(self, central: "MainWindow"):
        # Sem bloqueio: as notas em janelas continuam editáveis com as configurações abertas.
        super().__init__(central, modal=False, title=_("Configurações"), default_width=800,
                         default_height=590, width_request=400, height_request=360)
        self.central = central
        self.app, self.config, self.notebook = central.app, central.config, central.notebook
        self._build()
        for page in (self._appearance(), self._notes(), self._desktop(), self._entrelinhas(),
                     self._shortcuts(), self._data(), self._about()):
            self._add(page)
        self.show_page("appearance")

    def _build(self) -> None:
        self._stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=120 if self.config["animations"] else 0,
        )
        self._categories = Gtk.ListBox(margin_top=14, margin_bottom=14)
        self._categories.connect("row-selected", self._category_selected)
        self._categories.connect("row-activated", lambda *_args: self._split.set_show_content(True))
        sidebar = Gtk.ScrolledWindow(child=self._categories, css_classes=["drawer"],
                                     hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._toasts = Adw.ToastOverlay(child=self._stack)
        self._content = Adw.NavigationPage(title=self.get_title(), child=self._toasts)
        self._split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title=self.get_title(), child=sidebar),
            content=self._content, show_content=True,
            min_sidebar_width=184, max_sidebar_width=184,
        )
        back = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["flat"], visible=False,
                          tooltip_text=_("Categorias"))
        back.connect("clicked", lambda _button: self._split.set_show_content(False))
        # Um cabeçalho só, por cima das duas colunas.
        header = Adw.HeaderBar(show_title=False, css_classes=["settings-bar"])
        header.pack_start(back)
        header.pack_start(Gtk.Label(label=self.get_title(), css_classes=["brand"], margin_start=8))
        view = Adw.ToolbarView(content=self._split, css_classes=["settings-view"])
        view.add_top_bar(header)
        self.set_content(view)

        def show_back(*_args: object) -> None:
            back.set_visible(self._split.get_collapsed() and self._split.get_show_content())

        self._split.connect("notify::collapsed", show_back)
        self._split.connect("notify::show-content", show_back)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640sp"))
        narrow.add_setter(self._split, "collapsed", True)
        self.add_breakpoint(narrow)

    def _add(self, page: Adw.PreferencesPage) -> None:
        self._stack.add_named(page, page.get_name())
        label = Gtk.Box(spacing=9, margin_end=6)
        label.append(Gtk.Box(css_classes=["nav-mark"]))
        label.append(Gtk.Image(icon_name=page.get_icon_name()))
        label.append(Gtk.Label(label=page.get_title(), xalign=0, hexpand=True))
        self._categories.append(Gtk.ListBoxRow(child=label, name=page.get_name()))

    def _category_selected(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row:
            self._stack.set_visible_child_name(row.get_name())
            self._content.set_title(self._stack.get_visible_child().get_title())

    def show_page(self, name: str) -> None:
        index = 0
        while row := self._categories.get_row_at_index(index):
            if row.get_name() == name:
                self._categories.select_row(row)
                self._split.set_show_content(True)
            index += 1

    # Peças

    @staticmethod
    def _page(name: str, title: str, icon: str, *groups: Adw.PreferencesGroup, heading: str = "",
              text: str = "") -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(name=name, title=title, icon_name=icon)
        if heading:
            top = Adw.PreferencesGroup()
            top.add(poetic_heading(heading, text))
            page.add(top)
        for group in groups:
            page.add(group)
        return page

    @staticmethod
    def _group(title: str, *rows: Gtk.Widget, description: str = "") -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title=title, description=description)
        for row in rows:
            group.add(row)
        return group

    def _follow(self, name: str, show: Callable[[], object]) -> None:
        """A central, os atalhos e o Entrelinhas também mudam opções com esta janela aberta."""
        stop = self.config.connect(lambda changed: changed == name and show())
        self.connect("unrealize", lambda _window: stop())

    def _switch(self, name: str, title: str, subtitle: str = "") -> Adw.SwitchRow:
        row = Adw.SwitchRow(title=title, subtitle=subtitle, active=self.config[name])
        row.connect("notify::active", lambda row, _p: self.config.update({name: row.get_active()}))
        self._follow(name, lambda: row.set_active(self.config[name]))
        return row

    def _choice(self, name: str, title: str, options: dict[str, str],
                subtitle: str = "") -> Adw.ComboRow:
        keys = list(options)
        row = Adw.ComboRow(title=title, subtitle=subtitle,
                           model=Gtk.StringList.new(list(options.values())))
        row.set_selected(keys.index(self.config[name]) if self.config[name] in keys else 0)
        row.connect("notify::selected", lambda row, _p: self.config.update(
            {name: keys[row.get_selected()]}))
        self._follow(name, lambda: row.set_selected(keys.index(self.config[name])))
        return row

    def _number(self, name: str, title: str, low: float, high: float,
                subtitle: str = "") -> Adw.SpinRow:
        row = Adw.SpinRow.new_with_range(low, high, 1)
        row.set_title(title)
        row.set_subtitle(subtitle)
        row.set_value(self.config[name])
        row.connect("notify::value", lambda row, _p: self.config.update({name: row.get_value()}))
        self._follow(name, lambda: row.set_value(self.config[name]))
        return row

    @staticmethod
    def _button_row(title: str, subtitle: str, label: str, callback: Callable[[], None],
                    *classes: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        button = Gtk.Button(label=label, valign=Gtk.Align.CENTER, css_classes=list(classes))
        button.connect("clicked", lambda _button: callback())
        row.add_suffix(button)
        row.set_activatable_widget(button)
        return row

    def _link_row(self, title: str, subtitle: str, url: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title, subtitle=subtitle, activatable=True)
        row.add_suffix(Gtk.Image(icon_name="adw-external-link-symbolic"))
        row.connect("activated", lambda _row: self._open(url))
        return row

    def _open(self, url: str) -> None:
        Gtk.UriLauncher.new(url).launch(self, None, None)

    def toast(self, message: str) -> None:
        self._toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=4))

    # Notas e fonte

    def _notes(self) -> Adw.PreferencesPage:
        opacity = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, round(MIN_OPACITY * 100), 100, 5)
        opacity.set_value(self.config["default_opacity"] * 100)
        opacity.set_size_request(170, -1)
        opacity.set_draw_value(True)
        opacity.set_value_pos(Gtk.PositionType.LEFT)
        opacity.set_format_value_func(lambda _scale, value: f"{round(value)}%")
        opacity.connect("value-changed", lambda scale: self.config.update(
            {"default_opacity": scale.get_value() / 100}))
        opacity_row = Adw.ActionRow(title=_("Opacidade"))
        opacity_row.add_suffix(opacity)
        return self._page(
            "notes", _("Notas & Fonte"), "document-edit-symbolic",
            self._group(
                _("Aparência das novas notas"),
                self._choice("default_style", _("Estilo"), {s: STYLE_LABELS[s] for s in STYLES}),
                self._color_row(),
                self._switch("rotate_colors", _("Alternar cores"),
                             _("Cada nota nova recebe a próxima cor da paleta")),
                opacity_row,
                description=_("As notas existentes não mudam."),
            ),
            self._group(
                _("Texto"),
                self._choice("default_font", _("Fonte"), {f: FONT_LABELS[f] for f in FONTS}),
                self._number("default_font_size", _("Tamanho"), MIN_FONT, MAX_FONT),
                self._choice("cursor", _("Cursor"),
                             {"thin": _("Linha fina"), "block": _("Bloco")},
                             _("Nas notas com o estilo Atmosfera")),
            ),
            self._group(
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

    def _shortcuts(self) -> Adw.PreferencesPage:
        return self._page(
            "shortcuts", _("Atalhos"), "input-keyboard-symbolic", self._shortcut_group(),
            self._group(_("Nas janelas"), *(
                self._shortcut_row(title, keys) for title, keys in WINDOW_SHORTCUTS)),
            heading=_("Sem tirar as mãos do teclado."),
        )

    def _set_autostart(self, row: Adw.SwitchRow, _property: object) -> None:
        try:
            autostart.set_enabled(row.get_active())
        except OSError:
            self.toast(_("Não foi possível alterar o início automático."))

    def _template_group(self) -> list[Adw.PreferencesGroup]:
        templates = self.notebook.storage.templates()
        if not templates:
            return []
        group = self._group(_("Seus modelos"))
        for template in templates:
            row = Adw.ActionRow(title=GLib.markup_escape_text(template["name"]),
                                subtitle=KIND_LABELS[template["kind"]])
            remove = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["flat"],
                                valign=Gtk.Align.CENTER, tooltip_text=_("Excluir modelo"))
            remove.connect("clicked", self._remove_template, group, row, template["id"])
            row.add_suffix(remove)
            group.add(row)
        return [group]

    def _remove_template(self, _button: Gtk.Button, group: Adw.PreferencesGroup,
                         row: Adw.ActionRow, template_id: str) -> None:
        self.notebook.storage.delete_template(template_id)
        group.remove(row)
        group.set_visible(bool(self.notebook.storage.templates()))
        self.central.queue_refresh()

    @staticmethod
    def _shortcut_row(title: str, keys: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title)
        row.add_suffix(Gtk.Label(label=keys, css_classes=["dim-label"]))
        return row

    def _shortcut_group(self) -> Adw.PreferencesGroup:
        settings = shell.shortcut_settings()
        if settings is None:
            return self._group(_("Atalhos globais"), Adw.ActionRow(
                title=_("Disponíveis com a extensão do GNOME"),
                subtitle=_("No Wayland, só o GNOME Shell pode registrar atalhos em todo o "
                           "sistema."), subtitle_lines=3,
            ))
        group = self._group(_("Atalhos globais"),
                            description=_("Funcionam em qualquer aplicativo."))
        for key, title in GLOBAL_SHORTCUTS:
            group.add(self._global_shortcut(settings, key, title))
        return group

    def _global_shortcut(self, settings: Gio.Settings, key: str, title: str) -> Adw.ActionRow:
        def current() -> str:
            return next(iter(settings.get_strv(key)), "")

        def store(accelerator: str) -> None:
            for other, other_title in GLOBAL_SHORTCUTS:
                if other != key and accelerator and accelerator in settings.get_strv(other):
                    self.toast(_("Já em uso por “{name}”").format(name=other_title))
                    return
            settings.set_strv(key, [accelerator] if accelerator else [])
            button.set_label(accelerator_label(accelerator))

        row = Adw.ActionRow(title=title)
        button = Gtk.Button(label=accelerator_label(current()), valign=Gtk.Align.CENTER,
                            css_classes=["flat"], tooltip_text=_("Alterar atalho"))
        button.connect("clicked", lambda _b: ShortcutDialog(title, store).present(self))
        row.add_suffix(button)
        row.set_activatable_widget(button)
        return row

    # Aparência

    def _appearance(self) -> Adw.PreferencesPage:
        style = Adw.StyleManager.get_default()
        system = Adw.SwitchRow(title=FOLLOW_SYSTEM, subtitle=FOLLOW_SYSTEM_HINT,
                               active=self.config["theme"] == SYSTEM)
        system.connect("notify::active", lambda row, _p: follow_system(
            self.config, style.get_dark(), row.get_active()))
        self._follow("theme", lambda: system.set_active(self.config["theme"] == SYSTEM))
        atmospheres = Adw.PreferencesGroup()
        atmospheres.add(AtmospherePicker(self.config, self))
        return self._page(
            "appearance", _("Aparência"), "applications-graphics-symbolic", atmospheres,
            self._group("", system, *self._sync_summary()),
            self._group(
                "",
                self._switch("animations", _("Animações"), _("Transições curtas nas notas")),
                self._switch("blur", _("Desfoque no estilo Vidro"),
                             _("Desligue em computadores com vídeo mais simples")),
            ),
            heading=_("Seu espaço, sua luz."),
            text=_("Escolha a atmosfera que acompanha suas anotações. São as mesmas seis do "
                   "Entrelinhas."),
        )

    def _sync_summary(self) -> list[Adw.ActionRow]:
        if not entrelinhas.detect():
            return []
        row = Adw.ActionRow(title=_("Sincronização com o Entrelinhas"), subtitle_lines=3,
                            activatable=True)
        badge = Gtk.Label(css_classes=["badge"], valign=Gtk.Align.CENTER)
        row.add_suffix(badge)
        row.connect("activated", lambda _row: self.show_page("entrelinhas"))

        def show() -> None:
            state, text = sync_status(self.app)
            badge.set_label(state)
            (badge.add_css_class if self.app.sync.enabled else badge.remove_css_class)("on")
            row.set_subtitle(text)

        show()
        stop = self.app.sync.connect(show)
        self.connect("unrealize", lambda _window: stop())
        return [row]

    def _color_row(self) -> Adw.PreferencesRow:
        hint = Gtk.Label(xalign=0, wrap=True, css_classes=["caption", "dim-label"])
        colors = ColorPicker(lambda color: self.config.update({"default_color": color}))
        colors.set_valign(Gtk.Align.CENTER)

        def show(name: str) -> None:
            if name in ("default_color", "default_style"):
                style = self.config["default_style"]
                colors.select(self.config["default_color"])
                colors.set_style(style)
                hint.set_label(COLOR_HINTS.get(style, ""))
                hint.set_visible(style in COLOR_HINTS)

        show("default_color")
        stop = self.config.connect(show)
        self.connect("unrealize", lambda _window: stop())
        row = Adw.PreferencesRow(title=_("Cor inicial"), activatable=False)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True,
                         valign=Gtk.Align.CENTER)
        labels.append(Gtk.Label(label=row.get_title(), xalign=0, wrap=True))
        labels.append(hint)
        box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8)
        box.append(labels)
        box.append(colors)
        row.set_child(box)
        return row

    # Área de trabalho

    def _desktop(self) -> Adw.PreferencesPage:
        monitors = {"": _("O do ponteiro")}
        available = self.central.get_display().get_monitors()
        for monitor in (available.get_item(i) for i in range(available.get_n_items())):
            connector = monitor.get_connector() or ""
            monitors[connector] = f"{monitor.get_model() or _('Monitor')} ({connector})"
        saved = self.config["default_monitor"]
        monitors.setdefault(saved, _("{name} (desconectado)").format(name=saved))
        start = Adw.SwitchRow(title=_("Iniciar com o sistema"), active=autostart.is_enabled(),
                              subtitle=_("Notas e lembretes prontos ao entrar na sessão"))
        start.connect("notify::active", self._set_autostart)
        language = Adw.ActionRow(title=_("Idioma"), subtitle=_("Português (Brasil)"),
                                 tooltip_text=_("Acompanha o sistema quando houver tradução."))
        return self._page(
            "desktop", _("Área de trabalho"), "video-display-symbolic",
            self._group(
                "", ExtensionRow(self.app), *self._indicator_row(),
                description=_("A extensão mantém as notas sobre o papel de parede, abaixo das "
                              "janelas. Sem ela, as notas abrem em janelas comuns."),
            ),
            self._group(
                _("Posição"),
                self._choice("default_monitor", _("Monitor das novas notas"), monitors),
                self._choice("new_note_workspace", _("Espaços de trabalho"), {
                    "all": _("Mostrar em todos"), "current": _("Só no espaço em que foi criada"),
                }),
                self._switch("snap_to_notes", _("Alinhar às outras notas"),
                             _("Aproxima as bordas ao mover e redimensionar")),
                self._switch("snap_to_grid", _("Ajustar a uma grade")),
                self._number("grid_size", _("Tamanho da grade"), 8, 80, _("Em pixels")),
                self._button_row(
                    _("Trazer notas para a tela"),
                    _("Reorganiza as que ficaram fora de vista"), _("Reorganizar"),
                    self._rearrange),
            ),
            self._group(
                _("Privacidade"),
                self._switch("notes_hidden", _("Modo apresentação"),
                             _("Oculta todas as notas até você desligar")),
            ),
            self._group(
                _("Aplicativo"), start,
                self._choice("close_behavior", _("Ao fechar a janela principal"), {
                    "background": _("Manter as notas ativas"), "quit": _("Encerrar o aplicativo"),
                }),
                language,
            ),
            heading=_("À vista, sem atrapalhar."),
        )

    def _indicator_row(self) -> list[Adw.SwitchRow]:
        settings = shell.shortcut_settings()
        if settings is None:
            return []
        row = Adw.SwitchRow(title=_("Indicador na barra superior"))
        settings.bind("show-indicator", row, "active", Gio.SettingsBindFlags.DEFAULT)
        return [row]

    def _rearrange(self) -> None:
        self.notebook.rearrange()
        self.toast(_("As notas voltaram para a tela"))

    # Entrelinhas

    def _entrelinhas(self) -> Adw.PreferencesPage:
        found = entrelinhas.detect()
        if found:
            rows: list[Gtk.Widget] = [SyncRow(self.app, self.toast, self)]
            if entrelinhas.visual_preferences():
                rows.append(self._button_row(
                    _("Importar aparência"),
                    _("Copia uma vez o tema, a fonte, o tamanho e o cursor"),
                    _("Importar"), self._import_look))
            rows += [
                Adw.ActionRow(
                    title=_("Levar uma nota"), subtitle_lines=3,
                    subtitle=_("Com a sincronização ligada, a seta de cada nota abre uma cópia no "
                               "Entrelinhas. A nota continua aqui.")),
                Adw.ActionRow(
                    title=_("Continuar escrevendo"), subtitle_lines=3,
                    subtitle=_("No menu de uma nota, “Continuar no Entrelinhas” cria um documento "
                               "vinculado: o que mudar em um aparece no outro.")),
                Adw.ActionRow(title=_("Instalado em"), subtitle=str(found.executable)),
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
        return self._page(
            "entrelinhas", "Entrelinhas", "a-margem-sync-symbolic",
            self._group("", *rows),
            self._group(
                _("Arquivos"),
                Adw.ActionRow(
                    title=_("Texto e Markdown"), subtitle_lines=3,
                    subtitle=_("“Abrir com” no gerenciador de arquivos cria uma nota vinculada a "
                               "um .txt ou .md.") if opens_files
                    else _("“Abrir com” fica disponível depois de instalar o pacote.")),
                Adw.ActionRow(
                    title=_("Imagens"), subtitle_lines=2,
                    subtitle=_("Arraste, cole ou escolha uma imagem em uma nota desse tipo.")),
            ),
            self._group(
                _("Outros programas"),
                Adw.ActionRow(
                    title=_("Linha de comando"), subtitle_lines=2, subtitle_selectable=True,
                    subtitle="echo 'uma ideia' | a-margem --import-stdin"),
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

    def _data(self) -> Adw.PreferencesPage:
        self._trash_row = self._button_row(
            _("Lixeira"), "", _("Esvaziar…"), self._empty_trash, "destructive-action")
        self._show_trash()
        handler = self.notebook.connect("note-removed", lambda *_args: self._show_trash())
        self.connect("unrealize", lambda _window: self.notebook.disconnect(handler))
        return self._page(
            "data", _("Dados & Backup"), "drive-harddisk-symbolic",
            self._group(
                _("Backup"),
                self._button_row(_("Criar backup"), _("Notas, imagens, histórico e configurações"),
                                 _("Salvar…"), self._create_backup),
                self._button_row(_("Restaurar backup"), _("Substitui as notas atuais"),
                                 _("Escolher…"), self._choose_backup),
                description=_("Tudo fica neste computador. Nada é enviado para a internet."),
            ),
            self._group(
                _("Importar e exportar"),
                self._button_row(_("Importar"), _("Arquivos .txt, .md ou .json"), _("Escolher…"),
                                 self._import),
                self._button_row(_("Exportar em um arquivo"), _("Todas em Markdown, texto ou JSON"),
                                 _("Exportar…"), self._export_file),
                self._button_row(_("Exportar para uma pasta"), _("Um arquivo Markdown por nota"),
                                 _("Escolher…"), self._export_folder),
            ),
            self._group("", self._trash_row),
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

        dialog.select_folder(self, None, finished)

    # Sobre

    def _about(self) -> Adw.PreferencesPage:
        logo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_bottom=6)
        logo.append(Gtk.Image(icon_name=APP_ID, pixel_size=96, halign=Gtk.Align.CENTER))
        logo.append(Gtk.Label(label=APP_NAME, css_classes=["serif-title", "title-1"]))
        logo.append(Gtk.Label(label=_("Pequenas anotações para grandes ideias."),
                              css_classes=["dim-label"]))
        return self._page(
            "about", _("Sobre"), "help-about-symbolic",
            self._group("", logo),
            self._group(
                "",
                Adw.ActionRow(title=_("Versão"), subtitle=__version__, subtitle_selectable=True),
                Adw.ActionRow(title=_("Desenvolvedor"), subtitle="Davi Mascarenhas"),
                self._link_row(_("Licença"), "MIT", f"{REPOSITORY}/blob/main/LICENSE"),
            ),
            self._group(
                "",
                self._link_row(_("Repositório no GitHub"), REPOSITORY.removeprefix("https://"),
                               REPOSITORY),
                self._link_row(_("Histórico de versões"), "", f"{REPOSITORY}/blob/main/CHANGELOG.md"),
                self._link_row(_("Relatar um problema"), _("Nenhuma nota é incluída no relato"),
                               f"{REPOSITORY}/issues/new"),
            ),
        )
