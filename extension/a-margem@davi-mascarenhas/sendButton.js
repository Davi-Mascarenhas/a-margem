// Seta que leva uma cópia da nota ao Entrelinhas.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {assetIcon} from './widgets.js';

const EXPAND = 160;
const SENT_TIME = 1800;
// O aplicativo espera o Entrelinhas confirmar a abertura, que pode incluir iniciá-lo.
const TIMEOUT = 45000;
const LABELS = {idle: 'Entrelinhas', sending: 'Abrindo…', opened: 'Aberta no Entrelinhas'};
const FAILURES = {
    failed: 'Não foi possível abrir a nota no Entrelinhas.',
    unconfirmed: 'O Entrelinhas não confirmou a abertura da nota. Confira se há alguma mensagem ' +
        'esperando por você lá.',
};

/** Em repouso, só o ícone; com o ponteiro ou o foco do teclado, também o nome. */
export const SendButton = GObject.registerClass(
class AMargemSendButton extends St.Button {
    _init(owner) {
        super._init({
            style_class: 'a-margem-button a-margem-send', can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._owner = owner;
        this._icon = new St.Icon({style_class: 'a-margem-icon', y_align: Clutter.ActorAlign.CENTER});
        this._label = new St.Label({
            style_class: 'a-margem-send-label', y_align: Clutter.ActorAlign.CENTER, visible: false,
        });
        const box = new St.BoxLayout();
        box.add_child(this._icon);
        box.add_child(this._label);
        this.set_child(box);
        this._setState('idle');
        this.connect('clicked', () => this._send());
        this.connect('notify::hover', () => this.sync());
        this.connect('key-focus-in', () => this.sync());
        this.connect('key-focus-out', () => this.sync());
        this.connect('destroy', () => {
            this._destroyed = true;
            this._stopTimer();
        });
    }

    get busy() {
        return this._state !== 'idle';
    }

    _setState(state) {
        this._state = state;
        if (state === 'opened')
            this._icon.icon_name = 'object-select-symbolic';
        else
            this._icon.gicon = assetIcon(this._owner.layer.assets, 'a-margem-send-symbolic');
        this._label.text = LABELS[state];
        // Quem cede espaço é o título; só em notas muito estreitas o rótulo também encurta.
        this._label.clutter_text.ellipsize = this._owner.note.width < 250 ? 3 : 0;
        this.accessible_name = state === 'idle' ? 'Levar ao Entrelinhas' : LABELS[state];
        this.sync();
    }

    sync() {
        const {accent, accent_text: ink, animations} = this._owner.layer.settings;
        const expanded = this.busy || this.hover || this.has_key_focus();
        const style = expanded ? `background-color: ${accent}; color: ${ink};` : '';
        if ((this.get_style() ?? '') !== style)
            this.set_style(style);
        if (expanded === Boolean(this._expanded))
            return;
        this._expanded = expanded;
        this._label.remove_all_transitions();
        this._label.show();
        this._label.width = -1;
        const [, natural] = this._label.get_preferred_width(-1);
        this._label.width = expanded ? 0 : natural;
        this._label.ease({
            width: expanded ? natural : 0,
            duration: animations ? EXPAND : 0,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
                this._label.visible = expanded;
                this._label.width = -1;
            },
        });
    }

    async _send() {
        if (this._state === 'sending')
            return;
        this._stopTimer();
        this._setState('sending');
        const {client, note} = this._owner;
        let outcome = 'failed';
        try {
            await this._owner.flush();
            outcome = await client.call('SendToEntrelinhas', '(s)', [note.id], {timeout: TIMEOUT});
        } catch (error) {
            // Sem conteúdo da nota no registro.
            console.warn(`À Margem: ${error.message}`);
        }
        if (outcome !== 'opened')
            Main.notify('À Margem', FAILURES[outcome] ?? FAILURES.failed);
        if (this._destroyed)
            return;
        this._setState(outcome === 'opened' ? 'opened' : 'idle');
        if (outcome === 'opened') {
            this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, SENT_TIME, () => {
                this._timer = 0;
                this._setState('idle');
                this._owner.syncSend();
                return GLib.SOURCE_REMOVE;
            });
        }
        this._owner.syncSend();
    }

    _stopTimer() {
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
    }
});
