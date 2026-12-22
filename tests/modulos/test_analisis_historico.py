import subprocess
import sys
from datetime import datetime, timedelta

import pytest
from sqlalchemy import inspect, text

import app.models.models as modelos
from app.models.models import (
    HistorialEstacion, Lectura, db, lluvia_desde, obtener_analisis_historico, obtener_datos_por_fecha, obtener_resumen_semana,
    obtener_stats_dia,
)


def lectura(momento_utc, **valores):
    fila = Lectura(**valores)
    fila.timestamp = momento_utc
    db.session.add(fila)


def test_la_lluvia_del_mes_suma_sus_dias(client, sesion):
    for dia, lluvia in ((3, 10), (4, 5), (5, 0)):
        lectura(datetime(2026, 11, dia, 15), temp_exterior=20, lluvia_dia=lluvia / 2)
        lectura(datetime(2026, 11, dia, 20), temp_exterior=22, lluvia_dia=lluvia)
    db.session.commit()
    assert obtener_analisis_historico('meses') == [{'fecha': '2026-11', 'temp_avg': 21.0, 'lluvia': 15}]
    assert obtener_analisis_historico('años')[0]['lluvia'] == 15


def test_sin_temperatura_no_se_inventa_un_cero(client, sesion):
    lectura(datetime(2026, 11, 3, 15), lluvia_dia=1)
    db.session.commit()
    assert obtener_analisis_historico('dias')[0]['temp_avg'] is None


def test_un_dia_pasado_trae_su_lluvia_en_hora_de_colombia(client, sesion):
    lectura(datetime(2026, 11, 3, 4, 30), temp_exterior=15, lluvia_dia=9)
    lectura(datetime(2026, 11, 3, 15, 0), temp_exterior=20, lluvia_dia=4)
    lectura(datetime(2026, 11, 4, 4, 30), temp_exterior=17, lluvia_dia=6)
    db.session.commit()
    dia = obtener_datos_por_fecha('2026-11-03')
    assert (dia['lecturas'], dia['lluvia_total'], dia['temp_min']) == (2, 6, 17)


def test_anos_sin_tilde_responde_igual(client, sesion):
    lectura(datetime(2026, 11, 3, 15), temp_exterior=20, lluvia_dia=1)
    db.session.commit()
    assert client.get('/api/analisis?tipo=anos').get_json() == client.get('/api/analisis?tipo=años').get_json() != []


def test_una_tabla_que_ya_existia_recibe_su_indice_al_arrancar(app, sesion):
    db.session.execute(text('DROP INDEX IF EXISTS ix_lecturas_timestamp'))
    db.session.commit()
    # Otro proceso: un segundo create_app aqui cambiaria la cache y el limitador de las demas pruebas.
    subprocess.run([sys.executable, '-c', 'from app import create_app; create_app()'], check=True, timeout=60)
    assert ['timestamp'] in [i['column_names'] for i in inspect(db.engine).get_indexes('lecturas')]


def test_el_acumulado_de_ayer_no_se_cuela_en_el_dia_nuevo(client, sesion):
    lectura(datetime(2026, 11, 4, 4, 58), temp_exterior=17, lluvia_dia=20)
    lectura(datetime(2026, 11, 4, 5, 1), temp_exterior=17, lluvia_dia=20)
    lectura(datetime(2026, 11, 4, 5, 20), temp_exterior=17, lluvia_dia=0)
    db.session.commit()
    dias = {d['fecha']: d['lluvia'] for d in obtener_analisis_historico('dias')}
    assert dias == {'2026-11-03': 20, '2026-11-04': 0}


def test_ninguna_cifra_repite_el_acumulado_de_ayer(client, sesion, monkeypatch):
    class Reloj(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2026, 11, 4, 5, 30)

    for momento, lluvia in ((datetime(2026, 11, 4, 4, 58), 20), (datetime(2026, 11, 4, 5, 1), 20),
                            (datetime(2026, 11, 4, 5, 20), 0)):
        lectura(momento, temp_exterior=17, lluvia_dia=lluvia)
    db.session.commit()
    monkeypatch.setattr(modelos, 'datetime', Reloj)
    assert obtener_stats_dia()['lluvia_total'] == 0
    assert obtener_datos_por_fecha('2026-11-04')['lluvia_total'] == 0
    assert obtener_resumen_semana()['lluvia_semana'] == 20
    comparacion = client.get('/api/stats/comparative').get_json()['datos']['semanal']
    assert comparacion[0]['lluvia_max_diaria'] == 20


@pytest.mark.parametrize('tipo, cuantos, paso', [('dias', 30, 1), ('semanas', 12, 7), ('meses', 12, 31), ('años', 5, 366)])
def test_se_muestran_los_periodos_mas_recientes(client, sesion, tipo, cuantos, paso):
    for n in range(cuantos + 2):
        lectura(datetime(2026, 11, 15, 15) - timedelta(days=paso * n), temp_exterior=20, lluvia_dia=1)
    db.session.commit()
    fechas = [f['fecha'] for f in obtener_analisis_historico(tipo)]
    assert len(fechas) == cuantos
    assert fechas == sorted(fechas, reverse=True)
    assert fechas[0].startswith('2026')


def test_dos_semanas_seguidas_no_cuentan_la_misma_tormenta(client, sesion, monkeypatch):
    publicacion = datetime(2026, 11, 17, 15, 0)
    for hora, lluvia in ((8, 20), (14, 20), (20, 25)):
        lectura(datetime(2026, 11, 10, hora), lluvia_dia=lluvia)
    db.session.commit()
    assert lluvia_desde(publicacion - timedelta(days=7)) == 5
    assert lluvia_desde(publicacion - timedelta(days=14)) == 25


def test_sin_pluviometro_la_lluvia_queda_sin_dato(client, sesion):
    lectura(datetime(2026, 11, 10, 15), temp_exterior=20)
    db.session.commit()
    assert lluvia_desde(datetime(2026, 11, 9)) is None


def test_una_fecha_fuera_de_rango_responde_400(client):
    assert client.get('/api/fecha?fecha=9999-12-31').status_code == 400


def test_la_comparacion_de_semanas_usa_la_suma(client, sesion):
    lunes = datetime(2026, 11, 9, 20)
    for dia in range(7):
        lectura(lunes - timedelta(days=7 - dia), temp_exterior=20, lluvia_dia=15)
    lectura(lunes, temp_exterior=20, lluvia_dia=20)
    db.session.commit()
    assert 'La semana pasada llovió más que esta semana.' in client.get('/api/stats/comparative').get_json()['analisis']


def test_la_lluvia_de_una_caida_se_cuenta_con_lo_que_guardo_wu(client, sesion, monkeypatch):
    class Reloj(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2026, 11, 12, 15)

    lectura(datetime(2026, 11, 10, 22), temp_exterior=20, lluvia_dia=0)
    for hora, acumulado in ((0, 10), (1, 25), (3, 30)):
        db.session.add(HistorialEstacion(
            station_id='IGUAVA3', timestamp=datetime(2026, 11, 11, hora, 59), lluvia_mm=acumulado))
    db.session.add(HistorialEstacion(station_id='IVLEZ2', timestamp=datetime(2026, 11, 11, 3, 59), lluvia_mm=99))
    lectura(datetime(2026, 11, 11, 11), temp_exterior=18, lluvia_dia=0)
    db.session.commit()
    monkeypatch.setattr(modelos, 'datetime', Reloj)
    assert obtener_resumen_semana()['lluvia_semana'] == 30
    assert obtener_datos_por_fecha('2026-11-10')['lluvia_total'] == 30
    assert [(f['fecha'], f['lluvia']) for f in obtener_analisis_historico('dias')] == [('2026-11-11', 0), ('2026-11-10', 30)]
    assert obtener_analisis_historico('semanas')[0]['lluvia'] == 30


def test_el_historial_de_wu_anterior_a_la_estacion_no_agrega_periodos(client, sesion):
    db.session.add(HistorialEstacion(station_id='IGUAVA3', timestamp=datetime(2024, 3, 1, 15), lluvia_mm=8))
    lectura(datetime(2026, 11, 10, 15), temp_exterior=20, lluvia_dia=2)
    db.session.commit()
    assert [(f['fecha'], f['lluvia']) for f in obtener_analisis_historico('años')] == [('2026', 2)]
