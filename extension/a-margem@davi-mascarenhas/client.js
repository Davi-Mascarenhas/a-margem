// Cliente D-Bus assíncrono: nenhuma chamada bloqueia o Shell.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const NAME = 'io.github.bitdevy.AMargem';
const PATH = '/io/github/bitdevy/AMargem';
const SHELL_NAME = `${NAME}.Shell`;
const TIMEOUT = 5000;

export class Client {
    constructor({info, connected, disconnected, signal}) {
        this._connected = connected;
        this._disconnected = disconnected;
        this._info = info;
        this._cancellable = new Gio.Cancellable();
        // O aplicativo observa este nome para saber quando a extensão é desligada.
        this._owner = Gio.bus_own_name_on_connection(Gio.DBus.session, SHELL_NAME,
            Gio.BusNameOwnerFlags.NONE, null, null);
        this._subscription = Gio.DBus.session.signal_subscribe(NAME, NAME, null, PATH, null,
            Gio.DBusSignalFlags.NONE,
            (_bus, _sender, _path, _iface, name, parameters) =>
                signal(name, ...parameters.recursiveUnpack()));
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, NAME, Gio.BusNameWatcherFlags.NONE,
            () => this._register().catch(error => this._report(error)),
            () => {
                this.running = false;
                this._disconnected();
            });
        this.running = false;
    }

    async _register() {
        await this.call('RegisterShell', '(s)', [JSON.stringify({...this._info, name: SHELL_NAME})]);
        this.running = true;
        await this._connected();
    }

    /** `start` permite que o D-Bus inicie o aplicativo, só em pedidos do usuário. */
    call(method, signature = null, values = [], {start = false, timeout = TIMEOUT} = {}) {
        return new Promise((resolve, reject) => {
            Gio.DBus.session.call(NAME, PATH, NAME, method,
                signature ? new GLib.Variant(signature, values) : null, null,
                start ? Gio.DBusCallFlags.NONE : Gio.DBusCallFlags.NO_AUTO_START,
                start ? 20000 : timeout, this._cancellable,
                (connection, result) => {
                    try {
                        resolve(connection.call_finish(result).recursiveUnpack()[0]);
                    } catch (error) {
                        reject(error);
                    }
                });
        });
    }

    /** Falhas vão só para o registro, sem conteúdo das notas; a promessa nunca é rejeitada. */
    send(...args) {
        return this.call(...args).catch(error => this._report(error));
    }

    update(id, changes) {
        return this.send('UpdateNote', '(ss)', [id, JSON.stringify(changes)]);
    }

    _report(error) {
        if (!error.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
            console.warn(`À Margem: ${error.message}`);
    }

    destroy() {
        this._cancellable.cancel();
        Gio.bus_unwatch_name(this._watch);
        Gio.DBus.session.signal_unsubscribe(this._subscription);
        Gio.bus_unown_name(this._owner);
    }
}
