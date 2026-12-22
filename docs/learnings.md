# Aprendizajes y pendientes

## Pendientes que necesitan a Cristian

### Backups de PostgreSQL (crítico)
Hoy no hay copia fuera del volumen `pgdata`. Falta elegir dónde guardarlas fuera del VPS.
1. Crear el destino (bucket S3 compatible: Cloudflare R2, Backblaze B2) y sus claves.
2. En Coolify, base de datos → Backups: activar el dump diario hacia ese destino, con retención de 30 días.
3. Probar una restauración en local una vez: `pg_restore -d prueba copia.dump`.

### Proxy de Cloudflare
Activo desde el 2026-11-25 en `nuestroclima.co` y `www`, con SSL Full (strict); Always Use HTTPS y Bot Fight Mode apagados. La app toma la IP y el país reales solo de los rangos de Cloudflare (`app/cloudflare.py`). `api.nuestroclima.co` sigue sin proxy y deja ver la IP del VPS.

### Sello por hora en la red SNA
El servicio `sellador` (`scripts/sellador_horas.py`) calcula cada hora keccak256(SELLO_SAL || lecturas de la hora) y la manda al sellador HTTP del nodo SNA, que firma con la billetera de clima (así no chocan los nonces con otro firmante). Queda quieto hasta tener sus variables. En Coolify, app clima → Environment Variables:
- `SELLADOR_URL=https://sellador-clima-sna.proyecto.sbs`.
- `SELLADOR_SECRETO`: el valor de `D:/NITRO 5/secretos-sna/sellador-clima.env`.
- `SELLO_SAL`: texto aleatorio de 32+ caracteres; si se pierde, las horas selladas ya no se pueden verificar.
Luego desplegar y revisar el log de `clima_sellador`: debe decir "N horas selladas". Para ver la huella de una hora: `python -m scripts.sellador_horas huella 2026-11-25T14`.

### Cuota de Weather Underground
La llave gratuita da 1500 consultas al día. El 2026-11-25 se agotó y dejaron de entrar lecturas; el PR #134 baja el consumo. Si vuelve a pasar, el log de `clima_poller` dice "Llave limitada".

### Escaneo de código web viejo
El permiso automático bloqueó `npx modern-web-guidance legacy-scan`. Correrlo a mano o autorizarlo, y abrir un PR por cada hallazgo.

### Runner propio de GitHub Actions
El repo es público: un runner propio dejaría que el PR de un fork ejecute código en el VPS. Se sigue usando el de GitHub hasta que el repo sea privado o se limite a PR de colaboradores.

### Despliegue manual
Coolify no despliega solo al fusionar en `main`; cada cambio fusionado se ve en producción después de un despliegue desde Coolify.

## Aprendizajes

### Lluvia acumulada
Tanto la estación propia (`lluvia_dia`) como `precipTotal` de WU traen el total desde medianoche, no la lluvia de la hora: la lluvia por hora o por semana se saca restando, nunca sumando filas. En los primeros minutos del día WU repite el total de ayer, por eso se ignoran los primeros 10 minutos. WU lo documenta para el historial de 7 días, no para el endpoint por hora que usa el proyecto; se confirma con esta consulta, donde `bajan` debe dar casi cero:

```sql
SELECT count(*) FILTER (WHERE lluvia_mm < previa) AS bajan, count(*) FILTER (WHERE lluvia_mm > previa) AS suben
FROM (SELECT lluvia_mm, lag(lluvia_mm) OVER (PARTITION BY station_id, date_trunc('day', timestamp - interval '5 hours') ORDER BY timestamp) AS previa
      FROM historial_estaciones) t;
```

### Mapa de lluvias
El mapa usa Leaflet guardado en el repo. ArcGIS se bajaba de su CDN y demoraba el mapa en el celular. Las seis estaciones gastan seis consultas de la cuota `mapa` cada 30 minutos: se piden juntas o ninguna; la que WU no responde conserva su último dato de hasta una hora y se vuelve a pedir a los 10 minutos.
