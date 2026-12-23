// Menu de contexto de uma nota.
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const COLORS = [
    ['#FFF0B8', 'Amarelo manteiga'], ['#DCEBD5', 'Verde sálvia'], ['#DCE9F7', 'Azul névoa'],
    ['#F7DDE4', 'Rosa antigo'], ['#E7DFF5', 'Lilás'], ['#F9DFC9', 'Pêssego'],
    ['#F1E9DA', 'Bege'], ['#FAFAFA', 'Branco'], ['#E7E8EB', 'Cinza'], ['#27292D', 'Grafite'],
];
const STYLES = [
    ['atmosphere', 'Atmosfera'], ['paper', 'Papel'], ['glass', 'Vidro'], ['free', 'Livre'],
    ['terminal', 'Terminal'],
];
const MODES = [
    ['desktop', 'Na área de trabalho'], ['floating', 'Em janela flutuante'],
    ['above', 'Sempre visível'],
];

export class NoteMenu extends PopupMenu.PopupMenu {
    constructor(owner, source) {
        super(source, 0.5, St.Side.TOP);
        this._owner = owner;
        this._manager = new PopupMenu.PopupMenuManager(source);
        this._manager.addMenu(this);
        Main.uiGroup.add_child(this.actor);
        this.actor.hide();
        this._build();
    }

    _update(changes) {
        this._owner.client.update(this._owner.note.id, changes);
    }

    _setData(changes) {
        this._update({data: {...this._owner.note.data, ...changes}});
    }

    _send(method) {
        this._owner.client.send(method, '(s)', [this._owner.note.id]);
    }

    _build() {
        const {note} = this._owner;
        this._addSwatches(note);
        this._addChoices('Estilo', STYLES, note.style, style => this._update({style}));
        this._addChoices('Exibir', MODES, note.display_mode, mode => this._update({display_mode: mode}));
        this.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._addSpecific(note);
        this._addSwitch('Bloquear posição', note.is_locked, is_locked => this._update({is_locked}));
        this._addSwitch('Só neste espaço de trabalho', note.workspace_index >= 0, only =>
            this._update({
                workspace_index: only ? global.workspace_manager.get_active_workspace_index() : -1,
            }));
        this._addSwitch('Favorita', note.is_favorite, is_favorite => this._update({is_favorite}));
        this.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this.addAction('Editar em janela…', () => this._owner.openWindow());
        this.addAction('Renomear', () => this._owner.editTitle());
        this.addAction('Duplicar', () => this._send('DuplicateNote'));
        this.addAction('Arquivar', () => this._update({is_archived: true}));
        this.addAction('Mover para a lixeira', () => this._send('TrashNote'));
    }

    _addSwatches(note) {
        const following = note.style === 'atmosphere';
        const item = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        const row = new St.BoxLayout({style_class: 'a-margem-swatches'});
        for (const [color, name] of COLORS) {
            const swatch = new St.Button({
                style_class: `a-margem-swatch${!following && color === note.color ? ' selected' : ''}`,
                style: `background-color: ${color};`, can_focus: true, accessible_name: name,
            });
            swatch.connect('clicked', () => {
                // A atmosfera define a própria cor; escolher uma leva a nota ao estilo Papel.
                this._update(following ? {color, style: 'paper'} : {color});
                this.close();
            });
            row.add_child(swatch);
        }
        item.add_child(row);
        this.addMenuItem(item);
    }

    _addChoices(label, choices, current, callback) {
        const submenu = new PopupMenu.PopupSubMenuMenuItem(label);
        for (const [value, text] of choices) {
            const item = submenu.menu.addAction(text, () => callback(value));
            item.setOrnament(value === current ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
        }
        this.addMenuItem(submenu);
    }

    _addSwitch(label, active, callback) {
        const item = new PopupMenu.PopupSwitchMenuItem(label, active);
        item.connect('toggled', (_item, state) => callback(state));
        this.addMenuItem(item);
    }

    _addSpecific(note) {
        if (note.kind === 'checklist') {
            this._addSwitch('Ocultar concluídos', Boolean(note.data.hide_done),
                hide_done => this._setData({hide_done}));
            this._addSwitch('Mostrar progresso', note.data.show_progress !== false,
                show_progress => this._setData({show_progress}));
        } else if (note.kind === 'markdown') {
            this._addSwitch('Ver formatado', Boolean(note.data.preview),
                preview => this._setData({preview}));
        }
    }
}
