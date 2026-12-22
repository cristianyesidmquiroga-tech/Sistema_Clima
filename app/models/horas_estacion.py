from datetime import datetime, timedelta

from sqlalchemy.sql import func

from app.models.models import (
    ESTACION_PROPIA, MINUTOS_CAMBIO_DE_DIA, HistorialEstacion, Lectura, aplicar_compensacion_termica,
    corregir_humedad_por_temp, db, inicio_hoy_colombia_utc, lluvia_del_dia,
)

COLOMBIA = timedelta(hours=-5)
# Con pocas lecturas (una caida a mitad de hora) la fila completa de WU describe mejor la hora.
LECTURAS_MINIMAS = 10
CAMPOS = [c.name for c in HistorialEstacion.__table__.columns if c.name not in ('id', 'station_id', 'timestamp')]


def _hora(momento):
    return momento.replace(minute=0, second=0, microsecond=0)


def _dia_local(momento):
    return (momento + COLOMBIA).date()


def _redondeo(valor):
    return None if valor is None else round(valor, 1)


def _horas_propias(desde):
    """hora -> (cuantas lecturas, valores). En lluvia_mm va el acumulado del dia."""
    hora = func.date_trunc('hour', Lectura.timestamp).label('hora')
    filas = db.session.query(
        hora,
        func.count(Lectura.id).label('cuantas'),
        func.avg(Lectura.temp_exterior).label('temp_avg'),
        func.max(Lectura.temp_exterior).label('temp_max'),
        func.min(Lectura.temp_exterior).label('temp_min'),
        func.avg(Lectura.punto_rocio).label('dewpt_avg'),
        func.avg(Lectura.humedad_exterior).label('humedad_avg'),
        func.max(Lectura.humedad_exterior).label('humedad_max'),
        func.min(Lectura.humedad_exterior).label('humedad_min'),
        func.avg(Lectura.velocidad_viento).label('viento_avg'),
        func.max(Lectura.velocidad_viento).label('viento_max'),
        func.max(Lectura.rafaga_viento).label('rafaga_max'),
        func.max(Lectura.lluvia_hora).label('lluvia_rate_max'),
        func.max(Lectura.presion_relativa).label('presion_max'),
        func.min(Lectura.presion_relativa).label('presion_min'),
        func.max(Lectura.radiacion_solar).label('radiacion_solar_max'),
        func.max(Lectura.uv_index).label('uv_max'),
        lluvia_del_dia().label('lluvia_mm'),
    ).filter(Lectura.timestamp >= desde).group_by(hora).all()
    return {
        f.hora: (f.cuantas, {c: _redondeo(getattr(f, c)) for c in f._fields if c not in ('hora', 'cuantas')})
        for f in filas
    }


def _corregir_sol(valores):
    """WU guarda el sensor crudo, que se recalienta al sol. La maxima se corrige igual que las
    lecturas; promedio y minima solo se bajan hasta ella, porque no se sabe cuanto sol hubo antes."""
    cruda = valores['temp_max']
    tope = aplicar_compensacion_termica(cruda, valores['radiacion_solar_max'], valores['viento_avg'])
    if tope is None or tope == cruda:
        return
    piso_humedad = corregir_humedad_por_temp(valores['humedad_min'], cruda, tope)
    for campo in ('temp_avg', 'temp_max', 'temp_min'):
        if valores[campo] is not None:
            valores[campo] = min(valores[campo], tope)
    for campo in ('humedad_avg', 'humedad_max', 'humedad_min'):
        if valores[campo] is not None and piso_humedad is not None:
            valores[campo] = max(valores[campo], piso_humedad)


def _horas_wu(station_id, desde):
    """hora -> (momento, valores). WU tambien entrega la lluvia acumulada desde medianoche."""
    filas = HistorialEstacion.query.filter(
        HistorialEstacion.station_id == station_id,
        HistorialEstacion.timestamp >= desde,
    ).order_by(HistorialEstacion.timestamp.asc()).all()
    horas = {}
    for f in filas:
        # Un corte parcial (00:09) y el completo (00:59) son la misma hora: queda el ultimo.
        valores = {c: getattr(f, c) for c in CAMPOS}
        if f.timestamp - inicio_hoy_colombia_utc(f.timestamp) < timedelta(minutes=MINUTOS_CAMBIO_DE_DIA):
            valores['lluvia_mm'] = None
        if station_id == ESTACION_PROPIA:
            _corregir_sol(valores)
        horas[_hora(f.timestamp)] = (f.timestamp, valores)
    return horas


def _mezclar(propias, wu, ahora):
    horas = {}
    for hora in propias.keys() | wu.keys():
        cuantas, propia = propias.get(hora, (0, None))
        momento, externa = wu.get(hora, (hora, None))
        usar_propia = propia and (externa is None or cuantas >= LECTURAS_MINIMAS or hora == _hora(ahora))
        valores = dict(propia if usar_propia else externa)
        acumulados = [v['lluvia_mm'] for v in (propia, externa) if v and v['lluvia_mm'] is not None]
        valores['lluvia_mm'] = max(acumulados, default=None)
        horas[hora if usar_propia else momento] = valores
    return dict(sorted(horas.items()))


def _acumulado_a_lluvia_por_hora(horas):
    tope, dia = 0, None
    for momento, valores in horas.items():
        if _dia_local(momento) != dia:
            tope, dia = 0, _dia_local(momento)
        acumulado = valores['lluvia_mm']
        if acumulado is None:
            continue
        valores['lluvia_mm'] = round(max(acumulado - tope, 0), 1)
        tope = max(tope, acumulado)


def obtener_horas_estacion(station_id, dias=1):
    """Una fila por hora. La estacion propia usa sus lecturas y Wunderground solo llena los huecos."""
    ahora = datetime.utcnow()
    limite = ahora - timedelta(days=dias)
    # Se lee desde la medianoche local para que la primera hora no cargue la lluvia de todo el dia.
    desde = inicio_hoy_colombia_utc(limite)
    propias = _horas_propias(desde) if station_id == ESTACION_PROPIA else {}
    horas = _mezclar(propias, _horas_wu(station_id, desde), ahora)
    _acumulado_a_lluvia_por_hora(horas)
    # Son objetos nuevos, sin sesion: las filas guardadas del historial no se tocan.
    return [
        HistorialEstacion(station_id=station_id, timestamp=momento, **valores)
        for momento, valores in horas.items() if momento >= _hora(limite)
    ]
