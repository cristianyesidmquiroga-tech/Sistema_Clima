// dashboard/map-rain.js — mapa base, limites de municipios, estaciones y modal

const RAIN_COLORS = {
  sin_dato:   '#888888',
  sin_lluvia: '#bdbdbd',
  bajo:       '#4fc3f7',
  moderado:   '#66bb6a',
  alto:       '#ffa726',
  muy_alto:   '#e53935',
};

let rainMap = null;
let capaEstaciones = null;
let capaCalor = null;
let datosMapa = null;

// Techo de intensidad de la mancha, en mm/h (tasa actual, no acumulado del
// dia). Es una estimacion entre las 6 estaciones, no un radar real.
const HEATMAP_RATE_MAX = 15;

function initRainMap() {
  const mapEl = document.getElementById('gwRainMap');
  if (!mapEl || rainMap) return;

  rainMap = L.map(mapEl, {
    center: [5.96, -73.68], zoom: 11, minZoom: 7, maxZoom: 12, zoomControl: false,
    // El mapa no atrapa el desplazamiento de la pagina: la rueda sirve despues de
    // un clic y en el celular se mueve y se acerca con dos dedos.
    scrollWheelZoom: false, dragging: !L.Browser.mobile,
  });
  rainMap.on('click', () => rainMap.scrollWheelZoom.enable());
  rainMap.on('mouseout', () => rainMap.scrollWheelZoom.disable());
  L.control.zoom({ zoomInTitle: 'Acercar', zoomOutTitle: 'Alejar' }).addTo(rainMap);
  rainMap.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(rainMap);

  if (L.heatLayer) {
    capaCalor = L.heatLayer([], {
      radius: 30, blur: 25, max: HEATMAP_RATE_MAX, maxZoom: 0, minOpacity: 0.2,
      gradient: { 0.2: '#0000ff', 0.6: '#ff00ff', 1: '#ff0000' },
    }).addTo(rainMap);
  }
  capaEstaciones = L.layerGroup().addTo(rainMap);
  if (datosMapa) pintarEstaciones();
  else fetchMapaLluvias();
  cargarLimitesMunicipios(mapEl.dataset.limites);

  capaSatelitePorDefectoSegunHora();
  loadSatelliteLayer();
  cadaCiertoTiempo(loadSatelliteLayer, 10 * 60000);
  const satSelect = document.getElementById('gwSatSelect');
  if (satSelect) satSelect.addEventListener('change', loadSatelliteLayer);
}

// Contornos de OpenStreetMap de Velez, Guavata, Barbosa y Puente Nacional.
async function cargarLimitesMunicipios(url) {
  try {
    const limites = await pedirJson(url);
    L.geoJSON(limites, {
      interactive: false,
      style: { color: '#1c1e22', weight: 2, fill: false },
    }).addTo(rainMap);
  } catch (e) {
    console.error('Error cargando limites de municipios', e);
  }
}

// ─── ESTACIONES ───────────────────────────────────────────────
// Una estacion sigue parpadeando un rato despues de que su tasa vuelve a 0,
// para que no se apague de golpe cuando el chubasco pierde intensidad.
const PARPADEO_COOLDOWN_MS = 10 * 60 * 1000;
const ultimaLluviaPorEstacion = new Map();

function debeParpadear(est, ahora = Date.now()) {
  if (est.lluvia_rate > 0) ultimaLluviaPorEstacion.set(est.id, ahora);
  const ultimaVez = ultimaLluviaPorEstacion.get(est.id);
  return ultimaVez !== undefined && ahora - ultimaVez < PARPADEO_COOLDOWN_MS;
}

function iconoEstacion(nivel, parpadea) {
  const color = RAIN_COLORS[nivel] || RAIN_COLORS.sin_dato;
  return L.divIcon({
    className: `gw-marker${parpadea ? ' gw-marker-parpadeo' : ''}`,
    html: `<svg viewBox="0 0 20 18" width="20" height="18" aria-hidden="true"><path d="M10 1.5 18.5 16.5H1.5Z" fill="${color}" stroke="#1c1e22" stroke-width="1.5" stroke-linejoin="round"/></svg>`,
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    popupAnchor: [0, -8],
  });
}

function lineasEstacion(est) {
  if (est.nivel === 'sin_dato') return ['Sin datos recientes'];
  const lineas = [
    `Lluvia ahora: ${est.lluvia_rate != null ? `${est.lluvia_rate.toFixed(1)} mm/h` : 'sin dato'}`,
    `Acumulado hoy: ${est.lluvia_mm != null ? `${est.lluvia_mm.toFixed(1)} mm` : 'sin dato'}`,
  ];
  if (est.temp != null) lineas.push(`Temp: ${tempOGuion(est.temp)}`);
  return lineas;
}

function globoEstacion(est) {
  const caja = document.createElement('div');
  const titulo = document.createElement('strong');
  titulo.textContent = est.nombre;
  caja.append(titulo, ...lineasEstacion(est).map((texto) => {
    const linea = document.createElement('div');
    linea.textContent = texto;
    return linea;
  }));
  return caja;
}

const marcas = new Map();

function crearMarca(est) {
  const marca = L.marker([est.lat, est.lon], { title: est.nombre });
  const abrir = () => openStationModal(marca.estacion.id, marca.estacion.nombre);
  return marca
    .bindPopup(() => globoEstacion(marca.estacion))
    .on('click', abrir)
    .on('keypress', (e) => { if (e.originalEvent.key === 'Enter') abrir(); });
}

function pintarEstaciones() {
  if (!capaEstaciones || !datosMapa) return;
  const calor = [];
  datosMapa.forEach((est) => {
    if (est.lat == null || est.lon == null) return;
    const parpadea = debeParpadear(est);
    // Se actualiza la misma marca: rehacerla cerraba el globo abierto y quitaba el foco.
    const marca = marcas.get(est.id) || crearMarca(est);
    marca.estacion = est;
    const aspecto = `${est.nivel}/${parpadea}`;
    if (marca.aspecto !== aspecto) marca.setIcon(iconoEstacion(est.nivel, parpadea));
    marca.aspecto = aspecto;
    // El globo abierto se actualiza sin que Leaflet arrastre el mapa de vuelta a la estacion.
    const globo = marca.getPopup();
    globo.options.autoPan = false;
    marca.setLatLng([est.lat, est.lon]);
    if (!marcas.has(est.id)) {
      marcas.set(est.id, marca);
      marca.addTo(capaEstaciones);
    }
    if (marca.isPopupOpen()) globo.update();
    globo.options.autoPan = true;
    if (est.lluvia_rate > 0) calor.push([est.lat, est.lon, Math.min(est.lluvia_rate, HEATMAP_RATE_MAX)]);
  });
  if (capaCalor) capaCalor.setLatLngs(calor);
}

const REINTENTO_MAPA_MS = 45 * 1000;
let pedidoMapa = null;
let reintentoMapa = null;

async function traerMapaLluvias() {
  try {
    datosMapa = await pedirJson('/api/mapa_lluvias');
    actualizarPromedioRegional(datosMapa);
    pintarEstaciones();
  } catch (e) {
    console.error('Error cargando mapa de lluvias', e);
    // Sin ningun dato el mapa queda vacio: no se espera a la siguiente vuelta de 5 minutos.
    if (!datosMapa && !reintentoMapa) {
      reintentoMapa = setTimeout(() => { reintentoMapa = null; fetchMapaLluvias(); }, REINTENTO_MAPA_MS);
    }
  }
}

function fetchMapaLluvias() {
  if (!pedidoMapa) pedidoMapa = traerMapaLluvias().finally(() => { pedidoMapa = null; });
  return pedidoMapa;
}

function promedio(valores) {
  const validos = valores.filter(v => typeof v === 'number' && !isNaN(v));
  if (!validos.length) return null;
  return validos.reduce((a, b) => a + b, 0) / validos.length;
}

function actualizarPromedioRegional(data) {
  const elTemp = document.getElementById('gwRegionTemp');
  const elHum = document.getElementById('gwRegionHum');
  const elViento = document.getElementById('gwRegionViento');
  const elLluvia = document.getElementById('gwRegionLluvia');
  if (!elTemp) return;

  const tempProm = promedio(data.map(d => d.temp));
  const humProm = promedio(data.map(d => d.humedad));
  const vientoProm = promedio(data.map(d => d.viento));
  const lluviaProm = promedio(data.map(d => d.lluvia_mm));

  elTemp.textContent    = tempOGuion(tempProm);
  elHum.textContent     = humProm    != null ? `${humProm.toFixed(0)}%`   : '--%';
  elViento.textContent  = vientoProm != null ? `${vientoProm.toFixed(1)} km/h` : '-- km/h';
  elLluvia.textContent  = lluviaProm != null ? `${lluviaProm.toFixed(1)} mm`   : '-- mm';
}

// ─── MODAL DE DETALLE POR ESTACION ────────────────────────────
let stationCharts = {};
let estacionAbierta = null;
let focoPrevio = null;

function avisoEstacion24h(texto, ocultarGraficas) {
  const aviso = document.getElementById('gwStEstado24');
  if (!aviso) return;
  aviso.textContent = texto;
  aviso.hidden = !texto;
  document.querySelectorAll('.gw-station-chart-block').forEach((b) => { b.hidden = !!ocultarGraficas; });
}

function destruirStationCharts() {
  Object.values(stationCharts).forEach(c => c && c.destroy());
  stationCharts = {};
}

async function openStationModal(stationId, nombre) {
  const modal = document.getElementById('gwStationModal');
  const titulo = document.getElementById('gwStationModalTitle');
  if (!modal || !titulo) return;
  titulo.textContent = `${nombre} — últimas 24h y semana`;
  modal.classList.add('show');
  focoPrevio = document.activeElement;
  document.getElementById('gwStationModalClose')?.focus();
  estacionAbierta = stationId;
  const vigente = () => estacionAbierta === stationId;
  destruirStationCharts();
  avisoEstacion24h('Cargando las últimas 24 horas...', false);
  cargarSemanaEstacion(stationId, vigente);

  try {
    const [data] = await Promise.all([pedirJson(`/api/estacion/${stationId}/historial?dias=1`), conChart()]);
    if (!vigente()) return;
    renderStationCharts(data);
    avisoEstacion24h(data.length ? '' : 'No hay datos de las últimas 24 horas para esta estación.', !data.length);
  } catch (e) {
    console.error('Error cargando historial de estacion', e);
    if (vigente()) avisoEstacion24h('No se pudo cargar el historial de las últimas 24 horas.', true);
  }
}

function closeStationModal() {
  const modal = document.getElementById('gwStationModal');
  if (modal) modal.classList.remove('show');
  estacionAbierta = null;
  focoPrevio?.focus?.({ preventScroll: true });
  focoPrevio = null;
}

function renderStationCharts(data) {
  destruirStationCharts();
  if (!data.length) return;

  // El modal siempre tiene fondo blanco (independiente del tema de la
  // pagina), asi que los textos de las graficas van siempre oscuros.
  const textColor = '#333333';
  const labels = data.map(d => {
    const t = new Date(d.timestamp);
    return t.getHours().toString().padStart(2, '0') + ':00';
  });

  // Una linea de un solo punto no dibuja nada si el punto no se ve.
  const pointRadius = data.length === 1 ? 4 : 0;

  const baseOpts = {
    responsive: true, maintainAspectRatio: false,
    plugins: { legend: { labels: { color: textColor, font: { size: 10 }, boxWidth: 10 } } },
    scales: {
      x: { ticks: { color: textColor, font: { size: 9 } }, grid: { display: false } },
      y: { ticks: { color: textColor, font: { size: 9 } }, grid: { color: 'rgba(0,0,0,0.08)' } },
    },
  };

  stationCharts.temp = new Chart(document.getElementById('gwStChartTemp').getContext('2d'), {
    type: 'line',
    data: { labels, datasets: [
      { label: `Temp ${tempLabel()}`, data: data.map(d => tempNumero(d.temp_avg)), borderColor: '#fbbc04', backgroundColor: 'rgba(251,188,4,0.08)', fill: true, tension: 0.4, pointRadius, borderWidth: 2 },
      { label: `Punto de Rocío ${tempLabel()}`, data: data.map(d => tempNumero(d.dewpt_avg)), borderColor: '#66bb6a', backgroundColor: 'transparent', tension: 0.4, pointRadius, borderWidth: 2 },
    ]},
    options: baseOpts,
  });

  stationCharts.wind = new Chart(document.getElementById('gwStChartWind').getContext('2d'), {
    type: 'line',
    data: { labels, datasets: [
      { label: 'Viento km/h', data: data.map(d => d.viento_avg), borderColor: '#4fc3f7', backgroundColor: 'transparent', tension: 0.4, pointRadius, borderWidth: 2 },
      { label: 'Ráfaga km/h', data: data.map(d => d.rafaga_max), borderColor: '#ffa726', backgroundColor: 'transparent', tension: 0.4, pointRadius, borderWidth: 1.5, borderDash: [4, 3] },
    ]},
    options: baseOpts,
  });

  stationCharts.rain = new Chart(document.getElementById('gwStChartRain').getContext('2d'), {
    type: 'bar',
    data: { labels, datasets: [
      { label: 'Lluvia mm', data: data.map(d => d.lluvia_mm), backgroundColor: '#8ab4f8' },
    ]},
    options: baseOpts,
  });

  stationCharts.pressure = new Chart(document.getElementById('gwStChartPressure').getContext('2d'), {
    type: 'line',
    data: { labels, datasets: [
      { label: 'Presión hPa (máx)', data: data.map(d => d.presion_max), borderColor: '#5c6bc0', backgroundColor: 'transparent', tension: 0.3, pointRadius, borderWidth: 2 },
    ]},
    options: baseOpts,
  });

  stationCharts.solar = new Chart(document.getElementById('gwStChartSolar').getContext('2d'), {
    type: 'line',
    data: { labels, datasets: [
      { label: 'Radiación Solar W/m²', data: data.map(d => d.radiacion_solar_max), borderColor: '#ff8a65', backgroundColor: 'transparent', tension: 0.3, pointRadius, borderWidth: 2, yAxisID: 'y' },
      { label: 'UV', data: data.map(d => d.uv_max), borderColor: '#ce93d8', backgroundColor: 'transparent', tension: 0.3, pointRadius, borderWidth: 2, yAxisID: 'y1' },
    ]},
    options: { ...baseOpts, scales: { ...baseOpts.scales,
      y1: { position: 'right', ticks: { color: textColor, font: { size: 9 } }, grid: { display: false } } } },
  });
}

document.addEventListener('DOMContentLoaded', () => {
  const closeBtn = document.getElementById('gwStationModalClose');
  if (closeBtn) closeBtn.addEventListener('click', closeStationModal);
  const modal = document.getElementById('gwStationModal');
  if (modal) modal.addEventListener('click', (e) => { if (e.target === modal) closeStationModal(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && estacionAbierta) closeStationModal(); });
});
