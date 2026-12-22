from datetime import datetime, timedelta

from sqlalchemy.dialects.postgresql import aggregate_order_by, array_agg
from sqlalchemy.sql import func

from app.models.models import HistorialEstacion, Lectura, db

ESTACION_PROPIA = "IGUAVA3"
COLOMBIA = timedelta(hours=-5)


def _hora(momento):
    return momento.replace(minute=0, second=0, microsecond=0)


def _dia_local(momento):
    return (momento + COLOMBIA).date()


def _redondeo(valor):
    return None if valor is None else round(valor, 1)


def _lluvia_por_hora(filas):
    # lluvia_dia es el acumulado desde medianoche: la hora es lo que subio frente a la anterior.
    lluvia, anterior, dia = {}, 0, None
    for f in filas:
        if _dia_local(f.hora) != dia:
            anterior, dia = 0, _dia_local(f.hora)
        acumulado = f.lluvia_dia[0] if f.lluvia_dia else None
        if acumulado is None:
            lluvia[f.hora] = None
            continue
        lluvia[f.hora] = round(max(acumulado - anterior, 0), 1)
        anterior = acumulado
    return lluvia


def horas_de_lecturas(limite):
    # Se lee desde la medianoche local para que la primera hora no cargue la lluvia de todo el dia.
    desde = datetime.combine(_dia_local(limite), datetime.min.time()) - COLOMBIA
    hora = func.date_trunc('hour', Lectura.timestamp).label('hora')
    ultima_lluvia = array_agg(aggregate_order_by(Lectura.lluvia_dia, Lectura.timestamp.desc()))
    filas = db.session.query(
        hora,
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
        ultima_lluvia.filter(Lectura.lluvia_dia.isnot(None)).label('lluvia_dia'),
    ).filter(Lectura.timestamp >= desde).group_by(hora).order_by(hora).all()

    lluvia = _lluvia_por_hora(filas)
    return [
        HistorialEstacion(
            station_id=ESTACION_PROPIA, timestamp=f.hora, lluvia_mm=lluvia[f.hora],
            **{campo: _redondeo(getattr(f, campo)) for campo in f._fields if campo not in ('hora', 'lluvia_dia')},
        )
        for f in filas if f.hora >= _hora(limite)
    ]


def obtener_horas_estacion(station_id, dias=1):
    """Una fila por hora. La estacion propia usa sus lecturas y Wunderground solo llena los huecos."""
    limite = datetime.utcnow() - timedelta(days=dias)
    guardadas = HistorialEstacion.query.filter(
        HistorialEstacion.station_id == station_id,
        HistorialEstacion.timestamp >= limite,
    ).order_by(HistorialEstacion.timestamp.asc()).all()
    # WU puede guardar un corte parcial (00:09) y el completo (00:59) de la misma hora: queda el ultimo.
    horas = {_hora(f.timestamp): f for f in guardadas}
    if station_id == ESTACION_PROPIA:
        horas.update({f.timestamp: f for f in horas_de_lecturas(limite)})
    return [horas[h] for h in sorted(horas)]
