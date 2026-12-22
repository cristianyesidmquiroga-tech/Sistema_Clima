import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cargarTablero } from './tablero.mjs';

function radios(horas) {
  const graficas = [];
  const lienzo = { getContext: () => ({}) };
  const ids = ['Temp', 'Wind', 'Rain', 'Pressure', 'Solar'].map(n => [`gwStChart${n}`, lienzo]);
  const ctx = cargarTablero(['core.js', 'map-rain.js'], {
    porId: Object.fromEntries(ids),
    extra: { Chart: class { constructor(_c, conf) { graficas.push(conf); } destroy() {} } },
  });
  ctx.renderStationCharts(Array.from({ length: horas }, (_, h) => ({
    timestamp: new Date(Date.UTC(2026, 11, 22, h)).toISOString(), temp_avg: 17, dewpt_avg: 16,
  })));
  assert.equal(graficas.length, 5);
  return graficas.filter(g => g.type === 'line').flatMap(g => g.data.datasets.map(d => d.pointRadius));
}

test('con una sola hora el punto se ve', () => {
  assert.ok(radios(1).every(r => r > 0));
});

test('con varias horas queda la linea sin puntos', () => {
  assert.ok(radios(24).every(r => r === 0));
});
