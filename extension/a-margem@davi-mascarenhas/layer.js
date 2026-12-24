// Camada das notas: acima do papel de parede e dos ícones, abaixo das janelas.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import * as Geometry from './geometry.js';
import {NoteActor} from './noteActor.js';

// Ao fim da animação de troca, de 250 ms, o Shell tira o foco de quem o tiver.
const SWITCH_TIME = 300;

export class NoteLayer {
    constructor(client, assets) {
        this.client = client;
        this.assets = assets;
        this.settings = {};
        this._notes = new Map();
        this._actors = new Map();
        this._hidden = false;

        this._layer = new Clutter.Actor({name: 'aMargemLayer'});
        global.window_group.add_child(this._layer);
        // Uma nota recém-criada nasce à frente das janelas e volta ao fundo ao perder o foco.
        this._front = new Clutter.Actor({name: 'aMargemFront'});
        Main.layoutManager.uiGroup.insert_child_above(this._front, global.window_group);

        global.display.connectObject(
            'restacked', () => this._restack(),
            'window-created', (_display, window) => this._watchType(window), this);
        for (const actor of global.get_window_actors())
            this._watchType(actor.meta_window);
        Main.layoutManager.connectObject('monitors-changed', () => this._layoutAll(), this);
        global.display.connectObject('workareas-changed', () => this._layoutAll(), this);
        global.workspace_manager.connectObject('active-workspace-changed',
            () => this._syncVisibility(), this);
        this._restack();
    }

    /**
     * O Mutter reordena só as próprias janelas, então a camada volta ao lugar a cada mudança.
     * O DING desenha os ícones em janelas do tipo DESKTOP que cobrem a tela inteira.
     */
    _restack() {
        let below = Main.layoutManager._backgroundGroup;
        for (const child of global.window_group.get_children()) {
            if (child.meta_window?.get_window_type() === Meta.WindowType.DESKTOP)
                below = child;
        }
        if (this._layer.get_previous_sibling() !== below)
            global.window_group.set_child_above_sibling(this._layer, below);
    }

    /** O DING só declara a janela como DESKTOP depois de criá-la, sem emitir "restacked". */
    _watchType(window) {
        window.connectObject(
            'notify::window-type', () => this._restack(),
            'shown', () => this._restack(), this);
    }

    monitors() {
        const manager = global.backend.get_monitor_manager();
        const connectors = new Map();
        for (const monitor of manager.get_monitors?.() ?? []) {
            const connector = monitor.get_connector();
            connectors.set(manager.get_monitor_for_connector(connector), connector);
        }
        return Main.layoutManager.monitors.map(({index, x, y, width, height}) => ({
            index, x, y, width, height,
            connector: connectors.get(index) ?? `monitor-${index}`,
            primary: index === Main.layoutManager.primaryIndex,
        }));
    }

    area(monitor) {
        const {x, y, width, height} = Main.layoutManager.getWorkAreaForMonitor(monitor.index);
        return {x, y, width, height};
    }

    // Conteúdo

    reset(notes) {
        this.clear();
        for (const note of notes)
            this.update(note);
    }

    clear() {
        for (const actor of this._actors.values())
            actor.destroy();
        this._actors.clear();
        this._notes.clear();
    }

    update(note) {
        const shown = note.display_mode === 'desktop' && note.is_open &&
            !note.is_archived && !note.is_deleted;
        if (!shown) {
            this.remove(note.id);
            return;
        }
        this._notes.set(note.id, note);
        let actor = this._actors.get(note.id);
        if (actor) {
            actor.update(note);
        } else {
            actor = new NoteActor(this, note);
            this._actors.set(note.id, actor);
            this._layer.add_child(actor);
            actor.appear();
        }
        this._place(note, actor);
        this._syncActor(note, actor);
    }

    remove(id) {
        this._notes.delete(id);
        const actor = this._actors.get(id);
        this._actors.delete(id);
        actor?.disappear();
    }

    /** Entrega ao aplicativo tudo o que foi digitado e espera a resposta. */
    async flush() {
        await Promise.all([...this._actors.values()].map(actor => actor.finish()));
    }

    setSettings(settings) {
        this.settings = settings;
        this.setHidden(settings.notes_hidden);
        for (const [id, actor] of this._actors)
            actor.update(this._notes.get(id));
    }

    setHidden(hidden) {
        this._hidden = hidden;
        this._syncVisibility();
    }

    /** Traz a nota à frente das janelas com o cursor pronto para escrever. */
    focus(id) {
        const actor = this._actors.get(id);
        if (!actor || this._hidden)
            return false;
        if (!actor.visible) {
            this._goTo(id);
            return true;
        }
        this._reparent(actor, this._front);
        actor.startEditing();
        return true;
    }

    /** A nota mora em outro espaço de trabalho: a edição vai até ela. */
    _goTo(id) {
        global.workspace_manager.get_workspace_by_index(this._notes.get(id).workspace_index)
            ?.activate(global.get_current_time());
        if (this._arrival)
            GLib.source_remove(this._arrival);
        this._arrival = GLib.timeout_add(GLib.PRIORITY_DEFAULT, SWITCH_TIME, () => {
            this._arrival = 0;
            if (this._actors.get(id)?.visible)
                this.focus(id);
            return GLib.SOURCE_REMOVE;
        });
    }

    settle(actor) {
        if (actor.get_parent() === this._front)
            this._reparent(actor, this._layer);
    }

    _reparent(actor, parent) {
        if (actor.get_parent() === parent)
            return;
        actor.reparenting = true;
        // Trocar de pai cancela a animação de entrada; sem isto a nota ficaria invisível.
        actor.remove_all_transitions();
        actor.opacity = 255;
        actor.get_parent().remove_child(actor);
        parent.add_child(actor);
        actor.reparenting = false;
    }

    raise(actor) {
        actor.get_parent()?.set_child_above_sibling(actor, null);
    }

    // Posição

    _occupied(exceptId, monitor) {
        const result = [];
        for (const [id, actor] of this._actors) {
            if (id !== exceptId && actor.placed && actor.visible && actor.monitorIndex === monitor.index)
                result.push(actor.rect());
        }
        return result;
    }

    _place(note, actor) {
        if (actor.interacting)
            return;
        const monitor = Geometry.pickMonitor(this.monitors(), note.monitor_connector,
            this.settings.default_monitor);
        if (!monitor)
            return;
        const area = this.area(monitor);
        const height = note.is_collapsed ? actor.collapsedHeight() : note.height;
        let rect;
        if (note.x < 0 || note.y < 0) {
            rect = Geometry.freeSpot({width: note.width, height}, this._occupied(note.id, monitor), area);
            let workspace = note.workspace_index;
            if (this.settings.new_note_workspace === 'current' && workspace < 0)
                workspace = global.workspace_manager.get_active_workspace_index();
            this._save(note, rect, monitor, workspace);
        } else {
            // O ajuste vale só na tela: ao reconectar o monitor, a posição salva retorna.
            rect = Geometry.clamp(
                {x: monitor.x + note.x, y: monitor.y + note.y, width: note.width, height}, area);
        }
        actor.monitorIndex = monitor.index;
        actor.setRect(rect);
    }

    _save(note, rect, monitor, workspace = note.workspace_index) {
        const [x, y] = [rect.x - monitor.x, rect.y - monitor.y];
        Object.assign(note, {
            x, y, monitor_connector: monitor.connector, workspace_index: workspace,
        });
        this.client.send('MoveNote', '(siisi)', [note.id, x, y, monitor.connector, workspace]);
    }

    snap(actor, rect, pointerX, pointerY) {
        const monitors = this.monitors();
        const monitor = Geometry.monitorAt(monitors, pointerX, pointerY) ??
            monitors.find(m => m.index === actor.monitorIndex);
        actor.monitorIndex = monitor.index;
        return Geometry.snapPosition(rect, this._occupied(actor.note.id, monitor), this.area(monitor), {
            grid: this.settings.snap_to_grid ? this.settings.grid_size : 0,
            notes: this.settings.snap_to_notes,
        });
    }

    resized(actor, rect, edges, dx, dy) {
        const monitor = this.monitors().find(m => m.index === actor.monitorIndex);
        return Geometry.resize(rect, edges, dx, dy, this.area(monitor),
            this.settings.snap_to_grid ? this.settings.grid_size : 0);
    }

    commit(actor, {sized}) {
        const {note} = actor;
        const rect = actor.rect();
        const monitor = this.monitors().find(m => m.index === actor.monitorIndex);
        this._save(note, rect, monitor);
        if (sized) {
            note.width = rect.width;
            if (!note.is_collapsed)
                note.height = rect.height;
            this.client.send('ResizeNote', '(sii)', [note.id, note.width, note.height]);
        }
    }

    _layoutAll() {
        for (const [id, actor] of this._actors)
            this._place(this._notes.get(id), actor);
    }

    _syncActor(note, actor) {
        const active = global.workspace_manager.get_active_workspace_index();
        const count = global.workspace_manager.get_n_workspaces();
        // Se o espaço de trabalho não existe mais, a nota aparece em todos.
        const here = note.workspace_index < 0 || note.workspace_index === active ||
            note.workspace_index >= count;
        actor.visible = here && !this._hidden;
    }

    _syncVisibility() {
        for (const [id, actor] of this._actors)
            this._syncActor(this._notes.get(id), actor);
    }

    destroy() {
        if (this._arrival)
            GLib.source_remove(this._arrival);
        global.display.disconnectObject(this);
        for (const actor of global.get_window_actors())
            actor.meta_window.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        global.workspace_manager.disconnectObject(this);
        this.clear();
        this._layer.destroy();
        this._front.destroy();
    }
}
