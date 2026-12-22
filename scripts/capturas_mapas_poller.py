"""
Guarda 1 captura diaria de cada capa satelital (GeoColor e Infrarrojo,
NASA GOES-East / GIBS) para la Provincia de Velez, para ir armando un
archivo historico que en Fase 1+ sirve para un timelapse ("la tierra
desde el espacio") y para verificar visualmente el analisis que ya se
hace con datos numericos de las estaciones (propia + las 16 de IDEAM).

Fetch siempre server-side (Principio #1) - el navegador nunca ve la URL
de GIBS, solo la imagen final guardada en /static/img/reporte-velez/capturas/.

Politica de almacenamiento (decidida explicitamente por el equipo, ver
docs/archivo_capturas_mapas.md para el detalle completo):
- Los primeros 3 meses, cada captura queda como PNG individual (para que
  el timelapse mas reciente sea rapido de armar).
- Pasados 3 meses, las capturas de un mismo mes se comprimen en un solo
  .zip mensual y se borran los PNG individuales - los registros en la
  base de datos nunca se eliminan, solo cambia donde vive el archivo
  (ver marcar_capturas_comprimidas en app/models/reporte_velez.py).
"""
import os
import re
import sys
import zipfile
import requests
from datetime import datetime, timedelta
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.latido import dormir, latir

from app import create_app
from app.models.reporte_velez import (
    guardar_captura_mapa, marcar_capturas_comprimidas,
)

CAPTURA_INTERVALO = int(os.environ.get("CAPTURAS_MAPAS_INTERVALO", str(24 * 60 * 60)))
DIAS_ANTES_DE_COMPRIMIR = 90
FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")

# Mismos layer/tileMatrixSet/tile de referencia que ya usa y tiene
# verificado el mapa de estaciones (ver CAPAS_SATELITE y TILE_REGION en
# app/static/js/dashboard/map-satellite.js) - el zoom y el tile deben
# coincidir con el tileMatrixSet exacto, cada set tiene su propia
# cuadricula nativa.
MAPA = "reporte-velez"
CAPAS_SATELITE = {
    "satelite_geocolor": {
        "layer": "GOES-East_ABI_GeoColor", "tileMatrixSet": "GoogleMapsCompatible_Level7",
        "zoom": 7, "row": 61, "col": 37,
    },
    "satelite_infrarrojo": {
        "layer": "GOES-East_ABI_Band13_Clean_Infrared", "tileMatrixSet": "GoogleMapsCompatible_Level6",
        "zoom": 6, "row": 30, "col": 18,
    },
}

DIR_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR_CAPTURAS = os.path.join(DIR_BASE, "app", "static", "img", "reporte-velez", "capturas")
DIR_ARCHIVO_COMPRIMIDO = os.path.join(DIR_BASE, "archivo_datos", "capturas_mapas")


def _tile_url(cfg, tiempo):
    return (
        f"https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{cfg['layer']}/default/"
        f"{tiempo}/{cfg['tileMatrixSet']}/{cfg['zoom']}/{cfg['row']}/{cfg['col']}.png"
    )


def _horas_gibs_candidatas():
    """GIBS publica cada 10 min pero con retraso de procesamiento
    variable; se prueban varios horarios recientes y se usa el primero
    con datos reales (mismo enfoque que encontrarHoraValida() en
    map-satellite.js, reimplementado server-side)."""
    candidatos = []
    for atras in range(20, 250, 10):
        t = datetime.utcnow() - timedelta(minutes=atras)
        t = t.replace(second=0, microsecond=0)
        t = t.replace(minute=(t.minute // 10) * 10)
        candidatos.append(t.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return candidatos


def _capturar_capa(nombre_capa, cfg, fecha):
    contenido = None
    for tiempo in _horas_gibs_candidatas():
        latir()
        try:
            r = requests.get(_tile_url(cfg, tiempo), timeout=15)
            if r.status_code == 200 and len(r.content) > 2000:
                contenido = r.content
                break
        except Exception:
            continue

    if contenido is None:
        print(f"[CapturasMapas] {nombre_capa}: sin horario con datos reales disponible hoy, se omite")
        return

    os.makedirs(DIR_CAPTURAS, exist_ok=True)
    nombre_archivo = f"{nombre_capa}_{fecha.isoformat()}.png"
    ruta_absoluta = os.path.join(DIR_CAPTURAS, nombre_archivo)
    # Aparte y luego se cambia: con el disco lleno no se dana la captura que ya estaba.
    ruta_temporal = f"{ruta_absoluta}.tmp"
    try:
        with open(ruta_temporal, "wb") as f:
            f.write(contenido)
        os.replace(ruta_temporal, ruta_absoluta)
    except OSError as e:
        if os.path.exists(ruta_temporal):
            os.remove(ruta_temporal)
        print(f"[CapturasMapas] {nombre_capa}: no se pudo guardar: {e}")
        return
    ruta_relativa = f"/static/img/reporte-velez/capturas/{nombre_archivo}"
    guardar_captura_mapa(MAPA, nombre_capa, fecha, ruta_relativa)
    print(f"[CapturasMapas] {nombre_capa}: guardada {ruta_relativa}")


def capturar_hoy():
    hoy = datetime.utcnow().date()
    for nombre_capa, cfg in CAPAS_SATELITE.items():
        _capturar_capa(nombre_capa, cfg, hoy)


def _capturas_viejas(nombre_capa, hoy):
    """PNG con mas de 3 meses, por mes. Manda lo que hay en el disco y no la
    base: asi tambien se empacan los que quedaron marcados sin haber entrado al zip."""
    limite = (hoy - timedelta(days=DIAS_ANTES_DE_COMPRIMIR)).isoformat()
    por_mes = defaultdict(list)
    prefijo = f"{nombre_capa}_"
    for archivo in sorted(os.listdir(DIR_CAPTURAS) if os.path.isdir(DIR_CAPTURAS) else []):
        fecha = archivo[len(prefijo):-len(".png")]
        if archivo.startswith(prefijo) and archivo.endswith(".png") and FECHA.fullmatch(fecha) and fecha < limite:
            por_mes[fecha[:7]].append((fecha, archivo))
    return por_mes


def _leer(archivo):
    with open(os.path.join(DIR_CAPTURAS, archivo), "rb") as f:
        return f.read()


def _empacar(ruta_zip, archivos):
    """Arma el zip aparte y lo cambia de una sola vez: un corte a mitad de camino
    no puede danar el que ya existe."""
    temporal = f"{ruta_zip}.tmp"
    with zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED) as nuevo:
        if os.path.exists(ruta_zip):
            with zipfile.ZipFile(ruta_zip) as anterior:
                for nombre in dict.fromkeys(anterior.namelist()):
                    if nombre not in archivos:
                        nuevo.writestr(nombre, anterior.read(nombre))
        for archivo in archivos:
            nuevo.writestr(archivo, _leer(archivo))
    with zipfile.ZipFile(temporal) as listo:
        for archivo in archivos:
            if listo.read(archivo) != _leer(archivo):
                raise OSError(f"{archivo} no quedo igual dentro del zip")
    with open(temporal, "rb+") as f:
        os.fsync(f.fileno())
    os.replace(temporal, ruta_zip)


def comprimir_capturas_viejas(hoy=None):
    """Empaqueta en un .zip mensual las capturas con mas de 3 meses, sin
    perder el dato (ver docs/archivo_capturas_mapas.md)."""
    hoy = hoy or datetime.utcnow().date()
    for nombre_capa in CAPAS_SATELITE:
        for mes, capturas in _capturas_viejas(nombre_capa, hoy).items():
            os.makedirs(DIR_ARCHIVO_COMPRIMIDO, exist_ok=True)
            nombre_zip = f"{nombre_capa}_{mes}.zip"
            archivos = [archivo for _, archivo in capturas]
            try:
                _empacar(os.path.join(DIR_ARCHIVO_COMPRIMIDO, nombre_zip), archivos)
            except (OSError, zipfile.BadZipFile) as e:
                print(f"[CapturasMapas] {nombre_zip} no se pudo armar, los PNG se conservan: {e}")
                continue
            # Se borra despues de marcar: si marcar falla, la base no queda apuntando a archivos borrados.
            marcar_capturas_comprimidas(MAPA, nombre_capa, [f for f, _ in capturas], f"archivo_datos/capturas_mapas/{nombre_zip}")
            for archivo in archivos:
                os.remove(os.path.join(DIR_CAPTURAS, archivo))
            print(f"[CapturasMapas] Comprimidas {len(capturas)} capturas de {nombre_capa} ({mes}) en {nombre_zip}")


def run():
    app = create_app()
    print(f"[CapturasMapas] Iniciado. Intervalo={CAPTURA_INTERVALO}s")
    ultimo_dia_compresion = None
    while True:
        with app.app_context():
            try:
                capturar_hoy()
                hoy = datetime.utcnow().date()
                if hoy.day == 1 and ultimo_dia_compresion != hoy:
                    comprimir_capturas_viejas()
                    ultimo_dia_compresion = hoy
            except Exception as e:
                print(f"[CapturasMapas] Error en el ciclo: {e}")
        dormir(CAPTURA_INTERVALO)


if __name__ == "__main__":
    run()
