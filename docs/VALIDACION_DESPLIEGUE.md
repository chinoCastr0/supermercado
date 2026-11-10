# Validación automática y releases — cierre 10/11/2026

## Resultados verificados

- Backend integrado con PostgreSQL 17 descartable: **440 aprobadas, 14 subtests,
  ninguna omitida**, 398,45 s. JUnit verificado por `check-test-report.py`.
- Comprobación final de readiness (incluye conexión fallida real y recuperación),
  autenticación y arquitectura de aislamiento: **22 aprobadas**, sin omisiones.
- Frontend: **105 aprobadas**; ESLint, TypeScript/Vite y `check:release` correctos.
- Chromium: **6 aprobadas**, sin reintentos automáticos, en 2,7 minutos. Las pruebas
  bloquean fuentes HTTPS externas; no dependen de Google Fonts ni Clerk remoto.
- `git diff --check` correcto. No se desplegó ni se modificó producción.

Incidencias corregidas: el primer recorrido PostgreSQL detectó SQL de infraestructura
en un router; se movió a `app/readiness.py`, sin exceptuar ni debilitar la prueba de
aislamiento. La carrera de creación de cierres ahora acepta cualquiera de los dos
ganadores y exige exactamente un 200, un 409 y los importes íntegros del ganador.
La carga inicial de Vite en esta máquina requirió margen de arranque; el timeout
E2E es 120 s y las aserciones de comportamiento permanecen. Hubo intentos fallidos
por un Chromium ausente al retomar y por demoras de carga; se reinstaló el navegador
y se completó una corrida de los seis casos sin reintentos.

Persisten avisos de deprecación Starlette/httpx y tiempo de plugins Vite. Al instalar
Playwright, npm informó 14 vulnerabilidades (10 moderadas, 4 altas) en el árbol de
dependencias; esta tarea no hizo triage de esos avisos ni aplicó actualizaciones
masivas. Revisarlos antes de decidir el release. Estos resultados no certifican
GitHub Actions remoto, login Clerk real ni el hosting.

## CI y reproducción local

`.github/workflows/validate.yml` ejecuta tres jobs independientes en push/PR:
frontend (Node 24, `npm ci`, pruebas, lint, build y comprobación del release),
backend (Python 3.13, PostgreSQL 17 descartable, suite completa y JUnit sin
omisiones) y navegador (Chromium/Playwright, API real con identidad simulada).
No requiere secretos y no contiene comandos de despliegue. El resultado remoto
de GitHub Actions sólo existe después de publicar los cambios; una corrida local
no certifica ese runner ni configura las reglas de protección de ramas.

Desde raíz:

```powershell
npm ci
npm run test:frontend
npm run lint
npm run build
npm run check:release
npx playwright install chromium
npm run test:e2e
```

Instalar también `backend/requirements-dev.txt` en el venv. Playwright elige
`backend/.venv/Scripts/python.exe` en Windows, `.venv/bin/python` en Linux o
`python` del PATH si no existe ese venv. Puertos exclusivos: API 8019 y Vite 5199,
ambos en 127.0.0.1; un servidor previo produce error, nunca se reutiliza.

Para PostgreSQL, crear una instancia exclusiva (elegir otro nombre/puerto si
ya existen). No usar las bases del negocio ni `docker compose down -v`:

```powershell
docker run --rm -d --name supermercado-validation-test -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=validation_disposable -p 127.0.0.1:54939:5432 --tmpfs /var/lib/postgresql/data postgres:17
docker exec supermercado-validation-test pg_isready -U test -d validation_disposable
```

Esperar a que pg_isready indique disponibilidad. Desde `backend`, en una terminal
dedicada (las variables siguientes sustituyen cualquier configuración local):

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
$env:POSTGRES_HOST=''
$env:DATABASE_URL='sqlite:///:memory:'
$env:CLERK_SECRET_KEY='sk_test_fake_offline'
$env:TEST_POSTGRES_DISPOSABLE='1'
$env:TEST_POSTGRES_URL='postgresql+psycopg2://test:test@127.0.0.1:54939/validation_disposable'
.venv/Scripts/python.exe -m pytest tests ../scripts/tests -q --junitxml=../test-results/backend.xml
.venv/Scripts/python.exe ../scripts/check-test-report.py ../test-results/backend.xml
```

El fixture exige loopback, sufijo `_disposable` y opt-in. Crea una base nueva por
prueba y sólo elimina esa base. Al terminar, `docker stop supermercado-validation-test`
elimina el contenedor gracias a `--rm`. No eliminar otros contenedores. Los
reportes/traces están ignorados por Git y pueden contener datos de prueba.

## Qué prueban los navegadores

Los recorridos usan React, AuthGate, permisos, hooks, formularios, HTTP y routers
reales. Cubren respuesta perdida después del commit de una venta, recarga y
reintento con la misma clave, formulario de producto desactualizado, confirmación
atómica de cierre, empleado sin acceso a cierres/historial y cambio de organización
con borradores separados. La base SQLite se crea en un directorio temporal nuevo
por ejecución. Las carreras PostgreSQL y migraciones se prueban en el job backend.

La identidad simulada sólo existe en `e2e/`: configuración Vite independiente
que rechaza `build`, módulo Clerk sustituto y entrypoint Python de prueba. El
entrypoint fuerza base descartable y clave ficticia, desactiva dotenv y escucha
sólo en loopback. El Dockerfile de producción copia una lista explícita desde
`backend/` y no incluye `e2e/`. `app.main` no tiene flags de bypass. Una prueba
comprueba que el autenticador normal rechaza el token simulado; `check:release`
rechaza sus marcadores en los bundles productivos.

No se certifican login, JWKS, expiración, cookies ni configuración de Clerk real.
Para ese ensayo adicional usar exclusivamente una instancia de desarrollo y los
[helpers oficiales de Clerk](https://clerk.com/docs/guides/development/testing/playwright/overview).
Los Testing Tokens evitan detección de bots; no sustituyen una sesión autenticada.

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

## Actualización PWA

`npm run build` ejecuta `scripts/build-service-worker.mjs` después de Vite.
Calcula un hash de HTML, assets y plantilla del worker. Precarga todos los recursos
del build, incluidos chunks diferidos, antes de considerar instalada la versión.
Un fallo elimina sólo la caché incompleta; el worker anterior sigue activo.

Cada worker sirve HTML y recursos de su propia caché. No guarda peticiones API,
respuestas privadas ni contenido de otros orígenes. No ejecuta skipWaiting,
clients.claim ni recargas automáticas. La versión nueva espera que se cierren
los clientes de la anterior; al activar elimina sólo cachés del supermercado.

Los borradores de formularios abiertos no se interrumpen por una actualización.
Los borradores persistidos mantienen sus claves por usuario/organización.
Cerrar una pestaña termina su sessionStorage; no cerrar una venta incierta para
actualizar. Los formularios que sólo viven en memoria se pierden al cerrar la
pestaña deliberadamente. La estrategia no convierte esos formularios en borradores
durables ni permite operar sin conexión a Clerk/API.

`e2e/pwa.spec.mjs` usa dos releases sintéticos con la misma plantilla/generador
productivos para probar espera, instalación fallida, offline, chunk diferido,
sesión intacta durante la espera y limpieza acotada. No equivale a comprobar el
CDN o el hosting real. La transición desde el worker legado debe ensayarse en
staging: se conserva su caché hasta la activación del nuevo worker, pero la
primera migración no puede corregir retroactivamente la política del worker viejo.

## Procedimiento para un despliegue posterior

No ejecutado por esta tarea. Ver también MIGRACIONES.md y DEPLOY_BACKEND.md.

1. Revisar/guardar el conjunto completo de cambios: hay contratos de tareas previas
   y migraciones hasta 0012; no publicar solamente los archivos de esta entrega.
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

Pendientes externos: ejecución de Actions en GitHub, ensayo real de Clerk/CDN,
restauración con RPO/RTO acordados y alertas operativas. No se certificó producción.
