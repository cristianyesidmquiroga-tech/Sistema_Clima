from datetime import date, datetime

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
