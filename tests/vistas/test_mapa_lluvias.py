import threading

import pytest

import app.routes.api as api_mod


def _obs_falsa(station_id):
    if station_id in ('IGUAVA3', 'IBARBO1'):
        return {
            'lat': 5.9, 'lon': -73.7, 'humidity': 50,
            'obsTimeLocal': '2026-11-11 10:00:00',
            'metric': {'precipTotal': 0, 'precipRate': 0, 'temp': 27, 'windSpeed': 3},
        }
    return None


def test_todas_las_estaciones_aparecen_aunque_no_reporten(client, monkeypatch):
    monkeypatch.setattr(api_mod, 'WU_API_KEY', 'clave-de-pruebas')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', _obs_falsa)

    datos = client.get('/api/mapa_lluvias').get_json()
    ids = {d['id'] for d in datos}
    assert ids == {e['id'] for e in api_mod.ESTACIONES_MAPA_LLUVIAS}

    caida = next(d for d in datos if d['id'] == 'IBARBO2')
    assert caida['nivel'] == 'sin_dato'
    assert caida['lat'] is not None and caida['lon'] is not None
    assert caida['temp'] is None and caida['lluvia_mm'] is None

    viva = next(d for d in datos if d['id'] == 'IGUAVA3')
    assert viva['temp'] == 27
    assert viva['nivel'] == 'sin_lluvia'


def test_las_coordenadas_salen_aproximadas(client, monkeypatch):
    monkeypatch.setattr(api_mod, 'WU_API_KEY', 'clave-de-pruebas')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', lambda i: {'lat': 5.935903, 'lon': -73.730659, 'metric': {}})
    for d in client.get('/api/mapa_lluvias').get_json():
        assert round(d['lat'], 2) == d['lat'] and round(d['lon'], 2) == d['lon']


def test_las_estaciones_se_consultan_a_la_vez(client, monkeypatch):
    todas = threading.Barrier(len(api_mod.ESTACIONES_MAPA_LLUVIAS), timeout=5)

    def esperar(station_id):
        todas.wait()
        return _obs_falsa('IGUAVA3')

    monkeypatch.setattr(api_mod, 'WU_API_KEY', 'clave-de-pruebas')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', esperar)
    assert all(d['nivel'] == 'sin_lluvia' for d in client.get('/api/mapa_lluvias').get_json())


def test_una_estacion_con_error_no_tumba_a_las_demas(client, monkeypatch):
    def consultar(station_id):
        if station_id == 'IBARBO1':
            raise RuntimeError('WU caido')
        return _obs_falsa('IGUAVA3')

    monkeypatch.setattr(api_mod, 'WU_API_KEY', 'clave-de-pruebas')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', consultar)
    niveles = {d['id']: d['nivel'] for d in client.get('/api/mapa_lluvias').get_json()}
    assert niveles.pop('IBARBO1') == 'sin_dato'
    assert set(niveles.values()) == {'sin_lluvia'}


@pytest.mark.parametrize('obs, esperado', [
    (_obs_falsa('IGUAVA3'), api_mod.CACHE_MAPA_LLUVIAS_TTL),
    (None, api_mod.CACHE_MAPA_VACIO_TTL),
])
def test_el_mapa_vacio_se_reintenta_pronto(client, monkeypatch, obs, esperado):
    guardados = []
    monkeypatch.setattr(api_mod, 'WU_API_KEY', 'clave-de-pruebas')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', lambda i: obs)
    monkeypatch.setattr(api_mod.cache, 'set', lambda clave, valor, timeout: guardados.append(timeout))
    client.get('/api/mapa_lluvias')
    assert guardados == [esperado]
