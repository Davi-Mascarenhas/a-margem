"""Arco-íris no canto da janela, o mesmo desenho do Entrelinhas (`public/pride-corner.svg`)."""

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk

from ..atmosphere import SPECTRUM, current
from .cards import NoteView

# Cada algarismo é uma faixa de SPECTRUM; o ponto é transparente.
ARC = (
    "................", "................",
    "...........11111", ".........1122222",
    ".......112233333", "......1123344444",
    ".....12233445555", "....112344556666",
    "....12344566....", "...12334566.....",
    "...1234566......", "..1234456.......",
    "..123456........", "..123456........",
    "..123456........", "..123456........",
)
SIZE = 112


def _texture() -> Gdk.Texture:
    pixels = b"".join(
        bytes(4) if cell == "." else bytes.fromhex(SPECTRUM[int(cell) - 1][1:]) + b"\xff"
        for row in ARC for cell in row)
    side = len(ARC)
    return Gdk.MemoryTexture.new(side, side, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(pixels),
                                 side * 4)


class PrideCorner(Gtk.Widget):
    """Fica atrás das notas, sem receber cliques, e só aparece na Pride."""

    def __init__(self, notes: Gtk.Widget) -> None:
        super().__init__(halign=Gtk.Align.END, valign=Gtk.Align.END, can_target=False,
                         width_request=SIZE, height_request=SIZE,
                         css_classes=["pride-corner"],
                         accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self._arc = _texture()
        self._notes = notes
        self._source = 0

    def queue_check(self) -> None:
        """Espera a rolagem ou a mudança assentar antes de olhar o que ficou no canto."""
        if not self._source:
            self._source = GLib.timeout_add(60, self._check)

    def stop(self) -> None:
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0

    def _check(self) -> bool:
        self._source = 0
        crowded = current().name == "pride" and any(
            self._note_at(x, y) for x in (20, 56, 92) for y in (20, 56, 92))
        (self.add_css_class if crowded else self.remove_css_class)("behind-notes")
        return GLib.SOURCE_REMOVE

    def _note_at(self, x: float, y: float) -> bool:
        found, point = self.compute_point(self._notes, Graphene.Point().init(x, y))
        widget = self._notes.pick(point.x, point.y, Gtk.PickFlags.INSENSITIVE) if found else None
        return bool(widget and (isinstance(widget, NoteView)
                                or widget.get_ancestor(NoteView)))

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        if current().name == "pride":
            snapshot.append_scaled_texture(
                self._arc, Gsk.ScalingFilter.NEAREST, Graphene.Rect().init(0, 0, SIZE, SIZE))

    def do_css_changed(self, change: Gtk.CssStyleChange) -> None:
        """Uma troca de atmosfera chega aqui como uma mudança de estilo."""
        Gtk.Widget.do_css_changed(self, change)
        self.queue_draw()
        self.queue_check()
