"""Regras e agendamento dos lembretes.

As datas ficam em horário local, sem fuso: "todos os dias às 9h" continua às 9h
depois de uma viagem ou da mudança do horário de verão.
"""

import calendar
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from gi.repository import GLib

try:
    from gi.repository import GLibUnix

    _watch_descriptor = GLibUnix.fd_add_full
except (ImportError, AttributeError):
    _watch_descriptor = GLib.unix_fd_add_full

from .models import Note

FORMAT = "%Y-%m-%dT%H:%M"
SNOOZE_MINUTES = 10


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def next_occurrence(at: datetime, repeat: str, day: int, after: datetime) -> datetime | None:
    """Primeira repetição posterior a `after`; None se o lembrete não se repete."""
    if repeat == "none":
        return None
    if repeat in ("daily", "weekly"):
        step = 1 if repeat == "daily" else 7
        periods = max(0, (after - at).days // step) + 1
        moment = at + timedelta(days=step * periods)
        while moment - timedelta(days=step) > after:
            moment -= timedelta(days=step)
        return moment
    moment = at
    while moment <= after or moment == at:
        year, month = divmod(moment.year * 12 + moment.month, 12)
        # O dia original é mantido: 31 jan, 28 fev, 31 mar.
        last = calendar.monthrange(year, month + 1)[1]
        moment = moment.replace(year=year, month=month + 1, day=min(day or at.day, last))
    return moment


def schedule(at: datetime, repeat: str = "none") -> dict[str, Any]:
    """Mudanças para definir um lembrete em uma nota."""
    return {
        "reminder_at": at.strftime(FORMAT),
        "reminder_repeat": repeat,
        "reminder_day": at.day,
        "reminder_snooze": "",
        "reminder_fired": False,
    }


def clear() -> dict[str, Any]:
    return {
        "reminder_at": "", "reminder_repeat": "none", "reminder_day": 0,
        "reminder_snooze": "", "reminder_fired": False,
    }


def snooze(minutes: int = SNOOZE_MINUTES, now: datetime | None = None) -> dict[str, Any]:
    moment = (now or datetime.now()) + timedelta(minutes=minutes)
    return {"reminder_snooze": moment.strftime(FORMAT)}


def is_due(note: Note, now: datetime) -> bool:
    return bool(note.reminder_due) and parse(note.reminder_due) <= now


def after_firing(note: Note, now: datetime) -> dict[str, Any]:
    """Próximo estado da nota depois da notificação.

    Várias repetições perdidas com o computador desligado viram um único aviso.
    """
    changes: dict[str, Any] = {"reminder_snooze": ""}
    at = parse(note.reminder_at) if note.reminder_at else None
    if at and at <= now and not note.reminder_fired:
        following = next_occurrence(at, note.reminder_repeat, note.reminder_day, now)
        if following:
            changes["reminder_at"] = following.strftime(FORMAT)
        else:
            changes["reminder_fired"] = True
    return changes


class WallClockTimer:
    """Desperta em um horário do relógio, inclusive após suspensão ou ajuste da hora.

    Usa timerfd quando disponível; nenhum dos caminhos consulta o relógio em repouso.
    """

    def __init__(self, callback: Callable[[], None]):
        self.callback = callback
        self.source = 0
        self.descriptor = -1
        if hasattr(os, "timerfd_create"):
            self.descriptor = os.timerfd_create(
                time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC
            )

    def set(self, moment: datetime | None) -> None:
        self.cancel()
        if moment is None:
            return
        timestamp = max(moment.timestamp(), time.time() + 0.001)
        if self.descriptor < 0:
            # Sem timerfd, revisa a cada 15 minutos para tolerar suspensões.
            delay = min(900.0, timestamp - time.time())
            self.source = GLib.timeout_add(int(delay * 1000) + 1, self._fire)
            return
        os.timerfd_settime(
            self.descriptor,
            flags=os.TFD_TIMER_ABSTIME | os.TFD_TIMER_CANCEL_ON_SET,
            initial=timestamp,
        )
        self.source = _watch_descriptor(
            GLib.PRIORITY_DEFAULT, self.descriptor, GLib.IOCondition.IN, self._readable
        )

    def _readable(self, descriptor: int, _condition: GLib.IOCondition) -> bool:
        try:
            os.read(descriptor, 8)
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError:
            pass  # ECANCELED: a hora do sistema mudou e a agenda precisa ser refeita.
        return self._fire()

    def _fire(self) -> bool:
        self.source = 0
        self.callback()
        return GLib.SOURCE_REMOVE

    def cancel(self) -> None:
        if self.source:
            GLib.source_remove(self.source)
            self.source = 0

    def close(self) -> None:
        self.cancel()
        if self.descriptor >= 0:
            os.close(self.descriptor)
            self.descriptor = -1
