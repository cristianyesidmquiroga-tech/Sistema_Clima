from datetime import datetime, timedelta

import app.models.horas_estacion as horas
from app.models.models import HistorialEstacion, Lectura, db

AHORA = datetime(2026, 12, 22, 20, 30)


class Reloj(datetime):
    @classmethod
    def utcnow(cls):
        return AHORA


def lectura(momento, **valores):
    fila = Lectura(**valores)
    fila.timestamp = momento
    db.session.add(fila)


def pedir(client, monkeypatch, estacion='IGUAVA3'):
    db.session.commit()
    monkeypatch.setattr(horas, 'datetime', Reloj)
    return client.get(f'/api/estacion/{estacion}/historial?dias=1').get_json()


def test_la_estacion_propia_grafica_sus_lecturas_aunque_wu_traiga_una_hora(client, sesion, monkeypatch):
    db.session.add(HistorialEstacion(station_id='IGUAVA3', timestamp=datetime(2026, 12, 22, 5, 9), temp_avg=17))
    for h in range(24):
        for minuto in (0, 20, 40):
            lectura(AHORA - timedelta(hours=h, minutes=minuto), temp_exterior=20 + minuto / 20,
                    punto_rocio=15, velocidad_viento=3, rafaga_viento=8, presion_relativa=1012,
                    radiacion_solar=100, uv_index=2, humedad_exterior=80)
    datos = pedir(client, monkeypatch)
    assert len(datos) >= 24
    completa = datos[-2]
    assert (completa['temp_avg'], completa['temp_min'], completa['temp_max']) == (21.0, 20.0, 22.0)
    for campo in ('dewpt_avg', 'viento_avg', 'rafaga_max', 'presion_max', 'radiacion_solar_max', 'uv_max'):
        assert completa[campo] is not None


def test_la_lluvia_por_hora_sale_del_acumulado_del_dia(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 21, 18, 0), lluvia_dia=5)
    lectura(datetime(2026, 12, 21, 21, 0), lluvia_dia=6)
    lectura(datetime(2026, 12, 22, 5, 1), lluvia_dia=6)
    lectura(datetime(2026, 12, 22, 5, 50), lluvia_dia=0)
    lectura(datetime(2026, 12, 22, 6, 0), lluvia_dia=2.5)
    assert [h['lluvia_mm'] for h in pedir(client, monkeypatch)] == [1, 0, 2.5]


def test_wu_llena_las_horas_sin_lecturas(client, sesion, monkeypatch):
    db.session.add(HistorialEstacion(station_id='IGUAVA3', timestamp=datetime(2026, 12, 22, 10, 59), temp_avg=16))
    lectura(datetime(2026, 12, 22, 12, 0), temp_exterior=19)
    assert [h['temp_avg'] for h in pedir(client, monkeypatch)] == [16, 19]


def test_otra_estacion_no_usa_las_lecturas_propias_ni_repite_horas(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 22, 12, 0), temp_exterior=19)
    for minuto, temp in ((9, 17), (59, 18)):
        db.session.add(HistorialEstacion(
            station_id='IBARBO1', timestamp=datetime(2026, 12, 22, 5, minuto), temp_avg=temp))
    assert [h['temp_avg'] for h in pedir(client, monkeypatch, 'IBARBO1')] == [18]
