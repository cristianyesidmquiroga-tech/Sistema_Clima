import zipfile
from datetime import date

import pytest

from scripts import capturas_mapas_poller as capturas

HOY = date(2026, 12, 1)


@pytest.fixture
def carpetas(tmp_path, monkeypatch):
    fotos = tmp_path / 'capturas'
    fotos.mkdir()
    for dia in ('2026-07-01', '2026-07-02', '2026-11-30'):
        (fotos / f'geocolor_{dia}.png').write_bytes(dia.encode())
    monkeypatch.setattr(capturas, 'DIR_CAPTURAS', str(fotos))
    monkeypatch.setattr(capturas, 'DIR_ARCHIVO_COMPRIMIDO', str(tmp_path / 'zip'))
    monkeypatch.setattr(capturas, 'CAPAS_SATELITE', {'geocolor': {}})
    return fotos, tmp_path / 'zip' / 'geocolor_2026-07.zip'


def test_si_marcar_falla_el_png_no_se_borra(carpetas, monkeypatch):
    def falla(*a):
        raise RuntimeError('base caida')
    monkeypatch.setattr(capturas, 'marcar_capturas_comprimidas', falla)
    with pytest.raises(RuntimeError):
        capturas.comprimir_capturas_viejas(HOY)
    assert len(list(carpetas[0].iterdir())) == 3


def test_las_viejas_quedan_dentro_del_zip_y_las_nuevas_en_su_carpeta(carpetas, monkeypatch):
    fotos, ruta_zip = carpetas
    marcadas = []
    monkeypatch.setattr(capturas, 'marcar_capturas_comprimidas', lambda *a: marcadas.append(a))
    capturas.comprimir_capturas_viejas(HOY)
    with zipfile.ZipFile(ruta_zip) as zf:
        assert zf.read('geocolor_2026-07-01.png') == b'2026-07-01'
        assert len(zf.namelist()) == 2
    assert [p.name for p in fotos.iterdir()] == ['geocolor_2026-11-30.png']
    assert marcadas[0][2] == ['2026-07-01', '2026-07-02']


def test_un_zip_vacio_de_antes_se_completa(carpetas, monkeypatch):
    _, ruta_zip = carpetas
    ruta_zip.parent.mkdir()
    zipfile.ZipFile(ruta_zip, 'w').close()
    monkeypatch.setattr(capturas, 'marcar_capturas_comprimidas', lambda *a: None)
    capturas.comprimir_capturas_viejas(HOY)
    with zipfile.ZipFile(ruta_zip) as zf:
        assert len(zf.namelist()) == 2


def test_la_captura_diaria_se_guarda_donde_la_compresion_la_busca():
    assert capturas.DIR_CAPTURAS.endswith('app/static/img/reporte-velez/capturas')
