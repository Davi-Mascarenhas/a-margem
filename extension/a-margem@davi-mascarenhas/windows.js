// Janelas flutuantes do aplicativo: no Wayland só o Shell pode posicioná-las e mantê-las acima.
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const APPLICATION = 'io.github.bitdevy.amargem';
const SAVE_DELAY = 500;

export class FloatingWindows {
    constructor(client, layer) {
        this._client = client;
        this._layer = layer;
        this._notes = {};
        this._raised = new Set();
        this._positioned = new Set();
        this._sources = new Map();
        global.display.connectObject('window-created', (_display, window) => this._track(window), this);
        for (const actor of global.get_window_actors())
            this._track(actor.meta_window);
    }

    setNotes(notes) {
        this._notes = notes;
        for (const actor of global.get_window_actors())
            this._sync(actor.meta_window);
    }

    _track(window) {
        // O caminho D-Bus da janela chega pouco depois da própria janela.
        window.connectObject(
            'notify::gtk-window-object-path', () => this._sync(window),
            'shown', () => this._sync(window),
            'position-changed', () => this._moved(window),
            'unmanaging', () => this._forget(window), this);
        this._sync(window);
    }

    _noteOf(window) {
        if (window.get_gtk_application_id() !== APPLICATION)
            return null;
        return this._notes[window.get_gtk_window_object_path()] ?? null;
    }

    /** O Wayland não deixa o aplicativo se erguer sozinho; quem pediu a janela foi o atalho. */
    activate(path) {
        this._wanted = path;
        for (const actor of global.get_window_actors())
            this._present(actor.meta_window);
    }

    _present(window) {
        // Uma janela nova pode aparecer só depois da resposta do aplicativo.
        if (!this._wanted || window.get_gtk_application_id() !== APPLICATION ||
            window.get_gtk_window_object_path() !== this._wanted)
            return;
        this._wanted = null;
        Main.activateWindow(window);
    }

    _sync(window) {
        this._present(window);
        const note = this._noteOf(window);
        if (note?.above && !this._raised.has(window)) {
            window.make_above();
            this._raised.add(window);
        } else if (!note?.above && this._raised.delete(window)) {
            window.unmake_above();
        }
        if (note && !this._positioned.has(window) && window.get_compositor_private()) {
            this._positioned.add(window);
            if (note.x >= 0 && note.y >= 0)
                this._restore(window, note);
        }
    }

    _restore(window, note) {
        const monitor = this._layer.monitors().find(m => m.connector === note.monitor);
        if (!monitor)
            return;
        const area = this._layer.area(monitor);
        const {width, height} = window.get_frame_rect();
        const limit = (value, low, high) => Math.max(low, Math.min(value, Math.max(low, high)));
        window.move_frame(true,
            limit(monitor.x + note.x, area.x, area.x + area.width - width),
            limit(monitor.y + note.y, area.y, area.y + area.height - height));
    }

    _moved(window) {
        const note = this._noteOf(window);
        if (!note?.remember || !this._positioned.has(window))
            return;
        this._cancel(window);
        this._sources.set(window, GLib.timeout_add(GLib.PRIORITY_DEFAULT, SAVE_DELAY, () => {
            this._sources.delete(window);
            const {x, y} = window.get_frame_rect();
            const monitor = this._layer.monitors().find(m => m.index === window.get_monitor());
            if (monitor) {
                this._client.send('MoveNote', '(siisi)', [
                    note.id, Math.max(0, x - monitor.x), Math.max(0, y - monitor.y),
                    monitor.connector, note.workspace,
                ]);
            }
            return GLib.SOURCE_REMOVE;
        }));
    }

    _cancel(window) {
        if (this._sources.has(window))
            GLib.source_remove(this._sources.get(window));
        this._sources.delete(window);
    }

    _forget(window) {
        this._cancel(window);
        this._raised.delete(window);
        this._positioned.delete(window);
        window.disconnectObject(this);
    }

    destroy() {
        global.display.disconnectObject(this);
        for (const actor of global.get_window_actors())
            actor.meta_window.disconnectObject(this);
        for (const window of [...this._sources.keys()])
            this._cancel(window);
        for (const window of this._raised)
            window.unmake_above();
        this._raised.clear();
    }
}
