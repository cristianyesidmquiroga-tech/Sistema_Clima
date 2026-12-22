from datetime import datetime, timedelta, timezone

import pytest

from app.routes import api


def test_con_estacion_callada_el_modelo_no_marca_lluvia(app, monkeypatch):
    vieja = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)).isoformat() + "Z"
    monkeypatch.setattr(api, "obtener_ultima_lectura",
                        lambda: {"timestamp": vieja, "lluvia_hora": 0.4, "temp_exterior": 18.0})
    monkeypatch.setattr(api, "obtener_estimado_open_meteo", lambda: {"temp_exterior": 20.8})
    with app.app_context():
        api.cache.delete_memoized(api.armar_lectura_actual)
        datos = api.armar_lectura_actual()
    assert datos["fuente"] == "estimado"
    assert datos["temp_exterior"] == 20.8
    assert datos["lluvia_hora"] is None


def test_el_estimado_no_pide_precipitacion_al_modelo(client, monkeypatch):
    pedidos = []

    class Respuesta:
        def raise_for_status(self):
            pass

        def json(self):
            return {"current": {"temperature_2m": 20.8, "precipitation": 0.1}}

    def get(url, params, timeout):
        pedidos.append(params["current"])
        return Respuesta()

    monkeypatch.setattr(api.requests, "get", get)
    estimado = api.obtener_estimado_open_meteo()
    assert "precipitation" not in pedidos[0]
    assert "lluvia_hora" not in estimado


@pytest.mark.parametrize("estimado, fuente", [({"temp_exterior": 20.8}, "estimado"), ({}, "real_desactualizado")])
def test_con_la_estacion_callada_desde_ayer_no_se_muestra_la_lluvia_de_ayer(app, monkeypatch, estimado, fuente):
    vieja = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=25)).isoformat() + "Z"
    monkeypatch.setattr(api, "obtener_ultima_lectura", lambda: {
        "timestamp": vieja, "lluvia_hora": 0.4, "lluvia_dia": 3.6, "radiacion_solar": 0, "rafaga_viento": 7})
    monkeypatch.setattr(api, "obtener_estimado_open_meteo", lambda: estimado)
    with app.app_context():
        api.cache.delete_memoized(api.armar_lectura_actual)
        datos = api.armar_lectura_actual()
    assert datos["fuente"] == fuente
    assert [datos[c] for c in ("lluvia_hora", "lluvia_dia", "radiacion_solar", "rafaga_viento")] == [None] * 4


def test_la_lluvia_de_hoy_se_conserva_aunque_la_estacion_calle(app, monkeypatch):
    class Reloj(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2026, 12, 22, 20, 30)

    monkeypatch.setattr(api, "datetime", Reloj)
    monkeypatch.setattr(api, "inicio_hoy_colombia_utc", lambda: datetime(2026, 12, 22, 5))
    monkeypatch.setattr(api, "obtener_ultima_lectura", lambda: {"timestamp": "2026-12-22T12:00:00Z", "lluvia_dia": 3.6})
    monkeypatch.setattr(api, "obtener_estimado_open_meteo", lambda: {})
    with app.app_context():
        api.cache.delete_memoized(api.armar_lectura_actual)
        assert api.armar_lectura_actual()["lluvia_dia"] == 3.6
