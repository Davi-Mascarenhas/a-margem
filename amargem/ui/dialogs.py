"""Diálogos usados pelas janelas de nota e pela central."""

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from .. import exchange, reminders
from ..content import display_title, format_datetime, plain_text
from ..i18n import _, ngettext
from ..models import REPEAT_LABELS, REPEATS, Note, clean_tags
from ..notebook import Notebook
from ..palette import COLOR_NAMES
from .modal import AuxiliaryWindow
from .pickers import DateTimePicker

Report = Callable[[str], None]


def file_filter(name: str, *suffixes: str) -> Gtk.FileFilter:
    result = Gtk.FileFilter(name=name)
    for suffix in suffixes:
        result.add_suffix(suffix)
    return result


def _filters(*items: Gtk.FileFilter) -> Gio.ListStore:
    store = Gio.ListStore.new(Gtk.FileFilter)
    for item in items:
        store.append(item)
    return store


def save_file(parent: Gtk.Widget, title: str, name: str, filters: list[Gtk.FileFilter],
              chosen: Callable[[Path], None]) -> None:
    dialog = Gtk.FileDialog(title=title, initial_name=name, filters=_filters(*filters))

    def finished(_dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            path = dialog.save_finish(result).get_path()
        except GLib.Error:
            return  # Cancelado pelo usuário.
        if path:
            chosen(Path(path))

    dialog.save(parent.get_root(), None, finished)


def open_files(parent: Gtk.Widget, title: str, filters: list[Gtk.FileFilter],
               chosen: Callable[[list[Path]], None], *, multiple: bool = False) -> None:
    dialog = Gtk.FileDialog(title=title, filters=_filters(*filters))

    def finished(_dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            files = (dialog.open_multiple_finish(result) if multiple
                     else [dialog.open_finish(result)])
        except GLib.Error:
            return
        paths = [Path(file.get_path()) for file in files if file.get_path()]
        if paths:
            chosen(paths)

    (dialog.open_multiple if multiple else dialog.open)(parent.get_root(), None, finished)


def export_notes(parent: Gtk.Widget, notes: list[Note], report: Report) -> None:
    name = exchange.safe_name(display_title(notes[0])) if len(notes) == 1 else _("Notas")

    def write(path: Path) -> None:
        if path.suffix.lower().lstrip(".") not in exchange.EXPORT_FORMATS:
            path = path.with_name(path.name + ".md")
        try:
            exchange.export_file(notes, path)
        except (OSError, ValueError):
            report(_("Não foi possível exportar para esta pasta."))
        else:
            report(_("Exportado para {name}").format(name=path.name))

    save_file(parent, _("Exportar"), f"{name}.md", [
        file_filter(_("Markdown, texto ou JSON"), "md", "txt", "json"),
        file_filter(_("Markdown (.md)"), "md"),
        file_filter(_("Texto (.txt)"), "txt"),
        file_filter(_("JSON (.json)"), "json"),
    ], write)


def _entry_dialog(parent: Gtk.Widget, heading: str, body: str, value: str, action: str,
                  confirmed: Callable[[str], None]) -> None:
    dialog = Adw.AlertDialog(heading=heading, body=body)
    entry = Gtk.Entry(text=value, activates_default=True)
    dialog.set_extra_child(entry)
    dialog.add_response("cancel", _("Cancelar"))
    dialog.add_response("save", action)
    dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("save")
    dialog.connect(
        "response", lambda _d, answer: answer == "save" and confirmed(entry.get_text().strip())
    )
    dialog.present(parent.get_root())
    entry.grab_focus()


def edit_tags(parent: Gtk.Widget, notebook: Notebook, note_ids: list[str]) -> None:
    single = len(note_ids) == 1
    current = notebook.get(note_ids[0]).tags if single else []

    def confirmed(text: str) -> None:
        tags = clean_tags(text.split(","))
        for note_id in note_ids:
            kept = [] if single else notebook.get(note_id).tags
            notebook.update(note_id, tags=[*kept, *tags])

    known = ", ".join(name for name, _count in notebook.storage.tags())
    body = _("Separe por vírgulas.")
    if not single:
        body = _("Serão acrescentadas às notas selecionadas. Separe por vírgulas.")
    if known:
        body += "\n" + _("Em uso: {tags}").format(tags=known)
    _entry_dialog(parent, _("Etiquetas"), body, ", ".join(current), _("Aplicar"), confirmed)


def rename_tag(parent: Gtk.Widget, notebook: Notebook, tag: str) -> None:
    def confirmed(text: str) -> None:
        names = clean_tags([text])
        if names and names[0] != tag:
            notebook.flush()
            notebook.storage.rename_tag(tag, names[0])
            notebook.reload()

    _entry_dialog(parent, _("Renomear etiqueta"), "", tag, _("Renomear"), confirmed)


def save_template(parent: Gtk.Widget, notebook: Notebook, note_id: str, report: Report) -> None:
    def confirmed(name: str) -> None:
        if name:
            notebook.save_as_template(note_id, name)
            report(_("Modelo “{name}” guardado").format(name=name))

    _entry_dialog(
        parent, _("Salvar como modelo"), _("Novas notas podem começar com este conteúdo."),
        display_title(notebook.get(note_id)), _("Salvar"), confirmed,
    )


class ReminderDialog(AuxiliaryWindow):
    def __init__(self, parent: Gtk.Widget, notebook: Notebook, note_id: str):
        super().__init__(parent, title=_("Lembrete"), default_width=420, default_height=500,
                         width_request=360, height_request=300)
        self._notebook, self._note_id = notebook, note_id
        note = notebook.get(note_id)
        self._picker = DateTimePicker()
        if note.reminder_at:
            self._picker.value = max(reminders.parse(note.reminder_at), datetime(1970, 1, 1))
        self._repeat = Adw.ComboRow(
            title=_("Repetir"), model=Gtk.StringList.new([REPEAT_LABELS[key] for key in REPEATS])
        )
        self._repeat.set_selected(REPEATS.index(note.reminder_repeat))
        self._warning = Gtk.Label(label=_("Escolha um horário no futuro."), visible=False,
                                  css_classes=["error", "caption"])
        presets = Adw.WrapBox(child_spacing=6, line_spacing=6, align=0.5)
        now = datetime.now()
        tomorrow = (now + timedelta(days=1)).replace(hour=9, minute=0)
        for label, moment in (
            (_("Em 1 hora"), now + timedelta(hours=1)),
            (_("Amanhã, 9h"), tomorrow),
            (_("Em 1 semana"), tomorrow + timedelta(days=6)),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", self._use_preset, moment)
            presets.append(button)
        group = Adw.PreferencesGroup()
        group.add(self._repeat)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=18,
                          margin_end=18, margin_top=6, margin_bottom=18)
        for widget in (presets, self._picker, group, self._warning):
            content.append(widget)

        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = Gtk.Button(label=_("Cancelar"))
        cancel.connect("clicked", lambda _button: self.close())
        confirm = Gtk.Button(label=_("Definir"), css_classes=["suggested-action"])
        confirm.connect("clicked", self._confirm)
        header.pack_start(cancel)
        header.pack_end(confirm)
        if note.reminder_at or note.reminder_snooze:
            remove = Gtk.Button(label=_("Remover lembrete"), css_classes=["flat", "error"])
            remove.connect("clicked", self._remove)
            content.append(remove)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            child=Adw.Clamp(child=content, maximum_size=420),
            hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
        view.add_top_bar(header)
        self.set_content(view)
        self.set_default_widget(confirm)

    def _use_preset(self, _button: Gtk.Button, moment: datetime) -> None:
        self._picker.value = moment

    def _confirm(self, _button: Gtk.Button) -> None:
        moment = self._picker.value
        repeat = REPEATS[self._repeat.get_selected()]
        if moment <= datetime.now():
            if repeat == "none":
                self._warning.set_visible(True)
                return
            moment = reminders.next_occurrence(moment, repeat, moment.day, datetime.now())
        self._notebook.set_reminder(self._note_id, moment, repeat)
        self.close()

    def _remove(self, _button: Gtk.Button) -> None:
        self._notebook.set_reminder(self._note_id, None)
        self.close()


class HistoryDialog(AuxiliaryWindow):
    """Versões anteriores de uma nota, da mais recente para a mais antiga."""

    def __init__(self, parent: Gtk.Widget, notebook: Notebook, note_id: str):
        super().__init__(parent, title=_("Histórico"), default_width=460, default_height=500,
                         width_request=360, height_request=300)
        notebook.flush()
        self._notebook, self._note_id = notebook, note_id
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            description=_("Restaurar cria uma nova alteração; nada do histórico se perde.")
        )
        note = notebook.get(note_id)
        current = note.snapshot()
        for seq, created, snapshot in notebook.storage.revisions(note_id):
            version = Note(**{**note.to_dict(), **snapshot})
            preview = " ".join(plain_text(version).split())[:90] or _("Sem texto")
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(preview), title_lines=2,
                subtitle="{} · {}".format(
                    format_datetime(datetime.fromtimestamp(created)),
                    COLOR_NAMES.get(version.color, version.color),
                ),
            )
            if snapshot == current:
                row.add_suffix(Gtk.Label(label=_("Atual"), css_classes=["dim-label"]))
            else:
                button = Gtk.Button(label=_("Restaurar"), valign=Gtk.Align.CENTER)
                button.connect("clicked", self._restore, seq)
                row.add_suffix(button)
            group.add(row)
        page.add(group)
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        self.set_content(view)

    def _restore(self, _button: Gtk.Button, seq: int) -> None:
        self._notebook.restore_revision(self._note_id, seq)
        self.close()


def confirm_purge(parent: Gtk.Widget, notebook: Notebook, note_ids: list[str]) -> None:
    count = len(note_ids)
    dialog = Adw.AlertDialog(
        heading=ngettext(
            "Excluir {count} nota para sempre?", "Excluir {count} notas para sempre?", count
        ).format(count=count),
        body=_("O conteúdo, o histórico e as imagens anexadas não poderão ser recuperados."),
    )
    dialog.add_response("cancel", _("Cancelar"))
    dialog.add_response("delete", _("Excluir"))
    dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_default_response("cancel")
    dialog.connect(
        "response", lambda _d, answer: answer == "delete" and notebook.purge(note_ids)
    )
    dialog.present(parent.get_root())


def explain_above(parent: Gtk.Widget, enable: Callable[[], None]) -> None:
    """O Wayland não deixa um aplicativo se manter acima dos outros por conta própria."""
    dialog = Adw.AlertDialog(
        heading=_("Falta a extensão do GNOME"),
        body=_(
            "No Wayland, só o GNOME Shell pode manter uma janela acima das outras. A nota "
            "funcionará como janela comum até a extensão do À Margem ser ativada."
        ),
    )
    dialog.add_response("later", _("Agora não"))
    dialog.add_response("enable", _("Ver a extensão"))
    dialog.set_response_appearance("enable", Adw.ResponseAppearance.SUGGESTED)
    dialog.connect("response", lambda _d, answer: answer == "enable" and enable())
    dialog.present(parent.get_root())
