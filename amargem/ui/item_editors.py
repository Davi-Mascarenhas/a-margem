"""Editores de listas de tarefas e de links."""

from collections.abc import Callable
from typing import Any

from gi.repository import Gdk, GObject, Gtk, Pango

from ..content import normalize_url
from ..i18n import _
from ..models import Note, new_item, new_link, progress
from .text_editor import NoteTextView


class DraggedItem(GObject.Object):
    """Tipo próprio: como texto, o item cairia dentro do campo sob o ponteiro."""

    def __init__(self, item_id: str):
        super().__init__()
        self.item_id = item_id


class ItemText(NoteTextView):
    """Campo que cresce com o texto; o GtkTextView só mede a primeira linha antes de aparecer."""

    __gtype_name__ = "AMargemItemText"
    MARGIN = 3

    def __init__(self) -> None:
        super().__init__()
        self.set_vexpand(False)
        self.set_top_margin(self.MARGIN)
        self.set_bottom_margin(self.MARGIN)

    def do_get_request_mode(self) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation: Gtk.Orientation, for_size: int) -> tuple[int, int, int, int]:
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 40, 40, -1, -1
        buffer = self.get_buffer()
        layout = self.create_pango_layout(buffer.get_text(*buffer.get_bounds(), True))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        if for_size > 0:
            layout.set_width(for_size * Pango.SCALE)
        height = layout.get_pixel_size()[1] + 2 * self.MARGIN
        return height, height, -1, -1


class ItemRow(Gtk.Box):
    """Um item editável; Enter cria, Backspace vazio remove e Alt+setas move."""

    def __init__(self, editor: "ChecklistEditor", item: dict[str, Any]):
        super().__init__(spacing=8)
        self.item_id = item["id"]
        self._editor = editor
        self.check = Gtk.CheckButton(
            valign=Gtk.Align.START, css_classes=["item"], tooltip_text=_("Concluir")
        )
        self._toggled = self.check.connect("toggled", lambda _b: editor.toggle(self.item_id))
        self.text = ItemText()
        self._changed = self.text.get_buffer().connect("changed", self._on_changed)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.text.add_controller(keys)
        handle = Gtk.Image(
            icon_name="list-drag-handle-symbolic", css_classes=["quiet", "secondary"],
            valign=Gtk.Align.START, height_request=24, tooltip_text=_("Arrastar para reordenar"),
        )
        remove = Gtk.Button(
            icon_name="window-close-symbolic", css_classes=["flat", "quiet"],
            valign=Gtk.Align.START, tooltip_text=_("Remover item"),
        )
        remove.connect("clicked", lambda _button: editor.remove_item(self.item_id))
        for widget in (self.check, self.text, handle, remove):
            self.append(widget)
        self._setup_drag(handle)
        self.update(item)

    def _setup_drag(self, handle: Gtk.Widget) -> None:
        source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        source.connect(
            "prepare", lambda *_args: Gdk.ContentProvider.new_for_value(
                DraggedItem(self.item_id)
            )
        )
        source.connect("drag-begin", lambda drag, _d: drag.set_icon(Gtk.WidgetPaintable.new(self), 0, 0))
        handle.add_controller(source)
        target = Gtk.DropTarget.new(DraggedItem, Gdk.DragAction.MOVE)
        target.connect("enter", lambda *_args: self.add_css_class("drop-target") or Gdk.DragAction.MOVE)
        target.connect("leave", lambda *_args: self.remove_css_class("drop-target"))
        target.connect("drop", self._on_drop)
        self.add_controller(target)

    def _on_drop(self, _target: Gtk.DropTarget, value: DraggedItem, _x: float, _y: float) -> bool:
        self.remove_css_class("drop-target")
        return self._editor.move_before(value.item_id, self.item_id)

    @property
    def content(self) -> str:
        buffer = self.text.get_buffer()
        return buffer.get_text(*buffer.get_bounds(), True)

    def _on_changed(self, _buffer: Gtk.TextBuffer) -> None:
        self._editor.edit(self.item_id, self.content.replace("\n", " "))

    def _on_key(self, _controller, value: int, _code: int, state: Gdk.ModifierType) -> bool:
        if value in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._editor.insert_after(self.item_id)
        elif value == Gdk.KEY_BackSpace and not self.content:
            self._editor.remove_item(self.item_id, focus_previous=True)
        elif state & Gdk.ModifierType.ALT_MASK and value in (Gdk.KEY_Up, Gdk.KEY_Down):
            self._editor.move(self.item_id, -1 if value == Gdk.KEY_Up else 1)
        else:
            return False
        return True

    def update(self, item: dict[str, Any]) -> None:
        with self.check.handler_block(self._toggled):
            self.check.set_active(item["done"])
        (self.text.add_css_class if item["done"] else self.text.remove_css_class)("item-done")
        if item["text"] != self.content.replace("\n", " "):
            buffer = self.text.get_buffer()
            with buffer.handler_block(self._changed):
                buffer.set_text(item["text"])


class ChecklistEditor(Gtk.Box):
    def __init__(self, save: Callable[..., None], edit: Callable[..., None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._save, self._edit = save, edit
        self._data: dict[str, Any] = {}
        self._rows: dict[str, ItemRow] = {}
        self._focus_next = ""
        self._progress = Gtk.ProgressBar()
        self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._entry = Gtk.Entry(placeholder_text=_("Adicionar item"), css_classes=["plain"])
        self._entry.connect("activate", self._append_item)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self._list)
        content.append(self._entry)
        self.append(self._progress)
        self.append(Gtk.ScrolledWindow(
            child=content, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER
        ))

    @property
    def _items(self) -> list[dict[str, Any]]:
        return self._data.get("items", [])

    def _store(self, items: list[dict[str, Any]], *, later: bool = False) -> None:
        self._data = {**self._data, "items": items}
        (self._edit if later else self._save)(data=self._data)

    def _append_item(self, entry: Gtk.Entry) -> None:
        if text := entry.get_text().strip():
            entry.set_text("")
            self._store([*self._items, new_item(text)])

    def edit(self, item_id: str, text: str) -> None:
        self._store(
            [{**item, "text": text} if item["id"] == item_id else item for item in self._items],
            later=True,
        )

    def toggle(self, item_id: str) -> None:
        self._store([
            {**item, "done": not item["done"]} if item["id"] == item_id else item
            for item in self._items
        ])

    def remove_item(self, item_id: str, focus_previous: bool = False) -> None:
        index = self._index(item_id)
        if focus_previous and index > 0:
            self._focus_next = self._items[index - 1]["id"]
        self._store([item for item in self._items if item["id"] != item_id])

    def insert_after(self, item_id: str) -> None:
        item, items = new_item(), list(self._items)
        items.insert(self._index(item_id) + 1, item)
        self._focus_next = item["id"]
        self._store(items)

    def move(self, item_id: str, offset: int) -> None:
        items, index = list(self._items), self._index(item_id)
        if 0 <= index + offset < len(items):
            items.insert(index + offset, items.pop(index))
            self._focus_next = item_id
            self._store(items)

    def move_before(self, item_id: str, target_id: str) -> bool:
        if item_id == target_id or self._index(item_id) < 0:
            return False
        items = list(self._items)
        destination = self._index(target_id)
        items.insert(destination, items.pop(self._index(item_id)))
        self._store(items)
        return True

    def _index(self, item_id: str) -> int:
        return next((i for i, item in enumerate(self._items) if item["id"] == item_id), -1)

    def update(self, note: Note) -> None:
        self._data = note.data
        shown = [i for i in self._items if not (i["done"] and note.data.get("hide_done"))]
        for item_id in self._rows.keys() - {item["id"] for item in shown}:
            self._list.remove(self._rows.pop(item_id))
        previous = None
        for item in shown:
            row = self._rows.get(item["id"])
            if row is None:
                row = self._rows[item["id"]] = ItemRow(self, item)
                self._list.append(row)
            else:
                row.update(item)
            self._list.reorder_child_after(row, previous)
            previous = row
        done, total = progress(note)
        self._progress.set_visible(bool(total) and note.data.get("show_progress", True))
        self._progress.set_fraction(done / total if total else 0)
        self._progress.set_tooltip_text(
            _("{done} de {total} concluídos").format(done=done, total=total)
        )
        if row := self._rows.get(self._focus_next):
            row.text.grab_focus()
            row.text.get_buffer().place_cursor(row.text.get_buffer().get_end_iter())
        self._focus_next = ""

    def focus(self) -> None:
        self._entry.grab_focus()


class LinksEditor(Gtk.Box):
    def __init__(self, save: Callable[..., None], open_link: Callable[[str], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._save, self._open = save, open_link
        self._links: list[dict[str, str]] = []
        self._data: dict[str, Any] = {}
        self._editing = ""
        self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._title = Gtk.Entry(placeholder_text=_("Título (opcional)"))
        self._url = Gtk.Entry(
            placeholder_text=_("Endereço"), input_purpose=Gtk.InputPurpose.URL
        )
        self._form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        actions = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        cancel = Gtk.Button(label=_("Cancelar"), css_classes=["note-chip"])
        cancel.connect("clicked", lambda _button: self._close_form())
        confirm = Gtk.Button(label=_("Guardar"), css_classes=["note-chip"])
        confirm.connect("clicked", self._confirm)
        actions.append(cancel)
        actions.append(confirm)
        for widget in (self._url, self._title, actions):
            self._form.append(widget)
        for entry in (self._url, self._title):
            entry.connect("activate", self._confirm)
        self._add = Gtk.Button(label=_("Adicionar link"), css_classes=["note-chip"],
                               halign=Gtk.Align.START)
        self._add.connect("clicked", lambda _button: self._show_form())
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for widget in (self._list, self._add, self._form):
            content.append(widget)
        self.append(Gtk.ScrolledWindow(
            child=content, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER
        ))

    def _show_form(self, link: dict[str, str] | None = None) -> None:
        self._editing = link["id"] if link else ""
        self._title.set_text(link["title"] if link else "")
        self._url.set_text(link["url"] if link else "")
        self._url.remove_css_class("error")
        self._form.set_visible(True)
        self._add.set_visible(False)
        self._url.grab_focus()

    def _close_form(self) -> None:
        self._form.set_visible(False)
        self._add.set_visible(True)

    def _confirm(self, _widget: Gtk.Widget) -> None:
        try:
            url = normalize_url(self._url.get_text())
        except ValueError as error:
            self._url.add_css_class("error")
            self._url.set_tooltip_text(str(error))
            self._url.grab_focus()
            return
        link = new_link(self._title.get_text().strip(), url)
        if self._editing:
            links = [link if item["id"] == self._editing else item for item in self._links]
        else:
            links = [*self._links, link]
        self._close_form()
        self._save(data={**self._data, "links": links})

    def _remove(self, link_id: str) -> None:
        links = [link for link in self._links if link["id"] != link_id]
        self._save(data={**self._data, "links": links})

    def update(self, note: Note) -> None:
        self._data = note.data
        links = note.data.get("links", [])
        if links != self._links or not links:
            self._links = links
            while child := self._list.get_first_child():
                self._list.remove(child)
            for link in links:
                self._list.append(self._row(link))

    def _row(self, link: dict[str, str]) -> Gtk.Widget:
        row = Gtk.Box(spacing=2)
        label = Gtk.Label(
            label=link["title"] or link["url"].split("://", 1)[-1], xalign=0, hexpand=True,
            ellipsize=Pango.EllipsizeMode.END,
        )
        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name="web-browser-symbolic", css_classes=["secondary"]))
        content.append(label)
        button = Gtk.Button(child=content, css_classes=["flat"], hexpand=True, tooltip_text=link["url"])
        button.connect("clicked", lambda _button: self._open(link["url"]))
        edit = Gtk.Button(icon_name="document-edit-symbolic", css_classes=["flat", "quiet"],
                          tooltip_text=_("Editar link"))
        edit.connect("clicked", lambda _button: self._show_form(link))
        remove = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat", "quiet"],
                            tooltip_text=_("Remover link"))
        remove.connect("clicked", lambda _button: self._remove(link["id"]))
        for widget in (button, edit, remove):
            row.append(widget)
        return row

    def focus(self) -> None:
        if not self._links:
            self._show_form()
