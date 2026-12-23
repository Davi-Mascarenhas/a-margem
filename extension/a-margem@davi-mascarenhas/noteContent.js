// Corpo de cada tipo de nota. Todos oferecem `actor` e `update(note)`.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {focusEnd, iconButton, paintEntry, scrollView, textEntry, verticalBox} from './widgets.js';

const SAFE_URL = /^(https?|mailto|ftp|sftp|tel|geo|magnet):/i;

/** Translúcido para o caractere sob o bloco continuar legível. */
function blockCaret(ink) {
    const channels = [1, 3, 5].map(start => parseInt(ink.slice(start, start + 2), 16));
    return `caret-color: rgba(${channels.join(', ')}, 0.45);`;
}

const newId = () => GLib.uuid_string_random().replaceAll('-', '').slice(0, 12);

export function createContent(owner) {
    const {kind, data} = owner.note;
    switch (kind) {
    case 'checklist': return new ChecklistContent(owner);
    case 'image': return new ImageContent(owner);
    case 'links': return new LinksContent(owner);
    case 'countdown': return new CountdownContent(owner);
    case 'code': return new RenderedContent(owner);
    case 'markdown': return data.preview ? new RenderedContent(owner) : new TextContent(owner);
    default: return new TextContent(owner);
    }
}

/** Mantém o cursor visível enquanto o texto cresce além da nota. */
function followCursor(scroll, entry) {
    entry.clutter_text.connect('cursor-changed', () => {
        if (!entry.clutter_text.has_key_focus())
            return;
        const {origin, size} = entry.clutter_text.get_cursor_rect();
        const adjustment = scroll.vadjustment;
        const top = entry.y + entry.clutter_text.y + origin.y;
        if (top < adjustment.value)
            adjustment.value = top;
        else if (top + size.height > adjustment.value + adjustment.page_size)
            adjustment.value = top + size.height - adjustment.page_size;
    });
}

class TextContent {
    constructor(owner) {
        this._owner = owner;
        this._entry = textEntry({
            hint: owner.note.kind === 'reminder' ? 'Do que você quer lembrar?' : 'Escreva algo…',
        });
        const box = verticalBox({x_expand: true, y_expand: true, reactive: true});
        box.add_child(this._entry);
        // O espaço vazio abaixo do texto também leva à escrita.
        box.connect('button-press-event', (_actor, event) => {
            if (event.get_button() !== Clutter.BUTTON_PRIMARY)
                return Clutter.EVENT_PROPAGATE;
            this.focus();
            return Clutter.EVENT_STOP;
        });
        this.actor = scrollView(box);
        followCursor(this.actor, this._entry);
        this._entry.clutter_text.connect('text-changed', () => {
            if (!this._loading)
                owner.save({body: this._entry.get_text()});
        });
    }

    update(note) {
        const text = this._entry.clutter_text;
        const block = note.style === 'terminal' ? note.data.block_cursor !== false
            : note.style === 'atmosphere' && this._owner.layer.settings.cursor === 'block';
        paintEntry(this._entry, note.look, block ? blockCaret(note.look.ink) : '');
        text.cursor_size = block ? Math.max(6, Math.round(note.font_size * 0.6)) : -1;
        const align = {center: 1, right: 2}[note.align] ?? 0;
        if (text.line_alignment !== align)
            text.line_alignment = align;
        // Digitação ainda não enviada vence o eco de uma gravação anterior.
        if (this._owner.hasPending || note.body === this._entry.get_text())
            return;
        const cursor = text.cursor_position;
        this._loading = true;
        this._entry.set_text(note.body);
        this._loading = false;
        text.cursor_position = Math.min(cursor, note.body.length);
        text.selection_bound = text.cursor_position;
    }

    onKey(event) {
        const text = this._entry.clutter_text;
        const symbol = event.get_key_symbol();
        if (!text.has_key_focus())
            return false;
        // O St.Entry reserva o Enter para "ativar", mesmo em campos de várias linhas.
        if (symbol === Clutter.KEY_Return || symbol === Clutter.KEY_KP_Enter)
            this._insert('\n');
        else if (symbol === Clutter.KEY_Tab && this._owner.note.kind === 'code')
            this._insert('    ');
        else
            return false;
        return true;
    }

    _insert(value) {
        const text = this._entry.clutter_text;
        text.delete_selection();
        text.insert_text(value, text.cursor_position);
    }

    setActive(active) {
        // A dica só aparece durante a interação, para o repouso ficar limpo.
        const hint = this._entry.get_hint_actor?.();
        if (hint)
            hint.opacity = active ? 150 : 0;
    }

    focus() {
        focusEnd(this._entry);
    }
}

/** Código realçado e Markdown formatado; um clique abre a edição em texto simples. */
class RenderedContent {
    constructor(owner) {
        this._owner = owner;
        this.actor = new St.Widget({
            layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true,
        });
        this._label = new St.Label({x_expand: true});
        this._label.clutter_text.set({line_wrap: true, line_wrap_mode: 2, ellipsize: 0, use_markup: true});
        const box = verticalBox({x_expand: true, y_expand: true, reactive: true});
        box.add_child(this._label);
        box.connect('button-press-event', (_actor, event) => {
            if (event.get_button() !== Clutter.BUTTON_PRIMARY)
                return Clutter.EVENT_PROPAGATE;
            this.focus();
            return Clutter.EVENT_STOP;
        });
        this._view = scrollView(box);
        this._editor = new TextContent(owner);
        this._editor.actor.hide();
        this._editor._entry.clutter_text.connect('key-focus-out', () => this._showEditor(false));
        this.actor.add_child(this._view);
        this.actor.add_child(this._editor.actor);
        if (owner.note.kind === 'code') {
            this._copy = iconButton('edit-copy-symbolic', 'Copiar código', () => {
                St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, owner.note.body);
                this._copy.child.icon_name = 'object-select-symbolic';
                this._copySource ??= GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1200, () => {
                    this._copySource = null;
                    this._copy.child.icon_name = 'edit-copy-symbolic';
                    return GLib.SOURCE_REMOVE;
                });
            }, {
                opacity: 0, x_expand: true, y_expand: true,
                x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.END,
            });
            this.actor.add_child(this._copy);
            this.actor.connect('destroy', () => {
                if (this._copySource)
                    GLib.source_remove(this._copySource);
            });
        }
    }

    update(note) {
        this._editor.update(note);
        this._label.clutter_text.set_markup(note.markup ||
            '<span alpha="60%">Clique para escrever…</span>');
    }

    setActive(active) {
        this._editor.setActive(active);
        if (this._copy)
            this._copy.opacity = active && this._owner.note.body ? 255 : 0;
    }

    onKey(event) {
        return this._editor.onKey(event);
    }

    _showEditor(editing) {
        this._view.visible = !editing;
        this._editor.actor.visible = editing;
    }

    focus() {
        this._showEditor(true);
        this._editor.focus();
    }
}

class ChecklistContent {
    constructor(owner) {
        this._owner = owner;
        this._rows = new Map();
        this.actor = verticalBox({x_expand: true, y_expand: true, style_class: 'a-margem-rows'});
        this._progress = new St.Widget({
            style_class: 'a-margem-progress', x_expand: true, y_expand: false,
        });
        this._progress.layout_manager = new Clutter.BinLayout();
        this._bar = new St.Widget({x_expand: true, y_expand: true});
        this._progress.add_child(this._bar);
        this._box = verticalBox({x_expand: true, style_class: 'a-margem-rows'});
        this._add = textEntry({hint: 'Adicionar item', multiline: false});
        this._add.clutter_text.connect('activate', () => this._append());
        this._add.clutter_text.connect('key-focus-out', () => this._append());
        const column = verticalBox({x_expand: true, style_class: 'a-margem-rows'});
        column.add_child(this._box);
        column.add_child(this._add);
        this._scroll = scrollView(column);
        this.actor.add_child(this._progress);
        this.actor.add_child(this._scroll);
    }

    get _items() {
        return this._owner.note.data.items ?? [];
    }

    _save(items, now = false) {
        const data = {...this._owner.note.data, items};
        this._owner.note.data = data;
        this._owner.save({data}, now);
    }

    _append() {
        const text = this._add.get_text().trim();
        if (!text)
            return;
        this._add.set_text('');
        this._save([...this._items, {id: newId(), text, done: false}], true);
    }

    commit() {
        this._append();
    }

    update(note) {
        if (this._owner.hasPending)
            return;
        const {items = [], hide_done: hide, show_progress: progress = true} = note.data;
        const shown = items.filter(item => !(hide && item.done));
        const ids = new Set(shown.map(item => item.id));
        for (const [id, row] of this._rows) {
            if (!ids.has(id)) {
                row.actor.destroy();
                this._rows.delete(id);
            }
        }
        for (const [index, item] of shown.entries()) {
            let row = this._rows.get(item.id);
            if (!row) {
                row = new ChecklistRow(this, item);
                this._rows.set(item.id, row);
                this._box.add_child(row.actor);
            }
            this._box.set_child_at_index(row.actor, index);
            row.update(item, note.look);
        }
        paintEntry(this._add, note.look);
        this._progress.visible = progress && items.length > 0;
        this._bar.scale_x = items.length ? items.filter(item => item.done).length / items.length : 0;
        this._bar.set_style(`background-color: ${note.look.secondary}; border-radius: 2px;`);
        if (this._focusNext && this._rows.has(this._focusNext)) {
            this._rows.get(this._focusNext).focus();
            this._focusNext = null;
        }
    }

    setActive(active) {
        this._add.opacity = active || this._items.length === 0 ? 170 : 0;
    }

    focus() {
        this._add.clutter_text.grab_key_focus();
    }

    onKey(event) {
        return [...this._rows.values()].find(row => row.focused)?.onKey(this, event) ?? false;
    }

    edit(id, text) {
        this._save(this._items.map(item => item.id === id ? {...item, text} : item));
    }

    toggle(id) {
        this._owner.flush();
        this._owner.client.send('ToggleItem', '(ss)', [this._owner.note.id, id]);
    }

    remove(id) {
        const index = this._items.findIndex(item => item.id === id);
        this._focusNext = this._items[index - 1]?.id ?? null;
        this._save(this._items.filter(item => item.id !== id), true);
    }

    insertAfter(id) {
        const items = [...this._items];
        const item = {id: newId(), text: '', done: false};
        items.splice(items.findIndex(entry => entry.id === id) + 1, 0, item);
        this._focusNext = item.id;
        this._save(items, true);
    }

    move(id, offset) {
        const items = [...this._items];
        const index = items.findIndex(item => item.id === id);
        const target = index + offset;
        if (target < 0 || target >= items.length)
            return;
        items.splice(target, 0, ...items.splice(index, 1));
        this._focusNext = id;
        this._save(items, true);
    }
}

class ChecklistRow {
    constructor(list, item) {
        this.id = item.id;
        this.actor = new St.BoxLayout({
            style_class: 'a-margem-row', x_expand: true, reactive: true, track_hover: true,
        });
        this._check = new St.Button({
            style_class: 'a-margem-check', can_focus: true, toggle_mode: false,
            y_align: Clutter.ActorAlign.START, accessible_name: 'Concluir item',
        });
        this._check.connect('clicked', () => list.toggle(this.id));
        this._entry = textEntry({text: item.text});
        const text = this._entry.clutter_text;
        text.connect('text-changed', () => {
            if (!this._loading)
                list.edit(this.id, this._entry.get_text().replaceAll('\n', ' '));
        });
        const remove = iconButton('window-close-symbolic', 'Remover item', () => list.remove(this.id),
            {opacity: 0});
        this.actor.connect('notify::hover', () => (remove.opacity = this.actor.hover ? 160 : 0));
        this.actor.add_child(this._check);
        this.actor.add_child(this._entry);
        this.actor.add_child(remove);
    }

    get focused() {
        return this._entry.clutter_text.has_key_focus();
    }

    onKey(list, event) {
        const symbol = event.get_key_symbol();
        const alt = (event.get_state() & Clutter.ModifierType.MOD1_MASK) !== 0;
        if (symbol === Clutter.KEY_Return || symbol === Clutter.KEY_KP_Enter)
            list.insertAfter(this.id);
        else if (symbol === Clutter.KEY_BackSpace && this._entry.get_text() === '')
            list.remove(this.id);
        else if (alt && symbol === Clutter.KEY_Up)
            list.move(this.id, -1);
        else if (alt && symbol === Clutter.KEY_Down)
            list.move(this.id, 1);
        else
            return false;
        return true;
    }

    update(item, look) {
        this._check.set_style(`border-color: ${look.secondary};${
            item.done ? `background-color: ${look.secondary};` : ''}`);
        this._check.set_child(item.done ? new St.Icon({
            icon_name: 'object-select-symbolic', style_class: 'a-margem-check-icon',
            style: `color: ${look.background};`,
        }) : null);
        this._check.accessible_name = item.done ? 'Reabrir item' : 'Concluir item';
        this._entry.set_style(item.done
            ? `color: ${look.secondary}; text-decoration: line-through;` : `color: ${look.ink};`);
        if (this._entry.get_text() !== item.text) {
            this._loading = true;
            this._entry.set_text(item.text);
            this._loading = false;
        }
    }

    focus() {
        focusEnd(this._entry);
    }
}

class ImageContent {
    constructor(owner) {
        this._owner = owner;
        this.actor = verticalBox({x_expand: true, y_expand: true});
        this._image = new St.Widget({style_class: 'a-margem-image', x_expand: true, y_expand: true});
        this._empty = new St.Button({
            label: 'Escolher imagem', style_class: 'a-margem-chip', can_focus: true,
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER,
            x_expand: true, y_expand: true,
        });
        this._empty.connect('clicked', () => owner.openWindow());
        this._caption = new St.Label({x_align: Clutter.ActorAlign.CENTER});
        for (const child of [this._image, this._empty, this._caption])
            this.actor.add_child(child);
    }

    update(note) {
        const path = note.image_path;
        this._image.visible = Boolean(path);
        this._empty.visible = !path;
        if (path && path !== this._path) {
            // O cache de texturas do St carrega o arquivo fora do laço principal.
            const uri = Gio.File.new_for_path(path).get_uri();
            this._image.set_style(`background-image: url("${uri}");`);
        }
        this._path = path;
        this._caption.text = note.body;
        this._caption.visible = Boolean(note.body);
    }
}

class LinksContent {
    constructor(owner) {
        this._owner = owner;
        this._box = verticalBox({x_expand: true, style_class: 'a-margem-rows'});
        this._add = textEntry({hint: 'Colar um endereço', multiline: false});
        this._add.clutter_text.connect('activate', () => this._append());
        const column = verticalBox({x_expand: true, style_class: 'a-margem-rows'});
        column.add_child(this._box);
        column.add_child(this._add);
        this.actor = scrollView(column);
    }

    _append() {
        const url = this._add.get_text().trim();
        if (!url)
            return Promise.resolve();
        const data = {...this._owner.note.data};
        data.links = [...data.links ?? [], {id: newId(), title: '', url}];
        // O aplicativo confere o endereço; se recusar, o texto continua no campo.
        return this._owner.client.call('UpdateNote', '(ss)', [this._owner.note.id, JSON.stringify({data})])
            .then(() => this._add.set_text(''))
            .catch(() => this._add.clutter_text.set_selection(0, -1));
    }

    commit() {
        return this._append();
    }

    update(note) {
        paintEntry(this._add, note.look);
        this._box.destroy_all_children();
        for (const link of note.data.links ?? []) {
            const row = new St.BoxLayout({
                style_class: 'a-margem-row', x_expand: true, x_align: Clutter.ActorAlign.FILL,
            });
            row.add_child(new St.Icon({
                icon_name: 'web-browser-symbolic', style_class: 'a-margem-icon',
                y_align: Clutter.ActorAlign.CENTER,
            }));
            row.add_child(new St.Label({
                text: link.title || link.url.replace(/^https?:\/\/(www\.)?/, ''),
                y_align: Clutter.ActorAlign.CENTER, x_expand: true,
            }));
            const button = new St.Button({
                child: row, style_class: 'a-margem-link', can_focus: true, x_expand: true,
                accessible_name: `Abrir ${link.title || link.url}`,
            });
            button.connect('clicked', () => {
                if (SAFE_URL.test(link.url)) {
                    Gio.AppInfo.launch_default_for_uri_async(link.url,
                        global.create_app_launch_context(0, -1), null, null);
                }
            });
            this._box.add_child(button);
        }
    }

    setActive(active) {
        this._add.opacity = active || !this._owner.note.data.links?.length ? 170 : 0;
    }

    focus() {
        this._add.clutter_text.grab_key_focus();
    }
}

class CountdownContent {
    constructor(owner) {
        this._owner = owner;
        this.actor = verticalBox({x_expand: true, y_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._units = new St.BoxLayout({
            style_class: 'a-margem-units', x_expand: true, x_align: Clutter.ActorAlign.CENTER,
        });
        this._event = new St.Label({x_align: Clutter.ActorAlign.CENTER});
        this._empty = new St.Button({
            label: 'Escolher data', style_class: 'a-margem-chip', can_focus: true,
            x_align: Clutter.ActorAlign.CENTER,
        });
        this._empty.connect('clicked', () => owner.openWindow());
        for (const child of [this._units, this._event, this._empty])
            this.actor.add_child(child);
        this.actor.connect('destroy', () => this._stop());
        // Fora da tela não há motivo para acordar a cada minuto.
        this.actor.connect('notify::mapped', () => this._tick());
    }

    update(note) {
        this._note = note;
        this._event.text = note.body;
        this._event.visible = Boolean(note.body);
        this._empty.visible = !note.data.target;
        this._tick();
    }

    _stop() {
        if (this._source)
            GLib.source_remove(this._source);
        this._source = 0;
    }

    _tick() {
        this._stop();
        this._units.destroy_all_children();
        const {target, show_days: days = true, show_hours: hours = true, show_minutes: minutes = true} =
            this._note?.data ?? {};
        if (!target)
            return;
        const remaining = new Date(target).getTime() - Date.now();
        const {look, font_size: size} = this._note;
        if (remaining <= 0) {
            this._units.add_child(new St.Label({
                text: 'Chegou o momento', style: `font-size: ${size + 4}px; font-weight: 700;`,
            }));
            return;
        }
        let left = Math.ceil(remaining / 60000);
        const units = [
            [days || !(hours || minutes), 1440, 'dia', 'dias'],
            [hours, 60, 'hora', 'horas'],
            [minutes, 1, 'min', 'min'],
        ];
        for (const [enabled, length, one, many] of units) {
            if (!enabled)
                continue;
            const amount = Math.floor(left / length);
            left %= length;
            const unit = verticalBox();
            unit.add_child(new St.Label({
                text: String(amount), style_class: 'a-margem-unit-number',
                style: `font-size: ${Math.round(size * 2.4)}px;`, x_align: Clutter.ActorAlign.CENTER,
            }));
            unit.add_child(new St.Label({
                text: amount === 1 ? one : many, x_align: Clutter.ActorAlign.CENTER,
                style: `font-size: ${Math.max(11, size - 2)}px; color: ${look.secondary};`,
            }));
            this._units.add_child(unit);
        }
        if (!this.actor.mapped)
            return;
        // Acorda no instante exato em que o minuto exibido muda.
        const delay = remaining % 60000 || 60000;
        this._source = GLib.timeout_add(GLib.PRIORITY_DEFAULT_IDLE, delay + 20, () => {
            this._source = 0;
            this._tick();
            return GLib.SOURCE_REMOVE;
        });
    }
}
