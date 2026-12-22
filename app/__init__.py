from flask import Flask, jsonify, request, render_template, redirect
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_caching import Cache
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix
from app.models.models import db
from app.security import limite_dinamico_por_pais, alertar_limite_excedido
from app.estaticos import url_estatico, cache_de_estaticos
from app.cloudflare import IPDesdeCloudflare
import mimetypes
import os
import re
from urllib.parse import urlsplit

# Rutas validas para la redireccion canonica: solo caracteres de ruta URL.
_RUTA_CANONICA_VALIDA = re.compile(r'\A/[A-Za-z0-9._~!$&\'()*+,;=:@%/-]*\Z')


def _limite_dinamico():
    return limite_dinamico_por_pais(get_remote_address())


def _en_ruptura_de_limite(request_limit):
    ip = get_remote_address()
    alertar_limite_excedido(ip, request.path, str(request_limit.limit))


limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[_limite_dinamico],
    on_breach=_en_ruptura_de_limite,
    # Si Redis se cae se cuenta en memoria: sin esto toda la pagina y la ingesta daban 500.
    in_memory_fallback_enabled=True,
)

cache = Cache()

# La imagen slim no conoce la extension y sin el tipo Cloudflare no lo comprime.
mimetypes.add_type('application/geo+json', '.geojson')


def create_app():
    app = Flask(__name__, template_folder='templates', static_folder='static')
    # Detras de Traefik (1 solo proxy): confiar en X-Forwarded-For/Proto
    # para que request.remote_addr sea la IP real del visitante, no la
    # IP interna del proxy.
    app.wsgi_app = IPDesdeCloudflare(app.wsgi_app)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    # Redis: le da al rate-limiter un contador compartido entre los 2
    # workers de gunicorn (antes cada uno contaba por separado, con
    # memoria propia) y sirve de cache para las consultas mas pesadas.
    # Si no esta configurado (ej. entorno local sin Redis), cae a
    # almacenamiento en memoria para que la app igual funcione.
    redis_url = os.environ.get('REDIS_URL', '')
    if redis_url:
        app.config['RATELIMIT_STORAGE_URI'] = redis_url
        cache.init_app(app, config={'CACHE_TYPE': 'RedisCache', 'CACHE_REDIS_URL': redis_url, 'CACHE_DEFAULT_TIMEOUT': 300})
    else:
        cache.init_app(app, config={'CACHE_TYPE': 'SimpleCache', 'CACHE_DEFAULT_TIMEOUT': 300})
    limiter.init_app(app)

    @app.errorhandler(429)
    def limite_excedido(e):
        respuesta = jsonify({"error": "Demasiadas peticiones, intenta mas tarde"})
        respuesta.status_code = 429
        respuesta.headers['Retry-After'] = '60'
        return respuesta

    @app.errorhandler(404)
    def pagina_no_encontrada(e):
        if request.path.startswith('/api/'):
            return jsonify({"error": "No encontrado"}), 404
        return render_template('errores/404.html'), 404

    @app.errorhandler(500)
    def error_servidor(e):
        if request.path.startswith('/api/'):
            return jsonify({"error": "Error interno del servidor"}), 500
        return render_template('errores/500.html'), 500

    # nuestroclima.co (sin www) siempre redirige a www.nuestroclima.co,
    # que es la version canonica del sitio. Solo aplica a ese dominio
    # exacto, para no afectar localhost/desarrollo local.
    @app.before_request
    def _forzar_www():
        # El host es case-insensitive (RFC 3986), por eso se normaliza.
        if request.host.split(':')[0].lower() == 'nuestroclima.co':
            # El host destino es fijo; la ruta se valida contra una lista de
            # caracteres de ruta para no arrastrar nada raro a la redireccion.
            ruta = request.path if _RUTA_CANONICA_VALIDA.match(request.path) else '/'
            destino = f"https://www.nuestroclima.co{ruta}"
            qs = request.query_string
            if qs and b'\r' not in qs and b'\n' not in qs:
                destino += f"?{qs.decode('latin-1')}"
            # Solo redirige si el host destino es el canonico (allowlist)
            if urlsplit(destino).netloc == 'www.nuestroclima.co':
                return redirect(destino, code=301)
        return None

    # Modo mantenimiento: se activa con MODO_MANTENIMIENTO=true (sin
    # necesidad de detener el servidor ni tocar codigo). Deja pasar
    # /static/ para que la propia pagina de mantenimiento cargue su CSS
    # y fuentes.
    @app.before_request
    def _revisar_mantenimiento():
        if os.environ.get('MODO_MANTENIMIENTO', 'false').lower() == 'true' \
                and not request.path.startswith('/static/') and request.path != '/salud':
            return render_template('mantenimiento/mantenimiento.html'), 503
        return None

    # CORS: restringido al/los origenes permitidos por ALLOWED_ORIGINS
    # (separados por coma). Si no se define, no se habilita CORS
    # (el dashboard es same-origin, no lo necesita).
    allowed_origins = os.environ.get('ALLOWED_ORIGINS', '')
    if allowed_origins:
        CORS(app, origins=[o.strip() for o in allowed_origins.split(',') if o.strip()])

    # DB_USER y DB_PASS son obligatorias: sin valor por defecto
    DB_USER = os.environ['DB_USER']
    DB_PASS = os.environ['DB_PASS']
    DB_HOST = os.environ.get('DB_HOST', 'db')
    DB_PORT = os.environ.get('DB_PORT', '5432')
    DB_NAME = os.environ.get('DB_NAME', 'clima_db')

    app.config['SQLALCHEMY_DATABASE_URI'] = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    # Evita que la app se caiga por conexiones muertas a Postgres
    # (proxies/redes que cierran conexiones idle) y limita el tamano
    # maximo de una peticion como defensa basica ante abuso.
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_pre_ping': True,
        'pool_recycle': 280,
    }
    app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5 MB (deja espacio para imagenes de noticias)

    db.init_app(app)

    with app.app_context():
        from app.routes import api, buscadores
        app.register_blueprint(api.bp)
        app.register_blueprint(buscadores.bp)
        try:
            db.create_all()
        except Exception as e:
            # Si dos procesos arrancan a la vez (deploys con solapamiento,
            # por ejemplo) puede haber una condicion de carrera creando
            # una tabla nueva por primera vez. No es motivo para tumbar
            # la app: la tabla igual queda creada por el otro proceso.
            print(f"[DB] Aviso creando tablas (probable carrera entre workers): {e}")
            db.session.rollback()
        try:
            # create_all no agrega indices a una tabla que ya existe. Se mira antes de
            # crear porque CREATE INDEX frena las escrituras aunque el indice ya este.
            if db.session.execute(text("SELECT to_regclass('ix_lecturas_timestamp')")).scalar() is None:
                db.session.execute(text("SET LOCAL lock_timeout = '5s'"))
                db.session.execute(text('CREATE INDEX IF NOT EXISTS ix_lecturas_timestamp ON lecturas (timestamp)'))
            db.session.commit()
        except Exception as e:
            print(f"[DB] Aviso creando el indice de lecturas: {e}")
            db.session.rollback()

    @app.context_processor
    def _inyectar_anio():
        from datetime import datetime
        return {
            "anio_actual": datetime.utcnow().year,
            "cloudflare_token": os.environ.get('CLOUDFLARE_ANALYTICS_TOKEN', ''),
            "estatico": url_estatico,
        }

    @app.template_filter('fecha_corta')
    def _fecha_corta(fecha_iso):
        """'2026-08-01' -> '1 ago' (usado en el PDF del Reporte Velez,
        mismo formato que ya usa el navegador con toLocaleDateString)."""
        if not fecha_iso:
            return '--'
        meses = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
        anio, mes, dia = fecha_iso.split('-')
        return f"{int(dia)} {meses[int(mes) - 1]}"

    app.after_request(cache_de_estaticos)

    @app.after_request
    def set_security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        # HSTS por 1 anio, incluye subdominios
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        # El sitio no usa camara, microfono, ubicacion ni pagos
        response.headers['Permissions-Policy'] = (
            'geolocation=(), camera=(), microphone=(), payment=()'
        )
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            "img-src 'self' data: https://tile.openstreetmap.org https://gibs.earthdata.nasa.gov; "
            "connect-src 'self' https://api.open-meteo.com https://gibs.earthdata.nasa.gov https://cloudflareinsights.com; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    return app
