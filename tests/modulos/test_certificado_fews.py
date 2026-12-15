from pathlib import Path

from scripts import fews_ideam


def test_el_intermedio_de_fews_es_un_certificado_publico():
    ruta = Path(fews_ideam._CERT_INTERMEDIO_FEWS)
    texto = ruta.read_text(encoding='ascii')
    assert ruta.suffix == '.crt'
    assert texto.startswith('-----BEGIN CERTIFICATE-----')
    assert 'PRIVATE KEY' not in texto


def test_el_bundle_de_fews_incluye_el_intermedio():
    intermedio = Path(fews_ideam._CERT_INTERMEDIO_FEWS).read_bytes().strip()
    assert intermedio in Path(fews_ideam.FEWS_CA_BUNDLE).read_bytes()
