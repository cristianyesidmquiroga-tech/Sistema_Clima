import threading

from types import SimpleNamespace

import pytest
from redis.exceptions import RedisError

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


@pytest.fixture
def wu(client, monkeypatch):
    estado = {'caidas': set(), 'cuota': True, 'consultas': []}

    def consultar(station_id):
        estado['consultas'].append(station_id)
        if station_id in estado['caidas']:
            raise RuntimeError('WU caido')
        return _obs_falsa('IGUAVA3')

    monkeypatch.setattr(api_mod, 'WU_API_KEY', 'clave-de-pruebas')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', consultar)
    monkeypatch.setattr(api_mod, 'tomar', lambda *a, **k: estado['cuota'])
    return estado


TODAS = [e['id'] for e in api_mod.ESTACIONES_MAPA_LLUVIAS]


def _niveles(client):
    return {d['nivel'] for d in client.get('/api/mapa_lluvias').get_json()}


def _pasan(monkeypatch, segundos):
    """Vence el mapa en cache y adelanta el reloj."""
    api_mod.cache.delete('mapa_lluvias')
    ahora = api_mod.time.time() + segundos
    monkeypatch.setattr(api_mod.time, 'time', lambda: ahora)


def test_dos_visitas_gastan_una_sola_ronda_de_consultas(client, wu):
    client.get('/api/mapa_lluvias')
    client.get('/api/mapa_lluvias')
    assert sorted(wu['consultas']) == sorted(TODAS)


@pytest.mark.parametrize('falla', [{'caidas': set(TODAS)}, {'cuota': False}])
def test_si_wu_falla_se_muestra_el_ultimo_mapa_bueno_hasta_una_hora(client, wu, monkeypatch, falla):
    assert _niveles(client) == {'sin_lluvia'}
    wu.update(falla)
    _pasan(monkeypatch, 1900)
    assert _niveles(client) == {'sin_lluvia'}
    _pasan(monkeypatch, 1800)
    assert _niveles(client) == {'sin_dato'}


def test_una_estacion_que_falla_conserva_su_dato_y_se_pide_solo_ella(client, wu, monkeypatch):
    client.get('/api/mapa_lluvias')
    wu['caidas'] = {'IVLEZ2'}
    _pasan(monkeypatch, 1900)
    assert _niveles(client) == {'sin_lluvia'}
    wu.update(caidas=set(), consultas=[])
    _pasan(monkeypatch, 600)
    client.get('/api/mapa_lluvias')
    assert wu['consultas'] == ['IVLEZ2']


def test_una_estacion_apagada_no_cuenta_como_falla_de_wu(client, wu, monkeypatch):
    tiempos = {}
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', lambda e: None if e == 'IBARBO2' else _obs_falsa('IGUAVA3'))
    monkeypatch.setattr(api_mod.cache, 'set', lambda clave, valor, timeout: tiempos.update({clave: timeout}))
    mapa = {d['id']: d['nivel'] for d in client.get('/api/mapa_lluvias').get_json()}
    assert mapa['IBARBO2'] == 'sin_dato' and mapa['IVLEZ2'] == 'sin_lluvia'
    assert tiempos['mapa_lluvias'] == api_mod.CACHE_MAPA_LLUVIAS_TTL


def test_wu_responde_204_cuando_la_estacion_esta_apagada(monkeypatch):
    monkeypatch.setattr(api_mod.requests, 'get', lambda *a, **k: SimpleNamespace(
        status_code=204, raise_for_status=lambda: None))
    assert api_mod._consultar_estacion_wu('IBARBO2') is None


def test_sin_cuota_para_todas_no_se_consulta_ninguna(client, wu):
    wu['cuota'] = False
    assert _niveles(client) == {'sin_dato'}
    assert wu['consultas'] == []


@pytest.mark.parametrize('caidas, esperado', [
    (set(), api_mod.CACHE_MAPA_LLUVIAS_TTL), ({'IVLEZ2'}, api_mod.CACHE_MAPA_REINTENTO_TTL),
    (set(TODAS), api_mod.CACHE_MAPA_REINTENTO_TTL)])
def test_tras_una_falla_se_reintenta_pronto(client, wu, monkeypatch, caidas, esperado):
    wu['caidas'] = caidas
    tiempos = {}
    monkeypatch.setattr(api_mod.cache, 'set', lambda clave, valor, timeout: tiempos.update({clave: timeout}))
    client.get('/api/mapa_lluvias')
    assert tiempos['mapa_lluvias'] == esperado


def test_mientras_otra_visita_consulta_se_usa_el_ultimo_mapa(client, wu):
    client.get('/api/mapa_lluvias')
    wu['consultas'] = []
    api_mod.cache.delete('mapa_lluvias')
    api_mod.cache.add('mapa_lluvias_turno', 1, timeout=60)
    assert _niveles(client) == {'sin_lluvia'}
    assert wu['consultas'] == []


def test_sin_redis_el_mapa_responde_en_gris(client, wu, monkeypatch):
    def caido(*a, **k):
        raise RedisError('sin conexion')
    monkeypatch.setattr(api_mod.cache, 'get', caido)
    assert _niveles(client) == {'sin_dato'}
    assert wu['consultas'] == []


def test_la_llave_de_wu_no_queda_en_los_logs(client, wu, monkeypatch, capsys):
    def falla(station_id):
        raise RuntimeError('429 for url: https://api.weather.com/v2?stationId=X&apiKey=SECRETA&units=m')
    monkeypatch.setattr(api_mod, '_consultar_estacion_wu', falla)
    client.get('/api/mapa_lluvias')
    salida = capsys.readouterr().out
    assert 'apiKey=***' in salida and 'SECRETA' not in salida
