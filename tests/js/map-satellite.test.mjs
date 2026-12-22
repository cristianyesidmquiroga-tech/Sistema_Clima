import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const codigo = readFileSync(new URL('../../app/static/js/dashboard/map-satellite.js', import.meta.url), 'utf8');
const ctx = vm.createContext({});
vm.runInContext(codigo, ctx);
const { horasGibsCandidatas, encontrarHoraValida } = ctx;
const AHORA = Date.UTC(2026, 10, 25, 12, 25);
const GEOCOLOR = { tileMatrixSet: 'GoogleMapsCompatible_Level7' };

test('busca horarios hasta cuatro horas atras, del mas reciente al mas viejo', () => {
  const h = horasGibsCandidatas(AHORA);
  assert.equal(h[0], '2026-11-25T12:10:00Z');
  assert.equal(h.at(-1), '2026-11-25T08:20:00Z');
  assert.equal(h.length, 24);
});

test('elige el horario mas reciente que trae datos aunque tenga mas de una hora de retraso', async () => {
  const conDatos = new Set(['2026-11-25T11:10:00Z', '2026-11-25T11:00:00Z']);
  const pedidos = [];
  const probar = async (cfg, tile, t) => { pedidos.push(t); return conDatos.has(t); };
  assert.equal(await encontrarHoraValida(GEOCOLOR, probar, AHORA), '2026-11-25T11:10:00Z');
  assert.ok(pedidos.length <= 12, 'no deberia probar todos los horarios de una vez');
});

test('solo prueba el cuadro de la region', async () => {
  const tiles = new Set();
  await encontrarHoraValida(GEOCOLOR, async (cfg, tile) => { tiles.add(`${tile.level}/${tile.row}/${tile.col}`); return false; }, AHORA);
  assert.deepEqual([...tiles], ['7/61/37']);
});

test('sin datos en cuatro horas no devuelve horario', async () => {
  assert.equal(await encontrarHoraValida(GEOCOLOR, async () => false, AHORA), null);
});

function mapaDePrueba() {
  const capas = [];
  const hora = { textContent: '' };
  const select = { value: 'geocolor' };
  const c = vm.createContext({
    Date, Promise, Math, console: { warn() {} },
    setTimeout: () => 0, clearTimeout() {},
    document: { getElementById: id => (id === 'gwSatHora' ? hora : id === 'gwSatSelect' ? select : null) },
    L: {
      tileLayer: (url, opciones) => ({
        url, opciones, oyentes: {},
        on(tipo, fn) { this.oyentes[tipo] = fn; },
        addTo() { capas.push(this); },
      }),
    },
  });
  c.rainMap = { removeLayer: l => capas.splice(capas.indexOf(l), 1) };
  vm.runInContext(codigo, c);
  return { c, capas, hora, select };
}

const blobGrande = { ok: true, blob: async () => ({ size: 50000 }) };

test('si cambio de capa mientras la anterior busca, gana la que elegi', async () => {
  const { c, capas, select } = mapaDePrueba();
  let soltarGeocolor;
  const geocolorLista = new Promise(r => { soltarGeocolor = r; });
  c.fetch = async url => { if (url.includes('GeoColor')) await geocolorLista; return blobGrande; };
  const primera = c.loadSatelliteLayer();
  select.value = 'infrared';
  await c.loadSatelliteLayer();
  soltarGeocolor();
  await primera;
  assert.equal(capas.length, 1);
  assert.match(capas[0].url, /Band13_Clean_Infrared/);
});

test('sin imagen de la capa elegida quita la anterior y lo dice', async () => {
  const { c, capas, hora, select } = mapaDePrueba();
  c.fetch = async () => blobGrande;
  await c.loadSatelliteLayer();
  assert.equal(capas.length, 1);
  select.value = 'infrared';
  c.fetch = async () => ({ ok: false });
  await c.loadSatelliteLayer();
  assert.equal(capas.length, 0);
  assert.match(hora.textContent, /Sin imagen/);
});

test('de cerca se amplian los cuadros del ultimo nivel real del satelite', async () => {
  const { c, capas } = mapaDePrueba();
  c.fetch = async () => blobGrande;
  await c.loadSatelliteLayer();
  assert.equal(capas[0].opciones.maxNativeZoom, 7);
  assert.ok(capas[0].opciones.maxZoom >= 11);
});

test('si la hora no cambio no se vuelve a armar la capa', async () => {
  const { c, capas } = mapaDePrueba();
  c.fetch = async () => blobGrande;
  await c.loadSatelliteLayer();
  const antes = capas[0];
  await c.loadSatelliteLayer();
  assert.equal(capas.length, 1);
  assert.equal(capas[0], antes);
});

test('un cuadro que falla se pide una sola vez mas', () => {
  const { c } = mapaDePrueba();
  let pedidos = 0;
  c.setTimeout = fn => { pedidos++; fn(); };
  const tile = { dataset: {}, src: 'https://x/7/61/37.png' };
  c.reintentarCuadro({ tile });
  c.reintentarCuadro({ tile });
  assert.equal(pedidos, 1);
});
