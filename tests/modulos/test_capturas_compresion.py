import zipfile
from datetime import date
from types import SimpleNamespace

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


def test_una_captura_diaria_termina_dentro_de_su_zip(carpetas, monkeypatch):
    fotos, ruta_zip = carpetas
    cfg = {'layer': 'x', 'tileMatrixSet': 'y', 'zoom': 7, 'row': 1, 'col': 1}
    monkeypatch.setattr(capturas, 'marcar_capturas_comprimidas', lambda *a: None)
    monkeypatch.setattr(capturas, 'guardar_captura_mapa', lambda *a: None)
    monkeypatch.setattr(capturas, 'latir', lambda: None)
    monkeypatch.setattr(capturas.requests, 'get', lambda *a, **k: SimpleNamespace(status_code=200, content=b'x' * 3000))
    capturas._capturar_capa('geocolor', cfg, date(2026, 7, 9))
    capturas.comprimir_capturas_viejas(HOY)
    with zipfile.ZipFile(ruta_zip) as zf:
        assert len(zf.read('geocolor_2026-07-09.png')) == 3000


def _comprimido_en_dos_tandas(carpetas, monkeypatch):
    fotos, ruta_zip = carpetas
    monkeypatch.setattr(capturas, 'marcar_capturas_comprimidas', lambda *a: None)
    capturas.comprimir_capturas_viejas(HOY)
    (fotos / 'geocolor_2026-07-20.png').write_bytes(b'segunda tanda')
    return fotos, ruta_zip


def test_la_segunda_tanda_del_mes_conserva_la_primera(carpetas, monkeypatch):
    _, ruta_zip = _comprimido_en_dos_tandas(carpetas, monkeypatch)
    capturas.comprimir_capturas_viejas(HOY)
    with zipfile.ZipFile(ruta_zip) as zf:
        assert sorted(zf.namelist()) == [f'geocolor_2026-07-{d}.png' for d in ('01', '02', '20')]


def test_un_corte_a_mitad_no_dana_el_zip_ni_borra_imagenes(carpetas, monkeypatch):
    fotos, ruta_zip = _comprimido_en_dos_tandas(carpetas, monkeypatch)
    antes = ruta_zip.read_bytes()

    def disco_lleno(archivo):
        raise OSError('No space left on device')
    monkeypatch.setattr(capturas, '_leer', disco_lleno)
    capturas.comprimir_capturas_viejas(HOY)
    assert ruta_zip.read_bytes() == antes
    assert (fotos / 'geocolor_2026-07-20.png').exists()


def test_un_zip_ilegible_no_se_toca(carpetas, monkeypatch):
    fotos, ruta_zip = carpetas
    ruta_zip.parent.mkdir()
    ruta_zip.write_bytes(b'roto')
    capturas.comprimir_capturas_viejas(HOY)
    assert ruta_zip.read_bytes() == b'roto'
    assert (fotos / 'geocolor_2026-07-01.png').exists()


def test_se_buscan_capturas_de_hasta_cuatro_horas_atras():
    assert len(capturas._horas_gibs_candidatas()) >= 23


def test_con_el_disco_lleno_la_captura_del_dia_no_se_dana(carpetas, monkeypatch):
    fotos, _ = carpetas
    guardada = fotos / 'geocolor_2026-07-09.png'
    guardada.write_bytes(b'buena')
    monkeypatch.setattr(capturas, 'latir', lambda: None)
    monkeypatch.setattr(capturas.requests, 'get', lambda *a, **k: SimpleNamespace(status_code=200, content=b'x' * 3000))

    def disco_lleno(*a):
        raise OSError('No space left on device')
    monkeypatch.setattr(capturas.os, 'replace', disco_lleno)
    cfg = {'layer': 'x', 'tileMatrixSet': 'y', 'zoom': 7, 'row': 1, 'col': 1}
    capturas._capturar_capa('geocolor', cfg, date(2026, 7, 9))
    assert guardada.read_bytes() == b'buena'
    assert not list(fotos.glob('*.tmp'))
