// Pequenos blocos de interface compartilhados pelas notas.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import St from 'gi://St';

/** Caixa vertical nas versões do Shell com e sem a propriedade `orientation`. */
export function verticalBox(params = {}) {
    const box = new St.BoxLayout(params);
    if ('orientation' in box)
        box.orientation = Clutter.Orientation.VERTICAL;
    else
        box.vertical = true;
    return box;
}

export function scrollView(child, params = {}) {
    const scroll = new St.ScrollView({
        style_class: 'a-margem-scroll',
        hscrollbar_policy: St.PolicyType.NEVER,
        vscrollbar_policy: St.PolicyType.AUTOMATIC,
        overlay_scrollbars: true,
        x_expand: true,
        y_expand: true,
        ...params,
    });
    if (scroll.set_child)
        scroll.set_child(child);
    else
        scroll.add_actor(child);
    return scroll;
}

export function iconButton(iconName, label, callback, params = {}) {
    const button = new St.Button({
        style_class: 'a-margem-button',
        can_focus: true,
        accessible_name: label,
        y_align: Clutter.ActorAlign.CENTER,
        child: new St.Icon({icon_name: iconName, style_class: 'a-margem-icon'}),
        ...params,
    });
    button.connect('clicked', callback);
    return button;
}

export function assetIcon(assets, name) {
    return Gio.icon_new_for_string(`${assets}/icons/${name}.svg`);
}

/** Campo de texto com quebra de linha; St.Entry já cuida de copiar, colar e selecionar. */
export function textEntry({text = '', hint = '', multiline = true, params = {}}) {
    const entry = new St.Entry({
        style_class: 'a-margem-entry',
        can_focus: true,
        x_expand: true,
        ...params,
    });
    if (hint)
        entry.hint_text = hint;
    entry.set_text(text);
    entry.clutter_text.set({
        single_line_mode: !multiline,
        activatable: !multiline,
        line_wrap: multiline,
        line_wrap_mode: 2, // Pango.WrapMode.WORD_CHAR
        ellipsize: 0,
    });
    // O texto ocupa só a própria largura; clicar no resto do campo também deve editar.
    entry.connect('button-press-event', (_entry, event) => {
        if (event.get_button() !== Clutter.BUTTON_PRIMARY || entry.clutter_text.has_key_focus())
            return Clutter.EVENT_PROPAGATE;
        focusEnd(entry);
        return Clutter.EVENT_STOP;
    });
    return entry;
}

/** O tema do Shell usa texto claro nos campos; aqui eles seguem a tinta da nota. */
export function paintEntry(entry, look, extra = '') {
    entry.set_style(`color: ${look.ink};${extra}`);
    entry.get_hint_actor()?.set_style(`color: ${look.secondary};`);
}

/** Leva o foco ao campo com o cursor no fim do texto. */
export function focusEnd(entry) {
    entry.clutter_text.grab_key_focus();
    entry.clutter_text.cursor_position = -1;
    entry.clutter_text.selection_bound = -1;
}

export function setCursor(actor, name) {
    const type = Clutter.CursorType?.[name];
    if (type !== undefined)
        actor.set_cursor_type?.(type);
}
