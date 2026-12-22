from datetime import datetime

from sqlalchemy import inspect

from app.models.models import Lectura, db, obtener_analisis_historico, obtener_datos_por_fecha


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


def test_las_lecturas_tienen_indice_por_fecha(app, sesion):
    indices = inspect(db.engine).get_indexes('lecturas')
    assert ['timestamp'] in [i['column_names'] for i in indices]


def test_el_acumulado_de_ayer_no_se_cuela_en_el_dia_nuevo(client, sesion):
    lectura(datetime(2026, 11, 4, 4, 58), temp_exterior=17, lluvia_dia=20)
    lectura(datetime(2026, 11, 4, 5, 1), temp_exterior=17, lluvia_dia=20)
    lectura(datetime(2026, 11, 4, 5, 20), temp_exterior=17, lluvia_dia=0)
    db.session.commit()
    dias = {d['fecha']: d['lluvia'] for d in obtener_analisis_historico('dias')}
    assert dias == {'2026-11-03': 20, '2026-11-04': 0}
