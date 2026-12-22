// dashboard/map-defer.js — prepara el mapa sin frenar la primera pintura.
// Con la pagina ya cargada se adelantan la libreria y los datos; el mapa se
// arma cuando el usuario se acerca, para no bajar imagenes que no va a ver.

(function () {
  const mapEl = document.getElementById('gwRainMap');
  if (!mapEl) return;

  let libreria = null;
  let arrancado = false;

  function cargarLibreria() {
    if (!libreria) {
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = mapEl.dataset.leafletCss;
      document.head.appendChild(css);
      libreria = cargarScript(mapEl.dataset.leafletJs)
        // Sin el plugin de calor el mapa sirve igual, solo sin la mancha.
        .then(() => cargarScript(mapEl.dataset.calorJs).catch(e => console.warn(e)))
        .catch(e => { libreria = null; throw e; });
    }
    return libreria;
  }

  async function arrancarMapa() {
    if (arrancado) return;
    arrancado = true;
    try {
      await cargarLibreria();
      initRainMap();
    } catch (e) {
      arrancado = false;
      console.error('No se pudo cargar el mapa', e);
      mapEl.textContent = 'No se pudo cargar el mapa. Recargue la página para intentarlo de nuevo.';
    }
  }

  cuandoCargue(() => {
    cargarLibreria().catch(() => {});
    fetchMapaLluvias();
    cadaCiertoTiempo(fetchMapaLluvias, 5 * 60000);
    alAcercarse(mapEl, arrancarMapa, 400);
  });
})();
