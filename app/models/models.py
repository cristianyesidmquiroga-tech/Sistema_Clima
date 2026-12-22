import math
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import cast, null, text
from sqlalchemy.sql import func
from sqlalchemy.orm import validates
from datetime import datetime, timedelta

db = SQLAlchemy()

COLOMBIA = 'America/Bogota'
ESTACION_PROPIA = 'IGUAVA3'


# Los timestamps se guardan en UTC sin zona; los dias se cuentan en hora de Colombia.
def _hora_colombia(columna):
    return func.timezone(COLOMBIA, func.timezone('UTC', columna))


def inicio_hoy_colombia_utc(ahora_utc=None):
    ahora_utc = ahora_utc or datetime.utcnow()
    local = ahora_utc - timedelta(hours=5)
    return datetime.combine(local.date(), datetime.min.time()) + timedelta(hours=5)


# Recien pasada la medianoche WU aun entrega el acumulado de ayer. Como es un
# acumulado, saltarse esos minutos no pierde lluvia: queda en las lecturas siguientes.
MINUTOS_CAMBIO_DE_DIA = 10


def lluvia_del_dia(momento=None, acumulado=None):
    local = _hora_colombia(Lectura.timestamp if momento is None else momento)
    mismo_dia = func.date_trunc('day', local - timedelta(minutes=MINUTOS_CAMBIO_DE_DIA)) == func.date_trunc('day', local)
    return func.max(Lectura.lluvia_dia if acumulado is None else acumulado).filter(mismo_dia)


# ─── MODELOS (tablas) ──────────────────────────────────────────
class Lectura(db.Model):
    __tablename__ = 'lecturas'
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    temp_exterior = db.Column(db.Float)
    temp_interior = db.Column(db.Float)
    humedad_exterior = db.Column(db.Float)
    humedad_interior = db.Column(db.Float)
    velocidad_viento = db.Column(db.Float)
    rafaga_viento = db.Column(db.Float)
    direccion_viento = db.Column(db.Integer)
    lluvia_hora = db.Column(db.Float)
    lluvia_dia = db.Column(db.Float)
    lluvia_evento = db.Column(db.Float)
    presion_relativa = db.Column(db.Float)
    presion_absoluta = db.Column(db.Float)
    uv_index = db.Column(db.Integer)
    radiacion_solar = db.Column(db.Float)
    punto_rocio = db.Column(db.Float)
    sensacion_termica = db.Column(db.Float)
    passkey = db.Column(db.String(100))

    def __init__(self, temp_exterior=None, temp_interior=None, humedad_exterior=None,
                 humedad_interior=None, velocidad_viento=None, rafaga_viento=None,
                 direccion_viento=None, lluvia_hora=None, lluvia_dia=None,
                 lluvia_evento=None, presion_relativa=None, presion_absoluta=None,
                 uv_index=None, radiacion_solar=None, punto_rocio=None,
                 sensacion_termica=None, passkey=None):
        self.temp_exterior = temp_exterior
        self.temp_interior = temp_interior
        self.humedad_exterior = humedad_exterior
        self.humedad_interior = humedad_interior
        self.velocidad_viento = velocidad_viento
        self.rafaga_viento = rafaga_viento
        self.direccion_viento = direccion_viento
        self.lluvia_hora = lluvia_hora
        self.lluvia_dia = lluvia_dia
        self.lluvia_evento = lluvia_evento
        self.presion_relativa = presion_relativa
        self.presion_absoluta = presion_absoluta
        self.uv_index = uv_index
        self.radiacion_solar = radiacion_solar
        self.punto_rocio = punto_rocio
        self.sensacion_termica = sensacion_termica
        self.passkey = passkey

    def to_dict(self):
        return {
            'id': self.id,
            'timestamp': self.timestamp.isoformat() + "Z" if self.timestamp else None,
            'temp_exterior': self.temp_exterior,
            'humedad_exterior': self.humedad_exterior,
            'velocidad_viento': self.velocidad_viento,
            'rafaga_viento': self.rafaga_viento,
            'direccion_viento': self.direccion_viento,
            'lluvia_hora': self.lluvia_hora,
            'lluvia_dia': self.lluvia_dia,
            'lluvia_evento': self.lluvia_evento,
            'presion_relativa': self.presion_relativa,
            'presion_absoluta': self.presion_absoluta,
            'uv_index': self.uv_index,
            'radiacion_solar': self.radiacion_solar,
            'punto_rocio': self.punto_rocio,
            'sensacion_termica': self.sensacion_termica
        }


class HistorialEstacion(db.Model):
    """
    Historial por hora de estaciones publicas de Wunderground (no propias),
    usado para el mapa de lluvias y los graficos de detalle por estacion.
    Se llena con scripts/backfill_historial_wu.py y se consulta desde
    /api/estacion/<id>/historial.
    """
    __tablename__ = 'historial_estaciones'
    id = db.Column(db.Integer, primary_key=True)
    station_id = db.Column(db.String(20), nullable=False, index=True)
    timestamp = db.Column(db.DateTime, nullable=False, index=True)
    temp_avg = db.Column(db.Float)
    temp_max = db.Column(db.Float)
    temp_min = db.Column(db.Float)
    dewpt_avg = db.Column(db.Float)
    humedad_avg = db.Column(db.Float)
    humedad_max = db.Column(db.Float)
    humedad_min = db.Column(db.Float)
    viento_avg = db.Column(db.Float)
    viento_max = db.Column(db.Float)
    rafaga_max = db.Column(db.Float)
    direccion_viento_avg = db.Column(db.Integer)
    lluvia_mm = db.Column(db.Float)
    lluvia_rate_max = db.Column(db.Float)
    presion_max = db.Column(db.Float)
    presion_min = db.Column(db.Float)
    radiacion_solar_max = db.Column(db.Float)
    uv_max = db.Column(db.Float)

    __table_args__ = (
        db.UniqueConstraint('station_id', 'timestamp', name='uq_estacion_timestamp'),
    )

    def to_dict(self):
        return {
            'timestamp': self.timestamp.isoformat() + "Z" if self.timestamp else None,
            'temp_avg': self.temp_avg,
            'temp_max': self.temp_max,
            'temp_min': self.temp_min,
            'dewpt_avg': self.dewpt_avg,
            'humedad_avg': self.humedad_avg,
            'humedad_max': self.humedad_max,
            'humedad_min': self.humedad_min,
            'viento_avg': self.viento_avg,
            'viento_max': self.viento_max,
            'rafaga_max': self.rafaga_max,
            'direccion_viento_avg': self.direccion_viento_avg,
            'lluvia_mm': self.lluvia_mm,
            'lluvia_rate_max': self.lluvia_rate_max,
            'presion_max': self.presion_max,
            'presion_min': self.presion_min,
            'radiacion_solar_max': self.radiacion_solar_max,
            'uv_max': self.uv_max,
        }


class Noticia(db.Model):
    """
    Noticias para la provincia. La landing publica solo muestra las de
    hoy (ver obtener_noticias_hoy), pero ninguna se borra nunca: quedan
    todas guardadas como archivo historico.
    """
    __tablename__ = 'noticias'
    id = db.Column(db.Integer, primary_key=True)
    tipo = db.Column(db.String(20), nullable=False, default='informativa')  # informativa | alerta
    titulo = db.Column(db.String(160), nullable=False)
    texto = db.Column(db.Text, nullable=False)
    imagen_url = db.Column(db.String(300))
    fecha_publicacion = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    @validates('tipo')
    def _validar_tipo(self, key, valor):
        if valor not in ('informativa', 'alerta'):
            raise ValueError(f"tipo de noticia invalido: {valor!r}")
        return valor

    def to_dict(self):
        return {
            'id': self.id,
            'tipo': self.tipo,
            'titulo': self.titulo,
            'texto': self.texto,
            'imagen_url': self.imagen_url,
            'fecha_publicacion': self.fecha_publicacion.isoformat() + "Z" if self.fecha_publicacion else None,
        }


# ─── UTILIDADES DE CONVERSION Y CALIBRACION ────────────────────
def fahrenheit_a_celsius(f):
    if f is None:
        return None
    try:
        return round((float(f) - 32) * 5 / 9, 1)
    except Exception:
        return None


def mph_a_kmh(mph):
    if mph is None:
        return None
    try:
        return round(float(mph) * 1.60934, 1)
    except Exception:
        return None


def pulgadas_a_mm(pulgadas):
    if pulgadas is None:
        return None
    try:
        return round(float(pulgadas) * 25.4, 2)
    except Exception:
        return None


def inhg_a_hpa(inhg):
    if inhg is None:
        return None
    try:
        return round(float(inhg) * 33.8639, 1)
    except Exception:
        return None


def aplicar_compensacion_termica(temp_c, radiacion, viento_kmh):
    """Corrige el autocalentamiento del sensor exterior por sol directo
    sobre su carcasa. Calibrado contra clima.com/Google el 2026-07-25:
    con radiacion=1453 W/m2 y viento=1.6 km/h, el sensor marcaba ~30.6C
    crudo cuando la referencia real era ~20-23C (offset necesario ~8C)."""
    if temp_c is None or radiacion is None or viento_kmh is None:
        return temp_c

    try:
        rad = float(radiacion)
        viento = float(viento_kmh)
        temp = float(temp_c)

        if rad > 1200:   base = 8.0
        elif rad > 900:  base = 6.0
        elif rad > 600:  base = 4.0
        elif rad > 300:  base = 2.0
        else:             base = 0.0

        if base == 0.0:
            return round(temp, 1)

        # El viento enfria por conveccion la carcasa del sensor, reduce el error
        if viento >= 10:   factor = 0.4
        elif viento >= 5:  factor = 0.6
        elif viento >= 3:  factor = 0.8
        else:               factor = 1.0

        offset = base * factor
        return round(temp - offset, 1)
    except Exception:
        return temp_c


def a_entero(valor):
    if valor is None:
        return None
    try:
        return int(round(float(valor)))
    except Exception:
        return None


def _presion_vapor_saturado(temp_c):
    """Formula de Magnus-Tetens (hPa)."""
    return 6.1094 * math.exp(17.625 * temp_c / (temp_c + 243.04))


def corregir_humedad_por_temp(humedad_raw, temp_raw, temp_corregida):
    """El sensor de humedad esta en la misma carcasa que se recalienta con
    el sol, por lo que su lectura de humedad relativa sale mas baja de lo
    real (mismo vapor de agua, pero a una temperatura mas alta). Se recalcula
    la humedad relativa que corresponde al vapor de agua medido, evaluado a
    la temperatura ya corregida por aplicar_compensacion_termica."""
    if humedad_raw is None or temp_raw is None or temp_corregida is None:
        return humedad_raw
    try:
        h = float(humedad_raw)
        t_raw = float(temp_raw)
        t_corr = float(temp_corregida)
        if t_raw == t_corr:
            return round(h, 1)
        vapor = (h / 100.0) * _presion_vapor_saturado(t_raw)
        h_corr = (vapor / _presion_vapor_saturado(t_corr)) * 100.0
        return round(max(0.0, min(100.0, h_corr)), 1)
    except Exception:
        return humedad_raw


def get_field(datos, *nombres):
    for nombre in nombres:
        valor = datos.get(nombre)
        if valor is not None:
            return valor
    return None

def absoluta_a_relativa(hpa, altitud_m=1800):
    if hpa is None:
        return None
    try:
        return round(hpa / ((1 - (0.0065 * altitud_m / 288.15)) ** 5.255), 1)
    except Exception:
        return None


# ─── LECTURAS PROPIAS: ESCRITURA ────────────────────────────────
def guardar_lectura(datos_raw):
    try:
        temp_ext_raw = fahrenheit_a_celsius(datos_raw.get('tempf'))
        radiacion_solar = datos_raw.get('solarradiation')
        viento_vel = mph_a_kmh(datos_raw.get('windspeedmph'))
        sensacion_raw = fahrenheit_a_celsius(get_field(datos_raw, 'feelslikef', 'feelslike'))

        temp_ext_calibrada = aplicar_compensacion_termica(temp_ext_raw, radiacion_solar, viento_vel)

        hay_temps = temp_ext_raw is not None and temp_ext_calibrada is not None
        offset_aplicado = (temp_ext_raw - temp_ext_calibrada) if hay_temps else 0
        sensacion_calibrada = round(sensacion_raw - offset_aplicado, 1) if sensacion_raw is not None else None
        humedad_calibrada = corregir_humedad_por_temp(datos_raw.get('humidity'), temp_ext_raw, temp_ext_calibrada)

        nueva_lectura = Lectura(
            temp_exterior=temp_ext_calibrada,
            temp_interior=fahrenheit_a_celsius(get_field(datos_raw, 'tempinf', 'indoortempf')),
            humedad_exterior=humedad_calibrada,
            humedad_interior=get_field(datos_raw, 'humidityin', 'indoorhumidity'),
            velocidad_viento=viento_vel,
            rafaga_viento=mph_a_kmh(datos_raw.get('windgustmph')),
            direccion_viento=a_entero(datos_raw.get('winddir')),
            lluvia_hora=pulgadas_a_mm(datos_raw.get('rainratein')),
            lluvia_dia=pulgadas_a_mm(datos_raw.get('dailyrainin')),
            lluvia_evento=pulgadas_a_mm(datos_raw.get('eventrainin')),
            presion_absoluta=inhg_a_hpa(datos_raw.get('baromabsin')),
            presion_relativa=inhg_a_hpa(datos_raw.get('baromrelin')) or absoluta_a_relativa(inhg_a_hpa(datos_raw.get('baromabsin'))),
            uv_index=a_entero(datos_raw.get('uv')),
            radiacion_solar=radiacion_solar,
            punto_rocio=fahrenheit_a_celsius(get_field(datos_raw, 'dewptf', 'dewpoint')),
            sensacion_termica=sensacion_calibrada,
            passkey='estacion'
        )

        db.session.add(nueva_lectura)
        db.session.commit()
        return True
    except Exception as e:
        db.session.rollback()
        print(f"[DB] Error guardando: {e}")
        return False


def base_responde():
    try:
        db.session.execute(text('SELECT 1'))
        return True
    except Exception:
        db.session.rollback()
        return False


# ─── LECTURAS PROPIAS: CONSULTAS ────────────────────────────────
def obtener_ultima_lectura():
    lectura = Lectura.query.order_by(Lectura.timestamp.desc()).first()
    return lectura.to_dict() if lectura else None


def obtener_historial(horas=24):
    limite = datetime.utcnow() - timedelta(hours=horas)
    lecturas = Lectura.query.filter(Lectura.timestamp >= limite).order_by(Lectura.timestamp.asc()).all()
    return [l.to_dict() for l in lecturas]


def obtener_stats_dia():
    limite = datetime.utcnow() - timedelta(hours=24)
    stats = db.session.query(
        func.max(Lectura.temp_exterior).label('temp_max'),
        func.min(Lectura.temp_exterior).label('temp_min'),
        func.max(Lectura.humedad_exterior).label('hum_max'),
        func.min(Lectura.humedad_exterior).label('hum_min'),
        func.max(Lectura.velocidad_viento).label('viento_max'),
        func.max(Lectura.rafaga_viento).label('rafaga_max'),
        func.max(Lectura.uv_index).label('uv_max')
    ).filter(Lectura.timestamp >= limite).first()

    if stats:
        return {
            'temp_max': stats.temp_max,
            'temp_min': stats.temp_min,
            'hum_max': stats.hum_max,
            'hum_min': stats.hum_min,
            'viento_max': stats.viento_max,
            'rafaga_max': stats.rafaga_max,
            'lluvia_total': lluvia_desde(inicio_hoy_colombia_utc()),
            'uv_max': stats.uv_max
        }
    return {}


def obtener_stats_agrupadas():
    """Obtiene agregaciones por semana y mes usando to_char (PostgreSQL)"""

    mensual = db.session.query(
        func.to_char(_hora_colombia(Lectura.timestamp), 'YYYY-MM').label('mes'),
        func.max(Lectura.temp_exterior).label('temp_max'),
        func.min(Lectura.temp_exterior).label('temp_min'),
        lluvia_del_dia().label('lluvia_max_diaria'),
        func.sum(Lectura.lluvia_hora).label('estimacion_lluvia_total')
    ).group_by('mes').order_by(func.to_char(_hora_colombia(Lectura.timestamp), 'YYYY-MM').desc()).limit(12).all()

    semanal = db.session.query(
        func.to_char(_hora_colombia(Lectura.timestamp), 'IYYY-IW').label('semana'),
        func.max(Lectura.temp_exterior).label('temp_max'),
        func.min(Lectura.temp_exterior).label('temp_min'),
        lluvia_del_dia().label('lluvia_max_diaria')
    ).group_by('semana').order_by(func.to_char(_hora_colombia(Lectura.timestamp), 'IYYY-IW').desc()).limit(12).all()

    return {
        "mensual": [
            {
                "mes": m.mes,
                "temp_max": m.temp_max,
                "temp_min": m.temp_min,
                "lluvia_max_diaria": m.lluvia_max_diaria,
                "estimacion_lluvia_total": m.estimacion_lluvia_total
            } for m in mensual
        ],
        "semanal": [
            {
                "semana": s.semana,
                "temp_max": s.temp_max,
                "temp_min": s.temp_min,
                "lluvia_max_diaria": s.lluvia_max_diaria
            } for s in semanal
        ]
    }


def obtener_rafaga_maxima_reciente(minutos=15):
    """Rafaga mas fuerte detectada en los ultimos N minutos, para no perder
    picos de viento breves que ocurren entre un reporte y otro."""
    limite = datetime.utcnow() - timedelta(minutes=minutos)
    return db.session.query(func.max(Lectura.rafaga_viento)).filter(Lectura.timestamp >= limite).scalar()


def obtener_velocidad_viento_promedio_reciente(minutos=15):
    """Promedio de viento sostenido de los ultimos N minutos. El anemometro
    tiene un umbral minimo de arranque y marca 0 seguido aunque haya brisa,
    el promedio reciente representa mejor el viento real que el instante."""
    limite = datetime.utcnow() - timedelta(minutes=minutos)
    return db.session.query(func.avg(Lectura.velocidad_viento)).filter(Lectura.timestamp >= limite).scalar()


def _momentos_propios(desde, hasta=None):
    """Lecturas de la estacion propia mas las horas que WU guardo de ella: si el
    servidor estuvo caido, la lluvia de ese rato solo quedo en el historial."""
    propias = db.session.query(
        Lectura.timestamp.label('momento'), Lectura.temp_exterior.label('temp'),
        Lectura.lluvia_dia.label('lluvia'), Lectura.id.label('lectura'))
    de_wu = db.session.query(
        HistorialEstacion.timestamp, cast(null(), db.Float), HistorialEstacion.lluvia_mm, cast(null(), db.Integer),
    ).filter(HistorialEstacion.station_id == ESTACION_PROPIA)
    if desde is not None:
        propias = propias.filter(Lectura.timestamp >= desde)
        de_wu = de_wu.filter(HistorialEstacion.timestamp >= desde)
    if hasta is not None:
        propias = propias.filter(Lectura.timestamp < hasta)
        de_wu = de_wu.filter(HistorialEstacion.timestamp < hasta)
    return propias.union_all(de_wu).subquery().c


def lluvia_desde(limite, hasta=None):
    """Lluvia caida desde `limite`. Al primer dia se le resta lo que ya llevaba,
    para que dos periodos seguidos no cuenten la misma lluvia. None si no hay dato."""
    m = _momentos_propios(inicio_hoy_colombia_utc(limite), hasta)
    dia = func.date_trunc('day', _hora_colombia(m.momento)).label('dia')
    filas = db.session.query(
        dia,
        lluvia_del_dia(m.momento, m.lluvia).label('total'),
        lluvia_del_dia(m.momento, m.lluvia).filter(m.momento < limite).label('antes'),
    ).group_by(dia).all()
    dias = [max(f.total - (f.antes or 0), 0) for f in filas if f.total is not None]
    return round(sum(dias), 1) if dias else None


def obtener_datos_por_fecha(fecha_str):
    """Estadisticas del clima para un dia de Colombia (YYYY-MM-DD)."""
    try:
        inicio = datetime.strptime(fecha_str, "%Y-%m-%d") + timedelta(hours=5)
        fin = inicio + timedelta(days=1)
    except (ValueError, OverflowError):
        return None

    stats = db.session.query(
        func.count(Lectura.id).label('cantidad'),
        func.avg(Lectura.temp_exterior).label('temp_avg'),
        func.max(Lectura.temp_exterior).label('temp_max'),
        func.min(Lectura.temp_exterior).label('temp_min'),
        func.avg(Lectura.humedad_exterior).label('hum_avg'),
        func.max(Lectura.humedad_exterior).label('hum_max'),
        func.min(Lectura.humedad_exterior).label('hum_min'),
        func.max(Lectura.velocidad_viento).label('viento_max'),
        func.max(Lectura.rafaga_viento).label('rafaga_max'),
        func.max(Lectura.uv_index).label('uv_max'),
    ).filter(Lectura.timestamp >= inicio, Lectura.timestamp < fin).first()

    if not stats or not stats.cantidad:
        return {"fecha": fecha_str, "con_datos": False}

    return {
        "fecha": fecha_str,
        "con_datos": True,
        "lecturas": stats.cantidad,
        "temp_avg": round(stats.temp_avg, 1) if stats.temp_avg is not None else None,
        "temp_max": stats.temp_max,
        "temp_min": stats.temp_min,
        "hum_avg": round(stats.hum_avg, 1) if stats.hum_avg is not None else None,
        "hum_max": stats.hum_max,
        "hum_min": stats.hum_min,
        "viento_max": stats.viento_max,
        "rafaga_max": stats.rafaga_max,
        "lluvia_total": lluvia_desde(inicio, fin),
        "uv_max": stats.uv_max,
    }


def obtener_resumen_semana():
    """Extremos REALES (no promedio de promedios) de temperatura, humedad
    y viento de los ultimos 7 dias, consultando directo las lecturas
    crudas."""
    limite = datetime.utcnow() - timedelta(days=7)
    try:
        extremos = db.session.query(
            func.max(Lectura.temp_exterior).label('temp_max'),
            func.min(Lectura.temp_exterior).label('temp_min'),
            func.avg(Lectura.temp_exterior).label('temp_avg'),
            func.max(Lectura.humedad_exterior).label('humedad_max'),
            func.min(Lectura.humedad_exterior).label('humedad_min'),
            func.max(Lectura.velocidad_viento).label('viento_max'),
            func.min(Lectura.velocidad_viento).label('viento_min'),
        ).filter(Lectura.timestamp >= limite).one()

        def r(v):
            return round(v, 1) if v is not None else None

        return {
            'temp_max': r(extremos.temp_max),
            'temp_min': r(extremos.temp_min),
            'temp_avg': r(extremos.temp_avg),
            'humedad_max': r(extremos.humedad_max),
            'humedad_min': r(extremos.humedad_min),
            'viento_max': r(extremos.viento_max),
            'viento_min': r(extremos.viento_min),
            'lluvia_semana': lluvia_desde(limite),
        }
    except Exception as e:
        print(f"Error resumen semana: {e}")
        return {}


# tipo: formato del periodo, cuantos periodos se muestran y cuantos dias hay que leer.
PERIODOS_ANALISIS = {
    'dias': ('YYYY-MM-DD', 30, 31),
    'semanas': ('IYYY-IW', 12, 91),
    'meses': ('YYYY-MM', 12, 372),
    'años': ('YYYY', 5, None),
}


def obtener_analisis_historico(tipo="dias"):
    if tipo not in PERIODOS_ANALISIS:
        return []
    formato, cuantos, dias = PERIODOS_ANALISIS[tipo]
    try:
        # Primero por dia: lluvia_dia es un acumulado diario, asi que un mes es la suma de sus dias.
        primera, ultima = db.session.query(func.min(Lectura.timestamp), func.max(Lectura.timestamp)).one()
        if ultima is None:
            return []
        # El historial de WU puede empezar anos antes que la estacion: se cuenta desde la primera lectura.
        desde = max(primera, ultima - timedelta(days=dias)) if dias else primera
        m = _momentos_propios(desde)
        dia = func.date_trunc('day', _hora_colombia(m.momento)).label('dia')
        por_dia = db.session.query(
            dia,
            func.sum(m.temp).label('temp_suma'),
            func.count(m.temp).label('temp_cuantas'),
            func.count(m.lectura).label('lecturas'),
            lluvia_del_dia(m.momento, m.lluvia).label('lluvia'),
        ).group_by(dia).subquery()

        fecha = func.to_char(por_dia.c.dia, formato).label('fecha')
        filas = db.session.query(
            fecha,
            (func.sum(por_dia.c.temp_suma) / func.nullif(func.sum(por_dia.c.temp_cuantas), 0)).label('temp_avg'),
            func.sum(por_dia.c.lluvia).label('lluvia'),
        ).group_by(fecha).having(func.sum(por_dia.c.lecturas) > 0).order_by(fecha.desc()).limit(cuantos).all()

        return [{
            "fecha": f.fecha,
            "temp_avg": round(float(f.temp_avg), 1) if f.temp_avg is not None else None,
            "lluvia": round(f.lluvia or 0, 1),
        } for f in filas]
    except Exception as e:
        db.session.rollback()
        print(f"Error historico: {e}")
        return []


# ─── HISTORIAL DE ESTACIONES EXTERNAS: ESCRITURA ────────────────
def guardar_historial_estacion(station_id, obs):
    """Guarda (o actualiza si ya existe) una observacion horaria de una
    estacion externa de Wunderground. `obs` es el dict que devuelve la
    API de WU en metric (temp, humidity, windspeed, etc en metric)."""
    metric = obs.get('metric', {})
    ts_str = obs.get('obsTimeUtc')
    if not ts_str:
        return False
    ts = datetime.fromisoformat(ts_str.replace('Z', '+00:00')).replace(tzinfo=None)

    existente = HistorialEstacion.query.filter_by(station_id=station_id, timestamp=ts).first()
    fila = existente or HistorialEstacion(station_id=station_id, timestamp=ts)

    fila.temp_avg = metric.get('tempAvg')
    fila.temp_max = metric.get('tempHigh')
    fila.temp_min = metric.get('tempLow')
    fila.dewpt_avg = metric.get('dewptAvg')
    fila.humedad_avg = obs.get('humidityAvg')
    fila.humedad_max = obs.get('humidityHigh')
    fila.humedad_min = obs.get('humidityLow')
    fila.viento_avg = metric.get('windspeedAvg')
    fila.viento_max = metric.get('windspeedHigh')
    fila.rafaga_max = metric.get('windgustHigh')
    fila.direccion_viento_avg = obs.get('winddirAvg')
    fila.lluvia_mm = metric.get('precipTotal')
    fila.lluvia_rate_max = metric.get('precipRate')
    fila.presion_max = metric.get('pressureMax')
    fila.presion_min = metric.get('pressureMin')
    fila.radiacion_solar_max = obs.get('solarRadiationHigh')
    fila.uv_max = obs.get('uvHigh')

    if not existente:
        db.session.add(fila)
    db.session.commit()
    return True


# ─── NOTICIAS: ESCRITURA ─────────────────────────────────────────
def crear_noticia(tipo, titulo, texto, imagen_url=None):
    noticia = Noticia(tipo=tipo, titulo=titulo, texto=texto, imagen_url=imagen_url)
    db.session.add(noticia)
    db.session.commit()
    return noticia.to_dict()


# ─── NOTICIAS: CONSULTA ───────────────────────────────────────────
def obtener_noticias_hoy():
    """Noticias publicadas hoy (hora de Colombia), para la landing publica. No se
    borra nada: las noticias de dias anteriores quedan disponibles para
    siempre en la base de datos como archivo historico."""
    inicio_hoy = inicio_hoy_colombia_utc()
    filas = Noticia.query.filter(
        Noticia.fecha_publicacion >= inicio_hoy
    ).order_by(Noticia.fecha_publicacion.desc()).all()
    return [f.to_dict() for f in filas]
