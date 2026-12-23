// Indicador discreto na barra superior.
import GObject from 'gi://GObject';
import St from 'gi://St';

import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

import {assetIcon} from './widgets.js';

export const Indicator = GObject.registerClass(
class AMargemIndicator extends PanelMenu.Button {
    _init(assets, actions) {
        super._init(0.5, 'À Margem');
        this.add_style_class_name('a-margem-panel-button');
        // A caixa e as classes seguem os demais indicadores; sem elas, o tema soma 24 px vazios.
        const box = new St.BoxLayout({style_class: 'panel-status-indicators-box'});
        box.add_child(new St.Icon({
            gicon: assetIcon(assets, 'a-margem-symbolic'),
            style_class: 'system-status-icon a-margem-panel-icon',
        }));
        this.add_child(box);
        this.menu.addAction('Nova nota', actions.newNote);
        this.menu.addAction('Nota com o texto copiado', actions.fromClipboard);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._visibility = new PopupMenu.PopupSwitchMenuItem('Mostrar notas', true);
        this._visibility.connect('toggled', (_item, visible) => actions.setVisible(visible));
        this.menu.addMenuItem(this._visibility);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this.menu.addAction('Abrir a central', actions.openCentral);
        this.menu.addAction('Encerrar o aplicativo', actions.quit);
    }

    setNotesVisible(visible) {
        this._visibility.setToggleState(visible);
    }
});
