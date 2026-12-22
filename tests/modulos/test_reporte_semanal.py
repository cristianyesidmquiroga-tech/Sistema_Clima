from datetime import datetime, timedelta, timezone

import pytest

from app.models.models import Lectura, db, inicio_hoy_colombia_utc
from scripts import publicar_reporte_velez as reporte
from scripts.publicar_reporte_velez import segundos_para_publicar

SEMANA = 7 * 24 * 3600
AHORA = datetime(2026, 11, 25, 15, 0, tzinfo=timezone.utc)


def test_sin_reportes_publica_de_una():
    assert segundos_para_publicar(None, AHORA, SEMANA) == 0


def test_un_reinicio_a_los_dos_dias_no_publica_otro():
    ultimo = {"fecha_publicacion": "2026-11-23T15:00:00Z"}
    assert segundos_para_publicar(ultimo, AHORA, SEMANA) == 5 * 24 * 3600


def test_pasada_la_semana_publica():
    ultimo = {"fecha_publicacion": "2026-11-17T15:00:00Z"}
    assert segundos_para_publicar(ultimo, AHORA, SEMANA) == 0


def test_la_lluvia_acumulada_suma_los_dias(client, sesion):
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)
    mediodia = inicio_hoy_colombia_utc(ahora) - timedelta(hours=12)
    for dias, lluvia in ((0, 4), (1, 6)):
        fila = Lectura(temp_exterior=20, lluvia_dia=lluvia, velocidad_viento=3)
        fila.timestamp = mediodia - timedelta(days=dias)
        db.session.add(fila)
    db.session.commit()
    assert reporte._resumen_estacion_propia()['lluvia_mm'] == 10


def test_sin_lecturas_no_hay_resumen_de_la_estacion(client, sesion):
    assert reporte._resumen_estacion_propia() is None


@pytest.mark.parametrize('anterior, frases', [({'lluvia_mm': 5}, 0), ({'lluvia_mm': 5, 'lluvia_sumada': True}, 1)])
def test_solo_se_comparan_semanas_medidas_igual(monkeypatch, anterior, frases):
    monkeypatch.setattr(reporte, 'obtener_historial_reportes_publicados',
                        lambda limite: [{'contenido': {'estacion_propia': anterior}}])
    assert len(reporte._analisis_historico({'lluvia_mm': 10})) == frases
