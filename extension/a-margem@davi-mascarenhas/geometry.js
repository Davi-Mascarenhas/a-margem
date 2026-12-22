// Cálculos de posição sem dependência do Shell, testados com gjs.
// Retângulos usam {x, y, width, height}; posições salvas são relativas ao monitor.

const EDGE = 24;
const GAP = 16;
const SNAP_DISTANCE = 10;

export const MIN_WIDTH = 160;
export const MIN_HEIGHT = 90;

function limit(value, low, high) {
    return Math.max(low, Math.min(value, Math.max(low, high)));
}

/** Traz um retângulo para dentro da área, reduzindo-o apenas se não couber. */
export function clamp(rect, area) {
    const width = Math.min(rect.width, area.width);
    const height = Math.min(rect.height, area.height);
    return {
        x: Math.round(limit(rect.x, area.x, area.x + area.width - width)),
        y: Math.round(limit(rect.y, area.y, area.y + area.height - height)),
        width: Math.round(width),
        height: Math.round(height),
    };
}

/** Monitor de uma nota; se ele foi desconectado, cai no padrão ou no principal. */
export function pickMonitor(monitors, connector, preferred = '') {
    return monitors.find(m => connector && m.connector === connector) ??
        monitors.find(m => preferred && m.connector === preferred) ??
        monitors.find(m => m.primary) ?? monitors[0] ?? null;
}

export function monitorAt(monitors, x, y) {
    return monitors.find(m => x >= m.x && x < m.x + m.width &&
        y >= m.y && y < m.y + m.height) ?? null;
}

function overlaps(a, b, gap) {
    return a.x < b.x + b.width + gap && b.x < a.x + a.width + gap &&
        a.y < b.y + b.height + gap && b.y < a.y + a.height + gap;
}

/** Primeiro espaço livre, em colunas a partir do canto superior esquerdo. */
export function freeSpot(size, occupied, area) {
    const fits = candidate =>
        candidate.x + size.width <= area.x + area.width - EDGE &&
        candidate.y + size.height <= area.y + area.height - EDGE &&
        !occupied.some(rect => overlaps(candidate, rect, GAP - 1));
    const columns = new Set([area.x + EDGE]);
    const rows = new Set([area.y + EDGE]);
    for (const rect of occupied) {
        columns.add(rect.x + rect.width + GAP);
        rows.add(rect.y + rect.height + GAP);
    }
    const ascending = values => [...values].sort((a, b) => a - b);
    for (const x of ascending(columns)) {
        for (const y of ascending(rows)) {
            if (x < area.x + EDGE || y < area.y + EDGE)
                continue;
            const candidate = {x, y, width: size.width, height: size.height};
            if (fits(candidate))
                return clamp(candidate, area);
        }
    }
    // Sem espaço livre: distribui em cascata para nenhuma nota ficar escondida.
    const step = (occupied.length % 8) * 28;
    return clamp({x: area.x + EDGE + step, y: area.y + EDGE + step, ...size}, area);
}

function nearest(value, targets) {
    let best = null;
    for (const target of targets) {
        const distance = Math.abs(target - value);
        if (distance <= SNAP_DISTANCE && (best === null || distance < Math.abs(best - value)))
            best = target;
    }
    return best;
}

/** Ajusta a posição à grade ou às bordas das notas vizinhas. */
export function snapPosition(rect, others, area, {grid = 0, notes = false} = {}) {
    let {x, y} = rect;
    if (grid > 0) {
        x = area.x + Math.round((x - area.x) / grid) * grid;
        y = area.y + Math.round((y - area.y) / grid) * grid;
    } else if (notes) {
        const columns = [area.x + EDGE, area.x + area.width - EDGE - rect.width];
        const rows = [area.y + EDGE, area.y + area.height - EDGE - rect.height];
        for (const other of others) {
            columns.push(other.x, other.x + other.width - rect.width,
                other.x + other.width + GAP, other.x - GAP - rect.width);
            rows.push(other.y, other.y + other.height - rect.height,
                other.y + other.height + GAP, other.y - GAP - rect.height);
        }
        x = nearest(x, columns) ?? x;
        y = nearest(y, rows) ?? y;
    }
    return clamp({...rect, x, y}, area);
}

/** Novo tamanho ao arrastar bordas; `edges` combina 'left', 'right' e 'bottom'. */
export function resize(rect, edges, dx, dy, area, grid = 0) {
    const round = value => grid > 0 ? Math.round(value / grid) * grid : value;
    const result = {...rect};
    if (edges.includes('right')) {
        result.width = limit(round(rect.width + dx), MIN_WIDTH, area.x + area.width - rect.x);
    } else if (edges.includes('left')) {
        const right = rect.x + rect.width;
        result.width = limit(round(rect.width - dx), MIN_WIDTH, right - area.x);
        result.x = right - result.width;
    }
    if (edges.includes('bottom'))
        result.height = limit(round(rect.height + dy), MIN_HEIGHT, area.y + area.height - rect.y);
    return result;
}
