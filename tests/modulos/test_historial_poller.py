from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.cuota_wu import LlaveLimitada, SinCuota
from app.models.models import HistorialEstacion, db
from scripts import backfill_historial_wu as backfill
from scripts import historial_estaciones_poller as poller
from scripts.historial_estaciones_poller import ESTACIONES_DEFAULT, completar, hoy_colombia, pendientes

HOY = date(2026, 11, 18)
AYER = date(2026, 11, 17)


def test_hoy_es_el_dia_de_colombia():
    assert hoy_colombia(datetime(2026, 11, 19, 2, 0)) == HOY
    assert hoy_colombia(datetime(2026, 11, 18, 5, 0)) == HOY


def test_hoy_va_primero_y_los_cerrados_no_se_repiten():
    pares = pendientes(HOY, 3, ['A', 'B'], {('A', AYER)})
    assert pares[:2] == [('A', HOY), ('B', HOY)]
    assert ('A', AYER) not in pares
    assert ('B', AYER) in pares


def test_tabla_vacia_trae_toda_la_ventana():
    assert len(pendientes(HOY, 8, ['A'], set())) == 8


def test_un_dia_visto_a_medias_se_vuelve_a_pedir_al_terminar():
    pedidos, cerrados = [], set()

    def traer(estacion, fecha):
        pedidos.append((estacion, fecha))
        return 1

    completar(AYER, cerrados, traer, lambda s: None)
    pedidos.clear()
    completar(HOY, cerrados, traer, lambda s: None)
    assert (ESTACIONES_DEFAULT[0], AYER) in pedidos
    pedidos.clear()
    completar(HOY, cerrados, traer, lambda s: None)
    assert pedidos == [(e, HOY) for e in ESTACIONES_DEFAULT]


def test_sin_respuesta_de_wu_el_dia_sigue_pendiente():
    cerrados = set()
    completar(HOY, cerrados, lambda e, f: None, lambda s: None)
    assert cerrados == set()


def test_ayer_no_se_cierra_recien_pasada_la_medianoche():
    cerrados = set()
    completar(HOY, cerrados, lambda e, f: 1, lambda s: None, cerrar_antes_de=AYER)
    assert (ESTACIONES_DEFAULT[0], AYER) not in cerrados
    assert (ESTACIONES_DEFAULT[0], AYER - timedelta(days=1)) in cerrados


def test_con_la_llave_limitada_no_se_insiste():
    pedidos = []

    def traer(estacion, fecha):
        pedidos.append(fecha)
        raise LlaveLimitada('throttled')

    completar(HOY, set(), traer, lambda s: None)
    assert len(pedidos) == 1


def test_un_error_en_una_estacion_no_frena_a_las_demas(client, sesion):
    pausas, cerrados = [], set()

    def traer(estacion, fecha):
        if estacion == ESTACIONES_DEFAULT[0]:
            raise RuntimeError('base ocupada')
        return 1

    completar(HOY, cerrados, traer, pausas.append)
    assert (ESTACIONES_DEFAULT[1], AYER) in cerrados
    assert (ESTACIONES_DEFAULT[0], AYER) not in cerrados
    assert len(pausas) == len(ESTACIONES_DEFAULT) * poller.VENTANA_DIAS


def _wu_responde(monkeypatch, codigo=200, texto='', error=None):
    def get(*a, **k):
        if error:
            raise error
        return SimpleNamespace(status_code=codigo, text=texto, json=lambda: {'observations': []})
    monkeypatch.setattr(backfill, 'tomar', lambda c: True)
    monkeypatch.setattr(backfill.requests, 'get', get)


@pytest.mark.parametrize('respuesta, esperado', [
    ({'codigo': 500}, None), ({'error': OSError('sin red')}, None), ({'codigo': 204}, 0), ({}, 0)])
def test_traer_dia_distingue_sin_respuesta_de_dia_vacio(monkeypatch, respuesta, esperado):
    _wu_responde(monkeypatch, **respuesta)
    assert backfill.traer_dia('IVLEZ2', AYER) == esperado


def test_traer_dia_avisa_que_no_hay_que_insistir(monkeypatch):
    _wu_responde(monkeypatch, 429, 'API Key is throttled')
    with pytest.raises(LlaveLimitada):
        backfill.traer_dia('IVLEZ2', AYER)
    monkeypatch.setattr(backfill, 'tomar', lambda c: False)
    with pytest.raises(SinCuota):
        backfill.traer_dia('IVLEZ2', AYER)


def test_el_proceso_recuerda_los_dias_cerrados_y_usa_la_fecha_de_colombia(monkeypatch, app):
    vueltas = []

    class Fin(Exception):
        pass

    class Reloj(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2026, 11, 19, 2, 0)

    def dormir(_):
        if len(vueltas) == 2:
            raise Fin

    monkeypatch.setenv('WU_API_KEY', 'x')
    monkeypatch.setattr(poller, 'create_app', lambda: app)
    monkeypatch.setattr(poller, 'datetime', Reloj)
    monkeypatch.setattr(backfill, 'datetime', Reloj)
    monkeypatch.setattr(poller, 'dormir', dormir)
    monkeypatch.setattr(poller, 'completar', lambda hoy, cerrados, **k: vueltas.append((hoy, id(cerrados))))
    with pytest.raises(Fin):
        poller.run()
    assert vueltas[0] == vueltas[1]
    assert vueltas[0][0] == HOY


def test_el_backfill_no_salta_el_dia_siguiente(client, sesion):
    for hora in range(24):
        db.session.add(HistorialEstacion(
            station_id='IVLEZ2', timestamp=datetime(2026, 11, 17, 5, 59) + timedelta(hours=hora)))
    db.session.commit()
    assert backfill.dia_ya_guardado('IVLEZ2', AYER)
    assert not backfill.dia_ya_guardado('IVLEZ2', HOY)


def test_el_backfill_no_repite_los_dias_que_wu_no_tiene(client, sesion, app, monkeypatch):
    vacios, pedidos = set(), []
    redis = SimpleNamespace(smembers=lambda c: {v.encode() for v in vacios}, sadd=lambda c, v: vacios.add(v))

    def traer(estacion, fecha):
        if len(pedidos) == 12:
            raise SinCuota('sin cuota')
        pedidos.append((estacion, fecha))
        return 0

    monkeypatch.setattr(backfill, 'WU_API_KEY', 'x')
    monkeypatch.setattr(backfill, 'create_app', lambda: app)
    monkeypatch.setattr(backfill, 'cliente_redis', lambda: redis)
    monkeypatch.setattr(backfill, 'traer_dia', traer)
    monkeypatch.setattr(backfill.time, 'sleep', lambda s: None)
    monkeypatch.setattr(backfill.sys, 'argv', ['backfill', '--dias', '11', '--estaciones', 'IGUAVA3,IVLEZ2'])
    backfill.main()
    assert len(vacios) == 3
    del pedidos[:]
    backfill.main()
    assert [e for e, _ in pedidos].count('IGUAVA3') == 8
    assert [e for e, _ in pedidos].count('IVLEZ2') == 4
