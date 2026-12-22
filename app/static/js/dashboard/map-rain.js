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

  rainMap = L.map(mapEl, { center: [5.96, -73.68], zoom: 11, maxZoom: 12 });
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
  pintarEstaciones();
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

function pintarEstaciones() {
  if (!capaEstaciones || !datosMapa) return;
  capaEstaciones.clearLayers();
  const calor = [];
  datosMapa.forEach((est) => {
    if (est.lat == null || est.lon == null) return;
    const abrir = () => openStationModal(est.id, est.nombre);
    L.marker([est.lat, est.lon], { icon: iconoEstacion(est.nivel, debeParpadear(est)), title: est.nombre })
      .bindPopup(() => globoEstacion(est))
      .on('click', abrir)
      .on('keypress', (e) => { if (e.originalEvent.key === 'Enter') abrir(); })
      .addTo(capaEstaciones);
    if (est.lluvia_rate > 0) calor.push([est.lat, est.lon, Math.min(est.lluvia_rate, HEATMAP_RATE_MAX)]);
  });
  if (capaCalor) capaCalor.setLatLngs(calor);
}

async function fetchMapaLluvias() {
  try {
    datosMapa = await pedirJson('/api/mapa_lluvias');
    actualizarPromedioRegional(datosMapa);
    pintarEstaciones();
  } catch (e) {
    console.error('Error cargando mapa de lluvias', e);
  }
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
});
