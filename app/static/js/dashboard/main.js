// dashboard/main.js — arranque; debe cargarse despues de todos los demas modulos

applyStoredPrefs();
// La lectura ya viene en el HTML; solo se pide a la API si no vino.
if (!mostrarLecturaInicial()) fetchRealTime();
fetchHistory();
fetchForecast();

cadaCiertoTiempo(fetchRealTime,      30_000);
cadaCiertoTiempo(fetchHistory,  5 * 60_000);
cadaCiertoTiempo(fetchForecast, 15 * 60_000);

// El panel historico queda mas abajo: sus datos y Chart.js se piden al acercarse.
alAcercarse(document.querySelector('.gw-history-panel'), () => {
  fetchAnalisisHistorico();
  fetchResumenSemana();
  cadaCiertoTiempo(fetchAnalisisHistorico, 10 * 60_000);
  cadaCiertoTiempo(fetchResumenSemana,     10 * 60_000);
}, 600);
