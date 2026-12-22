import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cargarTablero } from './tablero.mjs';

const ESTACION = { id: 'IGUAVA3', nombre: 'Guavatá', lat: 5.94, lon: -73.73, nivel: 'bajo', lluvia_rate: 2, lluvia_mm: 3, temp: 20 };

function preparar(estaciones = [ESTACION]) {
  return cargarTablero(['core.js', 'map-rain.js'], {
    extra: {
      fetch: async () => ({ ok: true, json: async () => estaciones }),
    },
  });
}

test('los promedios de la region salen sin esperar a que cargue el mapa', async () => {
  const ctx = preparar();
  const temp = { textContent: '' };
  ctx.document.getElementById = () => temp;
  await ctx.fetchMapaLluvias();
  assert.notEqual(temp.textContent, '');
});

test('una estacion parpadea mientras llueve y diez minutos despues', () => {
  const ctx = preparar();
  assert.equal(ctx.debeParpadear({ id: 'A', lluvia_rate: 0 }, 0), false);
  assert.equal(ctx.debeParpadear({ id: 'A', lluvia_rate: 1 }, 0), true);
  assert.equal(ctx.debeParpadear({ id: 'A', lluvia_rate: 0 }, 9 * 60000), true);
  assert.equal(ctx.debeParpadear({ id: 'A', lluvia_rate: 0 }, 11 * 60000), false);
});

test('el globo dice cuando la estacion no reporta', () => {
  const ctx = preparar();
  assert.deepEqual([...ctx.lineasEstacion({ nivel: 'sin_dato' })], ['Sin datos recientes']);
  assert.equal([...ctx.lineasEstacion(ESTACION)][0], 'Lluvia ahora: 2.0 mm/h');
});

// Leaflet de mentira: guarda lo que se le pide y permite disparar los eventos.
function leaflet() {
  const visto = { marcas: [], tejas: [], limites: 0, arrastres: [] };
  const conEventos = base => ({
    oyentes: {},
    on(tipo, fn) { this.oyentes[tipo] = fn; return this; },
    addTo() { return this; },
    ...base,
  });
  const L = {
    Browser: { mobile: false },
    map: (_el, opciones) => (visto.mapa = conEventos({
      opciones, attributionControl: { setPrefix() {} }, removeLayer() {},
      scrollWheelZoom: { activa: false, enable() { this.activa = true; }, disable() { this.activa = false; } },
    })),
    control: { zoom: () => conEventos() },
    tileLayer: url => { visto.tejas.push(url); return conEventos(); },
    layerGroup: () => conEventos(),
    geoJSON: () => { visto.limites++; return conEventos(); },
    divIcon: opciones => opciones,
    marker: (punto) => {
      const globo = { options: { autoPan: true }, update() { visto.arrastres.push(this.options.autoPan); } };
      const marca = conEventos({
        punto, iconos: [], bindPopup() { return this; }, setIcon(i) { this.iconos.push(i); },
        setLatLng(p) { this.punto = p; visto.arrastres.push(globo.options.autoPan); },
        isPopupOpen: () => true, getPopup: () => globo,
      });
      visto.marcas.push(marca);
      return marca;
    },
  };
  return { L, visto };
}

function conMapa(pedir) {
  const { L, visto } = leaflet();
  const plazos = [];
  const ctx = cargarTablero(['core.js', 'map-satellite.js', 'map-rain.js'], {
    porId: { gwRainMap: { dataset: { limites: '/limites.json' } } },
    extra: {
      L, console: { error() {}, warn() {} },
      setTimeout: (fn, ms) => plazos.push({ fn, ms }),
      fetch: async (url) => {
        if (url === '/limites.json') return { ok: true, json: async () => ({}) };
        if (url === '/api/mapa_lluvias') return pedir();
        return { ok: false };
      },
    },
  });
  return { ctx, visto, plazos };
}

const espera = () => new Promise(r => setImmediate(r));
const bien = estaciones => ({ ok: true, json: async () => estaciones });

test('el mapa abre en la provincia con calles, limites y una marca por estacion', async () => {
  const { ctx, visto } = conMapa(() => bien([ESTACION, { ...ESTACION, id: 'IVLEZ2', lat: 6, lon: -73.7 }]));
  ctx.initRainMap();
  await espera();
  assert.deepEqual([...visto.mapa.opciones.center], [5.96, -73.68]);
  assert.equal(visto.tejas[0], 'https://tile.openstreetmap.org/{z}/{x}/{y}.png');
  assert.equal(visto.limites, 1);
  assert.deepEqual(visto.marcas.map(m => [...m.punto]), [[5.94, -73.73], [6, -73.7]]);
});

test('al tocar una marca se abre el detalle de esa estacion', async () => {
  const { ctx, visto } = conMapa(() => bien([ESTACION]));
  const abiertas = [];
  ctx.openStationModal = id => abiertas.push(id);
  ctx.initRainMap();
  await espera();
  visto.marcas[0].oyentes.click();
  visto.marcas[0].oyentes.keypress({ originalEvent: { key: 'Enter' } });
  visto.marcas[0].oyentes.keypress({ originalEvent: { key: 'a' } });
  assert.deepEqual(abiertas, ['IGUAVA3', 'IGUAVA3']);
});

test('al refrescar se reusa la marca y solo cambia el icono si cambio la lluvia', async () => {
  let estacion = ESTACION;
  const { ctx, visto } = conMapa(() => bien([estacion]));
  ctx.initRainMap();
  await espera();
  await ctx.fetchMapaLluvias();
  assert.equal(visto.marcas.length, 1);
  assert.equal(visto.marcas[0].iconos.length, 1);
  estacion = { ...ESTACION, nivel: 'alto' };
  await ctx.fetchMapaLluvias();
  assert.equal(visto.marcas.length, 1);
  assert.match(visto.marcas[0].iconos[1].html, /#ffa726/);
});

test('la rueda mueve la pagina hasta que se toca el mapa', () => {
  const { ctx, visto } = conMapa(() => bien([]));
  ctx.initRainMap();
  const { opciones, oyentes, scrollWheelZoom } = visto.mapa;
  assert.equal(opciones.scrollWheelZoom, false);
  oyentes.click();
  assert.equal(scrollWheelZoom.activa, true);
  oyentes.mouseout();
  assert.equal(scrollWheelZoom.activa, false);
});

test('si la primera carga falla el mapa reintenta pronto y se llena', async () => {
  let falla = true;
  const { ctx, visto, plazos } = conMapa(() => (falla ? { ok: false, status: 502 } : bien([ESTACION])));
  ctx.initRainMap();
  await espera();
  const reintentos = plazos.filter(p => p.ms === 45000);
  assert.equal(reintentos.length, 1);
  assert.equal(visto.marcas.length, 0);
  falla = false;
  reintentos[0].fn();
  await espera();
  assert.equal(visto.marcas.length, 1);
});

test('dos pedidos a la vez salen como uno solo', async () => {
  let pedidos = 0;
  const { ctx } = conMapa(() => { pedidos++; return bien([ESTACION]); });
  await Promise.all([ctx.fetchMapaLluvias(), ctx.fetchMapaLluvias()]);
  assert.equal(pedidos, 1);
});

test('actualizar el globo abierto no arrastra el mapa y tocarlo si lo acomoda', async () => {
  const { ctx, visto } = conMapa(() => bien([ESTACION]));
  ctx.initRainMap();
  await espera();
  await ctx.fetchMapaLluvias();
  assert.deepEqual(visto.arrastres, [false, false, false, false]);
  assert.equal(visto.marcas[0].getPopup().options.autoPan, true);
});
