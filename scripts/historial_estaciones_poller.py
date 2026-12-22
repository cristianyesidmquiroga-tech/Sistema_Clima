"""
Corre en bucle completando el historial por hora (tabla historial_estaciones)
de las estaciones publicas de Wunderground, para que los graficos de detalle
por estacion y el resumen de la semana siempre tengan dato reciente.

Auto-reparable: cada ciclo completa la ventana de los ultimos dias que falten,
asi una tabla vacia (despliegue nuevo) o un hueco por caida se llenan solos.
"""
import os
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.latido import dormir

from app import create_app
from app.cuota_wu import ConsultaNegada, sin_llave
from app.models.models import db
from scripts.backfill_historial_wu import ESTACIONES_DEFAULT, hoy_colombia, traer_dia

# Con menos de una hora, refrescar el dia de hoy se come la cuota y los huecos nunca se llenan.
POLL_INTERVAL = max(3600, int(os.environ.get("HISTORIAL_POLL_INTERVAL", "3600")))
VENTANA_DIAS = int(os.environ.get("HISTORIAL_VENTANA_DIAS", "8"))
PAUSA = 2.5  # WU admite 30 consultas por minuto


def pendientes(hoy, ventana_dias, estaciones, cerrados):
    """Primero el dia de hoy de todas (se refresca siempre) y luego los dias
    pasados que aun no se han traido completos."""
    pares = []
    for offset in range(ventana_dias):
        fecha = hoy - timedelta(days=offset)
        pares += [(e, fecha) for e in estaciones if offset == 0 or (e, fecha) not in cerrados]
    return pares


def completar(hoy, cerrados, traer=traer_dia, esperar=time.sleep, cerrar_antes_de=None):
    for station_id, fecha in pendientes(hoy, VENTANA_DIAS, ESTACIONES_DEFAULT, cerrados):
        filas = None
        try:
            filas = traer(station_id, fecha)
        except ConsultaNegada as e:
            print(f"[HistorialPoller] WU no admite mas consultas, sigo en la proxima vuelta: {e}")
            return
        except Exception as e:
            db.session.rollback()
            print(f"[HistorialPoller] Error {station_id} {fecha}: {sin_llave(e)}")
        if filas:
            print(f"[HistorialPoller] {station_id} {fecha}: {filas} horas")
        # Tener una hora guardada no basta: el dia solo se cierra si se trajo despues de terminar.
        if filas is not None and fecha < (cerrar_antes_de or hoy):
            cerrados.add((station_id, fecha))
        esperar(PAUSA)


def run():
    app = create_app()
    if not os.environ.get("WU_API_KEY"):
        print(f"[HistorialPoller] Falta WU_API_KEY; reintento cada {POLL_INTERVAL}s.")
    print(f"[HistorialPoller] Iniciado. Estaciones={ESTACIONES_DEFAULT} ventana={VENTANA_DIAS}d intervalo={POLL_INTERVAL}s")
    cerrados = set()
    while True:
        if os.environ.get("WU_API_KEY"):
            with app.app_context():
                # WU puede tardar en completar la ultima hora: ayer se cierra una hora despues de medianoche.
                hace_una_hora = datetime.utcnow() - timedelta(hours=1)
                completar(hoy_colombia(), cerrados, cerrar_antes_de=hoy_colombia(hace_una_hora))
        dormir(POLL_INTERVAL)


if __name__ == "__main__":
    run()
