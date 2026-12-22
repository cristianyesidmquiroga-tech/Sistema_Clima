import re


def test_la_csp_cierra_plugins_base_formularios_e_iframes(app):
    csp = app.test_client().get('/robots.txt').headers['Content-Security-Policy']
    for regla in ("object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'"):
        assert regla in csp, regla


def test_la_csp_no_permite_eval_ni_scripts_de_mapas_externos(app):
    csp = app.test_client().get('/robots.txt').headers['Content-Security-Policy']
    assert 'unsafe-eval' not in csp
    assert 'arcgis' not in csp and 'googleapis' not in csp


def test_la_csp_deja_pasar_lo_que_usa_el_mapa(app):
    csp = app.test_client().get('/robots.txt').headers['Content-Security-Policy']
    reglas = dict(r.strip().split(' ', 1) for r in csp.split(';'))
    assert 'https://tile.openstreetmap.org' in reglas['img-src']
    assert 'https://gibs.earthdata.nasa.gov' in reglas['img-src']
    assert 'https://gibs.earthdata.nasa.gov' in reglas['connect-src']
    assert 'https://api.open-meteo.com' in reglas['connect-src']


def test_la_pagina_trae_las_rutas_de_lo_que_se_carga_despues(app):
    web = app.test_client()
    html = web.get('/mapa-estaciones').get_data(as_text=True)
    for dato in ('chart-js', 'leaflet-js', 'leaflet-css', 'calor-js', 'limites'):
        ruta = re.search(rf'data-{dato}="([^"]+)"', html)
        assert ruta, dato
        assert web.get(ruta.group(1)).status_code == 200, dato
