"""Central de gerenciamento das anotações."""

from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from .. import APP_ID, APP_NAME, entrelinhas, exchange, shell
from ..i18n import _, ngettext
from ..models import KIND_LABELS, KINDS, Note, painted
from ..notebook import SECTIONS
from . import dialogs
from .cards import NoteItem, NoteRow, NoteView
from .inline_editor import InlineEditor
from .looks import look_sheet
from .mural import Mural
from .pickers import ColorPicker
from .pride import PrideCorner
from .send_button import Sender

if TYPE_CHECKING:
    from ..app import Application

SECTION_ROWS = (
    ("all", _("Todas as notas"), "view-grid-symbolic"),
    ("desktop", _("Na área de trabalho"), "video-display-symbolic"),
    ("favorites", _("Favoritas"), "starred-symbolic"),
    ("reminders", _("Lembretes"), "alarm-symbolic"),
    ("archived", _("Arquivadas"), "a-margem-archive-symbolic"),
    ("trash", _("Lixeira"), "user-trash-symbolic"),
)
EMPTY = {
    "all": (_("Um espaço para pequenas ideias"), _("Crie uma nota e deixe-a por perto.")),
    "desktop": (_("Nada na área de trabalho"), _("As notas que estiverem à vista aparecem aqui.")),
    "favorites": (_("Nenhuma favorita"), _("Marque com a estrela o que quiser reencontrar.")),
    "reminders": (_("Nenhum lembrete"), _("Qualquer nota pode avisar você na hora certa.")),
    "archived": (_("Nada arquivado"), _("Guarde aqui o que já não precisa estar à vista.")),
    "trash": (_("A lixeira está vazia"), _("Notas excluídas esperam aqui até você decidir.")),
}
# As mesmas medidas da navegação do Entrelinhas.
SIDEBAR_WIDTH = 244
SORTS = (
    ("updated", _("Última edição")), ("created", _("Data de criação")),
    ("title", _("Título")), ("color", _("Cor")),
)
EXTENSION_OFF = _("A extensão da área de trabalho não está ativa; suas notas estão abrindo em "
                  "janelas.")
# Texto e botão da faixa para cada estado em que as notas recorrem a janelas.
EXTENSION_BANNERS = {
    "relogin": (_("As notas estão abrindo em janelas até você encerrar a sessão e entrar "
                  "novamente para concluir a ativação da extensão."), _("Encerrar sessão…")),
    "outdated": (_("O GNOME ainda usa a cópia anterior da extensão, e as notas estão abrindo em "
                   "janelas. Encerre a sessão e entre novamente para concluir a atualização."),
                 _("Encerrar sessão…")),
    **dict.fromkeys(("missing", "disabled", "waiting", "user_disabled"),
                    (EXTENSION_OFF, _("Ativar extensão"))),
    "error": (EXTENSION_OFF, _("Ver detalhes")),
}


class SidebarRow(Gtk.ListBoxRow):
    def __init__(self, key: str, label: str, icon: str):
        super().__init__()
        self.key = key
        self.label = label
        self._count = Gtk.Label(css_classes=["count"])
        box = Gtk.Box(spacing=11)
        box.append(Gtk.Image(icon_name=icon))
        box.append(Gtk.Label(label=label, xalign=0, hexpand=True, ellipsize=3))
        box.append(self._count)
        self.set_child(box)

    def show_count(self, count: int) -> None:
        self._count.set_label(str(count) if count else "")


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: "Application"):
        look_sheet()
        self.app = app
        self.notebook = app.notebook
        self.config = app.config
        super().__init__(
            application=app, title=APP_NAME, width_request=420, height_request=320,
            default_width=self.config["window_width"],
            default_height=self.config["window_height"],
        )
        self.selecting = False
        self._closed = self._narrow = self._can_empty = False
        self._section, self._tag = "all", ""
        self._kind, self._color = "", ""
        self._items: dict[str, NoteItem] = {}
        self._undo: Callable[[], None] | None = None
        # Nota em edição no próprio cartão e se o cartão dela ainda deve receber o cursor.
        self._editing, self._wants_focus = "", False
        self._filters: tuple = ()
        self.sender = Sender(app.send_to_entrelinhas, self._send_changed, self.toast)
        self._refresh_source = 0
        self._tag_names: list[str] = []
        self._preferences: Any = None
        self._extension_state = "active"
        self._store = Gio.ListStore.new(NoteItem)
        self._build()
        self._add_actions()
        self._handlers = [
            self.notebook.connect(name, lambda *_args: self.queue_refresh())
            for name in ("note-added", "note-updated", "note-removed", "reset")
        ]
        self._stop_config = self.config.connect(self._setting_changed)
        self._stop_shell = self.app.watch_shell(self._check_extension)
        self.connect("close-request", self._on_close)
        self.refresh()
        self._check_extension()
        welcome = not self.config["onboarding_done"]
        invite = bool(app.companion) and not (self.config["sync_offered"] or app.sync.enabled)
        if welcome or invite:
            GLib.idle_add(self._show_onboarding, not welcome)

    # Montagem

    def _build(self) -> None:
        # Recolhida de propósito em qualquer largura: a barra desliza por cima do mural, que não
        # muda de lugar.
        self._split = Adw.OverlaySplitView(
            collapsed=True, show_sidebar=False, min_sidebar_width=SIDEBAR_WIDTH,
            max_sidebar_width=SIDEBAR_WIDTH, sidebar_width_unit=Adw.LengthUnit.PX,
            enable_show_gesture=False, vexpand=True,
        )
        view = self._build_content()
        self._split.set_sidebar(self._build_sidebar())
        self._split.connect("notify::show-sidebar", self._sidebar_toggled)
        self._panel = Gtk.Button(icon_name="sidebar-show-symbolic", css_classes=["flat"],
                                 tooltip_text=_("Mostrar a barra lateral (F9)"),
                                 action_name="win.sidebar")
        self._create = Gtk.Button(icon_name="list-add-symbolic", css_classes=["flat"],
                                  tooltip_text=_("Criar nota"), action_name="app.new-note")
        header = Adw.HeaderBar(css_classes=["central-bar"], show_title=False)
        header.pack_start(Gtk.Label(label=APP_NAME, css_classes=["brand"]))
        # Como no Entrelinhas, os botões ficam em uma faixa própria, fora da barra de título. Ela
        # fica por cima da divisão: a barra lateral vai até o topo e a faixa segue clicável.
        place = Gtk.Box(spacing=8)
        place.append(self._panel)
        place.append(self._heading)
        self._tools = Gtk.CenterBox(start_widget=place, end_widget=self._create,
                                    valign=Gtk.Align.START, css_classes=["mural-tools"])
        room = Gtk.Box()
        self._same_height = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        self._same_height.add_widget(self._tools)
        self._same_height.add_widget(room)
        self._selection_bar = self._build_selection_bar()
        self._page = Adw.ToolbarView(content=view, reveal_bottom_bars=False, vexpand=True)
        self._page.add_bottom_bar(self._selection_bar)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(room)
        page.append(self._page)
        self._split.set_content(page)
        body = Gtk.Overlay(child=self._split, css_classes=["mural"])
        body.add_overlay(self._tools)
        self._toolbar = Adw.ToolbarView(content=body)
        self._toolbar.add_top_bar(header)
        self.toasts = Adw.ToastOverlay(child=self._toolbar)
        self.set_content(self.toasts)
        self._show_hidden()
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
        narrow.connect("apply", lambda _b: self._set_narrow(True))
        narrow.connect("unapply", lambda _b: self._set_narrow(False))
        for widget in (self._select_everything, self._selected_label):
            narrow.add_setter(widget, "visible", False)
        self.add_breakpoint(narrow)

    def _build_sidebar(self) -> Gtk.Widget:
        self.search = Gtk.SearchEntry(placeholder_text=_("Buscar notas"), hexpand=True,
                                      search_delay=60)
        self.search.connect("search-changed", lambda _entry: self.refresh())
        self.search.connect("stop-search", self._stop_search)
        self.search.connect("activate", lambda _entry: self._open_first())
        self._filter = Gtk.MenuButton(icon_name="a-margem-filter-symbolic", css_classes=["flat"],
                                      popover=self._build_filter(), tooltip_text=_("Filtrar"))
        self._more = Gtk.MenuButton(icon_name="view-more-symbolic", css_classes=["flat"],
                                    tooltip_text=_("Criar, ordenar e outras ações"))
        self._collapse = Gtk.Button(icon_name="sidebar-show-symbolic", css_classes=["flat"],
                                    tooltip_text=_("Ocultar a barra lateral (F9)"),
                                    action_name="win.sidebar")

        self._sections = Gtk.ListBox()
        self._rows = {key: SidebarRow(key, label, icon) for key, label, icon in SECTION_ROWS}
        for row in self._rows.values():
            self._sections.append(row)
        self._tags = Gtk.ListBox()
        self._tags_title = self._nav_heading(_("ETIQUETAS"))
        self._sections.connect("row-selected", self._section_selected)
        self._tags.connect("row-selected", self._tag_selected)
        for rows in (self._sections, self._tags):
            rows.connect("row-activated", lambda *_args: self._narrow and self._close_sidebar())
        clicks = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        clicks.connect("pressed", self._tag_menu)
        self._tags.add_controller(clicks)
        lists = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for widget in (self._nav_heading(_("NOTAS"), self._filter, self._more), self._sections,
                       self._tags_title, self._tags):
            lists.append(widget)

        content = Gtk.Box(spacing=11)
        content.append(Gtk.Image(icon_name="emblem-system-symbolic"))
        content.append(Gtk.Label(label=_("Configurações"), xalign=0, hexpand=True))
        content.append(Gtk.Label(label="Ctrl+,", css_classes=["count"]))
        settings = Gtk.Button(css_classes=["flat"], action_name="app.preferences", child=content,
                              hexpand=True)
        settings.connect("clicked", lambda _button: self._close_sidebar())
        footer = Gtk.Box(css_classes=["settings"])
        footer.append(settings)
        drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["drawer"])
        top = self._nav_heading(_("SEU ESPAÇO"), self._collapse)
        top.add_css_class("top")
        for widget in (top, self.search, Gtk.ScrolledWindow(
                child=lists, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True), footer):
            drawer.append(widget)
        # A altura da barra é independente da largura da janela, que já tem o próprio limite.
        fitted = Adw.BreakpointBin(child=drawer, width_request=SIDEBAR_WIDTH, height_request=200)
        short = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-height: 480px"))
        short.connect("apply", lambda _b: drawer.add_css_class("short"))
        short.connect("unapply", lambda _b: drawer.remove_css_class("short"))
        fitted.add_breakpoint(short)
        return fitted

    @staticmethod
    def _nav_heading(title: str, *buttons: Gtk.Widget) -> Gtk.Box:
        heading = Gtk.Box(css_classes=["nav-heading"])
        heading.append(Gtk.Label(label=title, xalign=0, hexpand=True, css_classes=["nav-title"]))
        for button in buttons:
            button.set_valign(Gtk.Align.CENTER)
            heading.append(button)
        return heading

    def _more_menu(self) -> Gio.Menu:
        menu, order, more = Gio.Menu(), Gio.Menu(), Gio.Menu()
        menu.append_submenu(_("Nova nota"), self._create_menu())
        for key, label in SORTS:
            order.append(label, f"win.sort::{key}")
        menu.append_section(_("Ordenar por"), order)
        grid = self.config["layout"] == "grid"
        more.append(_("Ver em lista") if grid else _("Ver em grade"), "win.toggle-layout")
        more.append(_("Mostrar as notas") if self.notes_hidden else _("Ocultar todas as notas"),
                    "app.toggle-notes")
        more.append(_("Selecionar notas"), "win.select")
        more.append(_("Trazer notas para a tela"), "win.rearrange")
        more.append(_("Importar…"), "win.import")
        menu.append_section(None, more)
        return menu

    def _build_content(self) -> Gtk.Widget:
        self._banner = Adw.Banner(title=_("Suas notas estão ocultas."), button_label=_("Mostrar"))
        self._banner.connect("button-clicked", lambda _b: self.config.update(
            {"notes_hidden": False}))
        self._extension_banner = Adw.Banner()
        self._extension_banner.connect("button-clicked", lambda _b: self._fix_extension())
        self._title = Gtk.Label(xalign=0, ellipsize=3, css_classes=["place"])
        self._summary = Gtk.Label(xalign=0, css_classes=["count"])
        self._empty_trash = Gtk.Button(label=_("Esvaziar lixeira"), css_classes=["flat", "error"],
                                       action_name="win.empty-trash", visible=False)
        self._heading = Gtk.Box(spacing=8)
        for widget in (self._title, self._summary, self._empty_trash):
            self._heading.append(widget)

        self._grid = Mural(self._store, self)
        self._list = Gtk.ListView(
            model=Gtk.NoSelection(model=self._store), factory=self._row_factory(),
            css_classes=["notes-list"], single_click_activate=True,
        )
        self._empty = Adw.StatusPage(css_classes=["compact"], vexpand=True)
        self._empty_action = Gtk.Button(halign=Gtk.Align.CENTER, css_classes=["pill"])
        self._empty_action.connect("clicked", self._empty_clicked)
        self._empty.set_child(self._empty_action)
        self._stack = Gtk.Stack(vexpand=True, transition_duration=120,
                                transition_type=Gtk.StackTransitionType.CROSSFADE)
        for name, view in (("grid", self._grid), ("list", self._list)):
            view.connect("activate", lambda _v, position: self._activated(position))
            scroller = Gtk.ScrolledWindow(child=view, hscrollbar_policy=Gtk.PolicyType.NEVER)
            for signal in ("changed", "value-changed"):
                scroller.get_vadjustment().connect(signal, lambda _a: self._corner.queue_check())
            self._stack.add_named(scroller, name)
        self._grid.follow(self._grid.get_ancestor(Gtk.ScrolledWindow).get_vadjustment())
        self._stack.add_named(self._empty, "empty")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for widget in (self._banner, self._extension_banner, self._stack):
            box.append(widget)
        # O arco-íris fica embaixo de tudo, para nunca cobrir uma nota.
        self._corner = PrideCorner(self._stack)
        view = Gtk.Overlay(child=self._corner)
        view.add_overlay(box)
        view.set_measure_overlay(box, True)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", lambda _t, files, _x, _y: self.import_files(
            [Path(file.get_path()) for file in files.get_files() if file.get_path()]) or True)
        view.add_controller(drop)
        outside = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        outside.connect("pressed", self._clicked_outside)
        view.add_controller(outside)
        return view

    def _row_factory(self) -> Gtk.SignalListItemFactory:
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, cell: cell.set_child(NoteRow(self)))
        factory.connect("bind", lambda _f, cell: cell.get_child().bind(cell.get_item()))
        factory.connect("unbind", lambda _f, cell: cell.get_child().unbind())
        return factory

    def _build_filter(self) -> Gtk.Popover:
        self._kind_filter = Gtk.DropDown.new_from_strings(
            [_("Todos os tipos"), *(KIND_LABELS[kind] for kind in KINDS)]
        )
        self._kind_filter.connect("notify::selected", self._filter_changed)
        self._color_filter = ColorPicker(self._filter_color)
        clear = Gtk.Button(label=_("Limpar filtros"), css_classes=["flat"])
        clear.connect("clicked", lambda _button: self._clear_filters())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=8,
                      margin_bottom=8, margin_start=8, margin_end=8)
        for widget in (self._kind_filter, self._color_filter, clear):
            box.append(widget)
        self._color_filter.select("")
        return Gtk.Popover(child=box)

    def _build_selection_bar(self) -> Gtk.Widget:
        bar = Gtk.ActionBar()
        self._selected_label = Gtk.Label(css_classes=["heading"])
        everything = Gtk.Button(label=_("Selecionar todas"), css_classes=["flat"])
        self._select_everything = everything
        everything.connect("clicked", lambda _button: self._select_all())
        done = Gtk.Button(label=_("Concluir"), css_classes=["flat"])
        done.connect("clicked", lambda _button: self.stop_selecting())
        bar.pack_start(self._selected_label)
        bar.pack_start(everything)
        bar.pack_end(done)
        self._batch = Gtk.Box(spacing=2)
        bar.pack_end(self._batch)
        colors = ColorPicker(self._color_selected)
        colors.set_margin_top(8)
        colors.set_margin_bottom(8)
        colors.set_margin_start(8)
        colors.set_margin_end(8)
        self._batch_colors = Gtk.Popover(child=colors)
        self._batch_color_button = Gtk.MenuButton(
            icon_name="preferences-color-symbolic", popover=self._batch_colors,
            tooltip_text=_("Cor"), css_classes=["flat"],
        )
        return bar

    # Ações sobre notas

    def _add_actions(self) -> None:
        simple: dict[str, Callable[[], None]] = {
            "search": self._focus_search,
            "sidebar": lambda: self._split.set_show_sidebar(not self._split.get_show_sidebar()),
            "close": self.close,
            "select": self.start_selecting,
            "toggle-layout": lambda: self.config.update(
                {"layout": "list" if self.config["layout"] == "grid" else "grid"}),
            "rearrange": self._rearrange,
            "import": self._choose_import,
            "open-linked": self._choose_linked,
            "empty-trash": self._confirm_empty_trash,
            "undo": self._undo_last,
        }
        for name, callback in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, callback=callback: callback())
            self.add_action(action)
        self._note_actions: dict[str, Callable[[list[str]], Any]] = {
            "edit": lambda ids: self.app.open_note(ids[0]),
            "show": lambda ids: self._update(ids, is_open=True),
            "hide": lambda ids: self._update(ids, is_open=False),
            "favorite": lambda ids: self._toggle(ids, "is_favorite"),
            "pin": lambda ids: self._toggle(ids, "is_pinned"),
            "tags": lambda ids: dialogs.edit_tags(self, self.notebook, ids),
            "reminder": lambda ids: dialogs.ReminderDialog(self, self.notebook, ids[0]).present(),
            "history": lambda ids: dialogs.HistoryDialog(self, self.notebook, ids[0]).present(),
            "duplicate": self._duplicate,
            "export": lambda ids: dialogs.export_notes(
                self, [self.notebook.get(note_id) for note_id in ids], self.toast),
            "template": lambda ids: dialogs.save_template(
                self, self.notebook, ids[0], self.toast),
            "entrelinhas": self._open_in_entrelinhas,
            "archive": self._archive,
            "unarchive": lambda ids: self.notebook.archive(ids, False),
            "trash": self._trash,
            "restore": self._restore,
            "purge": lambda ids: dialogs.confirm_purge(self, self.notebook, ids),
        }
        for name, callback in self._note_actions.items():
            action = Gio.SimpleAction.new(f"note-{name}", GLib.VariantType("as"))
            action.connect("activate", self._run_note_action, callback)
            self.add_action(action)
        for name, callback in (("create", self.app.new_note), ("template", self._use_template)):
            action = Gio.SimpleAction.new(name, GLib.VariantType("s"))
            action.connect("activate", lambda _a, value, callback=callback: callback(
                value.get_string()))
            self.add_action(action)
        sort = Gio.SimpleAction.new_stateful(
            "sort", GLib.VariantType("s"), GLib.Variant("s", self.config["sort"]))
        sort.connect("activate", lambda _a, value: self.config.update(
            {"sort": value.get_string()}))
        self.add_action(sort)
        for name, accelerators in (("search", ["<Control>f"]), ("sidebar", ["F9"]), ("close", ["<Control>w"]),
                                   ("select", ["<Control>e"])):
            self.app.set_accels_for_action(f"win.{name}", accelerators)

    def _run_note_action(self, _action: Gio.SimpleAction, value: GLib.Variant,
                         callback: Callable[[list[str]], Any]) -> None:
        ids = [note_id for note_id in value.unpack() if self.notebook.find(note_id)]
        if ids:
            callback(ids)
        if self.selecting:
            self.stop_selecting()

    def _update(self, ids: list[str], **changes: Any) -> None:
        for note_id in ids:
            self.notebook.update(note_id, **changes)

    def _toggle(self, ids: list[str], field: str) -> None:
        value = not all(getattr(self.notebook.get(note_id), field) for note_id in ids)
        self._update(ids, **{field: value})

    def _duplicate(self, ids: list[str]) -> None:
        for note_id in ids:
            self.notebook.duplicate(note_id)

    def _open_in_entrelinhas(self, ids: list[str]) -> None:
        self.notebook.flush()
        try:
            path = entrelinhas.continue_writing(self.notebook, self.notebook.get(ids[0]))
        except (OSError, ValueError):
            self.toast(_("Não foi possível preparar o documento."))
            return
        if not entrelinhas.open_file(path):
            self.toast(_("Não foi possível abrir o Entrelinhas."))

    def _archive(self, ids: list[str]) -> None:
        self.notebook.archive(ids)
        self._offer_undo(
            ngettext("{count} nota arquivada", "{count} notas arquivadas", len(ids)), ids,
            lambda: self.notebook.archive(ids, False),
        )

    def _trash(self, ids: list[str]) -> None:
        self.notebook.trash(ids)
        self._offer_undo(
            ngettext("{count} nota na lixeira", "{count} notas na lixeira", len(ids)), ids,
            lambda: self._update(ids, is_deleted=False, deleted_at=None),
        )

    def _restore(self, ids: list[str]) -> None:
        self.notebook.restore(ids)
        self.toast(ngettext("{count} nota restaurada", "{count} notas restauradas",
                            len(ids)).format(count=len(ids)))

    def _offer_undo(self, message: str, ids: list[str], undo: Callable[[], None]) -> None:
        self._undo = undo
        self._undo_toast = Adw.Toast(
            title=message.format(count=len(ids)), button_label=_("Desfazer"),
            action_name="win.undo", timeout=6,
        )
        self.toasts.add_toast(self._undo_toast)

    def _undo_last(self) -> None:
        undo, self._undo = self._undo, None
        if undo:
            undo()
            self._undo_toast.dismiss()

    @property
    def can_send(self) -> bool:
        return self.app.can_send

    @property
    def animated(self) -> bool:
        return self.config["animations"]

    def send_state(self, note_id: str) -> str:
        return self.sender.state(note_id)

    def send(self, item: NoteItem) -> None:
        self.sender.send(item.note.id)

    def _send_changed(self, note_id: str) -> None:
        if item := self._items.get(note_id):
            item.emit("changed")

    def close_note(self, item: NoteItem) -> None:
        self._update([item.note.id], is_open=False)

    def toggle_favorite(self, item: NoteItem) -> None:
        self._toggle([item.note.id], "is_favorite")

    def show_menu(self, item: NoteItem, parent: Gtk.Widget, area: Gdk.Rectangle | None = None) -> None:
        ids = [item.note.id]
        if item.selected:
            ids = self._selected_ids()
        popover = Gtk.PopoverMenu.new_from_model(self._note_menu(item.note, ids))
        popover.set_parent(parent)
        popover.set_has_arrow(area is None)
        if area:
            popover.set_pointing_to(area)
            popover.set_halign(Gtk.Align.START)
        # A ação só roda depois do fechamento; desfazer o vínculo aqui a cancelaria.
        popover.connect("closed", lambda _p: GLib.idle_add(popover.unparent))
        popover.popup()

    def _note_menu(self, note: Note, ids: list[str]) -> Gio.Menu:
        menu, target, single = Gio.Menu(), GLib.Variant("as", ids), len(ids) == 1

        def section(*entries: tuple[str, str]) -> None:
            part = Gio.Menu()
            for label, name in entries:
                entry = Gio.MenuItem.new(label, None)
                entry.set_action_and_target_value(f"win.note-{name}", target)
                part.append_item(entry)
            menu.append_section(None, part)

        if note.is_deleted:
            section((_("Restaurar"), "restore"), (_("Excluir para sempre…"), "purge"))
            return menu
        if note.is_archived:
            section((_("Desarquivar"), "unarchive"), (_("Exportar…"), "export"),
                    (_("Mover para a lixeira"), "trash"))
            return menu
        shown = (_("Fechar sem excluir"), "hide") if note.is_open else (_("Mostrar na tela"), "show")
        section(*([(_("Abrir em janela"), "edit")] if single else []), shown)
        section((_("Remover das favoritas") if note.is_favorite else _("Favorita"), "favorite"),
                (_("Desafixar") if note.is_pinned else _("Fixar no início"), "pin"),
                (_("Etiquetas…"), "tags"),
                *([(_("Lembrete…"), "reminder"), (_("Histórico…"), "history")] if single else []))
        document = [(_("Duplicar"), "duplicate"), (_("Exportar…"), "export")]
        if single:
            document.append((_("Salvar como modelo…"), "template"))
            if entrelinhas.detect():
                document.append((_("Continuar no Entrelinhas"), "entrelinhas"))
        section(*document)
        section((_("Arquivar"), "archive"), (_("Mover para a lixeira"), "trash"))
        return menu

    # Seleção múltipla

    @property
    def notes_hidden(self) -> bool:
        return self.config["notes_hidden"]

    def _selected_ids(self) -> list[str]:
        return [item.note.id for item in self._store if item.selected]

    def start_selecting(self) -> None:
        self.finish_editing()
        self.selecting = True
        self._selection_changed()

    def stop_selecting(self) -> None:
        self.selecting = False
        for item in self._items.values():
            item.selected = False
        self._selection_changed()

    def toggle_selection(self, item: NoteItem) -> None:
        self.finish_editing()
        item.selected = not item.selected
        self.selecting = True
        self._selection_changed()

    def _select_all(self) -> None:
        for item in self._store:
            item.selected = True
        self._selection_changed()

    def _selection_changed(self) -> None:
        for item in self._store:
            item.emit("changed")
        self._page.set_reveal_bottom_bars(self.selecting)
        self._show_batch()

    def _show_batch(self) -> None:
        ids = self._selected_ids()
        self._selected_label.set_label(
            ngettext("{count} selecionada", "{count} selecionadas", len(ids)).format(count=len(ids))
        )
        while child := self._batch.get_first_child():
            self._batch.remove(child)
        if self._section == "trash":
            actions = [("edit-undo-symbolic", _("Restaurar"), "restore"),
                       ("edit-delete-symbolic", _("Excluir para sempre"), "purge")]
        else:
            shelve = ("a-margem-archive-symbolic", _("Desarquivar"), "unarchive") \
                if self._section == "archived" \
                else ("a-margem-archive-symbolic", _("Arquivar"), "archive")
            actions = [
                ("view-reveal-symbolic", _("Mostrar na tela"), "show"),
                ("view-conceal-symbolic", _("Fechar sem excluir"), "hide"),
                ("starred-symbolic", _("Favoritas"), "favorite"),
                ("a-margem-tag-symbolic", _("Etiquetas"), "tags"),
                ("document-save-symbolic", _("Exportar"), "export"),
                shelve,
                ("user-trash-symbolic", _("Mover para a lixeira"), "trash"),
            ]
            self._batch.append(self._batch_color_button)
            self._batch_color_button.set_sensitive(bool(ids))
        for icon, label, name in actions:
            button = Gtk.Button(icon_name=icon, tooltip_text=label, css_classes=["flat"])
            button.set_action_target_value(GLib.Variant("as", ids))
            button.set_action_name(f"win.note-{name}")
            button.set_sensitive(bool(ids))
            self._batch.append(button)

    def _color_selected(self, color: str) -> None:
        self._batch_colors.popdown()
        for note_id in self._selected_ids():
            self.notebook.update(note_id, **painted(self.notebook.get(note_id), color))

    # Lista

    def queue_refresh(self) -> None:
        if not self._refresh_source:
            self._refresh_source = GLib.timeout_add(30, self._run_refresh)

    def _run_refresh(self) -> bool:
        self._refresh_source = 0
        self.refresh()
        return GLib.SOURCE_REMOVE

    def refresh(self) -> None:
        if self._closed:
            return  # A pesquisa ainda pode avisar logo depois do fechamento.
        text = self.search.get_text().strip()
        filters = (self._section, text, self._tag, self._kind, self._color, self.config["sort"])
        if filters != self._filters:
            self._filters = filters
            self.finish_editing()
        notes = self.notebook.query(
            self._section, text, tag=self._tag, kind=self._kind, color=self._color,
            sort=self.config["sort"],
        )
        if self._editing:
            notes = self._hold_order(notes)
        items = []
        for note in notes:
            item = self._items.get(note.id)
            if item is None:
                item = self._items[note.id] = NoteItem(note)
            elif item.note != note:
                item.note = note
                item.emit("changed")
            items.append(item)
        self._items = {item.note.id: item for item in items}
        self._replace_items(items)
        self._grid.update()
        self._show_sidebar()
        self._show_heading(len(notes), bool(text or self._kind or self._color))
        self._more.set_menu_model(self._more_menu())
        self._show_extension()
        if self.selecting:
            self._show_batch()

    def _hold_order(self, notes: list[Note]) -> list[Note]:
        """Digitar muda a data e às vezes o próprio filtro; o cartão em edição não sai do lugar."""
        edited = self.notebook.find(self._editing)
        if edited is None or edited.is_deleted or edited.is_archived:
            self._editing = ""
            return notes
        places = {item.note.id: index for index, item in enumerate(self._store)}
        if edited.id in places and all(note.id != edited.id for note in notes):
            notes = [*notes, edited]
        # A ordenação é estável: notas criadas durante a edição entram na frente.
        return sorted(notes, key=lambda note: places.get(note.id, -1))

    def _replace_items(self, items: list[NoteItem]) -> None:
        """Troca só o trecho que mudou, sem perder a rolagem."""
        current = list(self._store)
        start = 0
        while start < min(len(current), len(items)) and current[start] is items[start]:
            start += 1
        end = 0
        while (end < min(len(current), len(items)) - start
               and current[-1 - end] is items[-1 - end]):
            end += 1
        removed, added = len(current) - start - end, items[start:len(items) - end]
        if removed or added:
            self._store.splice(start, removed, added)

    def _show_sidebar(self) -> None:
        notes = self.notebook.query("all") + self.notebook.query("archived")
        for key, row in self._rows.items():
            if key == "trash":
                row.show_count(len(self.notebook.query("trash")))
            else:
                row.show_count(sum(SECTIONS[key](note) for note in notes))
        counts = Counter(tag for note in notes if not note.is_archived for tag in note.tags)
        names = sorted(counts, key=str.casefold)
        if names != self._tag_names:
            self._tag_names = names
            self._tags.remove_all()
            for name in names:
                row = SidebarRow(name, name, "a-margem-tag-symbolic")
                self._tags.append(row)
                if name == self._tag:
                    self._tags.select_row(row)
        index = 0
        while row := self._tags.get_row_at_index(index):
            row.show_count(counts[row.key])
            index += 1
        self._tags_title.set_visible(bool(names))
        if self._tag and self._tag not in names:
            self._sections.select_row(self._rows["all"])
        elif not self._tag and self._sections.get_selected_row() is None:
            self._sections.select_row(self._rows[self._section])

    def _show_heading(self, count: int, filtered: bool) -> None:
        title = self._tag or self._rows[self._section].label
        self._title.set_label(title)
        self._summary.set_label(
            ngettext("{count} nota", "{count} notas", count).format(count=count) if count else ""
        )
        self._can_empty = self._section == "trash" and count > 0
        self._fit_tools()
        self._stack.set_visible_child_name(self.config["layout"] if count else "empty")
        self._corner.queue_check()
        active = bool(self._kind or self._color)
        (self._filter.add_css_class if active else self._filter.remove_css_class)("filter-active")
        if count:
            return
        self._empty_mode = "clear" if filtered else "create"
        if filtered:
            self._empty.set_icon_name("edit-find-symbolic")
            self._empty.set_title(_("Nenhuma nota encontrada"))
            self._empty.set_description(_("Tente outras palavras ou menos filtros."))
            self._empty_action.set_label(_("Limpar pesquisa"))
        else:
            heading, description = EMPTY[self._section]
            icon = f"{APP_ID}-symbolic" if self._section == "all" \
                else dict((key, icon) for key, _label, icon in SECTION_ROWS)[self._section]
            self._empty.set_icon_name(icon)
            self._empty.set_title(heading)
            self._empty.set_description(description)
            self._empty_action.set_label(_("Criar nota"))
        self._empty_action.set_visible(filtered or self._section == "all")

    def _create_menu(self) -> Gio.Menu:
        menu, kinds, templates, files = Gio.Menu(), Gio.Menu(), Gio.Menu(), Gio.Menu()
        for kind in KINDS:
            kinds.append(KIND_LABELS[kind], f"win.create::{kind}")
        for template in self.notebook.templates():
            entry = Gio.MenuItem.new(template["name"], None)
            entry.set_action_and_target_value("win.template", GLib.Variant("s", template["id"]))
            templates.append_item(entry)
        files.append_submenu(_("Modelos"), templates)
        files.append(_("Vincular a um arquivo…"), "win.open-linked")
        menu.append_section(None, kinds)
        menu.append_section(None, files)
        return menu

    def _use_template(self, template_id: str) -> None:
        self.app.present_note(self.notebook.create_from_template(template_id).id)

    def _activated(self, position: int) -> None:
        item = self._store.get_item(position)
        state = self._modifiers()
        if self.selecting or state & Gdk.ModifierType.CONTROL_MASK:
            self.toggle_selection(item)
        else:
            self._open(item.note)

    def _modifiers(self) -> Gdk.ModifierType:
        seat = self.get_display().get_default_seat()
        keyboard = seat.get_keyboard() if seat else None
        return keyboard.get_modifier_state() if keyboard else Gdk.ModifierType(0)

    def _open(self, note: Note) -> None:
        if not (note.is_deleted or note.is_archived):
            self._edit(note.id)
            return
        name = "restore" if note.is_deleted else "unarchive"
        toast = Adw.Toast(
            title=_("Restaure a nota para editá-la.") if note.is_deleted
            else _("Desarquive a nota para editá-la."),
            button_label=_("Restaurar") if note.is_deleted else _("Desarquivar"), timeout=5,
        )
        toast.set_action_target_value(GLib.Variant("as", [note.id]))
        toast.set_action_name(f"win.note-{name}")
        self.toasts.add_toast(toast)

    def _open_first(self) -> None:
        if self._store.get_n_items():
            self._open(self._store.get_item(0).note)

    # Edição no lugar

    def edit_note(self, note_id: str) -> None:
        """Encontra a nota no mural, mesmo fora da seção ou do filtro em uso, e abre a edição."""
        self.refresh()
        if note_id not in self._items:
            self._sections.select_row(self._rows["all"])
            self._clear_filters()
        if note_id in self._items:
            self._edit(note_id)

    def _edit(self, note_id: str) -> None:
        if self._editing != note_id:
            self.finish_editing()
            if self.selecting:
                self.stop_selecting()
            self._grid.hold()
            self._editing = note_id
            self._grid.update()
        item = self._items[note_id]
        self._wants_focus = True
        # Rolar antes garante que o cartão exista para receber o editor. Na lista, a linha cresce
        # ao abrir; por isso, uma segunda vez depois de o novo tamanho valer.
        self._reach(item)
        item.emit("changed")
        GLib.timeout_add(60, self._reach_edited)

    def _reach(self, item: NoteItem, flags: Gtk.ListScrollFlags = Gtk.ListScrollFlags.NONE) -> None:
        found, position = self._store.find(item)
        if found:
            view = self._grid if self.config["layout"] == "grid" else self._list
            view.scroll_to(position, flags, None)

    def _reach_edited(self) -> bool:
        item = None if self._closed else self._items.get(self._editing)
        if item:
            self._reach(item)
            text = self.get_focus()
            if isinstance(text, Gtk.TextView):
                text.scroll_mark_onscreen(text.get_buffer().get_insert())
        return GLib.SOURCE_REMOVE

    def finish_editing(self) -> None:
        """Volta à prévia. O texto já segue para o disco enquanto é digitado."""
        note_id, self._editing = self._editing, ""
        self._wants_focus = False
        if not note_id:
            return
        focus = self.get_focus()
        inside = bool(focus and focus.get_ancestor(InlineEditor))
        self._grid.release(note_id if inside else "")
        self.notebook.flush()
        if item := self._items.get(note_id):
            if inside:
                # O teclado continua no cartão, em vez de cair em qualquer botão.
                self._reach(item, Gtk.ListScrollFlags.FOCUS)
            item.emit("changed")
        self.queue_refresh()

    def edits(self, note_id: str, layout: str) -> bool:
        return note_id == self._editing and layout == self.config["layout"]

    def takes_focus(self) -> bool:
        wanted, self._wants_focus = self._wants_focus, False
        return wanted

    def _clicked_outside(self, gesture: Gtk.GestureClick, _count: int, x: float, y: float) -> None:
        if not self._editing:
            return
        target = gesture.get_widget().pick(x, y, Gtk.PickFlags.DEFAULT)
        view = target and (target if isinstance(target, NoteView)
                           else target.get_ancestor(NoteView))
        if not (view and view.item and view.item.note.id == self._editing):
            self.finish_editing()

    # Navegação e filtros

    def _section_selected(self, _list: Gtk.ListBox, row: SidebarRow | None) -> None:
        if row is None:
            return
        self._tags.unselect_all()
        self._section, self._tag = row.key, ""
        self.stop_selecting()
        self.refresh()

    def _tag_selected(self, _list: Gtk.ListBox, row: SidebarRow | None) -> None:
        if row is None:
            return
        self._section, self._tag = "all", row.key
        self._sections.unselect_all()
        self.stop_selecting()
        self.refresh()

    def _tag_menu(self, _gesture: Gtk.GestureClick, _count: int, _x: float, y: float) -> None:
        row = self._tags.get_row_at_y(int(y))
        if row:
            dialogs.rename_tag(self, self.notebook, row.key)

    def _filter_changed(self, dropdown: Gtk.DropDown, _property: object) -> None:
        index = dropdown.get_selected()
        self._kind = KINDS[index - 1] if index else ""
        self.refresh()

    def _filter_color(self, color: str) -> None:
        self._color = "" if color == self._color else color
        self._color_filter.select(self._color)
        self.refresh()

    def _clear_filters(self) -> None:
        self._color = ""
        self._color_filter.select("")
        self._kind_filter.set_selected(0)
        self.search.set_text("")
        self.refresh()

    def _empty_clicked(self, _button: Gtk.Button) -> None:
        if self._empty_mode == "clear":
            self._clear_filters()
        else:
            self.app.new_note()

    def _focus_search(self) -> None:
        self._split.set_show_sidebar(True)
        self.search.grab_focus()

    def _stop_search(self, entry: Gtk.SearchEntry) -> None:
        if entry.get_text():
            entry.set_text("")
        else:
            self._close_sidebar()

    def _close_sidebar(self) -> None:
        self._split.set_show_sidebar(False)

    def _set_narrow(self, narrow: bool) -> None:
        self._narrow = narrow
        self._fit_tools()

    def _fit_tools(self) -> None:
        """Com a barra lateral aberta, a faixa ocupa só o que sobra ao lado dela."""
        beside = self._split.get_show_sidebar()
        self._tools.set_margin_start(SIDEBAR_WIDTH + 7 if beside else 0)
        self._empty_trash.set_visible(self._can_empty and not (beside and self._narrow))

    def _sidebar_toggled(self, *_args: object) -> None:
        self._fit_tools()
        if self._split.get_show_sidebar():
            # Quem veio pelo botão continua no botão equivalente; por F9, segue para a lista.
            row = self._sections.get_selected_row() or self._tags.get_selected_row()
            (self._collapse if self._panel.has_focus() or not row else row).grab_focus()
            self._panel.set_visible(False)
        else:
            self._panel.set_visible(True)
            self._panel.grab_focus()

    def _on_key(self, _controller, value: int, _code: int, state: Gdk.ModifierType) -> bool:
        if self.get_visible_dialog():
            return False
        if value == Gdk.KEY_Escape and self.selecting:
            self.stop_selecting()
            return True
        if value == Gdk.KEY_Escape and self._editing:
            self.finish_editing()
            return True
        if value == Gdk.KEY_Escape and self._split.get_show_sidebar():
            self._close_sidebar()
            return True
        focused = self._focused_item()
        control = state & Gdk.ModifierType.CONTROL_MASK
        if control and Gdk.keyval_to_lower(value) == Gdk.KEY_a and self.selecting:
            self._select_all()
            return True
        ids = self._selected_ids() or ([focused.note.id] if focused else [])
        if not ids:
            return False
        if value == Gdk.KEY_Delete:
            action = "purge" if self._section == "trash" else "trash"
        elif control and Gdk.keyval_to_lower(value) == Gdk.KEY_d:
            action = "duplicate"
        else:
            return False
        self.activate_action(f"win.note-{action}", GLib.Variant("as", ids))
        return True

    def _focused_item(self) -> NoteItem | None:
        widget = self.get_focus()
        child = widget.get_first_child() if widget else None
        item = getattr(child, "item", None)
        return item if isinstance(item, NoteItem) else None

    # Arquivos

    def _choose_import(self) -> None:
        dialogs.open_files(self, _("Importar"), [
            dialogs.file_filter(_("Texto, Markdown ou JSON"), "txt", "md", "markdown", "json"),
        ], self.import_files, multiple=True)

    def import_files(self, files: list[Path]) -> None:
        count, failed = 0, []
        for path in files:
            try:
                count += len(exchange.import_file(self.notebook, path))
            except (OSError, ValueError):
                failed.append(path.name)
        if count:
            self.toast(ngettext("{count} nota importada", "{count} notas importadas", count)
                       .format(count=count))
        if failed:
            self.toast(_("Não foi possível importar: {names}").format(names=", ".join(failed)))

    def _choose_linked(self) -> None:
        dialogs.open_files(self, _("Vincular a um arquivo"), [
            dialogs.file_filter(_("Texto ou Markdown"), "txt", "md", "markdown"),
        ], lambda files: self.app.open_linked(files))

    def _rearrange(self) -> None:
        self.notebook.rearrange()
        self.toast(_("As notas voltaram para a tela"))

    def _confirm_empty_trash(self) -> None:
        dialogs.confirm_purge(self, self.notebook,
                              [note.id for note in self.notebook.query("trash")])

    # Janela

    def toast(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=4))

    def warn_unsaved(self) -> None:
        dialog = Adw.AlertDialog(
            heading=_("Há texto que ainda não foi salvo"),
            body=_("O disco pode estar cheio ou protegido. O À Margem continua aberto e tentando "
                   "de novo."),
        )
        dialog.add_response("close", _("Entendi"))
        dialog.present(self)

    def open_preferences(self, page: str = "") -> None:
        from .preferences import PreferencesDialog

        if self._preferences is None:
            self._preferences = PreferencesDialog(self)
            self._preferences.connect("closed", self._preferences_closed)
            self._toolbar.add_css_class("behind")
            self._preferences.appear(self)
        if page:
            self._preferences.show_page(page)

    def _preferences_closed(self, _dialog: Adw.Dialog) -> None:
        self._preferences = None
        self._toolbar.remove_css_class("behind")

    def _show_onboarding(self, invite: bool) -> bool:
        from .onboarding import OnboardingWindow

        if not self._closed:
            OnboardingWindow(self, invite=invite).present()
        return GLib.SOURCE_REMOVE

    # Extensão

    def _check_extension(self) -> None:
        def answered(state: str) -> None:
            self._extension_state = state
            self._show_extension()

        self.app.extension.status(self.app.shell_active, answered)

    def _show_extension(self) -> None:
        """Explica por que notas da área de trabalho estão abrindo em janelas."""
        if self._closed:
            return
        title, button = EXTENSION_BANNERS.get(self._extension_state, ("", ""))
        if title:
            self._extension_banner.set_title(title)
            self._extension_banner.set_button_label(button)
        self._extension_banner.set_revealed(
            bool(title) and not self.app.shell_active and not self.app.shell_may_return
            # A apresentação já oferece a ativação.
            and self.config["onboarding_done"] and not self.config["notes_hidden"]
            and (self.config["default_mode"] == "desktop"
                 or any(note.display_mode == "desktop" for note in self.notebook.visible())))

    def _fix_extension(self) -> None:
        def logging_out(accepted: bool) -> None:
            if not accepted:
                self.toast(_("Encerre a sessão pelo menu do sistema."))

        def enabled(accepted: bool) -> None:
            if not accepted and not shell.enabled_on_login():
                self.open_preferences("desktop")

        if self._extension_state in ("relogin", "outdated"):
            self.app.extension.log_out(logging_out)
        elif self._extension_state in ("missing", "error"):
            self.open_preferences("desktop")
        else:
            self.app.extension.enable(enabled)

    def _show_hidden(self) -> None:
        self._banner.set_revealed(self.notes_hidden)

    def redraw(self) -> None:
        """A atmosfera, o cursor ou a ligação com o Entrelinhas mudou."""
        for item in self._store:
            item.emit("changed")

    def _setting_changed(self, name: str) -> None:
        if name == "notes_hidden":
            self._show_hidden()
            self._more.set_menu_model(self._more_menu())
            self._show_extension()
            for item in self._store:
                item.emit("changed")
        elif name in ("default_mode", "onboarding_done"):
            self._show_extension()
        elif name == "layout":
            self.finish_editing()
            self.refresh()
        elif name == "sort":
            self.lookup_action("sort").set_state(GLib.Variant("s", self.config["sort"]))
            self.refresh()

    def remember_size(self) -> None:
        width, height = self.get_default_size()
        if not self.is_maximized():
            self.config.update({"window_width": width, "window_height": height})

    def _on_close(self, _window: Gtk.Window) -> bool:
        if dialog := self.get_visible_dialog():
            # O Libadwaita fecharia só o diálogo; a central continuaria aberta, já desligada.
            dialog.close()
            return True
        self.finish_editing()
        self._closed = True
        self._corner.stop()
        self.remember_size()
        for handler in self._handlers:
            self.notebook.disconnect(handler)
        self.sender.close()
        self._stop_config()
        self._stop_shell()
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = 0
        return False
