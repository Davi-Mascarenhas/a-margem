"""Editores de imagem e de contagem regressiva."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from .. import images
from ..content import countdown_finished, countdown_parts, format_datetime
from ..i18n import _
from ..models import Note
from ..reminders import FORMAT, WallClockTimer
from .pickers import DateTimePicker

log = logging.getLogger(__name__)


class CaptionEntry(Gtk.Entry):
    """Linha de texto ligada ao corpo da nota."""

    def __init__(self, placeholder: str, changed: Callable[..., None]):
        super().__init__(
            placeholder_text=placeholder, css_classes=["plain"], xalign=0.5, hexpand=True
        )
        self._handler = self.connect("changed", lambda entry: changed(body=entry.get_text()))
        # O foco inicial da janela marcaria a legenda inteira.
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda _c: GLib.idle_add(self.select_region, -1, -1))
        self.add_controller(focus)

    def show_text(self, text: str) -> None:
        if self.get_text() != text:
            with self.handler_block(self._handler):
                self.set_text(text)


class ImageEditor(Gtk.Box):
    def __init__(self, save: Callable[..., None], edit: Callable[..., None],
                 failed: Callable[[str], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._save, self._failed = save, failed
        self._data: dict = {}
        self._name = None
        self._picture = Gtk.Picture(
            content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, vexpand=True, hexpand=True
        )
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER,
                        vexpand=True)
        empty.append(Gtk.Image(icon_name="image-x-generic-symbolic", pixel_size=32,
                               css_classes=["secondary"], halign=Gtk.Align.CENTER))
        empty.append(Gtk.Label(
            label=_("Arraste ou cole uma imagem"), css_classes=["secondary"], wrap=True,
            justify=Gtk.Justification.CENTER,
        ))
        choose = Gtk.Button(label=_("Escolher arquivo"), css_classes=["note-chip"],
                            halign=Gtk.Align.CENTER)
        choose.connect("clicked", lambda _button: self.choose_file())
        empty.append(choose)
        self._stack = Gtk.Stack(vexpand=True)
        self._stack.add_named(empty, "empty")
        self._stack.add_named(self._picture, "image")
        self._caption = CaptionEntry(_("Legenda"), edit)
        self.append(self._stack)
        self.append(self._caption)
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.set_gtypes([Gdk.FileList, Gdk.Texture])
        target.connect("enter", lambda *_args: self.add_css_class("drop-target") or Gdk.DragAction.COPY)
        target.connect("leave", lambda *_args: self.remove_css_class("drop-target"))
        target.connect("drop", self._on_drop)
        self.add_controller(target)

    def choose_file(self) -> None:
        dialog = Gtk.FileDialog(title=_("Escolher imagem"))
        only_images = Gtk.FileFilter(name=_("Imagens"))
        only_images.add_mime_type("image/*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(only_images)
        dialog.set_filters(filters)

        def finished(_dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                self.load_file(Path(dialog.open_finish(result).get_path()))
            except GLib.Error:
                pass  # Cancelado pelo usuário.

        dialog.open(self.get_root(), None, finished)

    def _on_drop(self, _target: Gtk.DropTarget, value: object, _x: float, _y: float) -> bool:
        self.remove_css_class("drop-target")
        if isinstance(value, Gdk.Texture):
            self.load_texture(value)
            return True
        files = [file.get_path() for file in value.get_files() if file.get_path()]
        if files:
            self.load_file(Path(files[0]))
        return bool(files)

    def load_file(self, path: Path) -> None:
        try:
            self._store(images.store_file(path))
        except images.ImageError as error:
            self._failed(str(error))

    def load_texture(self, texture: Gdk.Texture) -> None:
        try:
            self._store(images.store(texture.save_to_png_bytes().get_data()))
        except images.ImageError as error:
            self._failed(str(error))

    def _store(self, data: dict) -> None:
        self._save(data={**self._data, **data})

    def paste(self) -> bool:
        """Cola uma imagem copiada; textos seguem para o campo em foco."""
        clipboard = self.get_clipboard()
        if not clipboard.get_formats().contain_gtype(Gdk.Texture):
            return False

        def finished(_clipboard: Gdk.Clipboard, result: Gio.AsyncResult) -> None:
            try:
                texture = clipboard.read_texture_finish(result)
            except GLib.Error:
                self._failed(_("Não foi possível ler a imagem copiada."))
                return
            if texture:
                self.load_texture(texture)

        clipboard.read_texture_async(None, finished)
        return True

    def update(self, note: Note) -> None:
        self._data = note.data
        name = note.data.get("image", "")
        if name != self._name:
            self._name = name
            path = images.path_of(name)
            self._picture.set_file(Gio.File.new_for_path(str(path)) if path else None)
            self._stack.set_visible_child_name("image" if path else "empty")
        self._picture.set_alternative_text(note.body or note.title or _("Imagem da nota"))
        self._caption.show_text(note.body)

    def focus(self) -> None:
        self._caption.grab_focus_without_selecting()


class CountdownEditor(Gtk.Box):
    UNITS = (("show_days", _("Dias")), ("show_hours", _("Horas")), ("show_minutes", _("Minutos")))

    def __init__(self, save: Callable[..., None], edit: Callable[..., None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER,
                         vexpand=True)
        self._save = save
        self._note: Note | None = None
        self._units = Gtk.Box(spacing=18, halign=Gtk.Align.CENTER)
        self._event = CaptionEntry(_("O que vem aí?"), edit)
        self._picker = DateTimePicker()
        self._toggles = {}
        options = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        for name, label in self.UNITS:
            toggle = Gtk.CheckButton(label=label)
            self._toggles[name] = toggle
            options.append(toggle)
        confirm = Gtk.Button(label=_("Definir"), css_classes=["suggested-action"])
        confirm.connect("clicked", self._confirm)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=6,
                        margin_bottom=6, margin_start=6, margin_end=6)
        for widget in (self._picker, options, confirm):
            panel.append(widget)
        self._popover = Gtk.Popover(child=panel)
        self._popover.connect("show", self._prepare)
        self._date = Gtk.MenuButton(
            popover=self._popover, css_classes=["note-chip"], halign=Gtk.Align.CENTER
        )
        self._date.add_css_class("flat")
        for widget in (self._units, self._event, self._date):
            self.append(widget)
        self._timer = WallClockTimer(self._tick)
        # Escondida, a contagem não acorda o processador.
        self.connect("map", lambda _widget: self._tick())
        self.connect("unmap", lambda _widget: self._timer.cancel())

    def close(self) -> None:
        self._timer.close()

    def _prepare(self, _popover: Gtk.Popover) -> None:
        if self._note.data.get("target"):
            self._picker.value = datetime.fromisoformat(self._note.data["target"])
        for name, toggle in self._toggles.items():
            toggle.set_active(self._note.data.get(name, True))

    def _confirm(self, _button: Gtk.Button) -> None:
        shown = {name: toggle.get_active() for name, toggle in self._toggles.items()}
        if not any(shown.values()):
            shown["show_days"] = True
        self._popover.popdown()
        target = self._picker.value.strftime(FORMAT)
        self._save(data={**self._note.data, **shown, "target": target})

    def update(self, note: Note) -> None:
        self._note = note
        self._event.show_text(note.body)
        target = note.data.get("target")
        self._date.set_label(
            format_datetime(datetime.fromisoformat(target)) if target else _("Escolher data")
        )
        self._tick()

    def _tick(self) -> None:
        self._timer.cancel()
        while child := self._units.get_first_child():
            self._units.remove(child)
        if self._note is None:
            return
        if countdown_finished(self._note):
            self._units.append(Gtk.Label(label=_("Chegou o momento"), css_classes=["note-title"]))
            return
        for amount, label in countdown_parts(self._note):
            unit = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            unit.append(Gtk.Label(label=str(amount), css_classes=["countdown-number"]))
            unit.append(Gtk.Label(label=label, css_classes=["secondary"],
                                  ellipsize=Pango.EllipsizeMode.NONE))
            self._units.append(unit)
        if self._note.data.get("target") and self.get_mapped():
            self._timer.set(self._next_change())

    def _next_change(self) -> datetime:
        """O destino cai em um minuto cheio, então a exibição muda a cada virada."""
        return datetime.now().replace(second=0, microsecond=20_000) + timedelta(minutes=1)

    def focus(self) -> None:
        self._event.grab_focus_without_selecting()
