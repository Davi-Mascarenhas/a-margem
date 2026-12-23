// Uma nota sobre a área de trabalho.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {createContent} from './noteContent.js';
import {NoteMenu} from './noteMenu.js';
import {SendButton} from './sendButton.js';
import {iconButton, setCursor, textEntry, verticalBox} from './widgets.js';

const EDGE = 8;
const HEADER_HEIGHT = 38;
const FADE = 130;
const SAVE_DELAY = 400;
// O St aceita apenas um nome entre aspas por lista, então os nomes vão sem aspas.
const FONTS = {
    sans: 'Ubuntu Sans, Adwaita Sans, Cantarell, sans-serif',
    serif: 'Literata, Noto Serif, Liberation Serif, serif',
    mono: 'Ubuntu Sans Mono, Adwaita Mono, monospace',
};
const STYLES = ['atmosphere', 'paper', 'glass', 'free', 'terminal'];
const CURSORS = {
    right: 'EW_RESIZE', left: 'EW_RESIZE', bottom: 'NS_RESIZE',
    'right,bottom': 'NWSE_RESIZE', 'left,bottom': 'NESW_RESIZE',
};

export const NoteActor = GObject.registerClass(
class AMargemNoteActor extends St.Widget {
    _init(layer, note) {
        super._init({
            style_class: 'a-margem-note',
            layout_manager: new Clutter.BinLayout(),
            reactive: true,
            track_hover: true,
            can_focus: false,
        });
        this.layer = layer;
        this.client = layer.client;
        this.note = note;
        this.placed = false;
        this.interacting = false;
        this.reparenting = false;
        this.monitorIndex = 0;
        this._pending = {};
        this._saveSource = 0;
        this._drag = null;

        this._box = verticalBox({x_expand: true, y_expand: true});
        this.add_child(this._box);
        this._buildHeader();
        this._body = verticalBox({style_class: 'a-margem-body', x_expand: true, y_expand: true});
        this._box.add_child(this._body);

        this._grip = new St.Widget({
            style_class: 'a-margem-grip', reactive: true, opacity: 0,
            x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.END,
            x_expand: true, y_expand: true,
        });
        this.add_child(this._grip);

        this.connect('notify::hover', () => this._syncControls());
        this.connect('destroy', () => this._onDestroy());
        // As notas entram na navegação por teclado do Shell.
        global.focus_manager.add_group(this);
        global.stage.connectObject('notify::key-focus', () => this._syncFocus(), this);
        this.update(note);
    }

    // Aparência

    _buildHeader() {
        this._header = new St.BoxLayout({style_class: 'a-margem-header', x_expand: true});
        this._title = new St.Label({
            style_class: 'a-margem-title', x_expand: true, y_align: Clutter.ActorAlign.CENTER,
        });
        this._titleEntry = textEntry({multiline: false, params: {visible: false}});
        this._titleEntry.clutter_text.connect('activate', () => this._finishTitle(true));
        this._titleEntry.clutter_text.connect('key-focus-out', () => this._finishTitle(true));
        this._header.add_child(this._title);
        this._header.add_child(this._titleEntry);

        this._send = new SendButton(this);
        this._header.add_child(this._send);
        this._controls = new St.BoxLayout({opacity: 0, visible: false});
        this._collapse = iconButton('pan-up-symbolic', 'Recolher', () =>
            this.client.update(this.note.id, {is_collapsed: !this.note.is_collapsed}));
        this._menuButton = iconButton('view-more-symbolic', 'Opções da nota', () => this.openMenu());
        const close = iconButton('window-close-symbolic', 'Fechar (a nota continua guardada)', () => {
            this.flush();
            this.client.send('CloseNote', '(s)', [this.note.id]);
        });
        for (const button of [this._collapse, this._menuButton, close])
            this._controls.add_child(button);
        this._header.add_child(this._controls);
        this._box.add_child(this._header);
    }

    /** Estilo de texto herdado por todos os filhos da nota. */
    _style() {
        const {look, style, font_family: family, font_size: size, align} = this.note;
        const parts = [
            `background-color: ${look.background_css}`,
            `color: ${look.ink}`,
            `font-family: ${FONTS[style === 'terminal' ? 'mono' : family]}`,
            `font-size: ${size}px`,
            `text-align: ${align}`,
        ];
        if (style === 'glass' || style === 'atmosphere')
            parts.push(`border: 1px solid ${look.border_css}`);
        if (style === 'free')
            parts.push(`text-shadow: 0 1px 3px ${look.shadow_css}`);
        return `${parts.join('; ')};`;
    }

    update(note) {
        const previous = this.note;
        this.note = note;
        for (const style of STYLES)
            this[style === note.style ? 'add_style_class_name' : 'remove_style_class_name'](style);
        const style = this._style();
        if (this.get_style() !== style)
            this.set_style(style);
        this._syncBlur();

        this._title.text = note.title;
        this._titleEntry.set_style(`color: ${note.look.ink}; font-weight: ${
            note.style === 'atmosphere' ? `500; font-family: ${FONTS.serif}` : 700};`);
        this.accessible_name = note.label;
        this._collapse.child.icon_name = note.is_collapsed ? 'pan-down-symbolic' : 'pan-up-symbolic';
        this._collapse.accessible_name = note.is_collapsed ? 'Expandir' : 'Recolher';
        this._body.visible = !note.is_collapsed;

        const shape = JSON.stringify([note.kind, note.kind === 'markdown' && note.data.preview]);
        if (!this._content || shape !== this._shape) {
            this._shape = shape;
            this._content?.actor.destroy();
            this._content = createContent(this);
            this._body.insert_child_at_index(this._content.actor, 0);
        }
        if (!note.is_collapsed)
            this._content.update(note, previous);
        this._syncReminder();
        this._syncControls();
    }

    _syncBlur() {
        const wanted = this.note.style === 'glass' && this.layer.settings.blur;
        if (wanted && !this._blur) {
            // O desfoque fica num filho para não borrar o texto da própria nota.
            this._blur = new St.Widget({x_expand: true, y_expand: true});
            this._blur.add_effect(new Shell.BlurEffect({
                mode: Shell.BlurMode.BACKGROUND, brightness: 1, radius: 28,
            }));
            this.insert_child_at_index(this._blur, 0);
        } else if (!wanted && this._blur) {
            this._blur.destroy();
            this._blur = null;
        }
    }

    _syncReminder() {
        const {reminder_label: label, reminder_fired: fired, reminder_snooze: snoozed} = this.note;
        this._footer?.destroy();
        this._footer = this._reminderActions = null;
        if (!label || this.note.is_collapsed)
            return;
        const waiting = fired && !snoozed;
        const color = `color: ${waiting ? this.note.look.ink : this.note.look.secondary};`;
        const size = `font-size: ${Math.max(11, this.note.font_size - 2)}px;`;
        this._footer = new St.BoxLayout({style_class: 'a-margem-row', x_expand: true});
        this._footer.add_child(new St.Icon({
            icon_name: 'alarm-symbolic', style_class: 'a-margem-icon', style: color,
            y_align: Clutter.ActorAlign.CENTER,
        }));
        this._footer.add_child(new St.Label({
            text: snoozed ? `Adiado: ${label}` : label, style_class: 'a-margem-reminder',
            style: `${color} ${size}${waiting ? ' font-weight: 700;' : ''}`,
            x_expand: true, y_align: Clutter.ActorAlign.CENTER,
        }));
        this._reminderActions = new St.BoxLayout({style_class: 'a-margem-row', visible: false});
        const actions = [
            ['Adiar', 'Adiar por 10 minutos', 'SnoozeReminder', '(si)', [this.note.id, 10]],
            ['Concluir', 'Concluir lembrete', 'FinishReminder', '(s)', [this.note.id]],
        ];
        for (const [text, description, ...call] of actions) {
            const button = new St.Button({
                label: text, style_class: 'a-margem-chip', can_focus: true, style: size,
                accessible_name: description,
            });
            button.connect('clicked', () => this.client.send(...call));
            this._reminderActions.add_child(button);
        }
        this._footer.add_child(this._reminderActions);
        this._body.add_child(this._footer);
    }

    get active() {
        return this.hover || this._focused || this._menu?.isOpen || this._drag !== null;
    }

    _syncControls() {
        const {active} = this;
        // Transparentes, os controles ainda ocupariam espaço e cortariam o título.
        if (active)
            this._controls.show();
        this._controls.ease({
            opacity: active ? 255 : 0,
            duration: this.layer.settings.animations ? FADE : 0,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => (this._controls.visible = active),
        });
        this.syncSend();
        this._title.opacity = this.note.title ? 255 : 0;
        this._content?.setActive?.(active);
        const waiting = this.note.reminder_fired && !this.note.reminder_snooze;
        if (this._reminderActions)
            this._reminderActions.visible = active || waiting;
    }

    /** A seta fica à vista em repouso; no estilo Livre, só durante a interação. */
    syncSend() {
        this._send.visible = Boolean(this.layer.settings.can_send) &&
            (this.note.style !== 'free' || this.active || this._send.busy);
        this._send.sync();
    }

    _syncFocus() {
        if (this.reparenting)
            return;
        const focus = global.stage.get_key_focus();
        const focused = focus !== null && focus !== this && this.contains(focus);
        if (focused === Boolean(this._focused))
            return;
        this._focused = focused;
        if (focused) {
            // Clicar fora, inclusive no papel de parede, encerra a edição.
            global.stage.connectObject('captured-event', (_stage, event) => {
                if (event.type() === Clutter.EventType.BUTTON_PRESS) {
                    const target = global.stage.get_event_actor(event);
                    if (target && !this.contains(target) && !this._menu?.actor.contains(target))
                        this.stopEditing();
                }
                return Clutter.EVENT_PROPAGATE;
            }, this._focusToken = {});
        } else {
            global.stage.disconnectObject(this._focusToken);
            this.flush();
            if (!this._menu?.isOpen)
                this.layer.settle(this);
        }
        this._syncControls();
    }

    appear() {
        if (!this.layer.settings.animations)
            return;
        this.opacity = 0;
        this.ease({opacity: 255, duration: 180, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    disappear() {
        this.flush();
        this.reactive = false;
        if (!this.layer.settings.animations || !this.mapped) {
            this.destroy();
            return;
        }
        this.ease({
            opacity: 0, duration: 140, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this.destroy(),
        });
    }

    // Edição

    startEditing() {
        if (this._content?.focus)
            this._content.focus();
        else
            this.editTitle();
    }

    stopEditing() {
        const focus = global.stage.get_key_focus();
        if (focus && this.contains(focus))
            global.stage.set_key_focus(null);
    }

    editTitle() {
        this._title.hide();
        this._titleEntry.set_text(this.note.title);
        this._titleEntry.show();
        this._titleEntry.grab_key_focus();
        this._titleEntry.clutter_text.set_selection(0, -1);
    }

    _finishTitle(save) {
        if (!this._titleEntry.visible)
            return;
        const text = this._titleEntry.get_text().trim();
        this._titleEntry.hide();
        this._title.show();
        if (save && text !== this.note.title) {
            this._title.text = text;
            this.save({title: text}, true);
        }
        this.stopEditing();
    }

    get hasPending() {
        return this._saveSource !== 0;
    }

    /** Agrupa a digitação e envia ao aplicativo, que grava no banco. */
    save(changes, now = false) {
        Object.assign(this._pending, changes);
        if (this._saveSource)
            GLib.source_remove(this._saveSource);
        this._saveSource = 0;
        if (now) {
            this.flush();
            return;
        }
        this._saveSource = GLib.timeout_add(GLib.PRIORITY_DEFAULT, SAVE_DELAY, () => {
            this._saveSource = 0;
            this.flush();
            return GLib.SOURCE_REMOVE;
        });
    }

    flush() {
        if (this._saveSource)
            GLib.source_remove(this._saveSource);
        this._saveSource = 0;
        if (Object.keys(this._pending).length === 0)
            return Promise.resolve();
        const changes = this._pending;
        this._pending = {};
        return this.client.update(this.note.id, changes);
    }

    /** Confirma também o que ainda está nos campos; usado antes de encerrar o aplicativo. */
    async finish() {
        this._finishTitle(true);
        await this._content?.commit?.();
        await this.flush();
    }

    openWindow() {
        this.flush();
        this.client.send('OpenNote', '(s)', [this.note.id]);
    }

    openMenu() {
        this.flush();
        this._menu?.destroy();
        this._menu = new NoteMenu(this, this._menuButton);
        this._menu.connect('open-state-changed', (_menu, open) => {
            this._syncControls();
            if (!open)
                this.layer.settle(this);
        });
        this._menu.open(true);
    }

    /** Trata as teclas na captura: o ClutterText consome algumas antes de emitir sinais. */
    vfunc_captured_event(event) {
        if (event.type() !== Clutter.EventType.KEY_PRESS)
            return Clutter.EVENT_PROPAGATE;
        return this._onKey(event) || this._content?.onKey?.(event) ? Clutter.EVENT_STOP : Clutter.EVENT_PROPAGATE;
    }

    _onKey(event) {
        const symbol = Clutter.keyval_to_lower?.(event.get_key_symbol()) ?? event.get_key_symbol();
        const state = event.get_state();
        const control = (state & Clutter.ModifierType.CONTROL_MASK) !== 0;
        const shift = (state & Clutter.ModifierType.SHIFT_MASK) !== 0;
        if (symbol === Clutter.KEY_Escape) {
            if (this._titleEntry.visible)
                this._finishTitle(false);
            this.stopEditing();
            return true;
        }
        if (!control || (state & Clutter.ModifierType.MOD1_MASK) !== 0)
            return false;
        const {id} = this.note;
        const lower = symbol >= 65 && symbol <= 90 ? symbol + 32 : symbol;
        const actions = {
            [Clutter.KEY_z]: () => this.client.send(shift ? 'Redo' : 'Undo', '(s)', [id]),
            [Clutter.KEY_d]: () => this.client.send('DuplicateNote', '(s)', [id]),
            [Clutter.KEY_n]: () => this.layer.newNote(),
            [Clutter.KEY_w]: () => this.client.send('CloseNote', '(s)', [id]),
        };
        if (!actions[lower])
            return false;
        this.flush();
        actions[lower]();
        return true;
    }

    // Mover e redimensionar

    rect() {
        return {
            x: Math.round(this.x), y: Math.round(this.y),
            width: Math.round(this.width), height: Math.round(this.height),
        };
    }

    setRect({x, y, width, height}) {
        this.set_position(x, y);
        this.set_size(width, height);
        this.placed = true;
    }

    collapsedHeight() {
        return HEADER_HEIGHT;
    }

    _edgesAt(event) {
        if (this.note.is_locked)
            return [];
        const [stageX, stageY] = event.get_coords();
        const [ok, x, y] = this.transform_stage_point(stageX, stageY);
        if (!ok)
            return [];
        const grip = event.type() !== Clutter.EventType.LEAVE &&
            x > this.width - 16 && y > this.height - 16 && !this.note.is_collapsed;
        const edges = [];
        if (x > this.width - EDGE || grip)
            edges.push('right');
        else if (x < EDGE)
            edges.push('left');
        if ((y > this.height - EDGE || grip) && !this.note.is_collapsed)
            edges.push('bottom');
        return edges;
    }

    /**
     * Desde o GNOME 49 botões e campos usam gestos, que não interrompem o evento:
     * sem esta verificação, clicar neles também começaria a arrastar a nota.
     */
    _isInteractive(actor) {
        for (; actor && actor !== this; actor = actor.get_parent()) {
            if (actor instanceof St.Button || actor instanceof St.Entry)
                return true;
        }
        return false;
    }

    vfunc_button_press_event(event) {
        const button = event.get_button();
        if (button === Clutter.BUTTON_PRIMARY &&
            this._isInteractive(global.stage.get_event_actor(event)))
            return Clutter.EVENT_PROPAGATE;
        if (button === Clutter.BUTTON_SECONDARY) {
            this.openMenu();
            return Clutter.EVENT_STOP;
        }
        if (button !== Clutter.BUTTON_PRIMARY)
            return Clutter.EVENT_PROPAGATE;
        const [x, y] = event.get_coords();
        const edges = this._edgesAt(event);
        const now = event.get_time();
        const [ok, , localY] = this.transform_stage_point(x, y);
        const inHeader = ok && localY <= HEADER_HEIGHT;
        if (inHeader && edges.length === 0 && now - (this._lastPress ?? 0) < 400) {
            this._lastPress = 0;
            this.editTitle();
            return Clutter.EVENT_STOP;
        }
        this._lastPress = inHeader ? now : 0;
        this.stopEditing();
        this.layer.raise(this);
        if (this.note.is_locked)
            return Clutter.EVENT_STOP;
        this._drag = {x, y, edges, rect: this.rect(), moved: false, grab: global.stage.grab(this)};
        this.interacting = true;
        return Clutter.EVENT_STOP;
    }

    vfunc_motion_event(event) {
        if (!this._drag) {
            setCursor(this, CURSORS[this._edgesAt(event).join(',')] ?? 'DEFAULT');
            return Clutter.EVENT_PROPAGATE;
        }
        const [x, y] = event.get_coords();
        const [dx, dy] = [x - this._drag.x, y - this._drag.y];
        if (!this._drag.moved && Math.hypot(dx, dy) < 4)
            return Clutter.EVENT_STOP;
        this._drag.moved = true;
        const {rect, edges} = this._drag;
        if (edges.length > 0) {
            this.setRect(this.layer.resized(this, rect, edges, dx, dy));
        } else {
            setCursor(this, 'GRABBING');
            this.setRect(this.layer.snap(this, {...rect, x: rect.x + dx, y: rect.y + dy}, x, y));
        }
        return Clutter.EVENT_STOP;
    }

    vfunc_button_release_event() {
        if (!this._drag)
            return Clutter.EVENT_PROPAGATE;
        this._endDrag();
        return Clutter.EVENT_STOP;
    }

    _endDrag() {
        const {grab, moved, edges} = this._drag;
        grab.dismiss();
        this._drag = null;
        this.interacting = false;
        setCursor(this, 'DEFAULT');
        if (moved)
            this.layer.commit(this, {sized: edges.length > 0});
        this._syncControls();
    }

    _onDestroy() {
        this.flush();
        this._drag?.grab.dismiss();
        this._drag = null;
        if (this._focusToken)
            global.stage.disconnectObject(this._focusToken);
        global.focus_manager.remove_group(this);
        this._menu?.destroy();
        this._menu = null;
    }
});
