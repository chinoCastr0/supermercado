# Validación y pruebas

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

## Scripts de diagnóstico

Ejecutar desde `backend` con `PYTHONPATH=.`:

| Script | Propósito | ¿Escribe datos? |
| --- | --- | --- |
| `scripts/audit_price_database.py` | Inspecciona tipo de columna, tablas, vistas, triggers y rules. | No. |
| `scripts/migrate_database.py` | Verifica/adopta/migra mediante Alembic; ver MIGRACIONES.md. | `check`: no; `upgrade`: esquema y backfill explícito de organización. |
| `scripts/trace_price_transaction.py` | Traza un decimal por API y DB. | Inserta temporalmente y revierte. |
| `scripts/verify_business_price_flow.py` | Verifica 5300 → 7000 y rechazo de 6000, campos intactos y reimpresión. | Inserta temporalmente y revierte. |
| `scripts/generate_sample_labels.py` | Genera un PDF de muestra. | Sólo archivo de salida. |
| `scripts/render_pdf_pages.py` | Renderiza un PDF a PNG para inspección visual. | Sólo archivos de salida. |
| `scripts/generate_price_trace_pdf.py` | Genera casos visuales de precisión monetaria. | Sólo archivo de salida. |

Estos diagnósticos no reemplazan pytest. Los que escriben temporalmente se
ejecutan sólo en bases descartables; el rollback de filas puede consumir secuencias.
Los generadores sobrescriben el destino solicitado. Sus PDFs no se versionan.

## Benchmark reproducible

Ejecutar desde backend: python -m scripts.benchmark_growth 1000 20000 100000,
sólo contra PostgreSQL descartable con las mismas salvaguardas de pytest.
Medir peticiones, bytes, sentencias, memoria y duración de transacciones/bloqueos;
comparar el mismo seed y escenarios. Los tiempos absolutos dependen de la carga.
La pantalla de pedidos conserva el mes visible completo para el calendario;
la importación mantiene costo ORM por fila y el render PDF ocurre fuera del bloqueo.
Las mediciones históricas están en Git, no son resultados del checkout actual.

## Comprobaciones externas pendientes

- GitHub Actions remoto y checkout limpio; una corrida local no certifica el runner.
- Clerk real: login, JWKS, expiración, membresías y cambio de organización.
- Hosting/CDN y transición desde el worker legado; no cerrar una venta incierta
  para actualizar. Las políticas del worker viejo no se corrigen retroactivamente.
- Restauración con RPO/RTO acordados y alertas operativas.
- Auditoría de dependencias; no trasladar recuentos de vulnerabilidades históricos
  como evidencia actual.
- Cámara, lector físico, impresión, exportación y recorridos completos de pedidos.
- UI en claro/oscuro: 320, 375, 470/471, 760/761, 768, 900/901, 1000/1001,
  1050, 1200/1201 y 1440 px, incluyendo nombres largos de organización.
  Revisar Productos, Faltantes, Equipo, Caja, formularios, ofertas y PDF; Tab,
  Shift+Tab, Escape, foco restaurado, teclado móvil, scroll, movimiento reducido
  y menús reales de Clerk. Los harnesses sin DOM no certifican estas interacciones.
