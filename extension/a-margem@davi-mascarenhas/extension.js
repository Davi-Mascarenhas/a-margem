import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Config from 'resource:///org/gnome/shell/misc/config.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Client} from './client.js';
import {Indicator} from './indicator.js';
import {NoteLayer} from './layer.js';
import {FloatingWindows} from './windows.js';

const START = {start: true};

export default class AMargemExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._client = new Client({
            info: {shell: Config.PACKAGE_VERSION, version: this.metadata['version-name']},
            connected: () => this._load(),
            disconnected: () => this._unload(),
            signal: (name, ...values) => this._onSignal(name, values),
        });
        this._layer = new NoteLayer(this._client, this.path);
        this._layer.newNote = () => this._newNote();
        this._windows = new FloatingWindows(this._client, this._layer);

        this._actions = {
            newNote: () => this._newNote(),
            fromClipboard: () => this._fromClipboard(),
            setVisible: visible => this._ask('SetNotesVisible', '(b)', [visible]),
            openCentral: () => this._ask('OpenCentral'),
            quit: () => this._quit(),
        };
        const shortcuts = {
            'new-note': this._actions.newNote,
            'new-note-from-clipboard': this._actions.fromClipboard,
            'toggle-notes': () => this._ask('ToggleNotesVisible'),
            'open-central': this._actions.openCentral,
        };
        this._shortcuts = Object.keys(shortcuts);
        for (const name of this._shortcuts) {
            Main.wm.addKeybinding(name, this._settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
                Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW, shortcuts[name]);
        }
        this._settings.connectObject('changed::show-indicator', () => this._syncIndicator(), this);
    }

    disable() {
        for (const name of this._shortcuts)
            Main.wm.removeKeybinding(name);
        this._settings.disconnectObject(this);
        this._indicator?.destroy();
        this._windows.destroy();
        this._layer.destroy();
        this._client.destroy();
        this._indicator = this._windows = this._layer = this._client = null;
        this._settings = this._actions = this._shortcuts = null;
        this._focusWhenReady = null;
    }

    /** Acompanha o processo: sem o aplicativo em execução, não há indicador. */
    _syncIndicator() {
        const wanted = this._client.running && this._settings.get_boolean('show-indicator');
        if (wanted && !this._indicator) {
            this._indicator = new Indicator(this.path, this._actions);
            this._indicator.setNotesVisible(!this._layer.settings.notes_hidden);
            Main.panel.addToStatusArea(this.uuid, this._indicator);
        } else if (!wanted) {
            this._indicator?.destroy();
            this._indicator = null;
        }
    }

    // Dados vindos do aplicativo

    async _load() {
        const [settings, notes, windows] = await Promise.all([
            this._client.call('GetSettings'),
            this._client.call('ListNotes', '(s)', ['visible']),
            this._client.call('ListWindows'),
        ]);
        // A extensão pode ter sido desligada enquanto as respostas chegavam.
        if (!this._layer)
            return;
        this._applySettings(JSON.parse(settings));
        this._syncIndicator();
        this._layer.reset(JSON.parse(notes));
        this._windows.setNotes(JSON.parse(windows));
        this._focusPending();
    }

    _unload() {
        if (!this._layer)
            return;
        this._syncIndicator();
        this._layer.clear();
        this._windows.setNotes({});
    }

    _applySettings(settings) {
        this._layer.setSettings(settings);
        this._indicator?.setNotesVisible(!settings.notes_hidden);
    }

    _onSignal(name, values) {
        if (!this._layer || !this._client.running)
            return;
        switch (name) {
        case 'NoteUpdated':
            this._layer.update(JSON.parse(values[1]));
            this._focusPending();
            break;
        case 'NoteDeleted':
            this._layer.remove(values[0]);
            break;
        case 'NotesChanged':
            this._load().catch(error => console.warn(`À Margem: ${error.message}`));
            break;
        case 'SettingsChanged':
            this._applySettings(JSON.parse(values[0]));
            break;
        case 'WindowsChanged':
            this._windows.setNotes(JSON.parse(values[0]));
            break;
        }
    }

    /** Nunca inicia o aplicativo; se ele fechar antes de responder, não há o que avisar. */
    async _quit() {
        await this._layer.flush();
        this._client?.send('Quit');
    }

    // Ações do usuário: iniciam o aplicativo se ele estiver fechado

    async _ask(method, signature = null, values = []) {
        try {
            return await this._client.call(method, signature, values, START);
        } catch (error) {
            console.warn(`À Margem: ${error.message}`);
            Main.notify('À Margem', 'Não foi possível falar com o aplicativo. Verifique se ele está instalado.');
            return null;
        }
    }

    async _newNote() {
        this._focusWhenReady = await this._ask('CreateNote', '(s)', ['{}']);
        this._focusPending();
    }

    _fromClipboard() {
        St.Clipboard.get_default().get_text(St.ClipboardType.CLIPBOARD, async (_clipboard, text) => {
            if (!text?.trim()) {
                Main.notify('À Margem', 'Não há texto copiado para criar uma nota.');
                return;
            }
            this._focusWhenReady = await this._ask('CreateNoteFromClipboard', '(s)', [text]);
            this._focusPending();
        });
    }

    /** A resposta da criação e o sinal com a nota podem chegar em qualquer ordem. */
    _focusPending() {
        const id = this._focusWhenReady;
        if (!id || !this._layer?.has(id))
            return;
        this._focusWhenReady = null;
        // Coberta por uma janela ou oculta, a nota fica onde está e é escrita no mural.
        if (!this._layer.edit(id))
            this._writeInMural(id);
    }

    async _writeInMural(id) {
        const path = await this._ask('EditNote', '(s)', [id]);
        if (path)
            this._windows?.activate(path);
    }
}
