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


def lluvias(client, monkeypatch, estacion='IGUAVA3'):
    return [h['lluvia_mm'] for h in pedir(client, monkeypatch, estacion)]


def wu(hora_utc, lluvia, estacion='IGUAVA3', dia=22, **valores):
    db.session.add(HistorialEstacion(
        station_id=estacion, timestamp=datetime(2026, 12, dia, hora_utc, 59), lluvia_mm=lluvia, **valores))


def test_un_hueco_con_lluvia_no_la_cuenta_dos_veces(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 22, 13, 30), lluvia_dia=0)
    for hora, acumulado in ((14, 4), (15, 8), (16, 12)):
        wu(hora, acumulado)
    lectura(datetime(2026, 12, 22, 17, 0), lluvia_dia=12)
    assert lluvias(client, monkeypatch) == [0, 4, 4, 4, 0]


def test_un_hueco_seco_despues_de_llover_no_repite_la_lluvia(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 22, 7, 30), lluvia_dia=10)
    for hora in (8, 9, 10):
        wu(hora, 10)
    lectura(datetime(2026, 12, 22, 11, 0), lluvia_dia=10)
    assert sum(lluvias(client, monkeypatch)) == 10


def test_otra_estacion_convierte_el_acumulado_en_lluvia_por_hora(client, sesion, monkeypatch):
    for hora, acumulado in ((7, 10), (8, 10), (9, 12)):
        wu(hora, acumulado, 'IVLEZ2')
    assert lluvias(client, monkeypatch, 'IVLEZ2') == [10, 0, 2]


def test_consultar_no_cambia_lo_guardado(client, sesion, monkeypatch):
    for hora, acumulado in ((7, 10), (8, 12)):
        wu(hora, acumulado, 'IVLEZ2')
    lluvias(client, monkeypatch, 'IVLEZ2')
    db.session.commit()
    db.session.expire_all()
    assert [f.lluvia_mm for f in HistorialEstacion.query.order_by(HistorialEstacion.timestamp)] == [10, 12]


def test_el_acumulado_de_ayer_no_pasa_al_dia_nuevo(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 22, 4, 58), lluvia_dia=20)
    lectura(datetime(2026, 12, 22, 5, 2), lluvia_dia=20)
    lectura(datetime(2026, 12, 22, 6, 10), lluvia_dia=4)
    assert lluvias(client, monkeypatch)[1:] == [None, 4]


def test_cada_dia_empieza_a_contar_de_cero(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 22, 4, 30), lluvia_dia=6)
    lectura(datetime(2026, 12, 22, 5, 50), lluvia_dia=4)
    assert lluvias(client, monkeypatch)[-1] == 4


def test_un_reinicio_del_contador_no_duplica_la_lluvia(client, sesion, monkeypatch):
    for hora, acumulado in ((7, 10), (8, 0), (9, 10)):
        lectura(datetime(2026, 12, 22, hora, 30), lluvia_dia=acumulado)
    assert sum(lluvias(client, monkeypatch)) == 10


def test_con_la_hora_bien_medida_mandan_las_lecturas_propias(client, sesion, monkeypatch):
    wu(12, 0, temp_avg=10)
    for minuto in range(0, 60, 5):
        lectura(datetime(2026, 12, 22, 12, minuto), temp_exterior=19)
    assert [h['temp_avg'] for h in pedir(client, monkeypatch)] == [19]


def test_una_lectura_suelta_no_tapa_la_hora_completa_de_wu(client, sesion, monkeypatch):
    wu(12, 0, temp_max=31, rafaga_max=48)
    lectura(datetime(2026, 12, 22, 12, 2), temp_exterior=22, rafaga_viento=5)
    hora, = pedir(client, monkeypatch)
    assert (hora['temp_max'], hora['rafaga_max']) == (31, 48)


def test_la_hora_en_curso_usa_la_estacion_aunque_tenga_pocas_lecturas(client, sesion, monkeypatch):
    db.session.add(HistorialEstacion(station_id='IGUAVA3', timestamp=datetime(2026, 12, 22, 20, 9), temp_avg=10))
    lectura(datetime(2026, 12, 22, 20, 20), temp_exterior=19)
    assert [h['temp_avg'] for h in pedir(client, monkeypatch)] == [19]


def test_la_semana_sale_de_las_lecturas_propias(client, sesion, monkeypatch):
    lectura(datetime(2026, 12, 21, 18, 0), temp_exterior=25, lluvia_dia=3)
    db.session.commit()
    monkeypatch.setattr(horas, 'datetime', Reloj)
    semana = client.get('/api/estacion/IGUAVA3/semana').get_json()
    assert semana['extremos']['temperatura']['max']['valor'] == 25
    assert semana['extremos']['lluvia']['total'] == 3


def test_el_calor_del_sensor_al_sol_se_corrige_en_las_horas_de_wu(client, sesion, monkeypatch):
    wu(12, 0, temp_avg=30.6, temp_max=30.8, temp_min=21, humedad_avg=45, humedad_max=80, humedad_min=44,
       radiacion_solar_max=1453, viento_avg=1.6)
    hora, = pedir(client, monkeypatch)
    assert (hora['temp_max'], hora['temp_avg'], hora['temp_min']) == (22.8, 22.8, 21)
    assert hora['humedad_min'] > 65 and hora['humedad_max'] == 80


def test_las_otras_estaciones_se_muestran_como_las_entrega_wu(client, sesion, monkeypatch):
    wu(12, 0, 'IVLEZ2', temp_avg=30, temp_max=31, radiacion_solar_max=1453, viento_avg=1)
    hora, = pedir(client, monkeypatch, 'IVLEZ2')
    assert (hora['temp_avg'], hora['temp_max']) == (30, 31)
