import unittest
from datetime import datetime, timedelta

from gi.repository import GLib

from amargem import reminders
from amargem.models import Note


def at(text):
    return datetime.fromisoformat(text)


class ReminderRulesTest(unittest.TestCase):
    def following(self, start, repeat, after, day=0):
        return reminders.next_occurrence(at(start), repeat, day, at(after))

    def test_repetitions(self):
        cases = (
            ("2026-12-22T09:00", "daily", "2026-12-22T09:00", "2026-12-23T09:00"),
            ("2026-12-22T09:00", "daily", "2026-12-25T08:00", "2026-12-25T09:00"),
            ("2026-12-22T09:00", "daily", "2026-12-25T10:00", "2026-12-26T09:00"),
            ("2026-12-22T09:00", "weekly", "2027-01-05T10:00", "2027-01-12T09:00"),
            ("2026-12-22T09:00", "monthly", "2026-12-22T09:00", "2027-01-22T09:00"),
        )
        for start, repeat, after, expected in cases:
            with self.subTest(start=start, repeat=repeat, after=after):
                self.assertEqual(self.following(start, repeat, after), at(expected))
        self.assertIsNone(self.following("2026-12-22T09:00", "none", "2026-12-23T09:00"))

    def test_monthly_keeps_the_original_day(self):
        february = self.following("2027-01-31T09:00", "monthly", "2027-01-31T09:00", 31)
        self.assertEqual(february, at("2027-02-28T09:00"))
        march = reminders.next_occurrence(february, "monthly", 31, february)
        self.assertEqual(march, at("2027-03-31T09:00"))

    def test_missed_while_off_fires_once_and_moves_forward(self):
        note = Note(**reminders.schedule(at("2026-12-10T09:00"), "daily"))
        now = at("2026-12-22T12:00")
        self.assertTrue(reminders.is_due(note, now))
        changes = reminders.after_firing(note, now)
        self.assertEqual(changes["reminder_at"], "2026-12-23T09:00")
        self.assertFalse(reminders.is_due(Note(**{**note.to_dict(), **changes}), now))

    def test_single_reminder_finishes_and_can_be_snoozed(self):
        now = at("2026-12-22T12:00")
        note = Note(**reminders.schedule(at("2026-12-22T11:00")))
        note = Note(**{**note.to_dict(), **reminders.after_firing(note, now)})
        self.assertEqual(note.reminder_due, "")
        note = Note(**{**note.to_dict(), **reminders.snooze(10, now)})
        self.assertFalse(reminders.is_due(note, now))
        self.assertTrue(reminders.is_due(note, now + timedelta(minutes=10)))
        note = Note(**{**note.to_dict(), **reminders.after_firing(note, now + timedelta(minutes=10))})
        self.assertEqual(note.reminder_due, "")

    def test_snoozing_a_repeating_reminder_keeps_the_next_date(self):
        note = Note(**reminders.schedule(at("2026-12-23T09:00"), "daily"))
        note.reminder_snooze = "2026-12-22T12:10"
        changes = reminders.after_firing(note, at("2026-12-22T12:10"))
        self.assertEqual(changes, {"reminder_snooze": ""})


class WallClockTimerTest(unittest.TestCase):
    def test_wakes_up_once_at_the_requested_time(self):
        loop, calls = GLib.MainLoop(), []

        def fired():
            calls.append(datetime.now())
            loop.quit()

        timer = reminders.WallClockTimer(fired)
        self.addCleanup(timer.close)
        expected = datetime.now() + timedelta(milliseconds=120)
        timer.set(expected)
        guard = GLib.timeout_add(3000, loop.quit)
        loop.run()
        GLib.source_remove(guard)
        self.assertEqual(len(calls), 1)
        self.assertGreaterEqual(calls[0], expected)
