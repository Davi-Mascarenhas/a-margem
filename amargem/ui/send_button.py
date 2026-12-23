"""Botão que leva uma cópia da nota ao Entrelinhas."""

from collections.abc import Callable

from gi.repository import GLib, Gtk, Pango

from ..i18n import _

SENT_TIME = 1800
# Estado -> texto revelado ao lado do ícone.
LABELS = {
    "idle": _("Entrelinhas"), "sending": _("Abrindo…"), "opened": _("Aberta no Entrelinhas"),
}
FAILURES = {
    "failed": _("Não foi possível abrir a nota no Entrelinhas."),
    "unconfirmed": _("O Entrelinhas não confirmou a abertura da nota. Confira se há alguma "
                     "mensagem esperando por você lá."),
}


class SendButton(Gtk.Button):
    """Em repouso, só o ícone; com o ponteiro ou o foco do teclado, também o nome."""

    def __init__(self, send: Callable[[], None]):
        super().__init__(css_classes=["flat", "send"], valign=Gtk.Align.CENTER,
                         tooltip_text=_("Levar uma cópia ao Entrelinhas"))
        self._state = "idle"
        self._icon = Gtk.Image()
        self._label = Gtk.Label()
        self._name = Gtk.Revealer(
            child=self._label, transition_type=Gtk.RevealerTransitionType.SLIDE_RIGHT)
        content = Gtk.Box()
        content.append(self._icon)
        content.append(self._name)
        self.set_child(content)
        self.connect("clicked", lambda _button: self._state != "sending" and send())
        self.connect("state-flags-changed", lambda *_args: self._expand())
        self.show_state("idle")

    def show_state(self, state: str, *, animated: bool = True) -> None:
        self._state = state
        self._name.set_transition_duration(160 if animated else 0)
        self._icon.set_from_icon_name(
            "object-select-symbolic" if state == "opened" else "a-margem-send-symbolic")
        self._label.set_label(LABELS[state])
        # O leitor de tela precisa do nome mesmo com o texto recolhido.
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [_("Levar ao Entrelinhas") if state == "idle" else LABELS[state]])
        self._expand()

    def set_compact(self, compact: bool) -> None:
        """Encurta o nome em janelas muito estreitas, em vez de alargar a nota."""
        self._label.set_ellipsize(
            Pango.EllipsizeMode.END if compact else Pango.EllipsizeMode.NONE)

    @property
    def expanded(self) -> bool:
        return self._name.get_reveal_child()

    def _expand(self) -> None:
        flags = self.get_state_flags()
        expanded = self._state != "idle" or bool(
            flags & (Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.FOCUS_VISIBLE))
        if expanded != self.expanded:
            self._name.set_reveal_child(expanded)
        (self.add_css_class if expanded else self.remove_css_class)("expanded")


class Sender:
    """Acompanha os envios de uma janela e avisa quando o estado de uma nota muda."""

    def __init__(self, send: Callable[[str, Callable[[str], None]], None],
                 changed: Callable[[str], None], warn: Callable[[str], None]):
        self._send, self._changed, self._warn = send, changed, warn
        self._states: dict[str, str] = {}
        self._sources: dict[str, int] = {}
        self._closed = False

    def state(self, note_id: str) -> str:
        return self._states.get(note_id, "idle")

    def send(self, note_id: str) -> None:
        if self.state(note_id) == "sending":
            return
        self._show(note_id, "sending")
        self._send(note_id, lambda outcome: self._finished(note_id, outcome))

    def close(self) -> None:
        self._closed = True
        for source in self._sources.values():
            GLib.source_remove(source)
        self._sources.clear()
        self._changed = self._warn = lambda *_args: None

    def _finished(self, note_id: str, outcome: str) -> None:
        if outcome != "opened":
            self._show(note_id, "idle")
            self._warn(FAILURES[outcome])
            return
        self._show(note_id, "opened")
        if self._closed:
            return
        self._sources[note_id] = GLib.timeout_add(SENT_TIME, self._rest, note_id)

    def _rest(self, note_id: str) -> bool:
        self._sources.pop(note_id, None)
        self._show(note_id, "idle")
        return GLib.SOURCE_REMOVE

    def _show(self, note_id: str, state: str) -> None:
        if source := self._sources.pop(note_id, 0):
            GLib.source_remove(source)
        self._states[note_id] = state
        self._changed(note_id)
