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
