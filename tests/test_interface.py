"""Interface montada sem ser apresentada. Exige um monitor, mas não abre janelas."""

import unittest
import warnings
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from base import PNG, ProfileTestCase
from test_notebook import run_loop

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from amargem import images
from amargem.config import Config
from amargem.entrelinhas import Installation
from amargem.models import KINDS, STYLES
from amargem.notebook import Notebook
from amargem.shell import ExtensionManager
from amargem.storage import Storage
from amargem.sync import Sync
from amargem.updates import Release, Updater, Version

HAS_DISPLAY = Gtk.init_check()


class FakeApplication(Adw.Application):
    def __init__(self, notebook):
        super().__init__(flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.notebook = notebook
        self.config = notebook.config
        self.extension = ExtensionManager(None)
        self.shell_active = self.shell_may_return = False
        self.opened = []
        self.open_note = self.present_note = self.edit_note = self.opened.append
        self.uses_window = lambda note: note.display_mode != "desktop" or not self.shell_active
        self.new_note = lambda kind=None: notebook.create(kind)
        self.open_preferences = lambda page="": None
        self.can_send = True
        self.companion = None
        self.sync = Sync(self.config)
        self.updater = Updater(lambda: True, lambda _release: None)
        self.sent = []
        self.send_to_entrelinhas = lambda note_id, done: self.sent.append((note_id, done))
        self.watch_shell = lambda listener: lambda: None


def descendants(widget, kind):
    child = widget.get_first_child()
    while child:
        if isinstance(child, kind):
            yield child
        yield from descendants(child, kind)
        child = child.get_next_sibling()


@unittest.skipUnless(HAS_DISPLAY, "sem monitor disponível")
class InterfaceTestCase(ProfileTestCase):
    def setUp(self):
        super().setUp()
        config = Config()
        config["onboarding_done"] = True
        self.notebook = Notebook(Storage(), config)
        self.app = FakeApplication(self.notebook)
        self.app.register(None)
        self.addCleanup(self.notebook.close)

    def window(self, note):
        from amargem.ui.note_window import NoteWindow

        window = NoteWindow(self.app, note.id)
        self.addCleanup(window.destroy)
        return window


class NoteWindowTest(InterfaceTestCase):
    def test_every_kind_and_style_can_be_built(self):
        for kind in KINDS:
            for style in STYLES:
                with self.subTest(kind=kind, style=style):
                    window = self.window(self.notebook.create(kind, style=style))
                    self.assertTrue(window.has_css_class(style))
                    window.focus_content()

    def test_typing_is_saved(self):
        note = self.notebook.create("text")
        window = self.window(note)
        window.editor.buffer.set_text("pão & café")
        window._title.set_text("Título")
        self.notebook.flush()
        saved = self.notebook.get(note.id)
        self.assertEqual((saved.body, saved.title), ("pão & café", "Título"))

    def test_outside_changes_reach_the_editor(self):
        note = self.notebook.create("text", body="antes")
        window = self.window(note)
        self.notebook.update(note.id, body="depois", style="terminal")
        self.assertEqual(window.editor.text, "depois")
        self.assertTrue(window.has_css_class("terminal"))
        self.assertFalse(window.has_css_class("paper"))

    def test_checklist_rows_follow_items(self):
        note = self.notebook.create("checklist", data={"items": [{"text": "um"}, {"text": "dois"}]})
        editor = self.window(note).editor
        first, second = (item["id"] for item in self.notebook.get(note.id).data["items"])
        editor.toggle(first)
        editor.move(second, -1)
        items = self.notebook.get(note.id).data["items"]
        self.assertEqual([(item["text"], item["done"]) for item in items],
                         [("dois", False), ("um", True)])
        editor.insert_after(second)
        self.assertEqual(len(self.notebook.get(note.id).data["items"]), 3)
        editor.remove_item(first)
        self.assertEqual(set(editor._rows), {i["id"] for i in self.notebook.get(note.id).data["items"]})

    def test_moving_items_down_lands_on_the_target(self):
        note = self.notebook.create("checklist", data={"items": [{"text": t} for t in "abc"]})
        editor = self.window(note).editor
        ids = [item["id"] for item in self.notebook.get(note.id).data["items"]]
        self.assertTrue(editor.move_before(ids[0], ids[2]))
        self.assertEqual("".join(i["text"] for i in self.notebook.get(note.id).data["items"]), "bca")
        self.assertFalse(editor.move_before("inexistente", ids[0]))

    def test_unsafe_link_is_refused(self):
        note = self.notebook.create("links")
        editor = self.window(note).editor
        editor._show_form()
        editor._url.set_text("javascript:alert(1)")
        editor._confirm(None)
        self.assertEqual(self.notebook.get(note.id).data.get("links", []), [])
        editor._url.set_text("gnome.org")
        editor._confirm(None)
        self.assertEqual(self.notebook.get(note.id).data["links"][0]["url"], "https://gnome.org")

    def test_dialogs_from_a_small_note_have_their_own_window(self):
        from amargem.ui.dialogs import HistoryDialog, ReminderDialog

        note = self.notebook.create("text", body="um", width=240, height=160)
        window = self.window(note)
        self.notebook.update(note.id, body="dois")
        for kind in (ReminderDialog, HistoryDialog):
            with self.subTest(kind=kind.__name__):
                dialog = kind(window, self.notebook, note.id)
                self.addCleanup(dialog.destroy)
                self.assertIs(dialog.get_transient_for(), window)
                self.assertTrue(dialog.get_modal())
                self.assertGreaterEqual(dialog.get_default_size()[0], 400)
                self.assertTrue(list(descendants(dialog, Gtk.ScrolledWindow)))

    def test_tags_can_be_edited_from_a_small_note(self):
        from amargem.ui import dialogs

        note = self.notebook.create("text", width=240, height=160)
        window = self.window(note)
        shown = []
        with mock.patch.object(Adw.AlertDialog, "present", lambda *args: shown.append(args)):
            dialogs.edit_tags(window, self.notebook, [note.id])
        (dialog, parent), = shown
        self.assertIs(parent, window)
        dialog.get_extra_child().set_text("casa, estudo")
        dialog.emit("response", "save")
        self.assertEqual(self.notebook.get(note.id).tags, ["casa", "estudo"])

    def test_controls_leave_the_title_alone_until_needed(self):
        window = self.window(self.notebook.create("markdown", title="Um título comprido"))
        self.assertFalse(window._controls.get_reveal_child())
        window._sync_active(hovered=True)
        self.assertTrue(window._controls.get_reveal_child())

    def test_menu_mentions_entrelinhas_only_when_installed(self):
        from amargem.ui import note_window

        window = self.window(self.notebook.create("text"))

        def labels(model):
            for index in range(model.get_n_items()):
                value = model.get_item_attribute_value(index, "label")
                if value:
                    yield value.get_string()
                section = model.get_item_link(index, "section")
                if section:
                    yield from labels(section)

        with mock.patch.object(note_window.entrelinhas, "detect", return_value=None):
            self.assertNotIn("Continuar no Entrelinhas", list(labels(window._menu_model())))
        with mock.patch.object(note_window.entrelinhas, "detect", return_value=object()):
            self.assertIn("Continuar no Entrelinhas", list(labels(window._menu_model())))


class CentralTest(InterfaceTestCase):
    def central(self):
        from amargem.ui.main_window import MainWindow

        window = MainWindow(self.app)
        self.addCleanup(window.destroy)
        self.addCleanup(window.emit, "close-request")
        return window

    def shown(self, window):
        return [item.note.title for item in window._store]

    def test_search_filters_and_empty_state(self):
        self.notebook.create("text", title="Café", color="#DCEBD5")
        self.notebook.create("checklist", title="Feira")
        window = self.central()
        self.assertCountEqual(self.shown(window), ["Café", "Feira"])
        window.search.set_text("cafe")
        window.refresh()
        self.assertEqual(self.shown(window), ["Café"])
        window.search.set_text("nada disso")
        window.refresh()
        self.assertEqual(window._stack.get_visible_child_name(), "empty")
        window._clear_filters()
        window._filter_color("#DCEBD5")
        self.assertEqual(self.shown(window), ["Café"])

    def test_batch_trash_and_undo(self):
        for title in "abc":
            self.notebook.create("text", title=title)
        window = self.central()
        for item in list(window._store)[:2]:
            window.toggle_selection(item)
        ids = window._selected_ids()
        window.activate_action("win.note-trash", GLib.Variant("as", ids))
        window.refresh()
        self.assertEqual(len(self.shown(window)), 1)
        self.assertFalse(window.selecting)
        window.activate_action("win.undo")
        window.refresh()
        self.assertEqual(len(self.shown(window)), 3)

    def test_tags_appear_and_leave_the_sidebar(self):
        note = self.notebook.create("text", tags=["casa"])
        window = self.central()
        window._tags.select_row(window._tags.get_row_at_index(0))
        self.assertEqual(window._tag, "casa")
        self.notebook.update(note.id, tags=[])
        window.refresh()
        self.assertEqual((window._section, window._tag), ("all", ""))

    def test_archived_note_is_not_opened(self):
        note = self.notebook.create("text", is_archived=True)
        window = self.central()
        window._open(self.notebook.get(note.id))
        self.assertEqual(self.app.opened, [])

    def card(self, window, note_id):
        return window._grid.cards[note_id]

    def test_clicking_edits_in_the_card_without_other_windows(self):
        note = self.notebook.create("text", title="Ideia", body="antes")
        self.notebook.config["notes_hidden"] = True  # O mural não depende da área de trabalho.
        window = self.central()
        card = self.card(window, note.id)
        window._open(note)
        editor = card._inline
        self.assertIsNotNone(editor)
        self.assertTrue(window.get_focus().is_ancestor(window._grid))
        self.assertFalse(card._body.get_visible())
        editor.editor.buffer.set_text("depois")
        editor._title.set_text("Novo título")
        window.finish_editing()
        self.assertIsNone(card._inline)
        self.assertTrue(card._body.get_visible())
        saved = self.notebook.storage.get(note.id)
        self.assertEqual((saved.title, saved.body), ("Novo título", "depois"))
        self.assertEqual(self.app.opened, [])
        self.assertTrue(self.notebook.config["notes_hidden"])

    def test_both_sides_follow_each_other_while_editing(self):
        note = self.notebook.create("text", body="um")
        window = self.central()
        card = self.card(window, note.id)
        window._open(note)
        buffer = card._inline.editor.buffer
        buffer.place_cursor(buffer.get_iter_at_offset(1))
        # A extensão grava pelo mesmo caminho do serviço D-Bus.
        self.notebook.save(note.id, body="um dois")
        window.refresh()
        self.assertEqual(card._inline.editor.text, "um dois")
        self.assertEqual(buffer.get_property("cursor-position"), 1)
        buffer.place_cursor(buffer.get_end_iter())
        self.notebook.save(note.id, body="um dois e")
        window.refresh()
        self.assertEqual(buffer.get_property("cursor-position"), 9)
        announced = []
        self.notebook.connect("note-updated", lambda _n, _id, changed: announced.append(changed))
        buffer.insert(buffer.get_end_iter(), " três")
        self.notebook.flush()
        self.assertIn("body", announced[0])
        self.assertEqual(self.notebook.get(note.id).body, "um dois e três")

    def test_card_stays_put_while_it_is_edited(self):
        first, second = (self.notebook.create("text", title=title) for title in ("a", "b"))
        for note, moment in ((first, 100), (second, 200)):
            self.notebook.storage.connection.execute(
                "UPDATE notes SET updated_at = ? WHERE id = ?", (moment, note.id))
        window = self.central()
        self.assertEqual(self.shown(window), ["b", "a"])
        window._open(self.notebook.get(first.id))
        self.notebook.edit(first.id, body="mais nova agora")
        self.notebook.flush()
        window.refresh()
        self.assertEqual(self.shown(window), ["b", "a"])
        window.finish_editing()
        window.refresh()
        self.assertEqual(self.shown(window), ["a", "b"])

    def test_editing_ends_when_the_note_leaves(self):
        window = self.central()
        for leave in (lambda ids: self.notebook.trash(ids), lambda ids: self.notebook.archive(ids)):
            note = self.notebook.create("text")
            window.refresh()
            window._open(note)
            self.assertTrue(window.edits(note.id, "grid"))
            leave([note.id])
            window.refresh()
            self.assertFalse(window.edits(note.id, "grid"))

    def test_new_note_is_found_past_the_filters(self):
        window = self.central()
        window.search.set_text("nada disso")
        window._sections.select_row(window._rows["favorites"])
        note = self.notebook.create("text")
        window.edit_note(note.id)
        self.assertEqual((window._section, window.search.get_text()), ("all", ""))
        self.assertTrue(window.edits(note.id, "grid"))
        self.assertFalse(window.edits(note.id, "list"))

    def test_every_kind_can_be_edited_in_the_mural(self):
        from amargem.ui.cards import NoteRow

        window = self.central()
        for kind in KINDS:
            with self.subTest(kind=kind):
                note = self.notebook.create(kind, body="**a**", data={"preview": True})
                window.refresh()
                window._open(note)
                card = self.card(window, note.id)
                self.assertIsNotNone(card._inline)
                self.notebook.config["layout"] = "list"
                self.assertIsNone(card._inline)
                window._open(note)
                row = NoteRow(window)
                row.bind(window._items[note.id])
                self.assertIsNotNone(row._inline)
                row.unbind()
                self.assertIsNone(row._inline)
                self.notebook.config["layout"] = "grid"
        # O Markdown formatado na área de trabalho continua formatado lá.
        self.assertTrue(self.notebook.get(note.id).data.get("preview"))

    def place(self, window, note, width=1060):
        order = [item.note.id for item in window._store]
        return window._grid.plan(width).places[order.index(note.id)]

    def test_cards_grow_with_the_text(self):
        from amargem.ui.mural import CARD_MAX, CARD_MIN, GAP, MAX_HEIGHT, TALLEST

        words = "palavra " * 400
        make = self.notebook.create
        empty, short = make("text"), make("text", title="Curta", body="Ligar para a gráfica.")
        medium = make("text", title="Média", body=words[:330])
        long = make("text", title="Longa", body=words[:1200])
        endless = make("text", title="Sem fim", body=words)
        code = make("code", title="Código", body="x" * 60)
        window = self.central()
        for width in (CARD_MIN + GAP, 420, 700, 1060, 1900):
            with self.subTest(width=width):
                usual = self.place(window, empty, width)
                self.assertEqual(usual[4:], self.place(window, short, width)[4:])
                self.assertLess(usual.height, usual.width)
                self.assertGreater(usual.height, usual.width * 0.88)
                self.assertLessEqual(self.place(window, endless, width).height, MAX_HEIGHT)
        usual = self.place(window, empty)
        grown, wide = self.place(window, medium), self.place(window, long)
        self.assertEqual((grown.span, grown.width), (1, usual.width))
        self.assertTrue(usual.height < grown.height <= usual.width * TALLEST)
        # Os 1.200 caracteres aceitos do Entrelinhas aparecem inteiros.
        self.assertEqual((wide.span, wide.width), (2, 2 * usual.width + GAP))
        self.assertTrue(usual.height < wide.height < MAX_HEIGHT)
        self.assertEqual(self.place(window, endless).height, MAX_HEIGHT)
        self.assertEqual(self.place(window, code).span, 2)
        self.assertEqual(self.place(window, empty, 460).width, CARD_MAX)

    def test_cards_never_overlap(self):
        for index in range(40):
            self.notebook.create("text", title=str(index), body="palavra " * (index * 37 % 160))
        window = self.central()
        for width in (300, 700, 1060, 1900):
            plan = window._grid.plan(width)
            for index, one in enumerate(plan.places):
                self.assertTrue(one.x >= 0 and one.x + one.width <= width)
                self.assertLessEqual(one.y + one.height, plan.height)
                for other in plan.places[index + 1:]:
                    self.assertTrue(one.x + one.width <= other.x or other.x + other.width <= one.x
                                    or one.y + one.height <= other.y
                                    or other.y + other.height <= one.y)

    def test_only_cards_near_the_screen_exist(self):
        for index in range(120):
            self.notebook.create("text", title=str(index))
        window = self.central()
        grid = window._grid
        self.assertLess(len(grid.cards), 60)
        last = window._store.get_item(119)
        self.assertNotIn(last.note.id, grid.cards)
        window._open(last.note)
        self.assertIsNotNone(grid.cards[last.note.id]._inline)
        self.assertEqual(len(list(grid)), len(grid.cards))

    def test_typing_does_not_move_other_cards_sideways(self):
        notes = [self.notebook.create("text", title=str(index)) for index in range(9)]
        window = self.central()
        columns = {note.id: self.place(window, note).column for note in notes}
        window._open(notes[4])
        self.notebook.save(notes[4].id, body="palavra " * 150)
        window.refresh()
        self.assertEqual({note.id: self.place(window, note).column for note in notes}, columns)
        edited = self.place(window, notes[4])
        self.assertEqual(edited.span, 1)
        self.assertGreater(edited.height, self.place(window, notes[0]).height)
        window.finish_editing()
        window.refresh()
        self.assertEqual(self.place(window, notes[4]).span, 2)

    def test_arrows_walk_through_the_cards(self):
        for index in range(12):
            self.notebook.create("text", title=str(index))
        window = self.central()
        grid, opened = window._grid, []
        grid.connect("activate", lambda _grid, position: opened.append(position))
        grid.scroll_to(0, Gtk.ListScrollFlags.FOCUS)
        places, visited = grid.plan(1060).places, []
        for key in (Gdk.KEY_Right, Gdk.KEY_Down, Gdk.KEY_Left, Gdk.KEY_Up, Gdk.KEY_Up,
                    Gdk.KEY_End, Gdk.KEY_Home):
            self.assertTrue(grid._on_key(None, key, 0, Gdk.ModifierType(0)))
            visited.append(list(window._store).index(window.get_focus().item))
        columns = grid.plan(1060).columns
        self.assertEqual(visited, [1, columns + 1, columns, 0, 0, 11, 0])
        self.assertEqual(len(places), 12)
        grid._on_key(None, Gdk.KEY_Return, 0, Gdk.ModifierType(0))
        self.assertEqual(opened, [0])
        self.assertIsNotNone(grid.cards[window._store.get_item(0).note.id]._inline)

    def test_every_preview_can_be_drawn(self):
        from amargem.ui.cards import NoteCard, NoteItem, NoteRow

        window = self.central()
        picture = images.store(PNG)
        target = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        extra = {"image": picture, "countdown": {"target": target},
                 "checklist": {"items": [{"text": "<b>&", "done": True}]}}
        for kind in KINDS:
            for body in ("", "<i>&amp; **a** `b`"):
                note = self.notebook.create(kind, body=body, data=extra.get(kind, {}))
                for view in (NoteCard, NoteRow):
                    with self.subTest(kind=kind, view=view.__name__):
                        widget = view(window)
                        widget.bind(NoteItem(note))
                        widget.unbind()

    def setting_rows(self, dialog):
        from amargem.ui.setting_rows import SettingRow

        return {row.get_title(): row for row in descendants(dialog._stack, SettingRow)}

    def test_preferences_write_the_configuration(self):
        from amargem.ui.atmospheres import AtmospherePicker
        from amargem.ui.preferences import PreferencesDialog

        dialog = PreferencesDialog(self.central())
        rows, config = self.setting_rows(dialog), self.notebook.config
        rows["Animações"].set_active(False)
        self.assertTrue(rows["Acompanhar o sistema"].get_active())
        picker, = descendants(dialog._stack, AtmospherePicker)
        picker.buttons["sepia"].set_active(True)
        self.assertFalse(config["animations"])
        self.assertEqual(config["theme"], "sepia")
        self.assertFalse(rows["Acompanhar o sistema"].get_active())
        rows["Fonte"].control.set_selected(1)
        rows["Tamanho"].control.set_value(21)
        rows["Opacidade"].control.set_value(80)
        self.assertEqual((config["default_font"], config["default_font_size"],
                          config["default_opacity"]), ("serif", 21, 0.8))
        self.assertEqual(rows["Tamanho"].get_subtitle(), "21 px")
        # Uma troca vinda de fora aparece com a caixa aberta.
        config.update({"theme": "tide", "default_font_size": 18})
        self.assertTrue(picker.buttons["tide"].get_active())
        self.assertEqual(rows["Tamanho"].control.get_value(), 18)
        self.assertEqual(rows["Tamanho"].get_subtitle(), "18 px")

    def test_settings_name_their_controls_for_screen_readers(self):
        from amargem.ui.preferences import PreferencesDialog

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            rows = self.setting_rows(PreferencesDialog(self.central()))
        for title in ("Fonte", "Tamanho", "Animações"):
            self.assertTrue(Gtk.test_accessible_has_property(
                rows[title].control, Gtk.AccessibleProperty.LABEL), title)
        self.assertTrue(Gtk.test_accessible_has_property(
            rows["Criar backup"].control, Gtk.AccessibleProperty.DESCRIPTION))

    def about(self):
        from amargem.ui.preferences import PreferencesDialog
        from amargem.ui.update_control import UpdateControl

        page = PreferencesDialog(self.central())._stack.get_child_by_name("about")
        return page, next(descendants(page, UpdateControl))

    def test_about_only_links_to_the_repository(self):
        from amargem.ui.setting_rows import SettingRow

        links = [row.get_subtitle() for row in descendants(self.about()[0], SettingRow)]
        self.assertEqual(links, ["github.com/Davi-Mascarenhas/a-margem"])

    @contextmanager
    def asking(self):
        """As perguntas são caixas do próprio aplicativo; nenhuma chega a ser desenhada."""
        from amargem.ui.modal import AskDialog

        shown = []
        with mock.patch.object(AskDialog, "appear", lambda dialog, _parent: shown.append(dialog)), \
                mock.patch.object(AskDialog, "close", lambda dialog: dialog.emit("closed")):
            yield shown

    def test_password_is_announced_before_the_system_asks(self):
        updater = self.app.updater
        updater.release = Release(Version.parse("9.0.0"), "Novidades", False, "", 1, "")
        with mock.patch("amargem.updates.can_install", return_value=True), \
                self.asking() as shown, mock.patch.object(updater, "apply") as apply:
            page, control = self.about()
            updater._show("available")
            control._apply.emit("clicked")
            apply.assert_not_called()
            text = " ".join(label.get_label() for label in descendants(shown[0].get_child(), Gtk.Label))
            self.assertIn("senha", text)
            shown[0].buttons["apply"].emit("clicked")
            apply.assert_called_once_with()
            # Quem cancelou só a senha tenta de novo sem repetir a pergunta.
            updater._show("ready")
            control._apply.emit("clicked")
            self.assertEqual((len(shown), apply.call_count), (1, 2))

    def test_nothing_is_fetched_without_permission(self):
        with mock.patch("amargem.updates._open", side_effect=AssertionError("rede")) as network:
            _page, control = self.about()
            self.assertFalse(control._apply.get_visible())
            with self.asking() as shown, mock.patch.object(self.app.updater, "check") as check:
                for answer, checks in (("cancel", 0), (None, 0), ("allow", 1)):
                    control._check.emit("clicked")
                    shown[-1].buttons[answer].emit("clicked") if answer else shown[-1].close()
                    self.assertEqual(check.call_count, checks)
        network.assert_not_called()

    def test_preview_needs_a_second_confirmation(self):
        updater = self.app.updater
        updater.release = Release(
            Version.parse("9.0.0-rc.1"), "Novidades", True, "", 1, "")
        with mock.patch("amargem.updates.can_install", return_value=True):
            _page, control = self.about()
            updater._show("available")
            self.assertTrue(control._warning.get_visible())
            self.assertIn("primary", control._wait.get_css_classes())
            with self.asking() as shown, mock.patch.object(updater, "apply") as apply:
                control._apply.emit("clicked")
                self.assertTrue(shown[0].buttons["wait"].has_css_class("primary"))
                shown[0].close()
                apply.assert_not_called()
                self.assertEqual(updater.phase, "available")
                control._apply.emit("clicked")
                shown[1].buttons["apply"].emit("clicked")
                apply.assert_called_once_with()
                control._apply.emit("clicked")
                shown[2].buttons["wait"].emit("clicked")
            self.assertEqual((updater.phase, updater.release), ("waiting", None))
            self.assertFalse(control._apply.get_visible())

    def test_scrolling_the_page_does_not_move_a_slider(self):
        from amargem.ui.setting_rows import slider

        controllers = slider(0, 10, 1).observe_controllers()
        self.assertFalse([item for item in controllers
                          if isinstance(item, Gtk.EventControllerScroll)])

    def test_closed_preferences_let_go_and_open_again(self):
        window = self.central()
        listeners = len(self.notebook.config._listeners)
        window.realize()
        window.open_preferences()
        first = window._preferences
        self.assertIs(window.get_visible_dialog(), first)
        self.assertGreater(len(self.notebook.config._listeners), listeners)
        first.realize()
        # Fechar a janela com a caixa aberta fecha só a caixa, e a central continua inteira.
        window.close()
        self.assertIsNone(window._preferences)
        self.assertFalse(window._closed)
        run_loop(0.3)
        self.assertEqual(len(self.notebook.config._listeners), listeners)
        window.open_preferences("data")
        self.assertIsNot(window._preferences, first)
        self.assertEqual(window._preferences._stack.get_visible_child_name(), "data")
        window._preferences.close()

    def test_colors_the_style_does_not_use_are_turned_off(self):
        from amargem.ui.pickers import ColorPicker

        colors = ColorPicker(lambda _color: None)
        for style, light, dark in (("paper", True, True), ("glass", True, True),
                                   ("free", False, False), ("terminal", False, True),
                                   ("atmosphere", False, False)):
            colors.set_style(style)
            self.assertEqual((colors._buttons["#FFF0B8"].get_sensitive(),
                              colors._buttons["#27292D"].get_sensitive()), (light, dark), style)

    def test_preferences_sidebar_leads_to_every_category(self):
        from amargem.ui.preferences import PreferencesDialog

        dialog = PreferencesDialog(self.central())
        for name in ("appearance", "notes", "desktop", "entrelinhas", "shortcuts", "data", "about"):
            dialog.show_page(name)
            page = dialog._stack.get_visible_child()
            self.assertEqual((page.get_name(), dialog._categories.get_selected_row().get_name()),
                             (name, name))
        self.notebook.config["notes_hidden"] = True
        rows = self.setting_rows(dialog)
        self.assertTrue(rows["Modo apresentação"].get_active())

    def test_banner_explains_why_notes_open_in_windows(self):
        window = self.central()
        for state in ("missing", "disabled", "waiting", "user_disabled", "relogin", "outdated", "error"):
            window._extension_state = state
            window._show_extension()
            self.assertTrue(window._extension_banner.get_revealed(), state)
        self.assertEqual(window._extension_banner.get_button_label(), "Ver detalhes")
        self.notebook.config["notes_hidden"] = True
        self.assertFalse(window._extension_banner.get_revealed())
        self.notebook.config["notes_hidden"] = False
        self.assertTrue(window._extension_banner.get_revealed())
        self.notebook.config["default_mode"] = "floating"
        self.assertFalse(window._extension_banner.get_revealed())
        self.notebook.create("text", display_mode="desktop")
        window.refresh()
        self.assertTrue(window._extension_banner.get_revealed())
        window._extension_state = "active"
        window._show_extension()
        self.assertFalse(window._extension_banner.get_revealed())

    def onboarding(self, theirs=None, **options):
        from amargem.ui import onboarding

        found = None if theirs is None else Installation(Path("/bin/true"), "local")
        with mock.patch.object(onboarding.entrelinhas, "detect", return_value=found), \
                mock.patch.object(onboarding.entrelinhas, "visual_preferences",
                                  return_value=theirs or {}):
            dialog = onboarding.OnboardingWindow(self.central(), **options)
        # Uma janela que nunca foi apresentada ignora close().
        dialog.close = lambda: dialog.emit("close-request")
        self.addCleanup(dialog.destroy)
        self.addCleanup(self.app.sync.close)
        return dialog

    def finish(self, dialog):
        for _ in dialog._pages:
            dialog._go(1)

    def test_onboarding_is_remembered(self):
        config = self.notebook.config
        config["onboarding_done"] = False
        dialog = self.onboarding()
        self.assertEqual(len(dialog._pages), 4)
        dialog._choose_style("free")
        dialog.emit("close-request")
        self.assertEqual((config["onboarding_done"], config["default_style"]), (True, "free"))
        # Sem o Entrelinhas não houve convite: ele ainda pode aparecer um dia.
        self.assertFalse(config["sync_offered"])

    def test_onboarding_choices_do_what_they_say(self):
        theirs = {"theme": "carmine", "fontFamily": "serif", "fontSize": 20, "cursor": "block"}
        config = self.notebook.config
        for choice, theme, enabled in (("none", "system", False), ("import", "carmine", False),
                                       ("sync", "carmine", True)):
            with self.subTest(choice=choice):
                config.update({"theme": "system", "sync_offered": False})
                dialog = self.onboarding(theirs)
                self.assertTrue(dialog._options["sync"].get_active())
                dialog._options[choice].set_active(True)
                self.finish(dialog)
                self.assertEqual((config["theme"], self.app.sync.enabled), (theme, enabled))
                self.assertTrue(config["sync_offered"])
        self.assertEqual((config["default_font"], config["default_font_size"], config["cursor"]),
                         ("serif", 15, "block"))

    def test_closing_the_invitation_changes_nothing(self):
        dialog = self.onboarding({"theme": "carmine"}, invite=True)
        self.assertEqual(len(dialog._pages), 1)
        dialog.close()
        self.assertEqual(self.notebook.config["theme"], "system")
        self.assertFalse(self.app.sync.enabled)
        self.assertTrue(self.notebook.config["sync_offered"])

    def test_who_updates_is_invited_once(self):
        window = self.central()
        for companion, offered, expected in ((None, False, 0), (object(), False, 1),
                                             (object(), True, 0)):
            self.app.companion = companion
            self.notebook.config["sync_offered"] = offered
            with mock.patch.object(type(window), "_show_onboarding", return_value=False) as show:
                self.central()
                run_loop(0.05)
            self.assertEqual(show.call_count, expected)
            if expected:
                show.assert_called_with(True)

    def test_sync_switch_asks_whose_look_prevails(self):
        from amargem.ui import integration

        window, shown, warned = self.central(), [], []
        self.addCleanup(self.app.sync.close)
        with mock.patch.object(integration.entrelinhas, "visual_preferences",
                               return_value={"theme": "tide"}), \
                mock.patch.object(Adw.AlertDialog, "present", lambda *args: shown.append(args[0])):
            row = integration.SyncRow(self.app, warned.append, Gtk.Window())
            row.switch.set_active(True)
            shown[-1].emit("response", "cancel")
            self.assertFalse(row.switch.get_active() or self.app.sync.enabled)
            row.switch.set_active(True)
            shown[-1].emit("response", "theirs")
        self.assertTrue(self.app.sync.enabled)
        self.assertEqual(self.notebook.config["theme"], "tide")
        self.assertIn("ainda não acompanha", row.get_subtitle())
        self.app.sync.disable()
        self.assertFalse(row.switch.get_active())
        self.assertEqual(warned, [])

    def test_rainbow_corner_belongs_to_pride_and_ignores_clicks(self):
        from amargem import atmosphere
        from amargem.ui.pride import ARC, SIZE, PrideCorner

        self.addCleanup(atmosphere.set_current, atmosphere.current().name)
        self.assertEqual({len(row) for row in ARC}, {len(ARC)})
        corner = PrideCorner(Gtk.Box())
        self.assertFalse(corner.get_can_target())
        for name in atmosphere.ATMOSPHERES:
            atmosphere.set_current(name)
            snapshot = Gtk.Snapshot()
            corner.do_snapshot(snapshot)
            self.assertEqual(snapshot.to_node() is not None, name == "pride", name)
        self.assertEqual(corner.measure(Gtk.Orientation.HORIZONTAL, -1)[0], SIZE)

    def test_preferences_give_animations_back(self):
        settings = Gtk.Settings.get_default()
        before = settings.get_property("gtk-enable-animations")
        window = self.central()
        window.open_preferences()
        self.assertFalse(settings.get_property("gtk-enable-animations"))
        window._preferences.close()
        self.assertEqual(settings.get_property("gtk-enable-animations"), before)

    def test_sidebar_starts_closed_and_does_not_move_the_notes(self):
        window = self.central()
        self.assertFalse(window._split.get_show_sidebar())
        self.assertTrue(window._split.get_collapsed())
        window.activate_action("win.sidebar")
        self.assertTrue(window._split.get_show_sidebar())
        # Aberta, ela vai até o topo: o botão da faixa sai e o do cabeçalho dela o substitui.
        self.assertFalse(window._panel.get_visible())
        self.assertGreater(window._tools.get_margin_start(), 200)
        window._on_key(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))
        self.assertFalse(window._split.get_show_sidebar())
        window.activate_action("win.search")
        self.assertTrue(window._split.get_show_sidebar())

    def test_sending_shows_success_only_when_confirmed(self):
        from amargem.ui.cards import NoteCard

        note = self.notebook.create("text", body="ideia")
        window = self.central()
        card = NoteCard(window)
        card.bind(window._items[note.id])
        button, warned = card.send, []
        window.sender._warn = warned.append
        self.assertFalse(button.expanded)
        button.set_state_flags(Gtk.StateFlags.FOCUS_VISIBLE, False)
        self.assertTrue(button.expanded)
        button.unset_state_flags(Gtk.StateFlags.FOCUS_VISIBLE)
        self.assertFalse(button.expanded)
        for outcome, state in (("failed", "idle"), ("unconfirmed", "idle"), ("opened", "opened")):
            button.emit("clicked")
            button.emit("clicked")
            self.assertEqual(window.send_state(note.id), "sending")
            (note_id, done), = self.app.sent
            self.app.sent.clear()
            done(outcome)
            self.assertEqual((note_id, window.send_state(note.id)), (note.id, state))
        self.assertEqual(len(warned), 2)
        self.assertEqual(button._label.get_label(), "Aberta no Entrelinhas")
        saved = self.notebook.get(note.id)
        self.assertFalse(saved.is_archived or saved.is_deleted)
        self.app.can_send = False
        window.redraw()
        self.assertFalse(button.get_visible())
        card.unbind()

    def test_choosing_a_color_leaves_the_atmosphere(self):
        note = self.notebook.create("text", style="atmosphere")
        self.notebook.create("text", style="glass")
        window = self.central()
        window._select_all()
        window._color_selected("#DCEBD5")
        self.assertEqual({(n.style, n.color) for n in self.notebook.query()},
                         {("paper", "#DCEBD5"), ("glass", "#DCEBD5")})
        self.assertEqual(self.notebook.get(note.id).style, "paper")


if __name__ == "__main__":
    unittest.main()
