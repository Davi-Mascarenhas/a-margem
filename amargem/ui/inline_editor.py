"""Editores de cada tipo de nota e a edição no lugar, dentro do mural."""

from collections.abc import Callable
from typing import Any

from gi.repository import Gdk, Gtk

from ..config import Config
from ..content import SAFE_SCHEMES
from ..i18n import _
from ..models import Note
from ..notebook import Notebook
from .item_editors import ChecklistEditor, LinksEditor
from .media_editors import CountdownEditor, ImageEditor
from .text_editor import CodeEditor, MarkdownEditor, TextEditor


def create_editor(note: Note, notebook: Notebook, config: Config, *,
                  failed: Callable[[str], None], open_link: Callable[[str], None],
                  toggle_preview: Callable[[], None] | None = None) -> Any:
    """Editor do tipo da nota. Sem `toggle_preview`, o Markdown aparece só como texto."""
    def save(**changes: Any) -> None:
        notebook.update(note.id, **changes)

    def edit(**changes: Any) -> None:
        notebook.edit(note.id, **changes)

    def block_cursor(current: Note) -> bool:
        if current.style == "terminal":
            return current.data.get("block_cursor", True)
        return current.style == "atmosphere" and config["cursor"] == "block"

    if note.kind == "checklist":
        return ChecklistEditor(save, edit)
    if note.kind == "links":
        return LinksEditor(save, open_link)
    if note.kind == "image":
        return ImageEditor(save, edit, failed)
    if note.kind == "countdown":
        return CountdownEditor(save, edit)
    if note.kind == "code":
        return CodeEditor(edit, block_cursor)
    if note.kind == "markdown" and toggle_preview:
        return MarkdownEditor(edit, toggle_preview, block_cursor)
    placeholder = {"reminder": _("Do que você quer lembrar?"),
                   "markdown": _("Escreva em Markdown…")}.get(note.kind, "")
    return TextEditor(edit, placeholder, block_cursor)


def open_link(parent: Gtk.Widget, url: str) -> None:
    if url.split(":", 1)[0].lower() in SAFE_SCHEMES:
        Gtk.UriLauncher.new(url).launch(parent.get_root(), None, None)


class InlineEditor(Gtk.Box):
    """A nota aberta no próprio cartão. Grava como a janela de nota, então os lados se acompanham."""

    def __init__(self, note: Note, notebook: Notebook, config: Config, *,
                 failed: Callable[[str], None], finished: Callable[[], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=5, vexpand=True,
                         hexpand=True)
        self.note = note
        self._notebook, self._finished = notebook, finished
        self._title = Gtk.Text(css_classes=["note-title", "card-title"], hexpand=True,
                               max_length=200, placeholder_text=_("Sem título"))
        self._title.update_property([Gtk.AccessibleProperty.LABEL], [_("Título")])
        self._title_handler = self._title.connect(
            "changed", lambda text: notebook.edit(note.id, title=text.get_text()))
        self._title.connect("activate", lambda _text: self.editor.focus())
        done = Gtk.Button(icon_name="object-select-symbolic", css_classes=["flat"],
                          valign=Gtk.Align.CENTER, tooltip_text=_("Concluir edição (Esc)"))
        done.connect("clicked", lambda _button: finished())
        header = Gtk.Box(spacing=6, height_request=26)
        header.append(self._title)
        header.append(done)
        self.editor = create_editor(note, notebook, config, failed=failed,
                                    open_link=lambda url: open_link(self, url))
        self.append(header)
        self.append(self.editor)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.update(note)

    def update(self, note: Note) -> None:
        self.note = note
        if self._title.get_text() != note.title:
            with self._title.handler_block(self._title_handler):
                self._title.set_text(note.title)
        self.editor.update(note)

    def focus(self) -> None:
        (getattr(self.editor, "focus_end", None) or self.editor.focus)()

    def close(self) -> None:
        if isinstance(self.editor, CountdownEditor):
            self.editor.close()

    def _on_key(self, _controller, value: int, _code: int, state: Gdk.ModifierType) -> bool:
        focus = self.get_root().get_focus()
        if focus and focus.get_ancestor(Gtk.Popover):
            return False  # O Esc fecha primeiro o que se abriu por cima.
        if value == Gdk.KEY_Escape:
            self._finished()
            return True
        if not state & Gdk.ModifierType.CONTROL_MASK:
            return False
        key = Gdk.keyval_to_lower(value)
        if key == Gdk.KEY_z:
            shift = state & Gdk.ModifierType.SHIFT_MASK
            (self._notebook.redo if shift else self._notebook.undo)(self.note.id)
        elif key == Gdk.KEY_y:
            self._notebook.redo(self.note.id)
        elif key == Gdk.KEY_v and isinstance(self.editor, ImageEditor):
            return self.editor.paste()
        else:
            return False
        return True
