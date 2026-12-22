import { test } from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { cargarTablero } from './tablero.mjs';

const LECTURA = { temp_exterior: 21, humedad_exterior: 80, velocidad_viento: 4, direccion_viento: 90 };

function contenedor() {
  return {
    hijos: [], style: {}, dataset: {}, scrollLeft: 0, clientWidth: 0,
    set innerHTML(_) { this.hijos = []; },
    appendChild(h) { this.hijos.push(h); },
    querySelector: () => null, querySelectorAll: () => [],
  };
}

function pronostico() {
  const horas = Array.from({ length: 72 }, (_, h) => {
    const t = new Date();
    t.setHours(h - 24, 0, 0, 0);
    return t.toISOString();
  });
  const fijo = v => horas.map(() => v);
  return { hourly: {
    time: horas, temperature_2m: fijo(17), relative_humidity_2m: fijo(70), wind_speed_10m: fijo(5),
    wind_direction_10m: fijo(90), weathercode: fijo(2), precipitation: fijo(0), precipitation_probability: fijo(0),
  } };
}

function preparar(respuestas) {
  const tarjetas = contenedor();
  const ctx = cargarTablero(['core.js', 'history.js'], {
    porId: { gwWindContainer: tarjetas, gwForecastRow: contenedor() },
    extra: { lastRawData: null, fetch: async url => ({ ok: true, json: async () => (url.includes('/api/historial') ? respuestas.historial : pronostico()) }) },
  });
  ctx.document.createElement = () => ({ className: '', innerHTML: '' });
  return { ctx, tarjetas };
}

test('con la estacion callada las tarjetas salen con la lectura estimada y el pronostico', async () => {
  const { ctx, tarjetas } = preparar({ historial: [] });
  vm.runInContext(`lastRawData = ${JSON.stringify(LECTURA)}`, ctx);
  await ctx.fetchHistory();
  assert.ok(tarjetas.hijos.length > 1);
  assert.ok(tarjetas.hijos.some(h => h.innerHTML.includes('21°')));
});

test('si el pronostico llega despues del historial las tarjetas se completan', async () => {
  const { ctx, tarjetas } = preparar({ historial: [{ ...LECTURA, timestamp: new Date().toISOString() }] });
  await ctx.fetchHistory();
  assert.ok(!tarjetas.hijos.some(h => h.innerHTML.includes('~17°')));
  await ctx.fetchForecast();
  assert.ok(tarjetas.hijos.some(h => h.innerHTML.includes('~17°')));
});

test('sin historial ni lectura no se pintan tarjetas vacias', async () => {
  const { ctx, tarjetas } = preparar({ historial: [] });
  await ctx.fetchHistory();
  assert.equal(tarjetas.hijos.length, 0);
});

test('una hora pasada guarda si llovio y cuanto sol hubo', () => {
  const { ctx } = preparar({ historial: [] });
  const hace = min => new Date(Date.now() - min * 60000).toISOString();
  const horas = ctx.alinearPorHora([
    { ...LECTURA, timestamp: hace(0), lluvia_hora: 0, radiacion_solar: 100 },
    { ...LECTURA, timestamp: hace(0), lluvia_hora: 3, radiacion_solar: 300 },
  ]);
  const actual = horas.find(h => h && !h.estimado);
  assert.equal(actual.lluvia_hora, 3);
  assert.equal(actual.radiacion_solar, 200);
});

test('con la estacion callada las horas sin dato no giran como flechas', () => {
  const { ctx, tarjetas } = preparar({ historial: [] });
  const flechas = Array.from({ length: 16 }, (_, i) => ({
    textContent: i < 6 ? '--' : '↓', style: {},
    parentElement: { classList: { contains: c => c === 'today' && i === 6 } },
  }));
  tarjetas.querySelectorAll = () => flechas;
  vm.runInContext(`currentTab = 'wind'; forecastOMData = ${JSON.stringify(pronostico())}; lastRawData = { velocidad_viento: 4, direccion_viento: 140 }`, ctx);
  ctx.renderMainChart();
  assert.ok(flechas.slice(0, 6).every(f => f.style.transform === undefined));
  assert.equal(flechas[6].style.transform, 'rotate(140deg)');
  assert.equal(flechas[7].style.transform, 'rotate(90deg)');
});

test('una hora sin lecturas estima la temperatura pero no inventa lluvia ni sol', () => {
  const { ctx } = preparar({ historial: [] });
  const horas = ctx.alinearPorHora([
    { ...LECTURA, timestamp: new Date(Date.now() - 4 * 3600000).toISOString(), lluvia_hora: 12, radiacion_solar: 0 },
  ]);
  const estimadas = horas.filter(h => h?.estimado);
  assert.ok(estimadas.length >= 3);
  assert.ok(estimadas.every(h => h.temp_exterior === 21 && h.lluvia_hora == null && h.radiacion_solar == null));
  assert.equal(ctx.getCondition(estimadas[0], new Date(2026, 10, 25, 15)).text, 'Sin dato');
});
