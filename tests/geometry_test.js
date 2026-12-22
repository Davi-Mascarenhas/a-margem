// Executado por tests/test_extension.py: gjs -m geometry_test.js <geometry.js>
import System from 'system';

const {clamp, freeSpot, monitorAt, pickMonitor, resize, snapPosition} =
    await import(`file://${System.programArgs[0]}`);

function equal(actual, expected, label) {
    const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
    if (a !== b)
        throw new Error(`${label}: ${a} difere de ${b}`);
}

const area = {x: 0, y: 32, width: 1440, height: 868};
const size = {width: 260, height: 220};

equal(clamp({x: 5000, y: -90, ...size}, area), {x: 1180, y: 32, ...size}, 'fora da tela');
equal(clamp({x: 0, y: 32, width: 3000, height: 100}, area),
    {x: 0, y: 32, width: 1440, height: 100}, 'maior que a tela');

const monitors = [
    {connector: 'eDP-1', primary: true, x: 0, y: 0, width: 1440, height: 900},
    {connector: 'HDMI-1', primary: false, x: 1440, y: 0, width: 1920, height: 1080},
];
equal(pickMonitor(monitors, 'HDMI-1').connector, 'HDMI-1', 'monitor salvo');
equal(pickMonitor(monitors.slice(0, 1), 'HDMI-1').connector, 'eDP-1', 'monitor desconectado');
equal(pickMonitor(monitors, '', 'HDMI-1').connector, 'HDMI-1', 'monitor padrão');
equal(pickMonitor([], 'HDMI-1'), null, 'sem monitores');
equal(monitorAt(monitors, 1500, 10).connector, 'HDMI-1', 'monitor sob o ponto');

const placed = [];
for (let i = 0; i < 12; i++)
    placed.push(freeSpot(size, placed, area));
for (const [i, a] of placed.entries()) {
    equal(clamp(a, area), a, 'nota visível');
    for (const b of placed.slice(i + 1)) {
        const apart = a.x + a.width <= b.x || b.x + b.width <= a.x ||
            a.y + a.height <= b.y || b.y + b.height <= a.y;
        equal(apart, true, 'notas sem sobreposição');
    }
}
for (let i = 0; i < 30; i++)
    placed.push(freeSpot(size, placed, area));
equal(clamp(placed.at(-1), area), placed.at(-1), 'área cheia');

equal(snapPosition({x: 47, y: 95, ...size}, [], area, {grid: 20}).x, 40, 'grade');
const neighbour = {x: 300, y: 200, ...size};
equal(snapPosition({x: 306, y: 440, ...size}, [neighbour], area, {notes: true}),
    {x: 300, y: 436, ...size}, 'alinhamento à vizinha');
equal(snapPosition({x: 700, y: 500, ...size}, [neighbour], area, {notes: true}).x, 700, 'livre');

const rect = {x: 100, y: 100, width: 260, height: 220};
equal(resize(rect, ['right', 'bottom'], -500, 40, area), {...rect, width: 160, height: 260}, 'mínimo');
equal(resize(rect, ['left'], 60, 0, area), {x: 160, y: 100, width: 200, height: 220}, 'esquerda');
equal(resize(rect, ['left'], -900, 0, area), {x: 0, y: 100, width: 360, height: 220}, 'limite');
equal(resize(rect, ['right'], 13, 0, area, 20).width, 280, 'tamanho na grade');

print('geometria ok');
