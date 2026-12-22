import math
import os
import re
from datetime import datetime, timezone

import redis

# La llave gratuita de WU da 1500 consultas al dia; se reparte entre quienes la usan.
CUOTAS = {"estacion": 750, "mapa": 400, "historial": 250}
DIA = 86400


def disponibles(cuota, segundos_del_dia):
    # Solo se gasta lo que corresponde a la hora: la cuota alcanza hasta medianoche.
    return math.floor(cuota * segundos_del_dia / DIA) + 1


def cliente_redis():
    url = os.environ.get("REDIS_URL")
    if not url:
        return None
    return redis.Redis.from_url(url, socket_timeout=2)


class ConsultaNegada(Exception):
    """No se debe seguir preguntando a WU por ahora."""


class SinCuota(ConsultaNegada):
    pass


class LlaveLimitada(ConsultaNegada):
    pass


def llave_limitada(respuesta):
    return respuesta.status_code in (401, 429) and "throttl" in respuesta.text.lower()


def sin_llave(error):
    # El error de requests trae la URL completa, con la llave, y termina en los logs.
    return re.sub(r"apiKey=[^&\s'\")]+", "apiKey=***", str(error))


def tomar(consumidor, ahora=None, cliente=None, cantidad=1):
    ahora = ahora or datetime.now(timezone.utc)
    cliente = cliente if cliente is not None else cliente_redis()
    if cliente is None:
        return True
    clave = f"wu:{consumidor}:{ahora:%Y-%m-%d}"
    segundos = ahora.hour * 3600 + ahora.minute * 60 + ahora.second
    try:
        usadas = cliente.incr(clave, cantidad)
        if usadas == cantidad:
            cliente.expire(clave, 2 * DIA)
        # La primera tanda del dia pasa aunque la cuota de esa hora aun no alcance para todas.
        if usadas > max(disponibles(CUOTAS[consumidor], segundos), cantidad):
            cliente.decr(clave, cantidad)
            return False
    except (redis.RedisError, OSError) as e:
        # Sin Redis se consulta igual: perder datos es peor que pasarse un poco.
        print(f"[CuotaWU] Sin contador ({e}); consulto igual.")
    return True
