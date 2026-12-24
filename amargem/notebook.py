"""Regras das anotações. Único ponto de escrita usado pela interface e pelo D-Bus."""

import logging
import random
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from gi.repository import GLib, GObject

from . import images, reminders
from .config import Config
from .content import display_title, matches
from .linked import LinkedFiles, read_text
from .models import (
    BUILTIN_TEMPLATES,
    DEFAULT_SIZES,
    REVISION_FIELDS,
    Note,
    clean_changes,
    clean_received,
    default_data,
    new_id,
    now,
)
from .palette import COLORS
from .storage import Storage

log = logging.getLogger(__name__)
SAVE_DELAY = 400
TEMPLATE_FIELDS = (*REVISION_FIELDS, "kind", "width", "height", "tags")

SECTIONS: dict[str, Callable[[Note], bool]] = {
    "all": lambda note: not note.is_archived,
    "desktop": lambda note: note.is_open and not note.is_archived,
    "favorites": lambda note: note.is_favorite and not note.is_archived,
    "reminders": lambda note: bool(note.reminder_at or note.reminder_snooze)
    and not note.is_archived,
    "archived": lambda note: note.is_archived,
}


class Notebook(GObject.Object):
    __gsignals__ = {
        "note-added": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "note-updated": (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
        "note-removed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "reset": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "reminder-fired": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
        "link-broken": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "save-failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, storage: Storage, config: Config):
        super().__init__()
        self.storage = storage
        self.config = config
        self._pending: dict[str, dict[str, Any]] = {}
        self._save_source = 0
        self.linked = LinkedFiles(self._linked_file_changed)
        self.timer = reminders.WallClockTimer(self.check_reminders)
        for note in storage.all():
            if note.linked_path and not note.is_deleted:
                self._refresh_linked(note)
                self.linked.watch(note.id, note.linked_path)

    # Leitura

    def get(self, note_id: str) -> Note:
        """Nota atual, já com as edições que ainda aguardam gravação."""
        return self._with_pending(self.storage.get(note_id))

    def find(self, note_id: str) -> Note | None:
        note = self.storage.find(note_id)
        return self._with_pending(note) if note else None

    def _with_pending(self, note: Note) -> Note:
        for name, value in self._pending.get(note.id, {}).items():
            setattr(note, name, value)
        return note

    def visible(self) -> list[Note]:
        return [self._with_pending(note) for note in self.storage.visible()]

    def query(
        self, section: str = "all", text: str = "", *, tag: str = "", kind: str = "",
        color: str = "", sort: str = "updated",
    ) -> list[Note]:
        notes = [self._with_pending(note) for note in self.storage.all()]
        if section == "trash":
            notes = [note for note in notes if note.is_deleted]
        else:
            accepts = SECTIONS[section]
            notes = [note for note in notes if not note.is_deleted and accepts(note)]
        notes = [
            note
            for note in notes
            if (not tag or tag in note.tags)
            and (not kind or note.kind == kind)
            and (not color or note.color == color)
            and (not text or matches(note, text))
        ]
        order = [color for color, _name in COLORS]
        keys: dict[str, Callable[[Note], Any]] = {
            "updated": lambda note: -note.updated_at,
            "created": lambda note: -note.created_at,
            "title": lambda note: display_title(note).casefold(),
            "color": lambda note: (
                order.index(note.color) if note.color in order else len(order), note.color,
            ),
        }
        if section == "reminders":
            notes.sort(key=lambda note: note.reminder_due or "9")
        else:
            notes.sort(key=keys[sort])
        notes.sort(key=lambda note: not note.is_pinned)
        return notes

    # Criação

    def create(self, kind: str | None = None, **values: Any) -> Note:
        config = self.config
        kind = kind or config["default_kind"]
        width, height = DEFAULT_SIZES[kind]
        base = {
            "kind": kind,
            "data": default_data(kind),
            "color": values["color"] if "color" in values else self._new_color(),
            "style": config["default_style"],
            "opacity": config["default_opacity"],
            "font_family": "mono" if kind == "code" else config["default_font"],
            "font_size": 13 if kind == "code" else config["default_font_size"],
            "display_mode": config["default_mode"],
            "monitor_connector": config["default_monitor"],
            "width": width,
            "height": height,
        }
        base.update(clean_changes(values))
        base["data"] = {**default_data(kind), **base["data"]}
        note = self.storage.insert(Note(**base))
        self.emit("note-added", note.id)
        self.reschedule()
        return note

    def _new_color(self) -> str:
        """A primeira nota tem a cor inicial, amarela de fábrica; as outras variam.

        Vale como primeira a nota criada quando não há outra fora da lixeira. As arquivadas contam
        como existentes.
        """
        notes = self.storage.all()
        if not self.config["vary_colors"] or all(note.is_deleted for note in notes):
            return self.config["default_color"]
        previous = max(notes, key=lambda note: note.created_at).color
        return random.choice([code for code, _name in COLORS if code != previous])

    def create_from_text(self, text: str, title: str = "", **values: Any) -> Note:
        """Cria a nota mais adequada a um texto recebido de fora."""
        from .content import normalize_url

        text = text.strip("\n")
        if text.strip().lower().startswith(("http://", "https://")) and len(text.split()) == 1:
            from .models import new_link

            link = new_link(title, normalize_url(text))
            return self.create("links", data={"links": [link]}, title=title, **values)
        return self.create(values.pop("kind", "text"), body=text, title=title, **values)

    def receive(self, text: str, title: str = "", source: str = "", kind: str = "text") -> Note:
        """Cria uma nota com o texto de outro programa, inteiro ou recusado."""
        text = clean_received(text)
        values: dict[str, Any] = {"tags": [source] if source.strip() else []}
        if kind == "markdown":
            values |= {"kind": kind, "data": {"preview": True}}
        return self.create_from_text(text, title.strip()[:200], **values)

    def create_image(self, content: bytes, **values: Any) -> Note:
        data = images.store(content)
        width = min(420, max(200, int(data["width"])))
        height = min(520, round(width * int(data["height"]) / int(data["width"])))
        return self.create("image", data=data, width=width, height=height, **values)

    def duplicate(self, note_id: str) -> Note:
        values = self.get(note_id).to_dict()
        for name in ("id", "created_at", "updated_at", "deleted_at", "linked_path"):
            values.pop(name)
        if values["x"] >= 0:
            values["x"] += 28
            values["y"] += 28
        values.update(is_open=True, is_archived=False, is_deleted=False, is_pinned=False)
        return self.create(**values)

    # Edição

    def edit(self, note_id: str, **changes: Any) -> None:
        """Agenda a gravação de uma edição contínua, como digitação."""
        cleaned = clean_changes(changes)
        self._pending.setdefault(note_id, {}).update(cleaned)
        if self._save_source:
            GLib.source_remove(self._save_source)
        self._save_source = GLib.timeout_add(SAVE_DELAY, self._save_timeout)

    def _save_timeout(self) -> bool:
        self._save_source = 0
        self.flush()
        return GLib.SOURCE_REMOVE

    def flush(self) -> bool:
        """Grava agora tudo o que está pendente. Falhas mantêm o texto na memória."""
        if self._save_source:
            GLib.source_remove(self._save_source)
            self._save_source = 0
        for note_id in list(self._pending):
            changes = self._pending.pop(note_id)
            if self.storage.find(note_id) is None:
                continue
            try:
                self._apply(note_id, changes)
            except Exception as error:  # Disco cheio, banco bloqueado etc.: nada pode se perder.
                self._keep_unsaved(note_id, changes, error)
        return not self._pending

    def save(self, note_id: str, **changes: Any) -> bool:
        """Grava agora um texto vindo de fora; se falhar, ele fica pendente e será tentado de novo."""
        self.get(note_id)  # Recusa notas inexistentes antes de guardar algo por elas.
        self.edit(note_id, **changes)
        self.flush()
        return note_id not in self._pending

    def _keep_unsaved(self, note_id: str, changes: dict[str, Any], error: Exception) -> None:
        log.error("Falha ao salvar uma nota: %s", type(error).__name__)
        self._pending[note_id] = {**changes, **self._pending.get(note_id, {})}
        if not self._save_source:
            self._save_source = GLib.timeout_add_seconds(5, self._save_timeout)
        self.emit("save-failed", note_id)

    def update(self, note_id: str, **changes: Any) -> Note:
        """Grava imediatamente, junto com o que estava pendente na mesma nota."""
        pending = self._pending.pop(note_id, {})
        try:
            return self._apply(note_id, {**pending, **changes})
        except Exception:
            if pending:
                self._pending[note_id] = pending
            raise

    def _apply(self, note_id: str, changes: dict[str, Any]) -> Note:
        before = self.storage.get(note_id)
        note = self.storage.update(note_id, changes)
        self._announce(before, note)
        return note

    def _announce(self, before: Note, note: Note) -> None:
        first, second = before.to_dict(), note.to_dict()
        changed = {name for name in second if first[name] != second[name]}
        if not changed:
            return
        # Um vínculo recém-trocado aponta para um arquivo que já nasce com o texto atual.
        same_file = note.linked_path and note.linked_path == before.linked_path
        if same_file and "body" in changed:
            if not self.linked.write(note.id, note.linked_path, before.body, note.body):
                note = self.storage.update(note.id, {"linked_path": ""})
                changed.add("linked_path")
                self.emit("link-broken", note.id)
        if "linked_path" in changed or "is_deleted" in changed:
            self.linked.forget(note.id)
            if note.linked_path and not note.is_deleted:
                self.linked.watch(note.id, note.linked_path)
        self.emit("note-updated", note.id, changed)
        if any(name.startswith("reminder") or name in ("is_deleted", "is_archived")
               for name in changed):
            self.reschedule()

    def set_data(self, note_id: str, **values: Any) -> Note:
        return self.update(note_id, data={**self.get(note_id).data, **values})

    def undo(self, note_id: str) -> Note | None:
        return self._step(note_id, self.storage.undo)

    def redo(self, note_id: str) -> Note | None:
        return self._step(note_id, self.storage.redo)

    def _step(self, note_id: str, action: Callable[[str], Note | None]) -> Note | None:
        self.flush()
        before = self.storage.get(note_id)
        note = action(note_id)
        if note:
            self._announce(before, note)
        return note

    def restore_revision(self, note_id: str, seq: int) -> Note | None:
        self.flush()
        snapshot = self.storage.revision(note_id, seq)
        return self.update(note_id, **snapshot) if snapshot else None

    def toggle_item(self, note_id: str, item_id: str) -> Note:
        items = self.get(note_id).data.get("items", [])
        return self.set_data(
            note_id,
            items=[
                {**item, "done": not item["done"]} if item["id"] == item_id else item
                for item in items
            ],
        )

    # Estados

    def close_note(self, note_id: str) -> None:
        """Retira da tela sem excluir: a nota continua na central."""
        self.update(note_id, is_open=False)

    def trash(self, note_ids: Iterable[str]) -> None:
        for note_id in note_ids:
            self.update(note_id, is_deleted=True, deleted_at=now())

    def restore(self, note_ids: Iterable[str]) -> None:
        for note_id in note_ids:
            self.update(note_id, is_deleted=False, deleted_at=None, is_archived=False)

    def archive(self, note_ids: Iterable[str], archived: bool = True) -> None:
        for note_id in note_ids:
            self.update(note_id, is_archived=archived)

    def purge(self, note_ids: Iterable[str]) -> None:
        ids = [note_id for note_id in note_ids if self.get(note_id).is_deleted]
        for note_id in ids:
            self._pending.pop(note_id, None)
            self.linked.forget(note_id)
        self.storage.purge(ids)
        images.remove_unused(self.used_images())
        for note_id in ids:
            self.emit("note-removed", note_id)

    def empty_trash(self) -> int:
        ids = [note.id for note in self.storage.all() if note.is_deleted]
        self.purge(ids)
        return len(ids)

    def used_images(self) -> set[str]:
        """Imagens em uso por notas, pelo histórico delas e por modelos salvos."""
        contents = [template.get("data", {}) for template in self.storage.templates()]
        for note in self.storage.all():
            contents.append(note.data)
            contents.extend(item[2]["data"] for item in self.storage.revisions(note.id))
        return {str(data["image"]) for data in contents if data.get("image")}

    def rearrange(self) -> None:
        """Descarta as posições para que todas as notas voltem a um lugar visível."""
        for note in self.visible():
            self.update(note.id, x=-1, y=-1, monitor_connector="")

    def reload(self) -> None:
        """Usado depois de restaurar um backup."""
        self._pending.clear()
        self.linked.clear()
        for note in self.storage.all():
            if note.linked_path and not note.is_deleted:
                self.linked.watch(note.id, note.linked_path)
        self.emit("reset")
        self.reschedule()

    # Modelos

    def templates(self) -> list[dict[str, Any]]:
        return [*BUILTIN_TEMPLATES, *({**item, "custom": True} for item in self.storage.templates())]

    def create_from_template(self, template_id: str) -> Note:
        template = next(item for item in self.templates() if item["id"] == template_id)
        values = {name: template[name] for name in TEMPLATE_FIELDS if name in template}
        if "items" in values.get("data", {}):
            items = [{**item, "id": new_id()[:12]} for item in values["data"]["items"]]
            values["data"] = {**values["data"], "items": items}
        return self.create(**values)

    def save_as_template(self, note_id: str, name: str) -> str:
        note = self.get(note_id).to_dict()
        payload = {field: note[field] for field in TEMPLATE_FIELDS}
        if "items" in payload["data"]:
            items = [{**item, "done": False} for item in payload["data"]["items"]]
            payload["data"] = {**payload["data"], "items": items}
        return self.storage.save_template(name, payload)

    # Arquivos vinculados

    def create_linked(self, path: Path) -> Note:
        path = path.expanduser().resolve()
        body = read_text(path)
        kind = "markdown" if path.suffix.lower() in (".md", ".markdown") else "text"
        note = self.create(kind, title=path.stem, body=body, linked_path=str(path))
        self.linked.watch(note.id, str(path))
        return note

    def _linked_file_changed(self, note_id: str) -> None:
        note = self.find(note_id)
        if note is not None and note_id not in self._pending:
            self._refresh_linked(note)

    def _refresh_linked(self, note: Note) -> None:
        try:
            body = read_text(Path(note.linked_path))
        except (OSError, ValueError):
            return  # O arquivo sumiu ou não é texto; a nota guarda a última versão lida.
        if body != note.body:
            self.storage.update(note.id, {"body": body})
            self.emit("note-updated", note.id, {"body", "updated_at"})

    # Lembretes

    def set_reminder(self, note_id: str, at: datetime | None, repeat: str = "none") -> Note:
        return self.update(note_id, **(reminders.schedule(at, repeat) if at else reminders.clear()))

    def snooze(self, note_id: str, minutes: int = reminders.SNOOZE_MINUTES) -> Note:
        return self.update(note_id, **reminders.snooze(minutes))

    def finish_reminder(self, note_id: str) -> Note:
        """Conclui: os únicos saem da nota e os repetidos seguem para a próxima data."""
        if self.get(note_id).reminder_repeat == "none":
            return self.update(note_id, **reminders.clear())
        return self.update(note_id, reminder_snooze="")

    def _scheduled(self) -> list[Note]:
        return [
            note
            for note in self.storage.all()
            if note.reminder_due and not note.is_deleted and not note.is_archived
        ]

    def check_reminders(self) -> None:
        moment = datetime.now()
        for note in self._scheduled():
            if reminders.is_due(note, moment):
                due = note.reminder_due
                self.update(note.id, **reminders.after_firing(note, moment))
                self.emit("reminder-fired", note.id, due)
        self.reschedule()

    def reschedule(self) -> None:
        dues = [reminders.parse(note.reminder_due) for note in self._scheduled()]
        self.timer.set(min(dues, default=None))

    def close(self) -> bool:
        saved = self.flush()
        self.timer.close()
        self.linked.clear()
        self.storage.close()
        return saved
