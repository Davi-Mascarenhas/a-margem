"""Janela independente de uma nota, usada com ou sem a extensão do GNOME."""

from typing import TYPE_CHECKING, Any

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import entrelinhas
from ..content import SAFE_SCHEMES, display_title, format_datetime, plain_text
from ..i18n import _
from ..models import MODE_LABELS, Note
from ..notebook import Notebook
from ..reminders import parse
from . import dialogs
from .appearance import AppearancePopover
from .item_editors import ChecklistEditor, LinksEditor
from .looks import apply_look
from .media_editors import CountdownEditor, ImageEditor
from .send_button import SendButton, Sender
from .text_editor import CodeEditor, MarkdownEditor, TextEditor

if TYPE_CHECKING:
    from ..app import Application

HEADER_ONLY = 44
# Larguras em que o nome ao lado da seta disputa espaço com os outros controles.
NARROW, VERY_NARROW = 340, 250


class NoteWindow(Gtk.ApplicationWindow):
    def __init__(self, app: "Application", note_id: str):
        self.notebook: Notebook = app.notebook
        self.note: Note = self.notebook.get(note_id)
        # Uma nota da área de trabalho em janela por falta da extensão fecha quando ela volta.
        self.is_fallback = self.note.display_mode == "desktop" and not app.shell_active
        super().__init__(
            application=app, css_classes=["note"], width_request=160,
            default_width=max(self.note.width, 240),
            default_height=HEADER_ONLY if self.note.is_collapsed else max(self.note.height, 140),
        )
        self.app = app
        self.editor: Any = None
        self._editor_kind = ""
        self._open_popovers = 0
        self._sender = Sender(app.send_to_entrelinhas, lambda _id: self._show_send(), self.toast)
        self._build()
        self._add_actions()
        self._update_handler = self.notebook.connect("note-updated", self._on_note_updated)
        self._broken_handler = self.notebook.connect("link-broken", self._on_link_broken)
        self._failed_handler = self.notebook.connect("save-failed", self._on_save_failed)
        self.connect("notify::is-active", lambda *_args: self._sync_active())
        self.connect("unrealize", self._on_unrealize)
        for name in ("default-width", "default-height"):
            self.connect(f"notify::{name}", self._on_resized)
        self.show_note()

    # Montagem

    def _build(self) -> None:
        self._title = Gtk.Text(css_classes=["note-title"], hexpand=True, max_length=200)
        self._title_handler = self._title.connect(
            "changed", lambda text: self.notebook.edit(self.note.id, title=text.get_text())
        )
        self._title.connect("activate", lambda _text: self.focus_content())
        self._preview = self._button("view-reveal-symbolic", _("Ver formatado"), self._toggle_preview)
        self._copy = self._button("edit-copy-symbolic", _("Copiar conteúdo"), self._copy_content)
        self._collapse = self._button("pan-up-symbolic", _("Recolher"), self._toggle_collapsed)
        close = self._button("window-close-symbolic", _("Fechar sem excluir"), self.close)
        self._appearance = AppearancePopover(self._update, self._set_data)
        self._menu = Gtk.PopoverMenu.new_from_model(None)
        appearance = Gtk.MenuButton(
            icon_name="preferences-color-symbolic", popover=self._appearance,
            css_classes=["flat"], tooltip_text=_("Aparência"),
        )
        more = Gtk.MenuButton(
            icon_name="view-more-symbolic", popover=self._menu, css_classes=["flat"],
            tooltip_text=_("Mais opções"),
        )
        more.set_create_popup_func(lambda _button: self._refresh_menu())
        for popover in (self._appearance, self._menu):
            popover.connect("show", lambda _p: self._count_popover(1))
            popover.connect("closed", lambda _p: self._count_popover(-1))
        controls = Gtk.Box(valign=Gtk.Align.CENTER)
        for widget in (self._preview, self._copy, appearance, more, self._collapse, close):
            controls.append(widget)
        header = Gtk.Box(spacing=4, css_classes=["note-header"])
        header.append(self._title)
        self._send = SendButton(lambda: self._sender.send(self.note.id))
        header.append(self._send)
        # Fora de uso, os controles não ocupam espaço: o título aproveita a largura toda.
        self._controls = Gtk.Revealer(
            child=controls, transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT)
        header.append(self._controls)
        self.set_titlebar(Gtk.WindowHandle(child=header))

        self._content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                                css_classes=["note-content"])
        self._footer = self._build_footer()
        self._content.append(self._footer)
        self.toasts = Adw.ToastOverlay(child=self._content)
        self.set_child(self.toasts)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_args: self._sync_active(hovered=True))
        motion.connect("leave", lambda *_args: self._sync_active(hovered=False))
        self._hovered = False
        self.add_controller(motion)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    @staticmethod
    def _button(icon: str, label: str, callback) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon, css_classes=["flat"], tooltip_text=label)
        button.connect("clicked", lambda _button: callback())
        return button

    def _build_footer(self) -> Adw.WrapBox:
        # Em notas estreitas, os botões passam para a linha de baixo.
        footer = Adw.WrapBox(child_spacing=6, line_spacing=6)
        self._reminder = Gtk.Button(css_classes=["note-chip"], tooltip_text=_("Editar lembrete"))
        self._reminder.connect("clicked", lambda _button: self._edit_reminder())
        self._snooze = Gtk.Button(label=_("Adiar"), css_classes=["note-chip"],
                                  tooltip_text=_("Adiar por 10 minutos"))
        self._snooze.connect("clicked", lambda _button: self.notebook.snooze(self.note.id))
        self._finish = Gtk.Button(label=_("Concluir"), css_classes=["note-chip"])
        self._finish.connect(
            "clicked", lambda _button: self.notebook.finish_reminder(self.note.id)
        )
        for widget in (self._reminder, self._snooze, self._finish):
            footer.append(widget)
        return footer

    def _create_editor(self) -> Any:
        edit = lambda **changes: self.notebook.edit(self.note.id, **changes)  # noqa: E731
        kind = self.note.kind
        if kind == "checklist":
            return ChecklistEditor(self._update, edit)
        if kind == "links":
            return LinksEditor(self._update, self.open_link)
        if kind == "image":
            return ImageEditor(self._update, edit, self.toast)
        if kind == "countdown":
            return CountdownEditor(self._update, edit)
        if kind == "code":
            return CodeEditor(edit, self._block_cursor)
        if kind == "markdown":
            return MarkdownEditor(edit, self._toggle_preview, self._block_cursor)
        placeholder = _("Do que você quer lembrar?") if kind == "reminder" else ""
        return TextEditor(edit, placeholder, self._block_cursor)

    def _block_cursor(self, note: Note) -> bool:
        if note.style == "terminal":
            return note.data.get("block_cursor", True)
        return note.style == "atmosphere" and self.app.config["cursor"] == "block"

    # Estado

    def show_note(self) -> None:
        note = self.note
        if self._editor_kind != note.kind:
            if self.editor:
                self._content.remove(self.editor)
            self.editor = self._create_editor()
            self._editor_kind = note.kind
            self._content.prepend(self.editor)
        apply_look(self, note)
        self.set_title(display_title(note))
        if self._title.get_text() != note.title:
            with self._title.handler_block(self._title_handler):
                self._title.set_text(note.title)
        self._title.set_placeholder_text(_("Sem título") if self._active else "")
        self.editor.update(note)
        self._show_reminder()
        self._preview.set_visible(note.kind == "markdown")
        previewing = bool(note.data.get("preview"))
        self._preview.set_icon_name("document-edit-symbolic" if previewing else "view-reveal-symbolic")
        self._preview.set_tooltip_text(_("Editar texto") if previewing else _("Ver formatado"))
        self._copy.set_visible(note.kind == "code")
        self._collapse.set_icon_name("pan-down-symbolic" if note.is_collapsed else "pan-up-symbolic")
        self._collapse.set_tooltip_text(_("Expandir") if note.is_collapsed else _("Recolher"))
        self.toasts.set_visible(not note.is_collapsed)
        self.set_resizable(not (note.is_locked or note.is_collapsed))
        self._appearance.show_note(note)
        self._show_send()
        (self.remove_css_class if self.app.config["animations"] else self.add_css_class)(
            "no-animations"
        )

    def _show_send(self) -> None:
        self._send.set_visible(self.app.can_send)
        self._send.set_compact(self.get_default_size()[0] < VERY_NARROW)
        self._send.show_state(
            self._sender.state(self.note.id), animated=self.app.config["animations"])
        self._reveal_controls()

    def _show_reminder(self) -> None:
        note = self.note
        due = note.reminder_due or note.reminder_at
        waiting = note.reminder_fired and not note.reminder_snooze
        label = _("Definir data e hora")
        if due:
            label = format_datetime(parse(due))
            if note.reminder_snooze:
                label = _("Adiado: {when}").format(when=label)
        self._reminder.set_child(self._labelled("alarm-symbolic", label))
        self._footer.set_visible(bool(due) or note.kind == "reminder")
        for button in (self._snooze, self._finish):
            button.set_visible(waiting or bool(note.reminder_snooze))

    @staticmethod
    def _labelled(icon: str, label: str) -> Gtk.Box:
        box = Gtk.Box(spacing=6)
        box.append(Gtk.Image(icon_name=icon, pixel_size=14))
        box.append(Gtk.Label(label=label))
        return box

    def _on_note_updated(self, _notebook: Notebook, note_id: str, changed: set[str]) -> None:
        if note_id != self.note.id:
            return
        collapsed = self.note.is_collapsed
        self.note = self.notebook.get(note_id)
        if self.note.is_collapsed and not collapsed:
            self.set_focus(None)  # Senão o foco passaria ao título e o deixaria selecionado.
        self.show_note()
        if collapsed != self.note.is_collapsed:
            self.set_default_size(
                self.note.width, HEADER_ONLY if self.note.is_collapsed else self.note.height
            )

    @property
    def _active(self) -> bool:
        return self._hovered or self._open_popovers > 0 or self.is_active()

    def _count_popover(self, amount: int) -> None:
        self._open_popovers = max(0, self._open_popovers + amount)
        self._sync_active()

    def _sync_active(self, hovered: bool | None = None) -> None:
        if hovered is not None:
            self._hovered = hovered
        (self.add_css_class if self._active else self.remove_css_class)("active")
        self._reveal_controls()
        self._title.set_placeholder_text(_("Sem título") if self._active else "")

    def _reveal_controls(self) -> None:
        # Durante o envio, os controles cedem o lugar ao aviso que não caberia junto deles.
        busy = self._sender.state(self.note.id) != "idle"
        crowded = busy and self.get_default_size()[0] < NARROW
        self._controls.set_transition_duration(130 if self.app.config["animations"] else 0)
        self._controls.set_reveal_child(self._active and not crowded)

    def _on_resized(self, *_args: object) -> None:
        # Editar uma nota da área de trabalho em janela não muda o tamanho dela lá.
        if self.note.is_collapsed or self.note.display_mode == "desktop" or not self.get_mapped():
            return
        width, height = self.get_default_size()
        if (width, height) != (self.note.width, self.note.height):
            self.notebook.edit(self.note.id, width=width, height=height)

    def _on_unrealize(self, _window: Gtk.Window) -> None:
        for handler in (self._update_handler, self._broken_handler, self._failed_handler):
            self.notebook.disconnect(handler)
        self._sender.close()
        if isinstance(self.editor, CountdownEditor):
            self.editor.close()

    def _on_link_broken(self, _notebook: Notebook, note_id: str) -> None:
        if note_id == self.note.id:
            self.toast(_("O arquivo mudou em outro programa. A nota foi desvinculada para "
                         "não substituir o que está lá."))

    def _on_save_failed(self, _notebook: Notebook, note_id: str) -> None:
        if note_id == self.note.id:
            self.toast(_("Não foi possível salvar. O texto continua aqui; tentando de novo."))

    # Edição

    def _update(self, **changes: Any) -> None:
        self.notebook.update(self.note.id, **changes)

    def _set_data(self, **values: Any) -> None:
        self.notebook.set_data(self.note.id, **values)

    def focus_content(self) -> None:
        if not self.note.is_collapsed:
            self.editor.focus()

    def toast(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=4))

    def open_link(self, url: str) -> None:
        if url.split(":", 1)[0].lower() in SAFE_SCHEMES:
            Gtk.UriLauncher.new(url).launch(self, None, None)

    def _toggle_preview(self) -> None:
        self.notebook.flush()
        self._set_data(preview=not self.note.data.get("preview"))
        self.focus_content()

    def _toggle_collapsed(self) -> None:
        self._update(is_collapsed=not self.note.is_collapsed)

    def _copy_content(self) -> None:
        self.get_clipboard().set(plain_text(self.notebook.get(self.note.id)))
        self.toast(_("Conteúdo copiado"))

    def _edit_reminder(self) -> None:
        dialogs.ReminderDialog(self, self.notebook, self.note.id).present()

    def _on_key(self, _controller, value: int, _code: int, state: Gdk.ModifierType) -> bool:
        control = state & Gdk.ModifierType.CONTROL_MASK
        shift = state & Gdk.ModifierType.SHIFT_MASK
        key = Gdk.keyval_to_lower(value)
        if value == Gdk.KEY_Escape:
            # Primeiro sai da edição; o texto já está salvo.
            self.set_focus(None)
            return True
        if not control:
            return False
        if key == Gdk.KEY_z:
            (self.notebook.redo if shift else self.notebook.undo)(self.note.id)
        elif key == Gdk.KEY_y:
            self.notebook.redo(self.note.id)
        elif key == Gdk.KEY_d:
            self._duplicate()
        elif key == Gdk.KEY_w:
            self.close()
        elif key == Gdk.KEY_v and isinstance(self.editor, ImageEditor):
            return self.editor.paste()
        else:
            return False
        return True

    # Ações do menu

    def _add_actions(self) -> None:
        actions = {
            "duplicate": self._duplicate,
            "copy": self._copy_content,
            "tags": lambda: dialogs.edit_tags(self, self.notebook, [self.note.id]),
            "reminder": self._edit_reminder,
            "history": lambda: dialogs.HistoryDialog(self, self.notebook, self.note.id).present(),
            "export": lambda: dialogs.export_notes(
                self, [self.notebook.get(self.note.id)], self.toast),
            "template": lambda: dialogs.save_template(
                self, self.notebook, self.note.id, self.toast),
            "entrelinhas": self._continue_in_entrelinhas,
            "unlink": lambda: self._update(linked_path=""),
            "archive": lambda: self.notebook.archive([self.note.id]),
            "trash": lambda: self.notebook.trash([self.note.id]),
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, callback=callback: callback())
            self.add_action(action)
        self._toggles = {"pinned": "is_pinned", "locked": "is_locked", "favorite": "is_favorite"}
        for name, field in self._toggles.items():
            action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant("b", False))
            action.connect("activate", lambda _a, _p, field=field: self._update(
                **{field: not getattr(self.note, field)}))
            self.add_action(action)
        self._options = {"hide-done": ("hide_done", False), "progress": ("show_progress", True)}
        for name, (key, default) in self._options.items():
            action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant("b", default))
            action.connect("activate", lambda _a, _p, key=key, default=default: self._set_data(
                **{key: not self.note.data.get(key, default)}))
            self.add_action(action)
        mode = Gio.SimpleAction.new_stateful(
            "mode", GLib.VariantType("s"), GLib.Variant("s", self.note.display_mode)
        )
        mode.connect("activate", lambda _a, value: self._set_mode(value.get_string()))
        self.add_action(mode)

    def _refresh_menu(self) -> None:
        note = self.note
        for name, field in self._toggles.items():
            self.lookup_action(name).set_state(GLib.Variant("b", getattr(note, field)))
        for name, (key, default) in self._options.items():
            self.lookup_action(name).set_state(GLib.Variant("b", bool(note.data.get(key, default))))
        self.lookup_action("mode").set_state(GLib.Variant("s", note.display_mode))
        self._menu.set_menu_model(self._menu_model())

    def _menu_model(self) -> Gio.Menu:
        note, menu = self.note, Gio.Menu()

        def section(*items: tuple[str, str]) -> None:
            part = Gio.Menu()
            for label, action in items:
                part.append(label, f"win.{action}")
            menu.append_section(None, part)

        modes = Gio.Menu()
        for value, label in MODE_LABELS.items():
            modes.append(label, f"win.mode::{value}")
        display = Gio.Menu()
        display.append_submenu(_("Exibir"), modes)
        menu.append_section(None, display)
        section((_("Fixar no início da lista"), "pinned"), (_("Bloquear posição"), "locked"),
                (_("Favorita"), "favorite"))
        if note.kind == "checklist":
            section((_("Ocultar concluídos"), "hide-done"), (_("Mostrar progresso"), "progress"))
        section((_("Lembrete…"), "reminder"), (_("Etiquetas…"), "tags"),
                (_("Histórico…"), "history"))
        document = [(_("Copiar conteúdo"), "copy"), (_("Duplicar"), "duplicate"),
                    (_("Exportar…"), "export"), (_("Salvar como modelo…"), "template")]
        if entrelinhas.detect():
            document.append((_("Continuar no Entrelinhas"), "entrelinhas"))
        if note.linked_path:
            document.append((_("Desvincular do arquivo"), "unlink"))
        section(*document)
        section((_("Arquivar"), "archive"), (_("Mover para a lixeira"), "trash"))
        return menu

    def _set_mode(self, mode: str) -> None:
        self.is_fallback = mode == "desktop" and not self.app.shell_active
        self._update(display_mode=mode, is_open=True)
        if mode == "above" and not self.app.shell_active:
            dialogs.explain_above(self, lambda: self.app.open_preferences("desktop"))
        elif mode == "desktop" and self.app.shell_active:
            self.close()

    def _duplicate(self) -> None:
        self.notebook.flush()
        self.app.present_note(self.notebook.duplicate(self.note.id).id)

    def _continue_in_entrelinhas(self) -> None:
        self.notebook.flush()
        try:
            path = entrelinhas.continue_writing(self.notebook, self.notebook.get(self.note.id))
        except (OSError, ValueError):
            self.toast(_("Não foi possível preparar o documento."))
            return
        if not entrelinhas.open_file(path):
            self.toast(_("Não foi possível abrir o Entrelinhas."))
