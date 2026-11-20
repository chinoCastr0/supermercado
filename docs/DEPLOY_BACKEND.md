# Operación del VPS y despliegues

Los comandos son para intervenciones autorizadas, no certifican el estado
actual de producción. Ejecutar en Bash sobre Ubuntu 24.04, desde
/opt/apps/supermercado. Acceso SSH: ssh -p 5422 chino@149.34.226.101.
API: https://api.supermercado.leacastro.dev; frontend: https://supermercado.leacastro.dev.
La evolución del esquema sigue exclusivamente [MIGRACIONES.md](MIGRACIONES.md).

No enviar un runbook completo por stdin a ssh: docker compose run -T puede
consumir los pasos restantes. Ejecutar cada paso por separado y usar < /dev/null
cuando no necesite stdin. No transferir .env, backups ni certificados desde la PC.

## Configuración

Ejecutar desde el directorio actual del proyecto en el VPS, conservando el nombre
original del proyecto Compose y sus opciones -p/COMPOSE_PROJECT_NAME si se usaron.
Cambiar ese nombre puede seleccionar otro volumen vacío. No agregar `name:` al
volumen ni cambiar su montaje. No usar `down -v`, `volume rm` ni `volume prune`.

El backend contiene app/main.py, rutas en app/api, modelos SQLAlchemy en
app/models y servicios de importación, exportación y PDF en app/services.
requirements.txt fija las dependencias: FastAPI/Uvicorn, SQLAlchemy/psycopg2,
Clerk, pandas/openpyxl y bibliotecas PDF. La imagen instala ese archivo sin cambios.

No reemplazar el .env existente por .env.example. Conservar POSTGRES_DB,
POSTGRES_USER y POSTGRES_PASSWORD correspondientes a la base actual. Proveer
CLERK_SECRET_KEY y ALLOWED_ORIGINS (orígenes HTTPS del frontend separados por coma)
en el entorno del proceso Compose o configurarlos manualmente en el VPS.
Las claves Clerk del frontend y backend deben pertenecer a la misma aplicación.
Para valores literales con $ o #, usar comillas simples en archivos .env.

Compose pasa credenciales como campos separados. POSTGRES_HOST=database y POSTGRES_PORT=5432
prevalecen sobre DATABASE_URL; SQLAlchemy URL.create admite caracteres especiales
sin codificar la contraseña. Fuera de Docker sigue funcionando DATABASE_URL.
El .env no entra en el contexto de construcción ni se carga dentro de la imagen.

Conservar el nombre original de Compose. Si se usó `-p` o COMPOSE_PROJECT_NAME,
exportar ese mismo nombre antes de los comandos. No adivinar otro nombre si no
aparece database. Los comandos se detienen si falta el contenedor/volumen previo.
No crear una base vacía como solución. Docker Compose v2 debe soportar `--wait`.

## Secuencia de despliegue

Ejecutar los bloques en orden en la misma sesión. Si falla una prueba, detenerse
y usar la tabla de diagnóstico. Se necesita Docker accesible al usuario SSH,
Python 3, curl, openssl, getent, ss, sha256sum y flock.

```bash
# 1–2. Entrar y actualizar (los cambios locales deben estar publicados previamente).
cd /opt/apps/supermercado
git pull --ff-only
set -euo pipefail
test -f nginx/templates/default.conf.template
test -f scripts/check-deploy-config.py
bash -n scripts/init-letsencrypt.sh

# 3. Verificar .env y configuración efectiva, sin volcar secretos en terminal.
# No usar cat .env, source .env ni docker compose config sin --quiet/filtro.
test -f .env
docker compose --env-file .env config --quiet
docker compose --env-file .env config --format json | python3 scripts/check-deploy-config.py

# 4. DNS: todas las A deben ser 149.34.226.101.
getent ahostsv4 api.supermercado.leacastro.dev | awk '{print $1}' | sort -u
test "$(getent ahostsv4 api.supermercado.leacastro.dev | awk '{print $1}' | sort -u)" = '149.34.226.101'
# Si está instalado dig, revisar también AAAA: ninguno o IPv6 operativa de ESTE VPS.
if command -v dig >/dev/null; then dig +short AAAA api.supermercado.leacastro.dev; fi

# 5. Puertos: libres antes del bootstrap, o únicamente nginx de este proyecto.
sudo ss -lntp '( sport = :80 or sport = :443 )'
docker ps --format 'table {{.Names}}\t{{.Ports}}'
sudo ufw status verbose
# Si faltan reglas, habilitar sólo los puertos requeridos (sin activar/resetear UFW):
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
# Abrir también TCP 80/443 en el firewall del proveedor, para las IP publicadas.

# 6. Compose completo validado silenciosamente.
docker compose config --quiet

# Proteger la identidad del contenedor y volumen ANTES de cualquier arranque.
previous_db=$(docker compose ps -a -q database)
test -n "$previous_db"
previous_volume=$(docker inspect "$previous_db" --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}')
test -n "$previous_volume"
docker volume inspect "$previous_volume" --format '{{.Name}}'
expected_volume=$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["volumes"]["postgres_data"]["name"])')
test "$previous_volume" = "$expected_volume"
# También el contenedor existente debe tener 5432 sin publicación.
docker inspect "$previous_db" --format '{{json .HostConfig.PortBindings}}' | python3 -c 'import json,sys; assert not any((json.load(sys.stdin) or {}).values()), "database publica puertos: detener y revisar"'

# 7a. Arrancar SÓLO el contenedor PostgreSQL ya existente; no recrearlo ni crear volumen.
docker compose start --wait --wait-timeout 180 database

# Verificar los dumps existentes sin escribir, reemplazar ni crear backups.
# Debe existir un respaldo reciente y adecuado al esquema antes de arrancar backend.
shopt -s nullglob
dumps=(backups/*.dump)
test "${#dumps[@]}" -gt 0
for dump in "${dumps[@]}"; do
  test -s "$dump"
  before=$(sha256sum -- "$dump")
  docker compose exec -T database pg_restore --list < "$dump" > /dev/null
  test "$before" = "$(sha256sum -- "$dump")"
  stat --format='Backup verificado: %n, fecha %y, bytes %s' "$dump"
done
# Si faltan backups, son antiguos o falla pg_restore, DETENERSE; no sobrescribirlos.
# La lista del dump valida su lectura, no sustituye una prueba de restauración aislada.

# 7b. Construir la imagen y detener escritores antes de migrar.
docker tag "$(docker compose images -q backend)" supermercado-backend:pre-upgrade
docker compose build --pull backend
docker compose stop backend
# Antes de continuar: backup final y restauración ensayada según MIGRACIONES.md.
# Detener también jobs u otros escritores; no basta detener solamente FastAPI.
# check informa estado; si no es actual, seguir reconocimiento, ensayo y upgrade
# de MIGRACIONES.md. No ignorar un esquema desconocido ni hacer stamp a ciegas.
docker compose run --rm --no-deps -T backend python -m scripts.migrate_database check < /dev/null
# Si hay revisión pendiente, completar el procedimiento de MIGRACIONES.md
# antes de retomar este bloque. El check final debe devolver salida 0.
docker compose up -d --no-deps --wait --wait-timeout 180 backend
test "$previous_db" = "$(docker compose ps -a -q database)"
current_volume=$(docker inspect "$previous_db" --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}')
test "$previous_volume" = "$current_volume"

# Readiness debe responder ready; liveness por sí sola no basta.
docker compose exec -T backend python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8000/health/ready", timeout=8).read().decode())'
# 8. Health INTERNO: no depende de publicar 8000 en el host.
docker compose exec -T backend python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=5).read().decode())'
# Esperado: {"status":"ok"}. Verificar además conexión real a PostgreSQL, sin DDL.
docker compose exec -T backend python - <<'PY'
try:
    from sqlalchemy import text
    from app.database import engine
    assert engine.url.host == "database" and engine.url.port == 5432
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1
    print("OK: conexión autenticada a database:5432")
except Exception as error:
    print("ERROR de conexión/configuración PostgreSQL:", type(error).__name__)
    raise SystemExit(1)
PY

# 9. Bootstrap: staging aislado y después emisión real. Conserva certificados válidos.
sudo --preserve-env=COMPOSE_PROJECT_NAME bash scripts/init-letsencrypt.sh --staging
sudo --preserve-env=COMPOSE_PROJECT_NAME bash scripts/init-letsencrypt.sh

# 10–11. Arrancar proxy/renovador, sin tocar database ni backend.
docker compose up -d --no-deps --wait --wait-timeout 120 nginx certbot
docker compose exec -T nginx nginx -t
docker compose exec -T nginx nginx -s reload
docker compose ps -a
# database/backend/nginx: running (healthy); certbot: running, sin healthcheck.

# 12. Logs recientes; revisar localmente errores sin compartir credenciales.
docker compose logs --since 10m --tail 80 database backend nginx certbot

# 13. HTTP: 301 y Location https://api.supermercado.leacastro.dev/health.
curl --connect-timeout 10 --max-time 20 -I http://api.supermercado.leacastro.dev/health
# 14. HTTPS: 200 y {"status":"ok"}, sin -k.
curl --connect-timeout 10 --max-time 20 -fsS https://api.supermercado.leacastro.dev/health
# 15. Endpoint protegido sin token: 401. No usar --fail para esta prueba.
curl --connect-timeout 10 --max-time 20 -i https://api.supermercado.leacastro.dev/products
# 16. Preflight: 200 y UN solo Access-Control-Allow-Origin con el frontend exacto.
curl --connect-timeout 10 --max-time 20 -i -X OPTIONS https://api.supermercado.leacastro.dev/products \
  -H 'Origin: https://supermercado.leacastro.dev' \
  -H 'Access-Control-Request-Method: GET' \
  -H 'Access-Control-Request-Headers: authorization'
```

Repetir las últimas cuatro pruebas desde otra máquina: una comprobación local
no demuestra que el firewall del proveedor permita conexiones externas.
Para probar una sesión real, iniciar sesión en el frontend y verificar en Network
que GET `/products` devuelve 200. No hace falta copiar el token a la terminal.
El 401 sin token confirma la protección, no valida por sí solo la instancia Clerk.

Si el verificador del paso 3 falla, editar **únicamente** los campos públicos del
`.env` existente con `sudoedit .env`, conservando claves y contraseñas:
API_SERVER_NAME=`api.supermercado.leacastro.dev`,
ALLOWED_ORIGINS=`https://supermercado.leacastro.dev`, LETSENCRYPT_EMAIL=correo real
del administrador (no se conoce; no se inventó). Mantener POSTGRES_DB/USER/PASSWORD
y CLERK_SECRET_KEY actuales. El nombre real de CORS es ALLOWED_ORIGINS, no CORS_ORIGINS.

### Renovación imprescindible

Certbot renueva cada 12 h. Comprobar la recarga cada 6 h en
`/etc/cron.d/supermercado-nginx-reload` (root, `-p supermercado`) y que cron esté
activo. Si esa entrada existe, no duplicarla en root crontab.

Para una instalación nueva, como alternativa a ese archivo, agregar con
`sudo crontab -e` una recarga cada 6 h:

```cron
0 */6 * * * cd /opt/apps/supermercado && /usr/bin/docker compose exec -T nginx nginx -t && /usr/bin/docker compose exec -T nginx nginx -s reload
```

Si hay nombre explícito de proyecto, usar ese mismo COMPOSE_PROJECT_NAME en ambos
comandos de cron. Confirmar la ruta con `command -v docker`. Probar renovación:

```bash
docker compose run --rm --no-deps --entrypoint certbot certbot renew --dry-run --webroot -w /var/www/certbot
```

## Si falla una prueba

Estos diagnósticos son de lectura; no ejecutan migraciones, eliminan certificados
ni recrean PostgreSQL. No imprimir `docker inspect` completo: contiene variables.

| Caso | Comando de diagnóstico | Resultado / siguiente paso |
| --- | --- | --- |
| Backend caído | `docker compose ps -a backend; docker compose logs --tail 100 backend` | exited/unhealthy o error de arranque; resolver antes de HTTPS. |
| Backend reiniciándose | `docker inspect "$(docker compose ps -a -q backend)" --format '{{.State.Status}} restarts={{.RestartCount}} exit={{.State.ExitCode}}'` | restarting o contador creciente; revisar traceback en logs. |
| PostgreSQL caído | `docker compose ps -a database; docker compose logs --tail 100 database` | Debe estar healthy; no crear otro proyecto/volumen. |
| Error de conexión PostgreSQL | Ejecutar el bloque SELECT 1 del paso 8 y `docker compose exec -T database sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'` | pg_isready no verifica contraseña; SELECT 1 sí. Conservar credenciales del volumen existente. |
| Clerk falla al importar auth | `docker compose logs --tail 100 backend` y comando de import debajo | CLERK_SECRET_KEY ausente impide arranque. No rotar claves: revisar inyección y app/instancia. |
| Nginx caído | `docker compose ps -a nginx; docker compose logs --tail 100 nginx` | Errores de certificado, bind de puertos o upstream; resolver la causa. |
| Certificado inexistente | `sudo test -s certbot/conf/live/api.supermercado.leacastro.dev/fullchain.pem && echo PRESENTE` | Sin PRESENTE: completar bootstrap; no borrar directorios live/archive. |
| Certificado inválido | `curl -Iv --connect-timeout 10 --max-time 20 https://api.supermercado.leacastro.dev/health` | Error TLS: revisar SAN, emisor, fecha y cadena con los comandos siguientes; no ocultarlo con -k. |
| Puerto 80 ocupado | `sudo ss -lntp 'sport = :80'; docker ps --filter publish=80 --format '{{.Names}} {{.Ports}}'` | Identificar proceso propietario; no detener otros servicios a ciegas. |
| Puerto 443 ocupado | `sudo ss -lntp 'sport = :443'; docker ps --filter publish=443 --format '{{.Names}} {{.Ports}}'` | Igual; el nginx de este proyecto es válido. |
| Firewall bloqueando | `sudo ufw status verbose; sudo nft list ruleset` | Si curl local con --resolve funciona y externo no, revisar firewall del host/proveedor y ruta de red. |
| DNS incorrecto | `getent ahostsv4 api.supermercado.leacastro.dev; dig +short A api.supermercado.leacastro.dev; dig +short AAAA api.supermercado.leacastro.dev` | A debe ser 149.34.226.101; AAAA sólo si esa IPv6 sirve este stack. |
| Upstream incorrecto / 502 | `docker compose exec -T nginx wget -qO- http://backend:8000/health; docker compose exec -T nginx nginx -T` | Debe responder ok y mostrar proxy_pass http://backend:8000. Tras recrear backend: nginx -t y nginx -s reload. |
| CORS incorrecto | Repetir OPTIONS del paso 16 y `docker compose config --format json \| python3 scripts/check-deploy-config.py` | Esperado 200 y un solo allow-origin. Corregir ALLOWED_ORIGINS y recrear sólo backend con --no-deps; recargar nginx. |

Import de auth sin imprimir secretos ni ejecutar `app.main`/DDL, incluso si el
backend no consigue permanecer arrancado (requiere que la imagen esté construida):

```bash
docker compose run --rm --no-deps --entrypoint python backend -c '
try:
    import app.auth
    print("OK: auth importada; falta verificar sesión real desde frontend")
except Exception as error:
    print("ERROR importando auth:", type(error).__name__)
    raise SystemExit(1)
'
```

TLS y aislamiento del firewall, después del bootstrap real:

```bash
sudo openssl x509 -in certbot/conf/live/api.supermercado.leacastro.dev/fullchain.pem -noout -subject -issuer -dates -ext subjectAltName
curl --connect-timeout 10 --max-time 20 --resolve api.supermercado.leacastro.dev:443:127.0.0.1 -fsS https://api.supermercado.leacastro.dev/health
openssl s_client -connect api.supermercado.leacastro.dev:443 -servername api.supermercado.leacastro.dev -verify_hostname api.supermercado.leacastro.dev -verify_return_error </dev/null
# Esperado Verify return code: 0 (ok).
# Desde OTRA máquina, omitir DNS para aislarlo (mantiene validación TLS/SNI):
curl --connect-timeout 10 --max-time 20 --resolve api.supermercado.leacastro.dev:443:149.34.226.101 -fsS https://api.supermercado.leacastro.dev/health
# Host HTTP desconocido: conexión cerrada sin respuesta (444, curl suele devolver 52).
curl --connect-timeout 10 --max-time 20 -i http://149.34.226.101/health -H 'Host: desconocido.invalid'
```

Rollback del proxy: `docker compose stop nginx certbot`; deshabilitar su cron.
La base y backend siguen intactos. No usar down -v, volume rm, reset de migraciones
ni borrar archivos de PostgreSQL o certificados válidos.

Referencias: [Compose start](https://docs.docker.com/reference/cli/docker/compose/start/),
[Compose up y --no-deps](https://docs.docker.com/reference/cli/docker/compose/up/),
[Certbot webroot](https://eff-certbot.readthedocs.io/en/stable/using.html).

## Comprobación de PostgreSQL y FastAPI

```bash
# Debe devolver {} o null, sin HostPort para 5432.
docker inspect "$(docker compose ps -q database)" --format '{{json .HostConfig.PortBindings}}'
# No debe mostrar listeners en 5432/5433 (investigar otros servicios si aparecen).
sudo ss -lntp '( sport = :5432 or sport = :5433 )'

# Desde backend, usando el mismo motor que FastAPI, sin imprimir credenciales.
docker compose exec -T backend python - <<'PY'
from sqlalchemy import text
from app.database import engine
assert engine.url.host == "database"
assert engine.url.port == 5432
with engine.connect() as connection:
    assert connection.execute(text("SELECT 1")).scalar_one() == 1
print("OK: backend conecta a database:5432")
PY
```

Desde otra máquina, ejecutar `nmap -Pn -p 5432,5433 IP_PUBLICA_DEL_VPS`:
ninguno debe figurar como open. Repetir con `nmap -6` si el VPS tiene IPv6 pública.
Un `5432/tcp` sin flecha de publicación en `docker compose ps` es metadato de la
imagen, no un puerto publicado. El healthcheck pg_isready comprueba disponibilidad,
no las credenciales del backend; SELECT 1 comprueba la conexión autenticada.
`/health` solo comprueba el proceso, no consulta la base de datos.

## Nginx y HTTPS

El frontend conserva `VITE_API_URL=https://api.supermercado.leacastro.dev`. Nginx publica
la raíz del subdominio: `/products`, `/labels/*` y los demás paths llegan intactos
a FastAPI, sin prefijo `/api`. Authorization, OPTIONS y CORS quedan a cargo de
FastAPI; nginx no agrega headers CORS ni cachea respuestas. El límite de carga
es 25 MiB (incluye multipart), con respuesta 413 para cargas mayores; los tiempos
de envío/lectura son 300 s entre operaciones, no un límite total del trabajo PDF.
Los buffers admiten headers grandes, aunque un header que exceda 64 KiB puede
seguir produciendo 502. No se comprimen PDFs.

### Requisitos y configuración

1. Crear el registro A de `api.supermercado.leacastro.dev` dirigido a la IPv4 pública del VPS.
   Si se publica AAAA, debe apuntar a una IPv6 operativa del mismo VPS; corregir
   o retirar registros obsoletos antes de emitir. El script avisa sobre diferencias
   entre DNS e IP pública (consulta api64.ipify.org); la emisión exige DNS correcto.
2. Abrir TCP 80/443 en el firewall del proveedor y en UFW:
   `sudo ufw allow 80/tcp` y `sudo ufw allow 443/tcp`. No publicar 8000 ni 5432.
   Verificar también las reglas de Docker, que pueden eludir reglas de UFW.
3. Comprobar `sudo ss -lntp '( sport = :80 or sport = :443 )'`: no debe haber
   otros procesos escuchando. En ejecuciones posteriores se permite el nginx
   del mismo proyecto. Se necesitan Bash, Docker Compose v2 con `--wait`, curl,
   openssl, getent, ss y flock en Ubuntu. El bootstrap instala openssl dentro
   del contenedor Certbot si falta: requiere acceso a los repositorios Alpine.
4. Completar manualmente el `.env` existente, sin reemplazar credenciales:

   ```dotenv
   API_SERVER_NAME=api.supermercado.leacastro.dev
   LETSENCRYPT_EMAIL=admin@TU-DOMINIO.com
   ALLOWED_ORIGINS=https://supermercado.leacastro.dev
   BOOTSTRAP_ORGANIZATION_ID=org_...   # ver «Organizaciones de Clerk»
   ```

   ALLOWED_ORIGINS debe incluir el dominio de Vercel sin barra final; separar
   varios orígenes por comas. También se valida el `azp` de Clerk. Las dos
   variables del bootstrap admiten valores literales con comillas, sin expansión
   de otras variables. El script lee solamente esas claves y no imprime secretos.

### Bootstrap y despliegue

Conservar siempre el directorio `/opt/apps/supermercado` y el nombre original
del proyecto. Si se usa `COMPOSE_PROJECT_NAME`, exportarlo antes; si antes se usó
`-p`, exportar ese mismo valor como `COMPOSE_PROJECT_NAME` para el script y cron.
Ejecutar el bootstrap como root porque Certbot escribe archivos propiedad de root:

```bash
cd /opt/apps/supermercado
sudo --preserve-env=COMPOSE_PROJECT_NAME bash scripts/init-letsencrypt.sh --staging
sudo --preserve-env=COMPOSE_PROJECT_NAME bash scripts/init-letsencrypt.sh
```

La primera ejecución crea un dummy de un día con OpenSSL dentro de Certbot y
arranca sólo nginx contra el backend existente saludable. Staging prueba el
desafío HTTP y guarda su certificado en `certbot/conf/staging`, sin instalarlo:
HTTPS todavía presenta el dummy, no confiable. La segunda ejecución emite el
certificado real, elimina el dummy y recarga nginx. No dejar el VPS en staging.
Ante un fallo de emisión se restaura el enlace al dummy para permitir reintentar.
El desafío HTTP permanece accesible en 80; el resto redirige a HTTPS con 301.

Un certificado real vigente hace que el script termine sin reemitir; `--force`
permite reemisión explícita (sujeta a límites de Let's Encrypt). Para repetir el
ensayo con un certificado real existente, usar `--staging --force`: queda aislado.
Después del bootstrap, continuar la secuencia de despliegue anterior, sin
recrear database ni cambiar el volumen.
Los certificados y desafíos son directorios bind ignorados por Git.

Uvicorn usa un único proceso con `--proxy-headers --forwarded-allow-ips '*'`.
Se confía en la red Compose y en los procesos locales del VPS: 8000 sólo se
publica en 127.0.0.1 y nginx es la entrada pública. No incorporar contenedores no
confiables a esa red ni ampliar la publicación de 8000. No se cambia la red de
database ni se introduce una subnet fija. Nginx fija Host, X-Real-IP y
X-Forwarded-Proto y agrega su salto a X-Forwarded-For.

## Organizaciones de Clerk (multi-organización)

### Modelo

Cada negocio es una **organización de Clerk**. Clerk es la única fuente de
usuarios, organizaciones, membresías y roles: no hay tablas locales de usuarios
ni de organizaciones. Las tablas `products`, `product_price_changes`,
`print_batches` y `missing_products` guardan `organization_id` (`org_...`,
`VARCHAR(64) NOT NULL`, indexado). `print_batch_items` la hereda de su lote
(FK `batch_id`). El código de barras es único por organización
(`uq_products_organization_barcode`) y el faltante pendiente por producto
también (`uq_missing_products_org_pending_product`). `product_price_changes.changed_by`
guarda el `user_...` que hizo el cambio; es NULL en el historial previo a la migración.

Cada request lleva el session token v2 de Clerk. `app.auth.get_auth_context`
arma un `AuthContext` (`user_id`, `org_id`, `org_role`, `permissions`) con los
claims `o.id`, `o.rol` y los permisos que el SDK decodifica desde `o.per`,
`o.fpm` y `fea`. Las respuestas son:

- **401**: sesión inválida.
- **403 `organization_required`**: no hay organización activa.
- **403 `unsupported_token`**: token v1.
- **403 `permission_denied`**: falta el permiso del endpoint.
- **404**: id de otra organización, igual que uno inexistente.

Los permisos `org:sys_*` no viajan en el token: el backend exige sólo
permisos personalizados.

### Roles y permisos

| Permiso | Habilita | admin | encargado (local) | member |
| --- | --- | :-: | :-: | :-: |
| `org:products:read` | Listar, buscar, detalle, historial, carteles pendientes | ✓ | ✓ | ✓ |
| `org:products:manage` | Alta, edición sin precio, borrado, importar Excel | ✓ | ✓ | – |
| `org:prices:edit` | Cambio de precio individual o masivo; subas por importación | ✓ | ✓ | – |
| `org:labels:print` | Generar, reimprimir y confirmar carteles; marcar impreso; ticket de oferta | ✓ | ✓ | ✓ |
| `org:missing:manage` | Ver, crear, editar, resolver y borrar faltantes | ✓ | ✓ | ✓ |
| `org:export:register` | Exportar PRESUR1.DAT para la caja | ✓ | ✓ | – |
| `org:sales:create` | Finalizar ventas | ✓ | ✓ | ✓ |
| `org:sales:read` | Historial de ventas del día | ✓ | ✓ | – |
| `org:closures:manage` | Consultar, guardar y confirmar cierres | ✓ | ✓ | – |
| Rol `org:admin` | Reabrir cierres | ✓ | – | – |
| `org:sys_memberships:manage` y demás `sys_*` | Invitar, cambiar roles y quitar miembros; perfil de la org | ✓ | – | – |
| `org:sys_memberships:read` | Ver la lista de miembros | ✓ | ✓ | ✓ |

**Encargado es un rol local**, no un rol de Clerk: el plan de Clerk de
producción no admite roles personalizados (`unsupported_subscription_plan_features:
org:roles`). En Clerk el encargado es un `org:member`, y la tabla `member_roles`
(`organization_id`, `user_id`, `role`) lo promueve. `apply_local_role` le suma
`products:manage`, `prices:edit`, `export:register`, `sales:create`, `sales:read`
y `closures:manage` (`ENCARGADO_EXTRA`). El
rol local sólo agrega permisos: nunca da administración de miembros.

Las capacidades nuevas de Caja no necesitan permisos creados en Clerk:
`MEMBER_EXTRA` concede `sales:create`; `ADMIN_EXTRA` concede todas las capacidades
de aplicación (`ALL`). Los permisos `sys_*` siguen siendo de Clerk y no se agregan
por esta regla. `AuthContext.effective_permissions` y la función pura
`effectivePermissions` del frontend usan la misma tabla `ROLE_EXTRAS`.
La interfaz no espera /me/permissions para reconocer admin/member, pero sí para
reconocer un encargado local. Cambiar de organización invalida la respuesta
anterior; si la consulta falla hay un aviso y un botón para reintentar.

El admin lo asigna en la sección **Equipo** de la app:

- `GET /members` lista los miembros vía la Backend API de Clerk y borra los
  roles locales de quien ya no es miembro.
- `PUT /members/{user_id}/role` asigna `org:member` u `org:encargado`. Sólo
  `org:admin` puede usarlo, y sólo sobre un `org:member` de Clerk.
- `GET /me/permissions` informa los permisos efectivos al frontend, que no
  puede leer el rol local desde el token.

El cambio rige en el backend en el request siguiente; la interfaz del empleado
lo refleja al recargar. Invitar, quitar miembros y nombrar admins sigue en
Clerk («Gestionar» del selector de organización). No hace falta webhook: sin
membresía en Clerk no hay token de esa organización, así que una fila local
vieja no da acceso.

Una importación que sube precios existentes exige `products:manage` **y**
`prices:edit`; sin el segundo no se aplica ninguna fila. El precio inicial de
un alta sólo exige `products:manage`. Las constantes viven en
`backend/app/permissions.py` y `src/utils/permissions.ts`.

### Configuración en Clerk

Configuración de la instancia, igual en desarrollo y producción:

- **Organizations** habilitado, con *Membership required*
  (`force_organization_selection: true`) y slugs habilitados
  (`slug_disabled: false`).
- **Role set** `role_set:default`: creator role `org:admin` y default role
  `org:member`. No hace falta ningún rol personalizado; desarrollo tiene un
  `org:encargado` de Clerk sin miembros, creado antes de pasar al rol local,
  que no se usa.
- **Session token v2**: es el formato por defecto en instancias nuevas.
  Comprobarlo con un token real (claim `v: 2`).

Comprobar la organización destino y sus membresías antes de modificarla.

Pasos para producción con el CLI de Clerk (`clerk link` ya apunta a la app
"Supermercado"). En Git Bash anteponer `MSYS_NO_PATHCONV=1` y redirigir
`< /dev/null`; ejecutar siempre primero con `--dry-run`:

```bash
# 0. Verificar la configuración actual.
clerk config pull --instance prod > /tmp/prod-config.json
# 1. Organizations + Membership required + slugs (revisar el diff del dry-run).
clerk enable orgs --instance prod --dry-run
echo '{"organization_settings":{"slug_disabled":false}}' > /tmp/patch.json
clerk config patch --instance prod --file /tmp/patch.json --dry-run
# 2. Permisos personalizados (repetir para los seis keys de la tabla).
clerk api /organization_permissions --instance prod -X POST \
  -d '{"name":"Ver productos","key":"org:products:read","description":"..."}'
# 3. Asignar permisos a los roles existentes (ids con: clerk api /organization_roles --instance prod).
clerk api /organization_roles/<role_id>/permissions/<perm_id> --instance prod -X POST -d '{}'
# 4. (Sin rol encargado en Clerk: es local, ver «Roles y permisos».)
# 5. Organización inicial con el usuario de producción como creador (queda org:admin).
clerk api '/users?email_address=leandrodaniel3786@gmail.com' --instance prod
clerk api /organizations --instance prod -X POST \
  -d '{"name":"Leandro Supermercado","slug":"leandro-supermercado","created_by":"user_..."}'
# 6. Verificar el rol y los permisos del admin.
clerk api /organizations/<org_id>/memberships --instance prod
```

Equivalente en el Dashboard, si no se usa el CLI:

1. **Organizations → Settings**: Enable, Membership required, Allow slugs.
2. **Roles & Permissions → Permissions**: crear los seis permisos de la tabla.
3. **Roles**: asignar a Admin y Member los permisos de la tabla.
4. **Role sets**: comprobar que el creator role sea Admin y el default role
   Member.
5. **Organizations → Create**: "Leandro Supermercado", slug
   `leandro-supermercado`, con el usuario como admin.

En desarrollo el límite de miembros por organización es 5, y en producción 20
(`max_allowed_memberships`);
ampliarlo con `clerk config patch` si hace falta. Con Billing deshabilitado los
permisos no dependen de Features.

## Preservación de información

### Objetivos a acordar

Definir RPO (cantidad máxima de información que puede perderse) y RTO (tiempo
máximo para volver a operar). Como punto de partida para discutir con el negocio:
RPO de 15 minutos y RTO de 2 horas; son objetivos propuestos, no garantías medidas.
Un dump nocturno por sí solo no satisface ese RPO.

### Procedimiento de respaldo propuesto

1. Backup lógico consistente de PostgreSQL con `pg_dump` en formato custom,
   incluyendo catálogo, historial, lotes y estado de secuencias. Guardar roles y
   configuración por separado, con secretos protegidos.
2. Copia cifrada fuera del equipo y del volumen Docker. Mantener una copia con
   retención/inmutabilidad independiente de las credenciales del servidor.
3. Si se acuerda RPO corto, backup base y archivado continuo WAL con monitoreo
   de fallos y retraso; verificar una recuperación a un instante anterior.
4. Retención inicial propuesta: diarios por 30 días, semanales por 12 semanas
   y mensuales por 12 meses, ajustada a espacio y necesidad del negocio.
5. Registrar fecha, tamaño, checksum, resultado y antigüedad de la última copia.
   Alertar por fallo, copia vacía y ausencia de ejecución; no sólo por salida cero.

Los dumps son snapshots consistentes y se restauran con las herramientas de
PostgreSQL; backups físicos más WAL habilitan PITR. Elegir según objetivos y
practicar ambos procedimientos que se decida mantener.
[Dumps](https://www.postgresql.org/docs/17/backup-dump.html),
[archivado continuo](https://www.postgresql.org/docs/17/continuous-archiving.html).

### Simulacro de restauración

Mensualmente y antes de cambios de esquema significativos:

1. Crear PostgreSQL aislado con versión compatible. Nunca restaurar el ensayo
   sobre la base del negocio ni usar comandos de limpieza contra ella.
2. Restaurar backup y, si corresponde, recuperar hasta el instante objetivo.
3. Comparar conteos y huellas de catálogo, historial y snapshots, además de
   constraints, índices y secuencias. Sumas de precios solas no detectan
   alteraciones compensatorias entre productos.
4. Iniciar la versión de aplicación compatible, consultar productos, generar
   y reimprimir un lote conocido y exportar PRESUR. Verificar centavos exactos.
5. Medir tiempo total y pérdida efectiva de datos; registrar evidencia, responsable
   y acciones correctivas. Un backup no está verificado hasta restaurarlo.

Para una eliminación accidental puntual, restaurar a una base auxiliar y recuperar
los registros elegidos con auditoría. Reemplazar toda la base por una copia vieja
puede perder modificaciones legítimas posteriores.

## Precauciones de recuperación

Para una adopción de datos pre-organizaciones, conservar la verificación
independiente de conteos/huérfanos además del runner. Con escritores detenidos,
capturar antes y comprobar después del upgrade (sin sobrescribir un snapshot):

```bash
docker compose run --rm --no-deps -T backend python -m scripts.verify_organizations_migration snapshot - > backups/org-counts-before.json < /dev/null
# Ejecutar el procedimiento de MIGRACIONES.md, con --organization-id verificado.
docker compose run --rm --no-deps -T backend python -m scripts.verify_organizations_migration check - < backups/org-counts-before.json
```

El antiguo CLI scripts.migrate_organizations está retirado; su función sigue
como adaptador para fixtures. No ejecutar SQL histórico suelto.

Los dumps postgres-2026092* y postgres-20261002* del VPS fueron identificados
como vacíos de datos útiles (906 bytes): no usarlos para recuperar. Verificar cada
copia por restauración, no por su mera existencia ni por un listado legible.
Un dump contiene todas las organizaciones; recuperar sólo una exige una base
intermedia y una operación revisada, nunca restaurar el dump completo en producción.
Conservar imagen anterior y configuración protegida. No retirar campos que una
versión desplegada siga usando; aplicar expandir/migrar/contraer cuando corresponda.

## Diagnóstico de Caja

```bash
cd /opt/apps/supermercado
# Diagnóstico de versión del checkout, código del contenedor y tablas existentes.
git log -1 --oneline
git status --short
docker compose ps
docker compose exec -T backend python -c 'from app import permissions as p; print({role: sorted(values) for role, values in p.ROLE_EXTRAS.items()})'
docker compose exec -T database sh -c 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT to_regclass('public.sales') AS sales,
       to_regclass('public.sale_items') AS sale_items,
       to_regclass('public.cash_closures') AS cash_closures;
SQL
```

Si falta ROLE_EXTRAS o el contenedor muestra una tabla antigua de permisos,
hay que actualizar el backend. Si alguna tabla SQL devuelve NULL, falta la
migración. No se puede concluir que ésa sea la causa en producción sin ejecutar
estas comprobaciones o inspeccionar la respuesta de una sesión autenticada.

Después de actualizar con el procedimiento de esquema vigente, comprobar extras:

```bash
docker compose exec -T backend python -c 'from app import permissions as p; assert p.SALES_CREATE in p.MEMBER_EXTRA; assert p.SALES_READ not in p.MEMBER_EXTRA; assert p.SALES_READ in p.ENCARGADO_EXTRA; print("OK: permisos de Caja")'
```

Publicar también el frontend actualizado en su hosting y recargar la página.
Con la sesión real del administrador, revisar GET /me/permissions en Network:
debe responder 200, el organization_id activo, rol org:admin y las capacidades
de aplicación. Una venta de prueba autorizada debe responder POST /sales 201.
No compartir ni registrar el token de sesión. Un botón habilitado no garantiza
que el backend remoto tenga el deploy o las tablas actualizados.

## Release coordinado de frontend y backend

1. Revisar el conjunto completo del release y su compatibilidad con el esquema;
   publicar juntos los cambios de contrato que dependan unos de otros.
2. Exigir jobs verdes y revisar los pendientes del plan. Construir con la clave
   pública y API del entorno destino; las claves ficticias del CI no son un release
   listo para usuarios.
3. Respaldar y probar restauración en una base separada. Detener escritores y
   seguir `python -m scripts.migrate_database upgrade`, luego `check`, con el
   procedimiento de MIGRACIONES.md. Nunca usar stamp a ciegas ni create_all.
4. Desplegar backend compatible y comprobar `/health/live` y `/health/ready`.
   Publicar el directorio dist completo mediante una sustitución atómica.
   Servir `service-worker.js` e `index.html` con Cache-Control: no-cache; assets
   con hash pueden llevar immutable. Excluir `/api` de rewrites SPA/caché.
5. Conservar los assets del release anterior durante la transición. Avisar que
   se terminen las operaciones antes de cerrar todas las pestañas para actualizar.
   Los clientes viejos pueden permanecer activos: coordinar una ventana para
   cambios incompatibles de API; el SW por sí solo no versiona contratos HTTP.
6. Verificar venta/reintento, conflictos, cierres, roles y dos organizaciones en
   staging con identidad real. Probar actualización desde la versión publicada.
7. Ante un fallo, conservar datos y diagnóstico. Revertir aplicación sólo si es
   compatible con el esquema vigente. Las migraciones no ofrecen un downgrade
   universal; una restauración debe seguir el plan operativo y contemplar las
   escrituras posteriores al backup.

## Disponibilidad

- `/health` se conserva como alias de `/health/live`: 200 si el proceso responde,
  sin depender de la base.
- `/health/ready`: abre una conexión independiente con connect_timeout de 2 s,
  statement_timeout/lock_timeout de 2 s; consulta PostgreSQL y la revisión Alembic.
  Devuelve 200 `{"status":"ready"}` o 503 `{"status":"unavailable"}`. Nunca
  expone excepciones, nombres internos, URLs o credenciales. Ambas respuestas
  llevan Cache-Control: no-store.
- El startup sigue validando el contrato completo del esquema. Readiness verifica
  conexión/revisión, no vuelve a inspeccionar todas las restricciones en cada
  llamada ni detecta todo drift posterior al startup.
- Compose usa readiness con 8 s de timeout HTTP y 10 s de timeout del healthcheck.
  Marcar unhealthy no implica reinicio automático de Docker. Configurar alertas
  externas y recuperación operativa según el entorno.
- No se consulta Clerk remoto por healthcheck: valida disponibilidad local de DB
  y revisión, no disponibilidad del proveedor de identidad ni del frontend/CDN.
