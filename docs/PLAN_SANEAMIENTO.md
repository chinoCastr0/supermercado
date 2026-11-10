# Plan de saneamiento — línea base del 05/11/2026

## Estado consolidado al 10/11/2026

Esta tabla reemplaza los estados de la **línea base histórica** que sigue abajo.
Se contrastaron los criterios con el código actual y las entregas acumuladas.
El detalle de ejecución de esta última tarea se registra al final; no se atribuyen
resultados de una entrega anterior a código posterior. La auditoría del 30/10
está en la conversación que originó este trabajo, no en AUDITORIA.md (07/09).

| Hallazgo | Estado actual y alcance | Evidencia / pendiente |
| --- | --- | --- |
| 1. Formularios desactualizados | Implementado: revisión en pedidos/cierres y conflictos sin sobrescritura | test_concurrency_postgres, test_orders, test_sales_closures; navegador conserva borrador de producto |
| 2. Confirmación separada | Implementado: importes y revisión en una operación | test_concurrency_postgres, test_closure_history; recorrido de cierre en navegador |
| 3. Idempotencia de pedidos | Implementado: clave por organización, huella y recuperación de intento | test_orders, test_order_history_postgres y tests/order-creation; flujo de pedidos completo en navegador sigue pendiente |
| 4. Historial | Implementado prospectivamente: eventos/pagos/anulaciones y fotos de cierres | test_order_history, test_closure_history y variantes PostgreSQL; no reconstruye historia anterior ni cambia informes a contabilidad retrospectiva |
| 5. Migraciones | Implementado: Alembic hasta 0012 y startup verificador | test_versioned_migrations, test_growth_migration; adopción de la base productiva no ejecutada |
| 6. Marcado manual | Implementado: versiones observadas y lote atómico | test_manual_label_status y test_manual_label_concurrency |
| 7. GET de pedidos | Implementado: proyección sin escritura | test_order_read_calendar y test_order_read_postgres |
| 8. Crecimiento | Parcial según el criterio amplio original | Inventario/pedidos/ventas paginados y agregados SQL; faltantes sigue descargando todas las páginas. Mediciones anteriores en RENDIMIENTO; no se repitieron benchmarks en esta entrega |
| 9. Transacciones | Implementados snapshots antes de render y orden compartido de bloqueos | test_growth_postgres; persisten costo ORM de importación y falta de timeout operacional global |
| 10. Aislamiento | Implementado: TenantStore, dependencias y FKs compuestas | test_tenant_store/endpoints/relations_postgres; RLS no es parte de la solución elegida |
| 11. Acoplamiento | Parcial según el criterio amplio original | HTTP/dinero/totales y coordinación extraídos. label_state aún importa VISIBLE_LABEL_FIELDS del renderer y sales_totals conserva HTTPException; no se presentan como dominio independiente de HTTP |
| 12. Validación/operación | Implementación local de CI, probes y PWA; cierre externo pendiente | VALIDACION_DESPLIEGUE.md. Actions remoto, Clerk real, hosting, restauración/RPO/RTO y alertas no certificados |

El criterio documental incluye `scripts/audit_edge_cases.py`: sigue usando un
contrato viejo de ParsedImport. Es un diagnóstico histórico, no parte del gate
de release; queda pendiente actualizarlo o retirarlo. No confundirlo con la suite
actual de regresión. Las siguientes secciones preservan evidencia fechada.

**Actualización del 06/11/2026 (lecturas de pedidos):** hallazgo 7 corregido
mediante proyección de calendario y persistencia durante las escrituras. Ver
«Consultas de pedidos sin transiciones persistentes» al final. Se conserva la
línea base como antecedente histórico, no como descripción del código actual.

**Actualización del 06/11/2026 (marcado manual):** hallazgo 6 corregido con
versiones observadas y selección atómica. Ver la evidencia de esta entrega al
final. Las afirmaciones de la línea base que siguen son antecedentes históricos.

**Actualización del 06/11/2026 (idempotencia):** hallazgo 3 implementado y probado
contra el código actual. Ver la entrega al final y [PEDIDOS.md](PEDIDOS.md).
Las afirmaciones de la línea base se conservan como antecedentes fechados.

**Actualización posterior del 05/11/2026:** se implementó el mecanismo Alembic y
se cerró el hallazgo 5 dentro del alcance reconocido. Ver
[MIGRACIONES.md](MIGRACIONES.md) para procedimiento y pruebas actuales. Los
resultados y limitaciones de la línea base que siguen se conservan como antecedente;
en esta entrega posterior sí se encontró Docker y se ejecutó PostgreSQL descartable.

**Actualización posterior del 05/11/2026 (concurrencia):** los hallazgos 1 y 2
quedaron resueltos dentro del alcance indicado abajo. Ver la sección
«Concurrencia de pedidos y cierres» al final. Los demás conservan su estado.

## Alcance y procedencia

Revisión del árbol de trabajo actual, no solamente de HEAD (`a636d40`). Esta
tarea documenta y ejecuta verificaciones; no corrige comportamiento, cambia
contratos HTTP, migra bases existentes ni despliega. Las propuestas y criterios
de aceptación siguientes son trabajo futuro, no garantías ya verificadas.

Se leyó Git antes de escribir. Había nueve archivos versionados modificados y
diecisiete archivos sin seguimiento, principalmente la implementación de pedidos.
Se conservaron todos. El único archivo fuente agregado por esta tarea es este
documento; el build regeneró artefactos locales ignorados en `dist`.

No se encontró `AGENTS.md` en el inventario accesible del repositorio. La lectura
del directorio padre fue denegada. Se revisaron las instrucciones e invariantes
del README, `docs/PEDIDOS.md`, `docs/caja.md`, `docs/MANTENIMIENTO.md` y las
verificaciones de `docs/MAPA_CODIGO.md`.

El antecedente disponible, `docs/AUDITORIA.md`, se titula **7 de septiembre de
2026**. No se encontró allí la auditoría fechada 30/10/2026 mencionada en la tarea.
Su identidad/contenido exacto queda **no confirmado**. Los doce hallazgos de la
solicitud se verificaron independientemente contra fuentes actuales. No se
trasladan los resultados ni los conteos antiguos a esta línea base.

Estados: **vigente** significa que existe evidencia actual del problema;
**resuelto** exige que el alcance del hallazgo esté cubierto; **no confirmado**
identifica evidencia insuficiente. Una brecha estática confirmada no demuestra
que ya haya ocurrido una pérdida, fuga, bloqueo o incidente en producción.

## Reglas de negocio que condicionan el saneamiento

- Dinero exacto: Decimal/Numeric y strings HTTP; centavos BigInt en cliente.
  Importar sólo aumenta precios existentes y no modifica sus demás campos;
  cambios manuales de productos requieren revisión. Conservar atomicidad de
  lotes, historial de precios y snapshots de carteles (README).
- Pedidos: fecha civil argentina, domingo cerrado, imputación del domingo al
  lunes, llegada original inmutable y contador por transición hábil. Alertas
  de sábado sobreviven a la recepción, pero se eliminan con el pedido.
  Los informes actuales muestran compra comprometida y estado actual de pago;
  editar/eliminar cambia totales históricos. Ganancia e ingreso quedan en null
  hasta conciliar fuentes (`docs/PEDIDOS.md`).
- Cierres: uno por organización/fecha; borrador editable, confirmación congela
  importes y total de ventas de ese momento; reapertura sólo por administrador,
  próxima confirmación toma otra foto. Ventas posteriores no cambian la foto
  confirmada (`docs/caja.md`).
- Organización obtenida del contexto autenticado, nunca del body. Conservar
  permisos actuales, 404 para IDs ajenos y unicidades por organización.

La documentación de pedidos describe expresamente las mutaciones al consultar
y la falta de historial contable: cambiarlas exige actualizar el contrato, no
presentarlas como un mero refactor. **Decisión del usuario (05/11/2026): conservar
los informes actuales y agregar trazabilidad.** Editar o eliminar pedidos seguirá
modificando sus totales históricos; no se incorporarán informes del estado a una
fecha pasada. La trazabilidad será prospectiva, sin inventar eventos anteriores
ni cambiar la imputación. Retención de eventos, tratamiento de la trazabilidad
ante borrados y objetivos de recuperación requieren definición antes de
implementarse. Pagos parciales y cambios a la política de borrado/anulación no
quedan autorizados por esta decisión.

## Hallazgos contrastados y aceptación futura

### 1. Formularios desactualizados en pedidos y cierres — vigente

**Evidencia:** `backend/app/schemas/order.py::OrderWrite` y
`schemas/cash_closure.py::ClosureWrite` no reciben revisión; tampoco la guardan
`models/order.py` ni `models/cash_closure.py`. `api/orders.py::update_order`
reemplaza datos editables después de bloquear la fila; `save_closure` sobrescribe
el borrador. `src/components/OrderForm.tsx` copia el estado al abrir;
`src/hooks/useCashClosure.ts` envía importes sin versión. Sus contadores locales
`revision` sólo disparan recargas y no son control de concurrencia del servidor.
El bloqueo serializa escrituras, pero no detecta un formulario abierto antes
de otra modificación. Los productos sí tienen `expected_revision`; no extender
este hallazgo a todas las entidades.

**Aceptación:** dos clientes leen la misma revisión; tras guardar uno, el otro
recibe 409 sin cambios parciales. Cubrir edición, entrega, borrado y transiciones
de cierre, incluida creación simultánea. Mostrar conflicto conservando el
borrador local y ofrecer recarga explícita. Probar HTTP y dos conexiones PostgreSQL.

### 2. Confirmación de cierre separada del guardado — vigente

**Evidencia:** `src/hooks/useCashClosure.ts::run` hace primero `save` y luego
`confirm`; `src/api/cashClosures.ts` usa PUT y POST independientes.
`backend/app/api/cash_closures.py` confirma cada transacción por separado y
`confirm_closure` no recibe importes ni revisión. Otra escritura entre ambas
peticiones puede cambiar el borrador que se termina confirmando. La separación
actual está documentada en `docs/caja.md`; el escenario concurrente no se reprodujo.

**Aceptación:** confirmar exactamente los importes/revisión revisados por el
operador, en una única operación transaccional o mediante precondición inequívoca.
Un fallo no deja una confirmación parcial; un reintento no toma otra foto.
Probar intercalado con guardado/reapertura y ventas posteriores en PostgreSQL.

### 3. Creación de pedidos sin idempotencia — vigente

**Evidencia:** `api/orders.py::create_order` siempre inserta; `OrderWrite`,
`models/order.py` y `migrations/20261022_add_orders.sql` carecen de clave de
solicitud y unicidad equivalente. `src/api/orders.ts::create` no envía una clave.
El ref `lock` de `useOrders` evita dobles acciones locales durante una llamada,
pero no duplicados tras respuesta perdida o recarga. Ventas sí tiene
`UNIQUE(organization_id, client_id)` y pruebas de reintento; pedidos no lo hereda.

**Aceptación:** misma organización, clave y payload producen un único pedido y
la misma identidad, incluso en concurrencia y tras perder la respuesta; misma
clave con otro contenido se rechaza. Otra organización no comparte esa clave.
Cliente conserva clave y contenido durante reintentos inciertos.

### 4. Falta de historial de pedidos, pagos y cierres — vigente

**Evidencia:** pedidos guarda estado de pago actual, no eventos/fecha de pago;
`delete_order` borra físicamente. `CashClosure` guarda una sola foto;
`reopen_closure` elimina `confirmed_at` y la reconfirmación sustituye el total.
No hay modelos/migraciones de eventos para esas operaciones. `missed_closures`
es una lista de sábados, no una bitácora completa. Sí existen historial de precios
y detalle histórico de ventas: la falta no es global.

**Aceptación:** cada mutación autorizada deja, en la misma transacción, evento
con organización, entidad, actor, fecha del servidor, operación y valores
necesarios para explicar el cambio. Reapertura no destruye confirmaciones previas;
reintentos no duplican eventos. Probar rollback, aislamiento y consulta paginada.
Definir previamente retención y conservación de eventos ante borrados; no
reconstruir pagos históricos sin evidencia. Por decisión del usuario, conservar
los informes de estado actual: probar que editar/eliminar sigue recalculando
sus totales y que agregar trazabilidad no cambia esa semántica.

### 5. Migraciones manuales mezcladas con cambios al iniciar — resuelto

**Evidencia de la línea base anterior:** `main.py` llamaba `initialize_database()` al importar.
`database.py` ejecuta `Base.metadata.create_all` y varios ALTER TABLE, mientras
coexisten SQL en `backend/migrations` y scripts de aplicación manual. La guardia
`pending_organization_migration` impide arrancar cierto esquema legado, pero no
elimina el DDL restante. Alembic está en requirements; no se encontró configuración
ni historial de revisiones Alembic en el repositorio en esa revisión inicial.

**Implementado:** cadena Alembic `0001_legacy` → `0006_schema_contract`, runner
único `scripts.migrate_database`, reconocimiento de esquema previo al stamp y
verificación final dentro de la misma transacción. El lifespan sólo verifica;
los CLI anteriores de mutación están retirados. Contrato congelado para variantes
SQL/ORM conocidas; esquemas desconocidos fallan sin adopción. Validado en PostgreSQL
17 descartable: creación vacía, cinco etapas históricas, adopción ORM, conservación
de datos, rollback, drift, lock entre migradores y startup con rol sin DDL.

**Aceptación:** una sola cadena versionada lleva una base vacía y una base legado
sintética al mismo esquema; reejecutarla no pierde datos. Importar/iniciar la API
no cambia esquema y detecta versión incompatible. Probar migraciones en PostgreSQL
descartable, incluidos conteos, restricciones e índices; runtime sin permisos DDL.

### 6. Marcado manual de impresión sin comprobar versión — vigente

**Evidencia:** `api/labels.py::set_print_status` recibe IDs/booleano, lee sin
bloqueo y asigna la `label_version` vigente; no recibe la versión que vio el
operador. `src/api/products.ts` llama `/labels/status` con ese contrato.
La confirmación por lote sí compara contra la versión capturada, pero también
lee sin bloqueo (su concurrencia se incluye en el punto 9).

**Aceptación:** marcado manual exige versión esperada por producto y la verifica
atómicamente. Un cartel viejo nunca confirma contenido nuevo. Probar conflicto
con edición/importación entre lectura y escritura, IDs ajenos, reintento y
semántica de lote parcial/atómico explícita en contrato.

### 7. Consultas de pedidos que modifican y bloquean todo el historial — vigente

**Evidencia:** `api/orders.py::records` selecciona todos los pedidos de la
organización ordenados por ID con FOR UPDATE, ejecuta `reschedule` para cada uno
y hace flush. GET `/orders` y `/orders/reports` llaman esa función y hacen commit;
el informe filtra el período después. No bloquea todas las organizaciones, sino
todo el historial de la organización solicitante. `services/orders.py::reschedule`
itera días vencidos. `docs/PEDIDOS.md` documenta esta conducta.

**Aceptación:** GET sin DML ni FOR UPDATE, y respuesta compatible con fechas,
contadores y alertas acordados. Separar avance persistido de lectura/proyección;
actualizar sólo pendientes afectados con operación idempotente. Pruebas de
sábado/domingo, recepción, llamadas repetidas y concurrencia; verificar SQL
emitido y ausencia de cambios persistidos por GET.

### 8. Descargas completas y agregaciones en memoria — vigente

**Evidencia:** `src/api/products.ts::list` y `src/api/missingProducts.ts::list`
recorren páginas de 500 hasta agotar resultados. El backend de productos sí
limita cada petición: falta paginación de extremo a extremo. Pedidos devuelve
todo; su informe filtra y suma listas Python (`services/orders.py::totals`).
`api/sales.py::sales_total` carga ventas del día y suma en Python; cierres lo
invoca dentro de operaciones de escritura.

**Aceptación:** listados con páginas y orden estable en servidor; el cliente
solicita sólo la página necesaria. Agregados SQL exactos, filtrados por organización
y período, sin hidratar historial completo. Comparar resultados con fixtures
monetarias/calendario actuales y medir consultas, bytes y memoria con 1.000,
20.000 y 100.000 registros sintéticos. Fijar presupuesto de latencia antes de
afirmar una mejora; esta tarea no hizo benchmarks.

### 9. Trabajo pesado dentro de transacciones y bloqueos inconsistentes — vigente

**Evidencia:** `api/labels.py::generate_labels` bloquea productos y renderiza PDF
antes del commit; `_products_in_requested_order` no ordena el SELECT por ID.
`api/products.py::import_products` bloquea por bloques de barcodes sin orden
global explícito y conserva bloqueos hasta terminar el archivo; las operaciones
masivas sí usan `order_by(Product.id)`. `confirm_batch` lee sin bloqueo.
Pedidos agrega informes antes de liberar todos sus bloqueos. El parseo del
archivo importado ocurre antes de adquirir bloqueos de productos: no atribuirle
incorrectamente ese costo bajo bloqueo.

**Aceptación:** orden común de adquisición en operaciones que comparten filas,
escrituras condicionales/bloqueos que protejan confirmación, y render desde
snapshot durable fuera del tramo bloqueado, con tratamiento explícito de errores.
Conservar atomicidad de importación. Probar intercalados en dos conexiones
PostgreSQL y medir duración de transacción; no declarar deadlocks observados
ni su eliminación con pruebas SQLite.

### 10. Aislamiento entre organizaciones dependiente de filtros manuales — vigente

**Evidencia:** `tenancy.py::get_owned` y filtros `organization_id == ctx.org_id`
son explícitos por consulta. `database.py::get_db` entrega Session sin alcance
automático; no se hallaron políticas RLS en migraciones. Hay autenticación,
permisos y tests de aislamiento (`test_organization_isolation.py`,
`test_orders.py`, `test_sales_closures.py`): no equivale a ausencia de aislamiento
ni demuestra una fuga actual. Roles/políticas de la base desplegada: no confirmados.

**Aceptación:** centralizar el acceso con alcance obligatorio y pruebas que
fallen ante una consulta de negocio sin organización. Si se elige RLS, probar
también contexto por transacción y reutilización del pool con rol runtime.
Matriz A/B para lecturas, mutaciones, informes, lotes y referencias cruzadas;
no aceptar organización del body. La elección entre mecanismos es diseño futuro.

### 11. Acoplamiento entre controladores, servicios y cliente HTTP — vigente

**Evidencia:** `api/cash_closures.py` importa `bounded` y `sales_total` del router
`api/sales.py`; `services/label_state.py` importa campos del renderizador
`label_pdf`. Los routers coordinan ORM, reglas y commits. Adaptadores de pedidos,
cierres y ventas importan transporte desde `src/api/products.ts`.
`services/orders.py` ya extrae calendario y agregación: conservar esa separación.

**Aceptación:** transporte común independiente de catálogo; casos de uso no
importan routers ni dependen de HTTP y reglas de cartel no dependen del renderer.
Extraer por flujo, conservando códigos HTTP, DTO, permisos y límites transaccionales;
pruebas de contratos antes/después y chequeo de dirección de dependencias.
No crear capas vacías ni reescribir la aplicación completa.

### 12. PostgreSQL, CI, disponibilidad, PWA y documentación — vigente, con límites

- **PostgreSQL — vigente:** hay cinco pruebas optativas de migración en
  `test_organizations_migration.py`; su fixture ejecuta DROP SCHEMA public CASCADE.
  Los tests de pedidos/cierres usan SQLite; no hay cobertura equivalente de
  concurrencia PostgreSQL. **Aceptación:** ejecutar migraciones y carreras en
  instancia descartable con dos conexiones y registrar resultados sin omisiones.
- **CI — vigente en el repositorio:** no se encontraron workflows versionados.
  `httpx` sí está declarado hoy; `pytest` no aparece en requirements. CI externo
  y reglas del hosting no se inspeccionaron. **Aceptación:** checkout limpio
  instala dependencias de test declaradas y ejecuta frontend, backend, PostgreSQL,
  lint y build automáticamente; no depender del venv de esta máquina.
- **Disponibilidad — vigente para readiness:** `/health` devuelve un literal
  sin consultar DB y Compose lo usa como salud del backend. Caídas reales,
  monitoreo, copias y tiempos de recuperación externos quedan **no confirmados**.
  **Aceptación:** distinguir proceso vivo de disponibilidad de DB/esquema,
  comprobar fallo y recuperación controlados y ensayar restauración con RPO/RTO
  acordados. No se ejecutaron operaciones contra servicios desplegados.
- **PWA — vigente por código:** `public/service-worker.js` usa caché fija
  `inventario-app-v1`, actualiza HTML sin precargar atómicamente sus chunks y
  activa con skipWaiting/clients.claim. Un fallo real de actualización queda
  **no confirmado**. **Aceptación:** probar dos builds, actualización interrumpida,
  offline y chunks diferidos; no mezclar assets ni cachear respuestas de negocio.
- **Documentación — vigente:** README todavía afirma ausencia de autenticación,
  a pesar de `app/auth.py` y routers protegidos; describe Compose local antiguo.
  Auditoría/mapa conservan resultados previos. El diagnóstico documentado
  `audit_edge_cases.py` falla hoy por contrato desactualizado de `ParsedImport`.
  **Aceptación:** comandos reproducibles, reglas y contratos coherentes con
  código; resultados antiguos fechados y separados de pruebas actuales.

En la línea base ninguno de los doce hallazgos estaba completamente resuelto.
La entrega posterior de Alembic resuelve el 5; los demás conservan su estado.
Las protecciones parciales existentes se explicitan para no eliminarlas.

## Verificaciones ejecutadas

Entorno observado: Windows/PowerShell, Node v24.18.0; venv Python del proyecto
configurado para 3.13.14. No se instaló ni actualizó ninguna dependencia.

| Verificación | Resultado de esta tarea |
| --- | --- |
| `npm.cmd run test:frontend` | 84 aprobadas, 0 fallidas, 0 omitidas |
| `npm.cmd run lint` | Salida 0, sin errores |
| `npm.cmd run build` | Salida 0; TypeScript y Vite 8.1.5 completados; aviso de tiempo en plugins Babel/CSS |
| pytest de `backend/tests` y `scripts/tests` | 205 aprobadas, 5 omitidas, 14 subtests aprobados; 1 warning de deprecación Starlette/httpx |
| `backend/scripts/audit_edge_cases.py` | Falló: `TypeError: 'ParsedImport' object is not subscriptable`, línea 38; no completó sus diagnósticos |
| `git diff --check` | Salida 0; avisos de conversión LF/CRLF en cambios previos |
| PostgreSQL | No ejecutado; Docker no encontrado en PATH ni en ubicación habitual de Docker Desktop |

Incidencias de entorno: `npm` eligió `npm.ps1` y falló por política de ejecución;
se usó `npm.cmd` sin cambiar la política. El intérprete Python fuera del workspace
necesitó ejecución con permiso ampliado. Primera colección pytest sin clave Clerk:
14 errores de colección; se repitió con clave ficticia, manteniendo `.env`
deshabilitado, y pasó. No se usaron credenciales reales para estas pruebas.

Comando reproducible en **terminal dedicada**, desde `backend`:

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
$env:POSTGRES_HOST = ''
$env:TEST_POSTGRES_URL = ''
$env:DATABASE_URL = 'sqlite:///:memory:'
$env:CLERK_SECRET_KEY = 'sk_test_fake_offline'
$env:PYTHONDONTWRITEBYTECODE = '1'
.\.venv\Scripts\python.exe -m pytest tests ../scripts/tests -q -rs -p no:cacheprovider
```

Vaciar POSTGRES_HOST importa: `get_database_url` prioriza ese valor sobre
DATABASE_URL. Deshabilitar dotenv evita que lo reponga desde archivos locales.
Las fixtures SQLite crean bases en memoria independientes; TEST_POSTGRES_URL
vacía omite los cinco tests destructivos. Cerrar esta terminal al terminar.
Para repetir el diagnóstico desde raíz, usar las mismas variables, agregar
`$env:PYTHONPATH = 'backend'` y ejecutar
`backend/.venv/Scripts/python.exe -B backend/scripts/audit_edge_cases.py`.

Estos resultados no prueban carreras PostgreSQL, sesión real de Clerk, instalación
desde cero, flujos visuales de navegador, hardware, PWA offline, rendimiento,
backup/restauración ni disponibilidad de producción.

## PostgreSQL descartable: procedimiento identificado, no ejecutado

Requiere Docker con contenedores Linux disponible. No usar el Compose del proyecto:
comparte configuración de servicios y volumen persistente `postgres_data`.
No ejecutar `docker compose down -v`. La suite de migración borra **todo** public
en TEST_POSTGRES_URL; nunca reutilizar una URL existente o heredada del entorno.

En una terminal dedicada desde `backend`, preparar primero las variables SQLite
anteriores. Crear una instancia nueva con nombre único, puerto loopback asignado
por Docker, credenciales ficticias y almacenamiento temporal sin volumen del negocio:

```powershell
$testPgName = 'supermercado-audit-' + [guid]::NewGuid().ToString('N')
docker run --detach --rm --name $testPgName --label purpose=supermercado-audit-disposable --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=audit -e POSTGRES_PASSWORD=audit_only -e POSTGRES_DB=supermercado_audit_disposable -p 127.0.0.1::5432 postgres:17
if ($LASTEXITCODE -ne 0) { throw 'No se creó la instancia descartable' }
docker inspect --format '{{.Config.Labels}} {{.HostConfig.Tmpfs}} {{.Mounts}}' $testPgName
docker port $testPgName 5432/tcp
docker exec $testPgName pg_isready -U audit -d supermercado_audit_disposable
```

Repetir pg_isready hasta salida 0 con límite de espera. Verificar etiqueta,
tmpfs y ausencia de montajes de datos existentes antes de continuar. Tomar el
puerto **de esta instancia** y comprobar identidad de la base:

```powershell
$testPgBinding = docker port $testPgName 5432/tcp
if ($LASTEXITCODE -ne 0 -or $testPgBinding -notmatch '^127\.0\.0\.1:(\d+)$') { throw 'Binding inesperado' }
$testPgPort = $Matches[1]
docker exec $testPgName psql -U audit -d supermercado_audit_disposable -c 'SELECT current_database(), current_user;'
if ($LASTEXITCODE -ne 0) { throw 'Base descartable no disponible' }
$env:TEST_POSTGRES_URL = "postgresql+psycopg2://audit:audit_only@127.0.0.1:${testPgPort}/supermercado_audit_disposable"
.\.venv\Scripts\python.exe -m pytest tests/test_organizations_migration.py -q -rs -p no:cacheprovider
$testPgExit = $LASTEXITCODE
$env:TEST_POSTGRES_URL = ''
# Detener exclusivamente el nombre único creado arriba; --rm elimina el contenedor.
docker stop $testPgName
Write-Output "Salida pytest PostgreSQL: $testPgExit"
```

Si un paso falla, no correr pytest; detener sólo la instancia creada y vaciar
TEST_POSTGRES_URL incluso ante interrupción. Mantener DATABASE_URL en SQLite
durante esta suite: sus pruebas PostgreSQL usan TEST_POSTGRES_URL expresamente.
Configurar DATABASE_URL a PostgreSQL no convierte las fixtures SQLite de pedidos
y cierres en pruebas PostgreSQL. La siguiente tarea debe agregar esas fixtures
y escenarios; las cinco pruebas existentes sólo cubren migración de organizaciones,
no toda la cadena ni la concurrencia de negocio.

## Continuidad y orden propuesto

1. Habilitar la base descartable y dependencia de tests reproducible; agregar
   pruebas PostgreSQL de intercalados antes de corregir concurrencia.
2. Resolver 1–3 y 6 con contratos explícitos, coordinando 2 con la revisión de
   cierre. Mantener el comportamiento de ventas y productos ya protegido.
3. Aplicar el alcance acordado de historial (4): trazabilidad con informes
   actuales, definiendo retención y conservación de eventos ante borrados.
   Separar migraciones del arranque (5) antes de agregar esquema de revisiones,
   idempotencia y eventos.
4. Separar efectos de lecturas (7), acotar datos (8) y duración/orden de bloqueos
   (9), conservando calendario e informes documentados.
5. Fortalecer aislamiento y límites internos (10–11) por flujo, y cerrar CI,
   readiness, PWA y documentación (12) con pruebas específicas.

Los pasos describen dependencias, no autorización para implementarlos en esta
tarea. No se alteró ningún contrato público. Para continuar, conservar los nueve
archivos modificados y diecisiete nuevos del usuario; no hacer reset/clean.
El diagnóstico antiguo roto y la falta de PostgreSQL ejecutable son pendientes
concretos. Una suite verde de SQLite no cierra los hallazgos de concurrencia.

## Concurrencia de pedidos y cierres — entrega del 05/11/2026

Verificación previa contra el código: ambos hallazgos seguían vigentes tal como
se describen (sin revisión en modelos/DTO; `useCashClosure` hacía PUT y luego
POST confirm sin importes ni revisión).

**Hallazgo 1 — resuelto.** Alembic `0007_revisions` agrega `revision` a
`orders` y `cash_closures`. PUT, PATCH delivery y DELETE de pedidos, y PUT,
confirm y reopen de cierres exigen `expected_revision`; se compara con la fila
ya bloqueada y una revisión vieja responde 409 `revision_conflict` con el estado
vigente, sin cambios parciales. Creación simultánea del mismo cierre: 409
recuperable equivalente. El frontend conserva el borrador, muestra diferencias
y exige elegir entre cargar lo actual o mantener el borrador sobre la revisión
actual. La reprogramación automática de pedidos no incrementa la revisión
(decisión documentada en PEDIDOS.md).

**Hallazgo 2 — resuelto.** POST confirm recibe los importes revisados y la
revisión, y guarda + confirma en una única transacción. El frontend hace una
sola petición. Reintento con la misma revisión e importes devuelve la misma
foto. No cambió la regla de ventas posteriores: la foto se toma al confirmar y
las ventas siguientes no la alteran (probado en PostgreSQL).

Pruebas: contrato HTTP en SQLite (`test_orders.py`, `test_sales_closures.py`),
carreras con dos sesiones PostgreSQL (`test_concurrency_postgres.py`: dos
ediciones de pedido, entrega vs. edición en ambos órdenes, borrado viejo, dos
ediciones y dos creaciones de cierre, modificación entre guardado y confirmación
secuencial y concurrente, confirmación vs. reapertura en ambos órdenes y
reaperturas simultáneas) y frontend (`tests/conflicts.test.mjs`). Con las
comparaciones de revisión desactivadas fallan 9 de las 12 carreras; las otras
3 quedan protegidas también por unicidad o por el estado confirmado.

Fuera de alcance y vigentes: idempotencia de creación de pedidos (3), historial
(4), GET de pedidos con DML/FOR UPDATE (7), y el resto. Clientes con el
frontend anterior (por ejemplo, una PWA en caché) recibirán 422 en estas
escrituras hasta actualizarse: desplegar backend y frontend juntos.

## Idempotencia de pedidos — entrega del 06/11/2026

Se volvió a comprobar el hallazgo 3: el POST insertaba siempre y no había clave
en el cliente ni en el esquema. Se tomó ventas como referencia para unicidad y
recuperación ante IntegrityError, agregando comparación de contenido inicial y
conservación de clave después del borrado (decisión confirmada por el usuario).
No se encontró una auditoría identificada como 30/10 en los documentos revisados;
no se atribuyen a ese antecedente pruebas realizadas ahora.

**Resuelto:** reintentos y respuestas perdidas recuperan el mismo pedido;
contenido diferente produce 409; la unicidad es por organización. Borrador y
UUID sobreviven a recargas dentro de la pestaña. Tras confirmar la creación,
el próximo pedido recibe otra clave. El borrado no libera la clave anterior.

Archivos de esta tarea (los cambios previos del usuario permanecen):

| Área | Archivos |
| --- | --- |
| Backend | `backend/app/api/orders.py`, `backend/app/models/order.py`, `backend/app/schemas/order.py` |
| Esquema | `backend/alembic/versions/0008_order_idempotency.py`, `backend/schema_migrations/sql/0008_order_idempotency.sql`, `backend/schema_migrations/schema.py`, `backend/schema_migrations/manifest.json` |
| Frontend | `src/App.tsx`, `src/api/orders.ts`, `src/hooks/useOrders.ts`, `src/components/OrderForm.tsx`, `src/components/OrdersView.tsx`, `src/utils/orderCreation.ts` |
| Pruebas backend | `backend/tests/test_orders.py`, `backend/tests/test_concurrency_postgres.py`, `backend/tests/test_versioned_migrations.py`, `backend/tests/test_product_schema_migration.py` |
| Pruebas frontend | `tests/conflicts.test.mjs`, `tests/order-creation.test.mjs`, `tests/order-form-idempotency.test.mjs` |
| Documentación | `docs/PEDIDOS.md`, `docs/MIGRACIONES.md`, este archivo |

Contrato nuevo: POST exige `client_id` UUID y `order_date` explícito; 201 en alta
y recuperación; 409 `idempotency_conflict` o `order_deleted`. Los otros contratos
de pedidos y ventas no cambian. Se documentan equivalencia, persistencia y
compatibilidad en PEDIDOS.md. Alembic head pasa a `0008_order_idempotency`.

Evidencia ejecutada:

- Suite completa `pytest tests ../scripts/tests -q -p no:cacheprovider`:
  **262 aprobadas, 0 omitidas, 14 subtests aprobados**. Después se agregó la
  compatibilidad explícita con el ORM 0007 sin versión y se repitió
  `tests/test_versioned_migrations.py`: **30 aprobadas**.
- PostgreSQL 17 exclusivo, base de mantenimiento `orders_disposable`, loopback,
  credenciales ficticias y tmpfs sin montajes del negocio. Cada fixture creó y
  eliminó su propia base. DATABASE_URL permaneció en SQLite en memoria, dotenv
  deshabilitado y POSTGRES_HOST vacío; TEST_POSTGRES_DISPOSABLE=1 explícito.
- Carreras HTTP: solicitudes iguales y diferentes esperando el bloqueo de la
  tabla de claves, verificadas mediante pg_stat_activity antes de liberarlo;
  un solo pedido/clave tras el commit. Otra organización usa la misma clave
  simultáneamente y obtiene su propio pedido. Reintentos posteriores y UUID
  nuevo también comprobados.
- HTTP SQLite: reintento tras ignorar respuesta, contenido equivalente,
  conflicto, edición/reprogramación posterior, borrado, UUID/fecha obligatorios
  y aislamiento. Migraciones: instalación nueva, 0007→0008 preservando filas,
  adopción ORM anterior/actual y controles existentes.
- `npm.cmd run test:frontend`: **93 aprobadas**. Incluye formulario ejecutado
  con hooks/JSX simulados: pérdida de respuesta, reconstrucción desde storage,
  bloqueo de campos, doble submit y nueva creación. Pruebas de almacenamiento
  no disponible/corrupto, rechazo inicial y rechazo después de incertidumbre.
- `npm.cmd run lint`, `npm.cmd run build` y `git diff --check`: salida 0.
  Warning Python existente de deprecación Starlette/httpx; avisos LF/CRLF en Git.

No se probó interacción visual en navegador real, sesión real de Clerk, cierre
y restauración de pestañas ni producción. sessionStorage no garantiza recuperar
datos después de cerrar la pestaña o borrarlos. La prueba de formulario no es E2E.
No hubo despliegue ni migración del negocio. Se detuvo el contenedor descartable
al finalizar. No se alteraron ventas ni los restantes hallazgos de la auditoría.

Siguiente tarea: aplicar la migración y actualizar clientes sólo bajo una tarea
de despliegue autorizada; los clientes anteriores reciben 422 al crear. Conservar
las claves de `order_creations` incluso después del borrado y mantener estable
la normalización del contenido al evolucionar el DTO. Si se requiere persistir
entre pestañas o sesiones, definir ese alcance aparte de la convención actual.

## Marcado manual de carteles — entrega del 06/11/2026

Se contrastó el hallazgo 6 con el código actual: PUT /labels/status todavía
recibía sólo IDs, no bloqueaba filas y marcaba la versión vigente. No se tomó
la auditoría mencionada del 30/10 como prueba del estado actual; la discrepancia
de fechas del antecedente disponible sigue registrada en «Alcance y procedencia».
Se revisaron README, las reglas de label_state y los contratos de marcado masivo
y confirmación por lote. Se preservaron los cambios preexistentes del usuario.

**Resuelto dentro de este alcance:** el frontend envía la label_version observada
en acciones individuales y múltiples. El servidor valida bajo SELECT FOR UPDATE,
en orden de ID, y modifica el estado dentro de la misma transacción. populate_existing
asegura refrescar también una instancia ya presente en la Session. Si una versión
no coincide, responde 409 label_version_conflict sin modificar ningún cartel.
Un ausente o un ID ajeno responde 404 label_products_missing, también sin cambios.
No se filtran datos ajenos. La selección es todos-o-ninguno, siguiendo la regla
existente del cambio masivo de precios; no hubo una decisión de negocio pendiente.
La interfaz conserva la selección y muestra la instrucción de recargar/revisar;
no obtiene versiones nuevas para reintentar silenciosamente.

Contrato detallado en README, sección «Marcado manual y selecciones». Body nuevo:
products: [{id, expected_label_version}], printed. Los DTO rechazan versiones
faltantes/no positivas, duplicados y el contrato anterior. Éxito mantiene 200 y
updated_count. La confirmación por lote no cambia: snapshots y resultado parcial
con marked_count, stale_product_ids y missing_product_ids.

Archivos de esta tarea:

- Backend: backend/app/api/labels.py y backend/app/schemas/product.py.
- Frontend: src/App.tsx, src/api/products.ts y src/hooks/useProducts.ts.
- Pruebas nuevas: backend/tests/test_manual_label_status.py,
  backend/tests/test_manual_label_concurrency.py y tests/manual-label-status.test.mjs.
- Pruebas adaptadas al nuevo contrato: backend/tests/test_bulk_products.py,
  backend/tests/test_price_integrity.py y backend/tests/test_organization_isolation.py.
- Documentación: README.md y este archivo. No cambió el esquema ni se agregó migración.

Verificaciones ejecutadas:

- Suite completa Python: **277 aprobadas, 1 fallida, 14 subtests aprobados**, sin
  omisiones. El fallo fue test_concurrency_postgres.py::test_two_sessions_create_same_closure:
  esperaba (200, 409) y obtuvo (409, 200), por orden inverso de ganadores. Ese
  caso y su código son ajenos al marcado manual y no se modificaron.
- Tras ampliar pruebas individuales/múltiples y distinguir revision de label_version,
  la selección de pruebas de carteles, aislamiento, precios y el caso anterior dio
  **53 aprobadas y 1 fallida**. El mismo test de cierres volvió a fallar por el mismo
  orden. No se declara verde la suite completa; revisar esa expectativa en otra tarea.
- Los casos del alcance aprobaron: precio cambiado entre carga y confirmación,
  marcar/desmarcar, selección atómica, timestamp intacto al rechazar, reintentos,
  eliminados/ajenos indistinguibles, validación del body y confirmación parcial de
  lote con un vigente, un modificado y un eliminado, repetida dos veces.
- Cuatro carreras PostgreSQL reales: precio→marcado, marcado→precio,
  borrado→marcado y marcado→borrado. Dos sesiones HTTP se encolan detrás de un
  bloqueo externo y pg_stat_activity confirma la espera antes de liberarlo.
  Ningún precio nuevo queda marcado por una solicitud de la versión anterior.
- Base explícitamente descartable: contenedor PostgreSQL 17 exclusivo,
  labels_disposable en loopback, credenciales ficticias, tmpfs y sin montajes
  del negocio. Cada fixture creó y eliminó una base nueva. DATABASE_URL quedó
  en SQLite en memoria, dotenv deshabilitado, POSTGRES_HOST vacío y
  TEST_POSTGRES_DISPOSABLE=1. El contenedor se retiró al terminar.
- Frontend: **95 aprobadas**, incluyendo payload con versiones observadas y
  conflicto sin reintento ni sustitución por versiones frescas. Hook probado con
  React simulado; no equivale a interacción visual E2E. Lint y build: salida 0.
- Warning existente de Starlette/httpx y aviso de tiempo de plugins Vite.
  Un intento de selección pytest con un nombre inexistente no ejecutó pruebas;
  se corrigió la selección antes de los resultados finales indicados arriba.

No hubo despliegue ni modificaciones a producción. No se probaron navegador/Clerk
reales. La concurrencia de confirmación por lote (lectura sin bloqueo, hallazgo 9)
no fue modificada ni se declara resuelta: aquí se preservó y probó su contrato
secuencial. Para una tarea posterior: actualizar frontend/backend juntos, porque
clientes antiguos reciben 422 al marcar manualmente, y revisar la expectativa de
orden de ganadores de la prueba de cierres. No hay migración nueva que aplicar.

## Consultas de pedidos sin transiciones persistentes — 06/11/2026

Se revisaron Git e instrucciones/reglas del proyecto antes de editar. No se
halló AGENTS.md en el inventario del repositorio. La auditoría mencionada del
30/10 no sustituye la verificación: records seguía usando FOR UPDATE y flush,
y ambos GET hacían commit. Se confirmó así el hallazgo 7 contra el código actual.
Los cambios existentes del usuario y las entregas anteriores se conservaron.

Solución: calendar_state calcula fechas, contador y cierres sin modificar su
entrada. Las lecturas proyectan mappings SQL en objetos independientes, sin
instrumentación ORM, con una sola fecha de referencia por consulta. No ejecutan
DML, flush, commit ni FOR UPDATE. Se conserva el formato HTTP, las reglas de
período, los importes y el aislamiento por organización. Conflictos de revisión
y reintentos idempotentes también presentan el calendario calculado sin guardarlo.

La persistencia sigue en las escrituras autorizadas: se aplica el mismo cálculo
bajo el bloqueo del pedido antes de cambiar sus fechas o entrega. Así se guardan
los cierres vencidos que deben sobrevivir al cambio. Mientras el pedido siga
pendiente, esos cierres son reproducibles desde el último punto guardado, aunque
no se consulte durante semanas. No hacen falta scheduler, nuevos endpoints,
tablas ni migraciones. Detalle y ejemplo en PEDIDOS.md.

Archivos modificados en esta tarea:

- backend/app/api/orders.py: consultas sin bloqueos/escrituras; respuestas proyectadas.
- backend/app/services/orders.py: cálculo puro separado de su materialización.
- backend/tests/test_orders.py: el fixture legado ya no supone que GET guardó avances.
- backend/tests/test_order_read_calendar.py: SQL sólo SELECT, sin commits ni ORM
  sucio; snapshots sin cambios, tiempo, cierres históricos, períodos y organización.
- backend/tests/test_order_read_postgres.py: READ ONLY real, lector mientras otra
  sesión bloquea la fila y seis intercalados de consultas con recepción/edición.
- docs/PEDIDOS.md y docs/PLAN_SANEAMIENTO.md: semántica, decisión y evidencia.

Las pruebas focalizadas aprobaron 40 casos. PostgreSQL 17 se ejecutó en contenedor
exclusivo order_reads_disposable, loopback, credenciales ficticias, tmpfs y sin
montajes del negocio; cada fixture creó una base nueva y la eliminó al finalizar.
DATABASE_URL se mantuvo en SQLite en memoria, dotenv deshabilitado, POSTGRES_HOST
vacío y TEST_POSTGRES_DISPOSABLE=1 explícito. Se comprobaron lecturas con SET
TRANSACTION READ ONLY y timeout, y escrituras que terminan mientras la transacción
de lectura sigue abierta. La respuesta en curso conserva su snapshot y la
siguiente consulta refleja la escritura. No se ensayó el bloqueo DDL.

Límites y continuidad: el calendario guardado ahora es un punto de partida y
puede ir detrás del mostrado por la API. Los consumidores SQL deben usar el
cálculo de calendario cuando necesiten el estado actual. Los informes todavía
leen el historial de la organización y agregan en memoria; optimizarlo no fue
parte del alcance. Las alertas se eliminan junto con el pedido, como antes, y
no se añadió historial contable. No se probaron navegador/Clerk reales ni se
realizó despliegue, migración o modificación de producción. No hay cambios de
frontend ni de DTO que requieran migrar clientes por esta tarea.

Resultados finales de esta entrega:

- `pytest tests/test_orders.py tests/test_order_read_calendar.py tests/test_order_read_postgres.py -q -p no:cacheprovider`: **40 aprobadas**, sin omisiones.
- `pytest tests ../scripts/tests -q -p no:cacheprovider`: **292 aprobadas, 1 fallida,
  14 subtests aprobados**, sin omisiones. Persiste el fallo previamente documentado
  de `test_two_sessions_create_same_closure`: esperaba (200, 409), obtuvo (409, 200).
  No se modificaron cierres ni su prueba; no se declara verde la suite completa.
- `npm.cmd run test:frontend`: **95 aprobadas**, sin omisiones.
- `git diff --check`: salida 0. No se repitieron lint/build porque no cambió
  frontend ni su configuración; no se atribuyen a esta entrega resultados anteriores.
- Warning existente Starlette/httpx. No se probaron ni modificaron servicios
  desplegados. Se detuvo y eliminó el contenedor descartable al finalizar.

La siguiente tarea debe revisar la expectativa de orden de ganadores en la prueba
de cierres. Esa incidencia no impidió validar las consultas puras, el calendario,
las alertas y la concurrencia de lectura/escritura del alcance actual.

## Cierre de trazabilidad de pedidos (07/11/2026)

Se verificó el código vigente: el pago era un estado editable y DELETE borraba la
fila. Ahora hay eventos durables, pago completo explícito y anulación conservando
historial. Las decisiones de pago y bloqueo de anulaciones pagadas fueron
confirmadas por el usuario; ver PEDIDOS.md para reglas y contratos completos.
Se conservaron las modificaciones preexistentes del workspace.

Archivos del alcance: modelos/esquemas/API de pedidos, servicio order_history y
proyección de calendario; revisión Alembic y SQL 0009, schema.py/manifest.json;
adaptador, hook, tipos y componentes de pedidos (incluye OrderHistory); pruebas de
pedidos, historial PostgreSQL, fixtures de migración y adaptadores frontend; esta
guía, PEDIDOS.md y MIGRACIONES.md. No hubo despliegue ni cambios en producción.

Evidencia ejecutada:

- Suite focalizada backend: 61 aprobadas antes de los últimos ajustes.
- Suite completa backend: 284 aprobadas, 21 fallidas, 14 subtests aprobados. Las
  fallas detectaron restricciones de pagos ausentes del manifiesto; se regeneró
  el manifiesto contra PostgreSQL, pero NO se repitió la suite tras esa corrección.
  Tampoco se ejecutaron las últimas ampliaciones de pruebas de reintento/no-op
  y aislamiento de un pago efectivamente registrado. No se declara backend verde.
- Se incluyeron pruebas de reconstrucción, rollback de evento/pago, permisos,
  aislamiento, legado y carreras pago/pago, pago/anulación y anulación/anulación.
- Frontend final: 96 aprobadas, sin omisiones. ESLint y TypeScript/Vite terminaron
  correctamente; Vite sólo informó tiempo elevado en plugins. No se probó UI en
  navegador ni autenticación Clerk real.

Las pruebas de base usaron PostgreSQL 17 exclusivo, tmpfs y puerto loopback 54931,
base de mantenimiento explícita `order_history_disposable`; cada fixture creó y
eliminó su base temporal. No se usaron datos o credenciales productivos.

Pendientes para retomar: repetir `pytest tests ../scripts/tests -q -p no:cacheprovider`
desde backend con TEST_POSTGRES_DISPOSABLE=1 y TEST_POSTGRES_URL apuntando únicamente
a una base descartable; revisar cualquier fallo nuevo. El incidente previo de
orden de ganadores de cierres sigue documentado en la entrega anterior.

La revisión automática de permisos falló por cuota agotada al intentar la última
suite backend; no ejecutó la acción y no determinó que fuera insegura. No se evadió
ese control. Queda pendiente detener/eliminar el contenedor exclusivo
`supermercado-order-history-test` (tmpfs, sin volúmenes persistentes); no se confirmó
su limpieza al cerrar esta tarea. Una vez disponibles los permisos, usar únicamente
`docker stop supermercado-order-history-test` y, si permanece, `docker rm
supermercado-order-history-test`. No usar limpieza global de Docker.

## Historial de confirmaciones y reaperturas de caja (07/11/2026)

Verificado contra el código actual, no asumido desde la auditoría: confirmar
sobrescribía los totales actuales y reabrir borraba confirmed_at. Se añadió una
tabla de eventos con snapshots independientes, actor y fecha del servidor, escrita
en la misma transacción. La fila actual y sus contratos permanecen. El historial
usa el permiso de gestionar cierres y está disponible en la pantalla. Un baseline
legado conserva únicamente lo observable, sin inventar actores ni confirmaciones.

Archivos de esta entrega: backend/app/models/cash_closure.py,
backend/app/api/cash_closures.py, revisión/SQL 0010_closure_history,
schema_migrations/schema.py y manifest.json; tests/test_closure_history.py y
 test_closure_history_postgres.py, adaptación de fixtures legadas en
 test_product_schema_migration.py y test_versioned_migrations.py;
src/api/cashClosures.ts, CashClosureView.tsx, nuevo CashClosureHistory.tsx,
tests/conflicts.test.mjs y documentación caja/MIGRACIONES/PLAN_SANEAMIENTO.
Se conservaron los cambios existentes; no se modificó producción ni se desplegó.

Resultados ejecutados:

- `pytest tests/test_closure_history.py tests/test_sales_closures.py -q -p no:cacheprovider`:
  28 aprobadas. Cubre ciclo completo, fotografías intactas, ventas posteriores,
  actor, paginación, permisos, aislamiento, reintentos y rollback de evento fallido.
- `pytest tests ../scripts/tests -q -p no:cacheprovider` sin TEST_POSTGRES_URL:
  244 aprobadas, 69 omitidas, 14 subtests aprobados. Se usó SQLite descartable en
  memoria. Warning preexistente de Starlette/httpx. La prueba PostgreSQL adicional
  de primera confirmación simultánea se agregó después y no fue ejecutada.
- `npm.cmd run test:frontend`: 96 aprobadas, sin omisiones, incluyendo el contrato
  de consulta paginada del historial. `npm.cmd run lint` y `npm.cmd run build`:
  correctos; Vite advierte tiempo alto en plugins, sin error.

Bloqueo y continuidad: Docker Desktop no responde y el usuario confirmó que no
puede abrirlo. No se reparó/reconfiguró Docker ni se accedió a bases existentes.
Quedan pendientes la migración 0010 y la concurrencia real en PostgreSQL, incluidos
los tests de cierres existentes y la verificación del manifiesto contra el servidor.
No se declara validada esa parte. El contenedor pendiente de la entrega previa
sigue sin poder inspeccionarse; no se afirma haberlo limpiado. La próxima tarea debe
usar una base descartable explícita, ejecutar la suite PostgreSQL y resolver fallos
antes de considerar un despliegue autorizado. Tampoco hubo validación visual ni
sesión Clerk real. No se incorporó infraestructura de ejecución nueva.

## Crecimiento: paginación, agregados, carteles y bloqueos (07/11/2026)

Se revisaron Git e instrucciones antes de editar (no hay AGENTS.md ni CLAUDE.md;
se usaron README, PEDIDOS.md, caja.md y este plan). Seguía sin encontrarse una
auditoría fechada 30/10; se verificaron contra el código actual los hallazgos 8 y
9: `productsApi.listAll` recorría páginas de 500, pedidos devolvía activos y
anulados completos, el informe filtraba y sumaba en Python, `sales_total`
hidrataba ventas e ítems, `generate_labels` renderizaba con productos bloqueados,
la importación bloqueaba por bloques de códigos sin orden global y
`confirm_batch` leía sin bloqueo. Se conservaron todos los cambios previos.

Diseño, contratos, selección entre páginas, orden de bloqueos, índices y
mediciones: [RENDIMIENTO.md](RENDIMIENTO.md). Hallazgos 8 y 9: **resueltos** para
inventario, pedidos, ventas/cierres, carteles e importación; faltantes conserva
la descarga completa (fuera de alcance). La importación todavía mantiene ~5 s
de trabajo ORM bajo bloqueo con 5.000 filas (medido; ver pendientes).

Archivos: backend `api/products.py`, `api/labels.py`, `api/orders.py`,
`api/sales.py`, `services/product_queries.py` (nuevo), `services/orders.py`,
`services/label_pdf.py`, `concurrency.py`, `tenancy.py`, modelos de productos,
pedidos y ventas, `schemas/product.py`, `schemas/sale.py`; Alembic
`0012_growth_indexes` + SQL, `schema_migrations/schema.py` y `manifest.json`;
`scripts/benchmark_growth.py`. Frontend: `App.tsx`, `api/products.ts`,
`api/orders.ts`, `api/sales.ts`, `hooks/useProducts.ts`, `hooks/useOrders.ts`,
`hooks/useSalesHistory.ts`, `utils/productSelection.ts` (nuevo),
`utils/productSearch.ts`, `utils/orders.ts` (sin `readyMoney`, ahora en servidor),
`types/product.ts`, `types/order.ts`, componentes `ProductsTable`, `StatsCards`,
`LabelPreviewModal`, `OrdersView`, `OrderReports`, `SalesHistory`, `Pager` y
`PagedOrders` (nuevos). Pruebas nuevas: `test_growth_equivalence.py`,
`test_growth_postgres.py`, `test_growth_migration.py`,
`tests/product-selection.test.mjs`; adaptadas al contrato: pruebas de pedidos,
lectura PostgreSQL, aislamiento, migraciones, `conflicts`, `orders`,
`manual-label-status` y `sales-api`. Documentación: RENDIMIENTO.md (nuevo),
README, PEDIDOS, caja, MIGRACIONES, MAPA_CODIGO y esta sección.

Verificaciones ejecutadas (PostgreSQL 17 exclusivo `supermercado-growth-test`,
loopback, credenciales ficticias, tmpfs, base de mantenimiento
`growth_disposable`; cada prueba/medición creó y eliminó su base; DATABASE_URL en
SQLite en memoria, dotenv deshabilitado, POSTGRES_HOST vacío,
TEST_POSTGRES_DISPOSABLE=1):

- `pytest tests ../scripts/tests` contra PostgreSQL: **412 aprobadas, 1 fallida,
  14 subtests**. La fallida fue `test_bulk_price_and_import_share_lock_order`: con
  la máquina cargada el masivo superó el `lock_timeout` de 20 s que fija la
  prueba y recibió 409 `lock_conflict` 55P03 (rollback completo; no interbloqueo).
  Se amplió ese margen de la prueba a 120 s y se repitieron
  `test_growth_postgres.py` + `test_growth_migration.py`: **8 aprobadas**. Una
  corrida anterior de esa prueba venció su espera de 60 s sin diagnóstico; no se
  repitió: después pasó en cuatro corridas y en la suite completa dio el 55P03
  descrito arriba (probable misma causa: carga de la máquina). `test_growth_migration.py` se agregó
  durante la corrida completa y sólo se ejecutó en esa repetición.
- Equivalencia contra la lógica anterior en memoria (`test_growth_equivalence.py`),
  SQLite y PostgreSQL: ventanas, panel, anulados, informes semanal/mensual,
  detalle paginado y proveedores con hoy sábado/domingo/lunes/miércoles; páginas
  de productos en los 5 órdenes y 5 filtros; selección por filtro; render fallido
  y reintento; ventas paginadas.
- Concurrencia con dos conexiones: generación no espera bloqueos y confirma el
  lote antes del render; edición durante el render queda como modificada;
  confirmación espera una edición en curso; importaciones cruzadas sin
  interbloqueo con orden global; control negativo con el orden anterior produce
  40P01 → 409 `lock_conflict` y el perdedor no deja cambios; masivo e importación
  comparten orden.
- Frontend: `npm.cmd run test:frontend` **102 aprobadas**; `lint` y `build` salida 0
  (aviso habitual de tiempo de plugins).
- Mediciones antes/después con 1.000, 20.000 y 100.000 registros: RENDIMIENTO.md.

No se probó en navegador real ni con Clerk real; no hubo despliegue ni cambios en
producción. Pendientes: aplicar 0012 y desplegar backend+frontend juntos (los GET
de pedidos/ventas e inventario cambiaron de contrato); faltantes sigue descargando
todo; la importación conserva ~5 s de trabajo ORM bajo bloqueo con 5.000 filas;
búsqueda por texto sin índice (pg_trgm opcional); no hay `lock_timeout` de
servidor: una operación puede esperar indefinidamente detrás de otra larga.

## Cierre de aislamiento por organización (07/11/2026)

Implementado `TenantStore` y `get_tenant_db`, migrados los ocho grupos API,
lookup del rol local, historial de pedidos y diagnósticos de precios. Inventario,
relaciones, excepciones de mantenimiento, política de errores, evaluación de RLS y
guía para endpoints nuevos: AISLAMIENTO.md. Se preservaron permisos y respuestas
que no revelan registros ajenos. No se introdujo RLS ni configuración de Clerk.

0011 agrega FKs compuestas de organización para venta/detalle, pedido/eventos/pagos
y cierre/eventos. Los snapshots y referencias que deben sobrevivir al catálogo
siguen sin FK al producto. PostgreSQL valida datos existentes y rechaza relaciones
cruzadas; el test de migración comprueba rollback completo sin reparar datos.
Se capturaron de PostgreSQL las firmas reales de 0010 y 0011. Una regresión surgida
al hacer flush del padre de un cierre antes del evento fue corregida: la primera
confirmación concurrente conserva el conflicto 409 en vez de lanzar error interno.

Pruebas ejecutadas por esta tarea:

- Focalizadas durante la implementación: 102 aprobadas.
- Suite local sin PostgreSQL: 258 aprobadas, 75 omitidas y 14 subtests aprobados.
- Suite completa con PostgreSQL 17: última ejecución 332 aprobadas, 1 fallida,
  14 subtests aprobados, ninguna omitida. Única falla restante:
  `test_two_sessions_create_same_closure` espera (200,409) y obtuvo (409,200),
  el incidente de orden de ganadores ya documentado. No se modificó esa expectativa
  ni se declara verde la suite completa. El primer recorrido había detectado dos
  fallas de integración, corregidas antes de esta última ejecución.
- Comprobación final de `test_tenant_store.py` y `test_tenant_endpoints.py` sobre el
  checkout compartido: 14 aprobadas. Incluye respuestas ajeno/inexistente, A/B con
  datos similares, relaciones, snapshots, operaciones masivas y permisos locales.
- `git diff --check`: salida 0; advertencias de normalización LF/CRLF.
- Warning preexistente Starlette/httpx. No se ejecutó navegador/Clerk real ni se
  atribuyen a esta tarea pruebas frontend de otras entregas.

El motor Docker volvió a estar disponible. Se creó exclusivamente
`supermercado-tenant-isolation-test`, PostgreSQL 17 con tmpfs, loopback 54932 y
base de mantenimiento `tenant_isolation_disposable`. Cada fixture creó y eliminó
su propia base; no se usaron las bases ni contenedores existentes.

Al cierre aparecieron cambios concurrentes ajenos a esta tarea en el mismo
checkout, incluidos endpoints paginados e índices 0012. Se conservaron. Los
resultados de la suite completa corresponden al código cargado al iniciarla, no
certifican automáticamente modificaciones posteriores; sólo la comprobación
focalizada final se repitió después. Consultar RENDIMIENTO.md para esos contratos.
La siguiente tarea debe revisar el test de orden de ganadores, y ejecutar la suite
integrada sobre una versión estable antes de desplegar. No hubo despliegue,
migración ni modificación de producción. Para incorporar nuevos accesos usar el
repositorio común y su prueba de arquitectura; no volver a filtros manuales aislados.

Limpieza confirmada: se detuvo el contenedor exclusivo con --rm; la consulta posterior por su nombre no devolvió contenedores. No se tocaron los contenedores preexistentes.

## Consolidación de validación y preparación de despliegue — 10/11/2026

Se conservaron los cambios de las tareas anteriores. No se hallaron instrucciones
AGENTS.md en el repositorio. Se revisaron README, MIGRACIONES, PEDIDOS, caja,
AISLAMIENTO, DESACOPLAMIENTO y este plan. La tabla inicial es la reevaluación de
todos los criterios: mantiene abiertos los alcances parciales y comprobaciones
externas, sin convertir los antecedentes en evidencia actual.

Implementación de esta entrega:

- `.github/workflows/validate.yml`: jobs frontend/backend/navegador, PostgreSQL 17
  descartable, JUnit, rechazo de pruebas omitidas y artifacts de fallos. Sin secretos
  ni despliegue. `scripts/check-test-report.py` implementa el gate de omisiones.
- `e2e/`, `playwright.config.mjs`, package.json/lock: Playwright y API real con
  base SQLite temporal e identidad sólo de prueba. El build E2E se rechaza y el
  build normal no incluye el shim. No hay flag de bypass en producción; una prueba
  del autenticador normal rechaza el token del harness. Prueba seis recorridos,
  incluida PWA. No se probó login/JWKS real de Clerk.
- `app/api/health.py`, `app/readiness.py`, `main.py`, Compose y test_health:
  liveness separado de readiness de conexión/revisión; 503 sin detalles sensibles.
  El chequeo completo del esquema permanece en startup. `/health` conserva 200
  y su body anterior; se agregan `/health/live` y `/health/ready`, ambos públicos.
- `public/service-worker.js`, `scripts/build-service-worker.mjs`, main.tsx y
  check-release: versiones por hash, precarga completa, instalación atómica y
  activación sin forzar recargas. Se preservan borradores mientras la pestaña
  permanece abierta. No se promete conservar sessionStorage al cerrar la pestaña.
- Ajuste del test de creación concurrente de cierre: el índice único no garantiza
  qué inserción gana después del rollback del bloqueo. Se exige un único ganador,
  conflicto del otro y estado consistente; no se modifica lógica de cierres.
- README, DEPLOY_BACKEND, VPS_COMMANDS, VALIDACION_DESPLIEGUE y este plan: contratos,
  comandos locales, secuencia de migración/release y pendientes explícitos.

Verificación ejecutada sobre el checkout integrado:

| Verificación | Resultado |
| --- | --- |
| Backend + scripts con PostgreSQL 17 | 440 aprobadas, 14 subtests aprobados, 0 fallidas y 0 omitidas; 398,45 s |
| Gate de reporte JUnit | 440 casos ejecutados, ninguno omitido o fallido |
| Readiness/auth/aislamiento tras la última ampliación de readiness | 22 aprobadas, sin omisiones |
| Pruebas frontend | 105 aprobadas, sin omisiones |
| ESLint, build y check:release | Correctos |
| Chromium | 6 aprobadas en 2,7 min, retries=0 |
| git diff --check | Correcto |

PostgreSQL utilizó exclusivamente `supermercado-validation-test`, tmpfs, loopback
54939 y base `validation_disposable`; cada fixture creó/eliminó su base propia.
Dotenv estuvo deshabilitado, DATABASE_URL en SQLite en memoria, POSTGRES_HOST vacío
y clave Clerk ficticia. Las pruebas del navegador usaron otra base temporal propia.
La instancia de la sesión anterior ya no existía al retomar; se inició Docker y
se recreó exclusivamente la instancia descartable. Al finalizar se detuvo con
`docker stop supermercado-validation-test` y --rm; no se tocó ningún contenedor
de negocio. No hubo migraciones sobre bases existentes ni despliegues.

La primera suite de esta entrega falló por la prueba de arquitectura de aislamiento
al agregar SQL de readiness en un router. Se corrigió la ubicación del probe y la
suite completa posterior pasó. La comprobación PostgreSQL ampliada de conexión
inexistente/recuperación se ejecutó después en la selección de 22 pruebas. Los
intentos de navegador fallidos por instalación ausente y carga lenta no se cuentan
como éxitos; la última corrida sí completó los seis escenarios.

Riesgos y continuidad: publicar todos los cambios relacionados y ejecutar Actions
en un checkout limpio; verificar login real, hosting/CDN y transición desde el SW
legado en staging. No se ensayó restauración con RPO/RTO acordados. Persisten las
deudas parciales de la tabla inicial y los avisos de dependencias registrados en
VALIDACION_DESPLIEGUE. Los contratos de negocio no cambian por esta última entrega;
las tareas previas sí cambiaron contratos y esquema, por lo que su despliegue debe
ser coordinado. Procedimiento completo en VALIDACION_DESPLIEGUE.md.
