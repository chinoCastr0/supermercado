# Migraciones versionadas de PostgreSQL

Desde el 05/11/2026, **Alembic es el único mecanismo de evolución del esquema**.
El comando soportado es `python -m scripts.migrate_database`; llama a Alembic
usando una conexión/transacción compartida. El lifespan de FastAPI verifica la
revisión y el esquema, sin crear tablas, ejecutar ALTER ni asignar organizaciones.
Importar `app.main` tampoco migra la base.

Los comandos operativos de esta guía requieren una intervención autorizada. No reemplazar
`.env`, cambiar el proyecto Compose ni borrar/recrear su volumen.

## Qué reconoce la transición

| Estado comprobado | Acción de `upgrade` |
| --- | --- |
| `public` vacío, sin versión | Ejecuta toda la cadena; no requiere organización porque no hay filas que asignar |
| Esquema histórico sin versión, compatible con una etapa reconocida | Verifica primero, registra esa etapa y ejecuta pendientes en la misma transacción |
| Esquema actual creado por SQL histórico o `Base.metadata.create_all` | Verifica columnas, restricciones e índices antes de adoptar y registrar head |
| Base versionada en revisión anterior conocida | Verifica que su esquema corresponde a esa revisión y ejecuta pendientes |
| Base en head | Verifica esquema real; no basta el número de revisión |
| Estado parcial, desconocido, drift o revisión futura | Falla con detalle, sin reparar ni marcar la base automáticamente |

Etapas congeladas en `backend/alembic/versions` y `backend/schema_migrations/sql`:

1. `0001_legacy`: catálogo con dinero Numeric, versiones de carteles, snapshots,
   historial de precios, faltantes y unicidad de pendientes, todavía sin organización.
2. `0002_organizations`: dueño de filas, actor nullable e índices por organización.
3. `0003_roles`: roles locales.
4. `0004_cash`: ventas, detalle y cierres.
5. `0005_orders`: pedidos con sus restricciones actuales.
6. `0006_schema_contract`: retirada explícita del campo legado `products.active`
   y establecimiento del contrato actual. No elimina productos.
7. `0007_revisions`: columna `revision INTEGER NOT NULL DEFAULT 1` en `orders`
   y `cash_closures` para control de concurrencia. Las filas existentes quedan
   en 1; no cambia ningún otro valor.
8. `0008_order_idempotency`: tabla `order_creations` con clave primaria
   por organización/UUID, huella del contenido y referencia sin FK al pedido.
   No modifica pedidos históricos. La clave sobrevive a su eliminación.
9. `0009_order_history`: agrega `orders.cancelled_at`, `order_events` y
   `order_payments`. Inserta un estado inicial `legacy` por pedido existente, con
   actor desconocido y fecha de migración; no genera pagos ni inventa historia.
10. `0010_closure_history`: eventos de confirmación/reapertura de caja y
    estado inicial legado; no reconstruye confirmaciones anteriores.
11. `0011_tenant_relations`: unicidades y FKs compuestas por organización.
12. `0012_growth_indexes`: sólo índices para páginas, agregados y
    pendientes (ver índices abajo). No modifica filas; se adopta también un
    esquema ORM de 0011 sin versión.
13. `0013_sale_name` (head): agrega `sales.name VARCHAR(80) NULL`. Conserva
    ventas y totales existentes, con nombre NULL. Adopta también el ORM de 0012
    sin versión; no cambia identidad ni idempotencia.

Sólo 0001–0005 pueden existir sin versión (SQL histórico). Un esquema sin
versión creado con `Base.metadata.create_all` de los modelos actuales se adopta
como head únicamente si coincide exactamente con el contrato de head; uno creado
con modelos anteriores a 0007 se reconoce como 0005 y recibe las pendientes.
Se conserva también la adopción exacta del ORM de 0007 y 0008 sin versión.

El punto histórico más antiguo adoptable es el esquema completo equivalente a
las migraciones hasta el 12/09/2026 (las cinco tablas de la etapa 0001). Se acepta
`active` booleano legado, retirado en 0006. Una instalación más antigua, una
migración parcialmente aplicada, tablas fuera de esas combinaciones o columnas
personalizadas se rechazan: preparar una copia descartable y una migración de
transición revisada. No completar columnas a ciegas ni usar `stamp head`.

`manifest.json` es un contrato congelado obtenido de PostgreSQL 17, independiente
de los modelos vivos. Verifica conjuntos de tablas/columnas, tipos y precisión,
nulabilidad, defaults conocidos, secuencia serial propia, PK, FK (incluida acción
de borrado), CHECK y sus expresiones, índices, unicidades y predicados parciales.
Rechaza índices inválidos, objetos inesperados y mecanismos adicionales no
reconocidos (por ejemplo triggers propios, RLS o unicidades diferidas).
Los nombres de índices/restricciones no definen equivalencia; sus propiedades sí.
Si el SQL histórico requiere un nombre concreto y no lo encuentra, el upgrade
falla y revierte, en lugar de dar por resuelto el estado.

Se aceptan exclusivamente variantes conocidas de defaults SQL/ORM y de índices
redundantes de ID. Por ejemplo, ciertos timestamps tienen DEFAULT CURRENT_TIMESTAMP
en SQL histórico y default de Python en ORM. No se reescriben esos defaults ni
datos para uniformar instalaciones compatibles. Esta tolerancia está enumerada
por columna y tabla, no desactiva la verificación de esquema.

## Reglas conservadas y organización inicial

No cambian DTO, endpoints, dinero, precios, snapshots, permisos ni informes.
Los informes mantienen estado actual; los eventos de 0009/0010 agregan
trazabilidad prospectiva sin reconstruir operaciones anteriores.

Si una base **anterior a organizaciones contiene datos**, el comando exige
`--organization-id org_...`: todas sus filas pasan a ese dueño. Es la política
histórica documentada, no una inferencia por usuario o nombre del comercio.
No se toma automáticamente BOOTSTRAP_ORGANIZATION_ID del entorno; copiar su valor
al argumento sólo después de comprobarlo. Las filas posteriores a organizaciones
no se reasignan aunque se proporcione otra organización. `changed_by` histórico
queda NULL; no se inventa un actor ni se reconstruyen snapshots antiguos.

## Backup y preparación

1. Registrar revisión Git, imagen anterior, versión PostgreSQL y configuración
   del despliegue. Conservar credenciales fuera de logs y del repositorio.
2. Detener API, jobs y otros escritores durante backup final y migración.
3. Crear dump completo, verificar código de salida y tamaño, y copiarlo fuera
   del host/volumen. `pg_restore --list` sólo comprueba que el archivo es legible:
   **restaurarlo en una base descartable** es la prueba necesaria de recuperación.
4. Comparar en la copia conteos y datos representativos de productos, precios,
   snapshots, faltantes, roles, ventas/detalle, cierres y pedidos. Probar allí
   `check`, ensayo y upgrade con el mismo artefacto que se pretende ejecutar.

Ejemplo Bash para el servicio existente, sin modificar su volumen:

```bash
umask 077
mkdir -p backups
backup_file="backups/pre-alembic-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T database sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup_file"
# Verificar salida 0 del pg_dump antes de continuar.
test -s "$backup_file"
docker compose exec -T database pg_restore --list < "$backup_file" > /dev/null
sha256sum "$backup_file"
```

No se requiere ni se usa conexión a Clerk para migrar. El usuario migrador necesita
DDL sobre public y sus objetos; el usuario runtime sólo necesita acceso de negocio
y lectura de `alembic_version`/catálogos, no permisos para alterar tablas.

## Ejecución explícita y verificación

Desde `backend`, con Python del proyecto y credenciales **del destino elegido**:

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_database check
.\.venv\Scripts\python.exe -m scripts.migrate_database upgrade --dry-run
.\.venv\Scripts\python.exe -m scripts.migrate_database upgrade
.\.venv\Scripts\python.exe -m scripts.migrate_database check
```

Para datos pre-organizaciones, agregar `--organization-id org_ID_VERIFICADO` a
ambas llamadas `upgrade`. No usar ese marcador literal. `check` es sólo lectura:
devuelve salida 0 únicamente si la revisión registrada y el esquema son actuales;
salida 1 si está pendiente, vacío o no reconocido. El ensayo hace DDL y bloquea
como una migración real, verifica y termina en rollback; no es un chequeo liviano.

El runner toma un advisory lock para excluir otro migrador y bloquea las tablas
existentes durante la inspección final/upgrade. Usa lock_timeout de 5 segundos;
si hay escritores activos, corregir la operación y reintentar, no quitar el lock.
Adopción, registro Alembic, DDL y verificación final están en una única transacción
PostgreSQL. También verifica conteos antes del commit. Las migraciones no
recalculan importes ni modifican campos de negocio; las pruebas comparan valores
completos, no solamente conteos.

En imagen Docker se incluyen `alembic.ini`, `alembic/` y `schema_migrations/`.
La operación equivalente es `docker compose run --rm --no-deps -T backend python
-m scripts.migrate_database ...`, con el backend escritor detenido y la base ya
disponible. La imagen no migra automáticamente en entrypoint. Ejecutar `check`
antes de iniciar los workers; después comprobar arranque y flujos de lectura.
`/health` comprueba el proceso; `/health/ready` comprueba conexión y revisión.

`DATABASE_URL` sigue soportada; **POSTGRES_HOST tiene precedencia** y selecciona
POSTGRES_DB/USER/PASSWORD/PORT. No cambiar sólo DATABASE_URL si POSTGRES_HOST
todavía apunta a otra instancia. En ensayos deshabilitar dotenv explícitamente.

## Recuperación ante fallos

- Fallo de reconocimiento: no hay adopción. Leer las diferencias; no borrar
  columnas, datos o restricciones para forzar un match. Trabajar sobre una copia
  y agregar una transición específica si corresponde.
- Error SQL o verificación final: toda la transacción, incluido el stamp inicial,
  se revierte. Repetir `check` para comprobar el estado después de reconectar.
  Si se perdió la conexión durante commit, no asumir rollback: `check` determina
  si quedó en head o pendiente antes de reintentar.
- Si upgrade ya confirmó pero la aplicación nueva falla, detener escritores.
  Evaluar compatibilidad de la imagen anterior; no asumir que puede usar columnas
  retiradas o filas con nueva organización. No se ofrece downgrade destructivo.
- Para volver exactamente al estado anterior, restaurar el dump en **otra base**,
  verificarlo y cambiar la conexión durante una intervención autorizada.
  Conservar la base que falló para diagnóstico. No restaurar sobre la única copia
  disponible ni usar `pg_restore --clean` contra el negocio como ensayo.
- Si hubo escrituras después del upgrade, una restauración anterior las pierde:
  acordar recuperación/reconciliación antes de cambiar la conexión.

Ejemplo de restauración en un contenedor descartable ya creado (nombres elegidos
para el ensayo, no los del servicio real):

```bash
docker exec "$test_container" createdb -U audit restore_check
docker exec -i "$test_container" pg_restore -U audit -d restore_check --exit-on-error < "$backup_file"
docker exec "$test_container" psql -U audit -d restore_check -c 'SELECT count(*) FROM products;'
```

Verificar todas las tablas y valores, no sólo ese ejemplo. Mantener versión
compatible de pg_dump/pg_restore con el servidor. Un rollback de ensayo no
sustituye un respaldo ni una prueba de restauración.

## Mantenimiento del mecanismo

- Los SQL de `backend/migrations/` son antecedentes y fixtures; no aplicarlos
  manualmente. Los scripts antiguos de mutación están retirados como CLI; sus
  funciones de compatibilidad delegan en el runner único. Importarlos no migra.
- No ejecutar `alembic stamp` directamente: env.py lo rechaza. `alembic history`
  sigue disponible para consultar la cadena. El runner sólo hace stamp después
  de reconocer el esquema completo, nunca para ocultar un error.
- Agregar una revisión nueva, no editar las ya publicadas. Actualizar el contrato
  congelado y HEAD/STAGES junto con el modelo y tests; no importar modelos vivos
  desde revisiones antiguas. Verificar nueva instalación, upgrade anterior,
  adopción si corresponde, fallos transaccionales y compatibilidad de arranque.

## Índices (Alembic `0012_growth_indexes`)

| Índice | Consulta que lo justifica |
| --- | --- |
| `products (organization_id, last_updated, id)` | Página por actualización (recorrido hacia atrás) |
| `products (organization_id, name, id)` / `(…, price, id)` | Páginas por nombre y precio |
| `products (organization_id, last_updated, id) WHERE pendiente` | Conteo y página de pendientes |
| `orders (organization_id, expected_date) WHERE delivered IS FALSE AND cancelled_at IS NULL` | Pendientes vencidos (ventana, panel, alertas) |
| `orders (organization_id, cancelled_at, id) WHERE cancelled_at IS NOT NULL` | Anulados paginados |
| `sales (organization_id, date, created_at, id)` | Total/conteo del día y página ordenada |

La creación de índices ocurre dentro de la transacción del runner y bloquea
escrituras durante su construcción. No modifica filas. La revisión 0011 valida
FKs por organización: una relación inválida aborta la transacción sin reparar datos.

## Pruebas PostgreSQL descartables

Seguir [VALIDACION_DESPLIEGUE.md](VALIDACION_DESPLIEGUE.md): contenedor exclusivo,
loopback, base con sufijo _disposable, dotenv deshabilitado y opt-in explícito.
La suite prueba instalación vacía, etapas históricas, adopción ORM, idempotencia,
rollback, drift, exclusión entre migradores y startup sin DDL. El gate JUnit
rechaza omisiones; SQLite no sustituye estas pruebas.
