import os
import io
import time
from concurrent.futures import ThreadPoolExecutor
import uuid
import requests
from werkzeug.utils import secure_filename
from flask import Blueprint, request, jsonify, render_template, send_file
from openpyxl import Workbook
from redis.exceptions import RedisError
from app import limiter, cache
from app.cuota_wu import sin_llave, tomar
from app.reenvio import reenviar_al_piloto
from app.security import clave_valida
from app.models.models import (
    PERIODOS_ANALISIS, Lectura, db, guardar_lectura, obtener_ultima_lectura,
    obtener_historial, obtener_stats_dia, obtener_stats_agrupadas,
    obtener_analisis_historico, obtener_datos_por_fecha,
    inicio_hoy_colombia_utc, obtener_rafaga_maxima_reciente, obtener_velocidad_viento_promedio_reciente,
    obtener_resumen_semana,
    obtener_noticias_hoy, crear_noticia, base_responde
)
from app.models.horas_estacion import obtener_horas_estacion
from app.models.reporte_velez import obtener_ultimo_reporte_publicado
from app.models.resumen_estacion import obtener_resumen_semanal
from datetime import datetime, timedelta

bp = Blueprint('api', __name__)


# Lo consulta el healthcheck del contenedor. Responde 200 aunque falle la base
# para que Traefik no saque de servicio las paginas que no la necesitan.
@bp.route('/salud')
@limiter.exempt
def salud():
    return jsonify({'estado': 'ok', 'db': base_responde()})

# ─── CONFIGURACION / CONSTANTES ───────────────────────────────
STATION_PASSKEY = os.environ.get('STATION_PASSKEY', '')
ADMIN_PASSKEY = os.environ.get('ADMIN_PASSKEY', '')
WU_API_KEY = os.environ.get('WU_API_KEY', '')

FINCA_LAT = 5.96
FINCA_LON = -73.63

DATOS_DESACTUALIZADOS_MIN = 15

UPLOADS_NOTICIAS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static', 'uploads', 'noticias')
EXTENSIONES_IMAGEN_VALIDAS = {'.jpg', '.jpeg', '.png', '.webp'}

# Estaciones publicas de Wunderground para el mapa de lluvias de la region
# (Guavata, Velez, Barbosa, Puente Nacional). No requieren ser propias:
# la API de lectura de WU permite consultar cualquier estacion publica
# con una sola API Key.
# lat/lon fija por estacion: se usa cuando WU no reporta, para que la
# estacion NO desaparezca del mapa (queda en gris 'sin_dato'). Las que
# reportan traen su lat/lon en vivo. Barbosa 2 y Puente Nacional usan la
# ubicacion aproximada del municipio (no exponen el punto exacto).
ESTACIONES_MAPA_LLUVIAS = [
    {"id": "IGUAVA3",  "nombre": "Guavatá (nuestra)", "lat": 5.94,     "lon": -73.73},
    {"id": "IBARBO1",  "nombre": "Barbosa 1",         "lat": 5.945381, "lon": -73.640910},
    {"id": "IBARBO2",  "nombre": "Barbosa 2",         "lat": 5.930000, "lon": -73.620000},
    {"id": "IVLEZ2",   "nombre": "Vélez 1",           "lat": 5.977131, "lon": -73.662934},
    {"id": "IVLEZ7",   "nombre": "Vélez 2",           "lat": 6.010081, "lon": -73.663589},
    {"id": "IPUENT49", "nombre": "Puente Nacional",   "lat": 5.878300, "lon": -73.677800},
]
# 6 estaciones cada 30 min caben en la parte del mapa de la cuota diaria de WU.
CACHE_MAPA_LLUVIAS_TTL = 1800
# La estacion que WU no alcanzo a responder conserva su ultimo dato (de hasta una hora) y se
# vuelve a pedir pronto. Con menos de 10 min, una sola estacion caida se comeria la cuota.
CACHE_MAPA_REINTENTO_TTL = 600
MAPA_EDAD_MAXIMA = 3600
TURNO_MAPA = 20

COLUMNAS_EXPORTAR = [
    ("timestamp", "Fecha/Hora (UTC)"),
    ("temp_exterior", "Temp. Exterior (C)"),
    ("humedad_exterior", "Humedad Exterior (%)"),
    ("velocidad_viento", "Viento (km/h)"),
    ("rafaga_viento", "Rafaga (km/h)"),
    ("direccion_viento", "Direccion Viento (grados)"),
    ("lluvia_hora", "Lluvia por hora (mm)"),
    ("lluvia_dia", "Lluvia del dia (mm)"),
    ("presion_relativa", "Presion Relativa (hPa)"),
    ("uv_index", "Indice UV"),
    ("radiacion_solar", "Radiacion Solar (W/m2)"),
    ("punto_rocio", "Punto de Rocio (C)"),
    ("sensacion_termica", "Sensacion Termica (C)"),
]

# Vistas de las fases 2-4 (aun no construidas) - placeholder para que el
# menu no tenga enlaces rotos mientras se construyen una por una.
# 'reporte-velez' (Fase 1) ya tiene su propia vista real, ver mas abajo.
VISTAS_EN_CONSTRUCCION = {
    'rios': 'Ríos',
    'cultivos': 'Cultivos',
    'incendios': 'Incendios',
    'riesgo-geologico': 'Riesgo Geológico',
}

MARCA_AGUA_TEXTO = "www.nuestroclima.co"


# ─── HELPERS PRIVADOS ──────────────────────────────────────────
def _nivel_lluvia(mm_hr):
    """Clasifica segun la TASA de lluvia actual (mm/h), no el acumulado
    del dia: asi que en cuanto para de llover, la estacion vuelve a
    'sin_lluvia' sola, sin esperar a que pase la medianoche."""
    if mm_hr is None:
        return "sin_dato"
    if mm_hr <= 0:
        return "sin_lluvia"
    if mm_hr <= 2.5:
        return "bajo"
    if mm_hr <= 7.5:
        return "moderado"
    if mm_hr <= 15:
        return "alto"
    return "muy_alto"


def _consultar_estacion_wu(station_id):
    r = requests.get(
        "https://api.weather.com/v2/pws/observations/current",
        params={"stationId": station_id, "format": "json", "units": "m", "apiKey": WU_API_KEY},
        timeout=5,
    )
    r.raise_for_status()
    if r.status_code == 204:
        return None
    return (r.json().get("observations") or [None])[0]


# Un fallo tambien se recuerda ({}): si no, con Open-Meteo caido la portada tardaba 5 s cada vez.
@cache.memoize(timeout=300)
def obtener_estimado_open_meteo():
    """Clima actual aproximado (Open-Meteo) para usar cuando la estacion no reporta."""
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": FINCA_LAT,
                "longitude": FINCA_LON,
                "current": "temperature_2m,relative_humidity_2m,"
                           "wind_speed_10m,wind_direction_10m,surface_pressure,uv_index",
                "timezone": "America/Bogota",
            },
            timeout=5,
        )
        r.raise_for_status()
        cur = r.json().get("current", {})
        return {
            "temp_exterior": cur.get("temperature_2m"),
            "humedad_exterior": cur.get("relative_humidity_2m"),
            "velocidad_viento": cur.get("wind_speed_10m"),
            "direccion_viento": cur.get("wind_direction_10m"),
            "presion_relativa": cur.get("surface_pressure"),
            "uv_index": cur.get("uv_index"),
        }
    except Exception:
        return {}


def get_moon_phase(date):
    """Calcula la fase lunar aproximada (0-7)"""
    year = date.year
    month = date.month
    day = date.day
    if month < 3:
        year -= 1
        month += 12
    month += 1
    c = 365.25 * year
    e = 30.6 * month
    jd = c + e + day - 694039.09
    jd /= 29.5305882
    b = int(jd)
    jd -= b
    b = round(jd * 8)
    if b >= 8: b = 0
    return b


def _crear_vista_pendiente(slug, titulo):
    def vista():
        return render_template('paginas/proximamente.html', activo=slug, titulo_vista=titulo)
    vista.__name__ = f'vista_pendiente_{slug.replace("-", "_")}'
    return vista


# ─── INGESTA DE DATOS DE LA ESTACION PROPIA ────────────────────
@bp.route('/data/report/', methods=['POST', 'GET'])
@limiter.limit("120 per hour")
def recibir_datos():
    """La estación envía datos aquí cada 60 segundos"""
    if request.method == 'POST':
        datos = request.form.to_dict()
    else:
        datos = request.args.to_dict()

    if not datos:
        return "No data", 400

    if not clave_valida(datos.get('PASSKEY'), STATION_PASSKEY):
        return "Forbidden", 403

    # Con 500 la estacion reintenta; con OK la lectura se perdia sin aviso.
    if not guardar_lectura(datos):
        return "Error guardando", 500
    try:
        cache.delete_memoized(armar_lectura_actual)
    except RedisError as e:
        print(f"[Ingesta] Lectura guardada; no se pudo refrescar la cache: {e}")
    reenviar_al_piloto(datos)
    return "OK", 200


# ─── API: CLIMA Y ESTACION PROPIA ──────────────────────────────
# Cache corto: la usan la pagina (lectura inicial) y /api/actual, y la estacion reporta cada minuto.
@cache.memoize(timeout=30)
def armar_lectura_actual():
    datos = obtener_ultima_lectura()
    if not datos:
        return None

    datos["fase_lunar"] = get_moon_phase(datetime.now())

    timestamp = datos.get("timestamp")
    edad_min = None
    if timestamp:
        try:
            ts = timestamp[:-1] if timestamp.endswith("Z") else timestamp
            edad_min = (datetime.utcnow() - datetime.fromisoformat(ts)).total_seconds() / 60
        except Exception:
            edad_min = None

    if edad_min is not None and edad_min > DATOS_DESACTUALIZADOS_MIN:
        # Lluvia, sol y rafaga los dice solo la estacion: los de hace horas no son los de ahora.
        datos.update(lluvia_hora=None, radiacion_solar=None, rafaga_viento=None)
        if datetime.utcnow() - timedelta(minutes=edad_min) < inicio_hoy_colombia_utc():
            datos["lluvia_dia"] = None
        estimado = obtener_estimado_open_meteo()
        if estimado:
            datos.update(estimado)
            datos["fuente"] = "estimado"
            datos["ultimo_dato_real"] = timestamp
        else:
            datos["fuente"] = "real_desactualizado"
    else:
        datos["fuente"] = "real"
        rafaga_reciente = obtener_rafaga_maxima_reciente(15)
        if rafaga_reciente is not None:
            datos["rafaga_viento"] = max(rafaga_reciente, datos.get("rafaga_viento") or 0)
        velocidad_reciente = obtener_velocidad_viento_promedio_reciente(15)
        if velocidad_reciente is not None:
            datos["velocidad_viento"] = round(velocidad_reciente, 1)

    return datos


@bp.route('/api/actual')
@limiter.limit("300 per hour")
def api_actual():
    datos = armar_lectura_actual()
    if not datos:
        return jsonify({"error": "Sin datos aún. Esperando la estación..."}), 404
    return jsonify(datos)

@bp.route('/api/historial')
@limiter.limit("150 per hour")
@cache.cached(timeout=60, query_string=True)
def api_historial():
    horas = request.args.get('horas', 24, type=int)
    horas = max(1, min(horas, 24 * 30))
    datos = obtener_historial(horas)
    return jsonify(datos)

@bp.route('/api/stats')
@limiter.limit("150 per hour")
@cache.cached(timeout=60)
def api_stats():
    return jsonify(obtener_stats_dia())

@bp.route('/api/stats/comparative')
@limiter.limit("150 per hour")
@cache.cached(timeout=300)
def api_stats_comparative():
    stats = obtener_stats_agrupadas()

    analisis_texto = []

    semanas = obtener_analisis_historico('semanas')
    if len(semanas) >= 2:
        actual, anterior = semanas[0]["lluvia"], semanas[1]["lluvia"]
        if actual > anterior:
            analisis_texto.append(f"En esta semana (Semana {semanas[0]['fecha'].split('-')[1]}) ha llovido más que en la semana pasada.")
        elif actual < anterior:
            analisis_texto.append("La semana pasada llovió más que esta semana.")

    if len(stats["mensual"]) >= 2:
        temp_m1 = stats["mensual"][0]["temp_max"] or 0
        temp_m2 = stats["mensual"][1]["temp_max"] or 0

        if temp_m1 > temp_m2:
            analisis_texto.append(f"Este mes ha sido más caluroso que el mes anterior (Max {temp_m1}°C vs {temp_m2}°C).")
        elif temp_m1 < temp_m2:
            analisis_texto.append("El mes anterior fue más caluroso que este mes.")

    return jsonify({
        "datos": stats,
        "analisis": analisis_texto
    })

# ─── API: MAPA DE LLUVIAS Y ESTACIONES REGIONALES ──────────────
# Dos decimales (~1 km): ubica el municipio sin senalar la casa del dueno.
def _aproximar(coordenada):
    return round(float(coordenada), 2)


# La estacion SIEMPRE aparece con su ubicacion fija. Si WU no reporta queda
# en gris 'sin_dato'; lluvia_rate manda el color y el parpadeo.
def _entrada_vacia(est):
    return {
        "id": est["id"], "nombre": est["nombre"],
        "lat": _aproximar(est["lat"]), "lon": _aproximar(est["lon"]),
        "lluvia_mm": None, "nivel": "sin_dato", "lluvia_rate": None,
        "temp": None, "humedad": None, "viento": None, "obs_local": None,
    }


MAPA_SIN_DATOS = [_entrada_vacia(est) for est in ESTACIONES_MAPA_LLUVIAS]


def _entrada_mapa(est):
    """None si WU no respondio. Una estacion apagada si responde, solo que sin datos."""
    entrada = _entrada_vacia(est)
    try:
        obs = _consultar_estacion_wu(est["id"])
    except Exception as e:
        print(f"[MapaLluvias] Error consultando {est['id']}: {sin_llave(e)}")
        return None
    if obs:
        metric = obs.get("metric", {})
        lluvia_rate = metric.get("precipRate")
        entrada.update({
            "lat": _aproximar(obs.get("lat") or est["lat"]),
            "lon": _aproximar(obs.get("lon") or est["lon"]),
            "lluvia_mm": metric.get("precipTotal"),
            "nivel": _nivel_lluvia(lluvia_rate),
            "lluvia_rate": lluvia_rate,
            "temp": metric.get("temp"),
            "humedad": obs.get("humidity"),
            "viento": metric.get("windSpeed"),
            "obs_local": obs.get("obsTimeLocal"),
        })
    return entrada


def _edad(guardadas, est):
    momento, _ = guardadas.get(est["id"], (0, None))
    return time.time() - momento


def _consultar_mapa(guardadas):
    """Pone al dia en `guardadas` (id -> hora y entrada) las estaciones vencidas. False si falto alguna."""
    vencidas = [e for e in ESTACIONES_MAPA_LLUVIAS if _edad(guardadas, e) >= CACHE_MAPA_LLUVIAS_TTL]
    if not vencidas:
        return True
    if not tomar("mapa", cantidad=len(vencidas)):
        return False
    ahora = time.time()
    with ThreadPoolExecutor(max_workers=len(vencidas)) as hilos:
        respuestas = list(hilos.map(_entrada_mapa, vencidas))
    guardadas.update({e["id"]: (ahora, r) for e, r in zip(vencidas, respuestas) if r})
    return all(respuestas)


def _armar_mapa(guardadas):
    return [
        guardadas[e["id"]][1] if _edad(guardadas, e) < MAPA_EDAD_MAXIMA else _entrada_vacia(e)
        for e in ESTACIONES_MAPA_LLUVIAS
    ]


def _mapa_de_otra_visita(esperar=time.sleep):
    for _ in range(30):
        esperar(0.2)
        entradas = cache.get('mapa_lluvias')
        if entradas is not None:
            return entradas
    return None


def _mapa_con_cache():
    entradas = cache.get('mapa_lluvias')
    if entradas is not None:
        return entradas
    guardadas = cache.get('mapa_lluvias_ultimo') or {}
    # Consulta una sola visita; las demas usan el ultimo dato bueno o esperan ese resultado.
    if not cache.add('mapa_lluvias_turno', 1, timeout=TURNO_MAPA):
        return _armar_mapa(guardadas) if guardadas else _mapa_de_otra_visita() or MAPA_SIN_DATOS
    try:
        completo = _consultar_mapa(guardadas)
        entradas = _armar_mapa(guardadas)
        cache.set('mapa_lluvias_ultimo', guardadas, timeout=MAPA_EDAD_MAXIMA)
        cache.set('mapa_lluvias', entradas, timeout=CACHE_MAPA_LLUVIAS_TTL if completo else CACHE_MAPA_REINTENTO_TTL)
        return entradas
    finally:
        cache.delete('mapa_lluvias_turno')


@bp.route('/api/mapa_lluvias')
@limiter.limit("60 per hour")
def api_mapa_lluvias():
    if not WU_API_KEY:
        return jsonify([])
    try:
        return jsonify(_mapa_con_cache())
    except RedisError as e:
        # Sin contador no se consulta WU: agotar la cuota cortaria la lectura de la estacion.
        print(f"[MapaLluvias] Sin Redis: {e}")
        return jsonify(MAPA_SIN_DATOS)


@bp.route('/api/estacion/<station_id>/historial')
@limiter.limit("80 per hour")
@cache.cached(timeout=180, query_string=True)
def api_estacion_historial(station_id):
    ids_validos = {e["id"] for e in ESTACIONES_MAPA_LLUVIAS}
    if station_id not in ids_validos:
        return jsonify({"error": "Estacion desconocida"}), 404
    # De cara al publico solo se muestra la ultima semana. El historial
    # completo (hasta 2 anos, traido por scripts/backfill_historial_wu.py)
    # queda guardado en la base de datos para uso interno/privado.
    dias = request.args.get('dias', 7, type=int)
    dias = max(1, min(dias, 7))
    return jsonify([h.to_dict() for h in obtener_horas_estacion(station_id, dias)])


@bp.route('/api/estacion/<station_id>/semana')
@limiter.limit("80 per hour")
@cache.cached(timeout=180)
def api_estacion_semana(station_id):
    ids_validos = {e["id"] for e in ESTACIONES_MAPA_LLUVIAS}
    if station_id not in ids_validos:
        return jsonify({"error": "Estacion desconocida"}), 404
    return jsonify(obtener_resumen_semanal(station_id))


# ─── API: REPORTE PROVINCIA DE VELEZ ───────────────────────────
@bp.route('/api/reporte_velez')
@limiter.limit("60 per hour")
def api_reporte_velez():
    # Cadencia publica semanal (Principio #2): esta ruta jamas calcula en
    # vivo, solo sirve el ultimo snapshot ya congelado por
    # scripts/publicar_reporte_velez.py. FEWS/IDEAM nunca se consultan
    # desde aqui ni desde el navegador (Principio #1).
    publicado = obtener_ultimo_reporte_publicado()
    if not publicado:
        return jsonify({"disponible": False}), 200
    return jsonify({"disponible": True, **publicado})

@bp.route('/api/reporte_velez/pdf')
@limiter.limit("20 per hour")
def api_reporte_velez_pdf():
    publicado = obtener_ultimo_reporte_publicado()
    if not publicado:
        return jsonify({"error": "Aun no hay un reporte publicado"}), 404

    from weasyprint import HTML
    html = render_template(
        'paginas/reporte-velez-pdf.html',
        reporte=publicado,
        marca_agua=MARCA_AGUA_TEXTO,
    )
    buffer = io.BytesIO()
    HTML(string=html, base_url=request.host_url).write_pdf(buffer)
    buffer.seek(0)

    fecha = publicado['fecha_publicacion'][:10]
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"reporte_velez_{fecha}.pdf",
        mimetype="application/pdf",
    )


# ─── API: ANALISIS HISTORICO Y EXPORTACION ─────────────────────
@bp.route('/api/analisis')
@limiter.limit("80 per hour")
@cache.cached(timeout=300, query_string=True)
def api_analisis():
    tipo = request.args.get('tipo', 'dias')
    tipo = 'años' if tipo == 'anos' else tipo
    if tipo not in PERIODOS_ANALISIS:
        return jsonify({"error": "tipo invalido"}), 400
    datos = obtener_analisis_historico(tipo)
    return jsonify(datos)

@bp.route('/api/analisis/semana')
@limiter.limit("80 per hour")
@cache.cached(timeout=300)
def api_analisis_semana():
    return jsonify(obtener_resumen_semana())

@bp.route('/api/fecha')
@limiter.limit("80 per hour")
def api_fecha():
    fecha = request.args.get('fecha')
    if not fecha:
        return jsonify({"error": "Falta el parametro 'fecha' (YYYY-MM-DD)"}), 400
    datos = obtener_datos_por_fecha(fecha)
    if datos is None:
        return jsonify({"error": "Formato de fecha invalido, usa YYYY-MM-DD"}), 400
    return jsonify(datos)

@bp.route('/api/exportar')
@limiter.limit("20 per hour")
def api_exportar():
    dias = request.args.get('dias', 7, type=int)
    dias = max(1, min(dias, 90))
    desde = datetime.utcnow() - timedelta(days=dias)
    # Fila por fila: con todo en memoria, varias descargas a la vez tumbaban el contenedor.
    filas = db.session.query(*[getattr(Lectura, campo) for campo, _ in COLUMNAS_EXPORTAR]).filter(
        Lectura.timestamp >= desde).order_by(Lectura.timestamp.asc()).yield_per(1000)

    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Clima")
    ws.append([titulo for _, titulo in COLUMNAS_EXPORTAR])
    for momento, *valores in filas:
        ws.append([momento.isoformat() + "Z", *valores])

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    nombre = f"clima_guavata_{datetime.utcnow().strftime('%Y-%m-%d')}.xlsx"
    return send_file(
        buffer,
        as_attachment=True,
        download_name=nombre,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ─── API: NOTICIAS (publica) ───────────────────────────────────
@bp.route('/api/noticias')
@limiter.limit("120 per hour")
@cache.cached(timeout=60)
def api_noticias():
    return jsonify(obtener_noticias_hoy())


# ─── VISTAS DEL SITIO PUBLICO ───────────────────────────────────
@bp.route('/')
def dashboard():
    # La lectura va dentro del HTML para que se vea en la primera pintura, sin esperar a /api/actual.
    try:
        inicial = armar_lectura_actual()
    except Exception:
        inicial = None
    return render_template('paginas/index.html', lectura_inicial=inicial)

@bp.route('/inicio')
def inicio():
    return render_template('paginas/inicio.html', activo='inicio')

@bp.route('/mapa-estaciones')
def mapa_estaciones():
    return render_template('paginas/index.html')

@bp.route('/reporte-velez')
def reporte_velez():
    return render_template('paginas/reporte-velez.html', activo='reporte-velez')

@bp.route('/privacidad')
def privacidad():
    return render_template('legal/privacidad.html', activo='privacidad')

@bp.route('/nosotros')
def nosotros():
    return render_template('paginas/proximamente.html', activo='nosotros', titulo_vista='Nosotros')

for _slug, _titulo in VISTAS_EN_CONSTRUCCION.items():
    bp.add_url_rule(f'/{_slug}', view_func=_crear_vista_pendiente(_slug, _titulo))


# ─── ADMINISTRACION ─────────────────────────────────────────────
@bp.route('/admin/noticias', methods=['GET', 'POST'])
@limiter.limit("30 per hour", methods=["GET"])
@limiter.limit("10 per hour", methods=["POST"])  # mas estricto: aca se prueba la clave
def admin_noticias():
    error = None
    exito = False

    if request.method == 'POST':
        if not clave_valida(request.form.get('clave'), ADMIN_PASSKEY):
            error = "Clave incorrecta."
        else:
            titulo = (request.form.get('titulo') or '').strip()
            texto = (request.form.get('texto') or '').strip()
            tipo = request.form.get('tipo') if request.form.get('tipo') in ('informativa', 'alerta') else 'informativa'
            if not titulo or not texto:
                error = "Falta el título o el texto."
            else:
                imagen_url = None
                archivo = request.files.get('imagen')
                if archivo and archivo.filename:
                    ext = os.path.splitext(archivo.filename)[1].lower()
                    if ext not in EXTENSIONES_IMAGEN_VALIDAS:
                        error = "Formato de imagen no soportado (usa jpg, png o webp)."
                    else:
                        os.makedirs(UPLOADS_NOTICIAS_DIR, exist_ok=True)
                        nombre_archivo = f"{uuid.uuid4().hex}{ext}"
                        archivo.save(os.path.join(UPLOADS_NOTICIAS_DIR, secure_filename(nombre_archivo)))
                        imagen_url = f"/static/uploads/noticias/{nombre_archivo}"
                if not error:
                    crear_noticia(tipo, titulo, texto, imagen_url)
                    exito = True

    noticias = obtener_noticias_hoy()
    return render_template('admin/noticias.html', error=error, exito=exito, noticias=noticias)
