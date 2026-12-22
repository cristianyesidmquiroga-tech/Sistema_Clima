# Reglas del repositorio

Sistema Clima (nuestroclima.co) en Flask: recoge, guarda y publica el clima de la provincia de Vélez (Santander) con una estación propia, estaciones públicas de Weather Underground, estaciones hidrológicas FEWS/IDEAM e imágenes satelitales de la NASA. Ofrece panel en vivo, mapa de lluvias, reporte regional en PDF y exportación a Excel. Hace parte de Nuestro Clima junto con `nuestroclima-backend-go`, `nuestroclima-frontend-react` y `nuestroclima-blockchain`.

## Comandos

- Instalar: `pip install -r requisitos/requirements-dev.txt` (Python 3.12).
- Probar Python, igual que el CI: `python -m pytest tests -v` con `PYTHONPATH=.`. Necesita PostgreSQL 18 en `127.0.0.1:5432` con la base `clima_pruebas`; en el CI es un servicio con `DB_USER=clima` y `DB_PASS=pruebas`, y sin esa base las pruebas no corren en local.
- Probar JavaScript: `node --test "tests/js/*.test.mjs"` (no necesita base).
- Dependencias vulnerables: `pip-audit -r requisitos/requirements.txt`.
- Correr todo: copiar `docker/.env.example` a `.env`, llenarlo y `docker compose -f docker/docker-compose.yml --env-file .env up -d --build`.
- Entregar: `node ~/repos/herramientas/skills/git/entregar.js "tipo: descripción" --probar "python -m pytest tests && node --test tests/js/*.test.mjs"`.

## Reglas

- Leer `docs/learnings.md` antes de trabajar.
- Todo en español: commits, PR, issues y textos del sitio.
- Una funcionalidad por rama y por PR, con su issue; commits `tipo: descripción`.
- Nada de force, reset --hard, amend ni rebase sobre lo publicado; se corrige con `git revert`.
- Sin atribución a herramientas de IA en commits, PRs ni archivos. `CLAUDE.md` y `.claude/` nunca se suben.
- Archivos de código de máximo 700 líneas y casi sin comentarios.
- Todo lo nuevo entra con sus pruebas en `tests/modulos`, `tests/roles`, `tests/vistas` o `tests/js`; una tarea solo se cierra con las pruebas en verde y su salida pegada en el PR.
- El `.env` real no se sube; cada variable va documentada con su comentario en `docker/.env.example`. Si falta una credencial, la app falla en vez de usar un valor por defecto.
- Dependencias con versión fija; se actualizan solo con aprobación.
- El repo es público: el CI corre en máquinas de GitHub, no en un runner propio.
- Coolify no despliega solo al fusionar: cada cambio se despliega a mano. `MODO_MANTENIMIENTO=true` es el primer paso si un despliegue falla.

## Reglas del sistema

- El historial climático no se puede reconstruir: ningún cambio borra lecturas ni historial.
- Cada contenedor tiene límite de memoria y CPU, healthcheck y logs que rotan.
- La estación entra por `/data/report/` solo con `STATION_PASSKEY`; las claves se comparan con `hmac.compare_digest`.
- Límite de peticiones por país con contador en Redis; la IP y el país reales solo se toman de los rangos de Cloudflare (`app/cloudflare.py`).
- La llave de Weather Underground da 1500 consultas al día, repartidas en `app/cuota_wu.py`; nada nuevo consulta WU sin pasar por esa cuota.
- Las llaves de servicios externos (WU, SMTP, sellador) solo se usan en el servidor; el navegador nunca las ve.
- Privacidad (Ley 1581 de 2012): en lo público las estaciones se nombran por municipio, nunca por su dueño ni su ID real; no se guardan IP ni correos sin un propósito concreto.
- `SELLO_SAL` no se cambia ni se pierde: sin ella las horas selladas en la red SNA ya no se pueden verificar.

## Estructura

- `run.py`: arranque local. `app/__init__.py`: `create_app`, CORS, límite de peticiones, caché y modo mantenimiento.
- `app/routes/api.py`: páginas públicas, API de lecturas, mapa, reporte, exportación, noticias y recepción de la estación. `app/routes/buscadores.py`: `robots.txt`, `sitemap.xml` y `llms.txt`.
- `app/models/`: lecturas e historial, horas de cada estación (`horas_estacion.py`: mezcla lecturas propias y WU), reporte de Vélez, resumen por estación y sellos.
- `app/security.py`: país de la IP, alertas por correo de IP bloqueadas y comparación de claves.
- `app/cloudflare.py`, `app/cuota_wu.py`, `app/estaticos.py` y `app/reenvio.py`: IP real, cuota de WU, huella de los estáticos y reenvío de lecturas al piloto.
- `app/templates/` y `app/static/`: páginas, admin, errores y mantenimiento; CSS y JS por módulo (`dashboard`, `reporte-velez`, `site`). Leaflet y Chart.js van en `app/static/lib/`, sin CDN.
- `scripts/`: procesos de cada contenedor: `wu_poller.py`, `historial_estaciones_poller.py`, `lecturas_fews_poller.py`, `publicar_reporte_velez.py`, `capturas_mapas_poller.py`, `email_reporter.py`, `sellador_horas.py` y `latido.py` (healthcheck); más importadores de historial.
- `docker/`: Dockerfile, compose con los diez servicios, Gunicorn y `.env.example`.
- `requisitos/`: `requirements.txt` y `requirements-dev.txt`.
- `tests/`: `modulos/`, `roles/`, `vistas/` y `js/`.
- `docs/`: aprendizajes, estructura, archivo de capturas satelitales y capturas del sitio.
