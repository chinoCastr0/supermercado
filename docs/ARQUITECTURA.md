# Arquitectura y decisiones vigentes

## 1. Panorama en un minuto

Sistema de gestión para supermercados, **multi-organización** (cada negocio es
una organización de Clerk y sus datos están aislados).

| Módulo | Qué hace | Quién lo usa |
| --- | --- | --- |
| Productos | Catálogo, precios, importación Excel, historial de precios | Admin / encargado |
| Carteles y ofertas | PDF de etiquetas de precio y tickets de oferta | Con `labels:print` |
| Exportar caja | Archivo binario `PRESUR1.DAT` para la balanza/caja registradora | Admin / encargado |
| Caja | Registrar ventas (carrito) | Todos |
| Cierre de caja | Arqueo diario: borrador → confirmado → (reabrir) | Admin / encargado |
| Pedidos | Pedidos a proveedores, entregas, pagos, calendario, informes | Admin edita; empleados reciben |
| Faltantes | Lista operativa de productos a reponer | Con `missing:manage` |
| Equipo | Asignar rol local "encargado" | Sólo admin |

### Stack

| Capa | Tecnología |
| --- | --- |
| Frontend | React 19 + TypeScript + Vite, PWA (service worker propio), `@zxing` para escanear |
| Auth | Clerk (usuarios, organizaciones, roles, JWT de sesión) |
| Backend | FastAPI (síncrono) + SQLAlchemy 2 + Pydantic |
| Base | PostgreSQL 17 (SQLite sólo en tests) |
| Migraciones | Alembic con SQL congelado + verificación de esquema al arrancar |
| Infra | Frontend en Vercel; backend en VPS con Docker Compose (Postgres + FastAPI + nginx + certbot) |
| CI | GitHub Actions: tests frontend, backend contra Postgres real, Playwright |

### Despliegue

```mermaid
flowchart LR
  U[Navegador / PWA] -->|HTML, JS| V[Vercel<br/>build de Vite]
  U -->|login, JWT| C[Clerk]
  U -->|HTTPS + Bearer JWT| N[nginx :443<br/>VPS]
  N --> B[FastAPI :8000<br/>uvicorn]
  B -->|verifica JWT con JWKS| C
  B -->|lista miembros| C
  B --> P[(PostgreSQL 17<br/>volumen Docker)]
  CB[certbot] -.renueva TLS.-> N
```

Puntos a notar:

- **No hay tabla de usuarios.** Clerk es la única fuente de identidad. La base
  sólo guarda `organization_id` y `user_id` como strings opacos.
- El frontend y el backend están en dominios distintos → CORS
  (`ALLOWED_ORIGINS`) y `authorized_parties` de Clerk deben coincidir.

---

## 2. Recorrido de un request

Tomemos "registrar una venta" (`POST /sales`) de punta a punta.

```mermaid
sequenceDiagram
  participant UI as CashRegisterView
  participant H as useCashRegister
  participant HTTP as api/http.ts
  participant F as FastAPI
  participant A as auth.py
  participant T as TenantStore
  participant DB as PostgreSQL

  UI->>H: Cobrar
  H->>HTTP: request("/sales", {client_id, items, paid})
  HTTP->>HTTP: getToken() de Clerk → Authorization: Bearer
  HTTP->>F: POST /sales
  F->>A: get_auth_context (dependency)
  A->>A: Clerk.authenticate_request → payload v2
  A->>DB: ¿member_roles dice "encargado"?
  A-->>F: AuthContext(user, org, role, permisos)
  F->>F: require_permission(SALES_CREATE)
  F->>T: get_tenant_db → TenantStore(org)
  F->>T: ¿ya existe venta con este client_id? (idempotencia)
  F->>T: valida productos de la org, calcula subtotales
  T->>DB: INSERT sale + items, COMMIT
  F-->>HTTP: 201 SaleResponse (montos como string)
  HTTP-->>H: venta guardada → limpia sessionStorage
```

### Capas del backend

```
app/main.py          composición: routers + CORS + auth base para todos
app/auth.py          JWT → AuthContext; require_permission / require_admin
app/permissions.py   catálogo de permisos y extras por rol
app/dependencies.py  get_tenant_db: sesión envuelta en TenantStore
app/tenancy.py       TenantStore: TODA lectura/escritura pasa por acá
app/api/*.py         endpoints (y bastante lógica de negocio — ver deuda)
app/services/*.py    lógica extraída: PDFs, import Excel, calendario, totales
app/schemas/*.py     DTOs Pydantic (validan entrada, serializan salida)
app/models/*.py      tablas SQLAlchemy
app/concurrency.py   errores 409 estandarizados (revisión, bloqueos)
app/money.py         parser de dinero exacto
```

Regla de dependencias deseada: `api → services → models`, y todo acceso a datos
vía `TenantStore`. Hoy se cumple la segunda; la primera sólo parcialmente.

---

## 3. Los seis patrones que se repiten

Si entendés estos seis, entendés el 80% del backend. Cada uno resuelve un
problema concreto; vale más aprender el problema que el código.

### 3.1 Multi-tenancy con `TenantStore` — *"que un negocio nunca vea datos de otro"*

**Problema:** con una sola base para todos los negocios, basta olvidar un
`WHERE organization_id = ...` en una consulta para filtrar datos ajenos.

**Solución** ([tenancy.py](../backend/app/tenancy.py)): los endpoints nunca
reciben la sesión cruda de SQLAlchemy, reciben un `TenantStore` atado a la
organización del token. Ese objeto:

- agrega el filtro por `organization_id` a cada `select`/`delete`;
- rechaza SQL crudo, subconsultas sin alcance y joins sin política revisada;
- al hacer `commit`/`flush` revisa cada fila nueva o modificada: si no tiene
  organización se la pone, si es de otra lanza `TenantViolation`;
- valida que las referencias (`product_id`, `order_id`) apunten a filas propias.

Además la base tiene **FKs compuestas** `(organization_id, id)` para que ni
siquiera un bug pueda colgar un ítem de una venta de otra organización.

Un id ajeno responde **404, no 403**: no se revela que existe.

El repositorio y las restricciones de base proporcionan defensa en profundidad.
La decisión sobre RLS se documenta abajo.

### 3.2 Autorización en tres capas — *"qué puede hacer cada rol"*

```mermaid
flowchart TD
  T[JWT de Clerk] -->|org_role| R{Rol Clerk}
  R -->|org:admin| ADM[ADMIN_EXTRA = todos]
  R -->|org:member| M{¿fila en member_roles<br/>con 'encargado'?}
  M -->|no| EMP[MEMBER_EXTRA:<br/>vender, ver y recibir pedidos]
  M -->|sí| ENC[ENCARGADO_EXTRA:<br/>productos, precios, caja, cierres...]
  T -->|org_permissions| P[permisos explícitos de Clerk]
  ADM & EMP & ENC & P --> E[effective_permissions]
```

- **Clerk** sólo conoce `admin` y `member` (el plan pago no permite roles custom).
- **`ROLE_EXTRAS`** ([permissions.py](../backend/app/permissions.py)) mapea rol → permisos de la app sin tocar Clerk.
- **Rol local "encargado"**: una fila en `member_roles` que eleva a un member.
  Por eso `get_auth_context` consulta la base en *cada* request, y el frontend
  pide `/me/permissions` (el token no lo sabe).

El frontend ([PermissionsProvider.tsx](../src/components/PermissionsProvider.tsx),
[utils/permissions.ts](../src/utils/permissions.ts)) replica la misma tabla
**sólo para ocultar botones**. La seguridad real está en el backend.

> Riesgo: la tabla de permisos existe dos veces (Python y TS) y se sincroniza a
> mano.

### 3.3 Concurrencia optimista con `revision` — *"dos personas editan lo mismo"*

Productos, pedidos y cierres tienen un entero `revision`. El cliente manda la
revisión que vio (`expected_revision`); el servidor:

1. bloquea la fila (`SELECT … FOR UPDATE`);
2. compara; si no coincide → **409 `revision_conflict`** con el estado actual;
3. si coincide, aplica y hace `revision += 1`.

El frontend ([utils/conflicts.ts](../src/utils/conflicts.ts)) muestra las
diferencias y el usuario decide: nunca se fusiona automáticamente.

Para operaciones sobre muchos productos (importación, cambio masivo, carteles)
se bloquea **siempre en orden de `id` ascendente** para evitar deadlocks; si
igual Postgres aborta, `translate_lock_errors` responde 409 `lock_conflict`
con `retryable: true` ([concurrency.py](../backend/app/concurrency.py)).

### 3.4 Idempotencia con `client_id` — *"el usuario tocó dos veces / se cortó la red"*

Ventas y pedidos llevan un UUID generado en el navegador **antes** de enviar
y guardado en `sessionStorage`. Si la respuesta se pierde y se reintenta:

- **Ventas:** unicidad `(organization_id, client_id)`; si ya existe, devuelve la existente.
- **Pedidos:** tabla `order_creations` con un **hash del contenido**: mismo id
  y mismo contenido → devuelve el pedido original; mismo id con otro contenido
  → 409 `idempotency_conflict`.
- **Confirmar/reabrir cierre:** detecta "esta misma operación ya se aplicó".

Si dos requests llegan a la vez, el índice único decide el ganador y el
perdedor hace rollback y devuelve lo del ganador.

### 3.5 Dinero exacto — *"0.1 + 0.2 ≠ 0.3"*

- Postgres `NUMERIC(12,2)`, Python `Decimal`, JSON como **string** (`"1234.56"`).
- Frontend: texto + centavos en `BigInt` ([utils/money.ts](../src/utils/money.ts)).
- Un parser aceptado en ambos lados (`1.234,56` y `1,234.56`), con reglas
  explícitas para casos ambiguos ([money.py](../backend/app/money.py)).

### 3.6 Historial append-only y snapshots — *"¿qué pasó y quién fue?"*

| Entidad | Registro histórico |
| --- | --- |
| Precio | `product_price_changes` (viejo, nuevo, origen, actor) |
| Cartel impreso | `print_batch_items` guarda una copia de lo impreso; el PDF se rearma desde ahí |
| Pedido | `order_events` (before/after en JSON, secuencia) y `order_payments` |
| Cierre | `cash_closure_events` con una foto completa al confirmar/reabrir |

Son **prospectivos** (no reconstruyen el pasado anterior a su creación) y la
inmutabilidad es por convención del código, no impuesta por la base.

---

## 5. Frontend

```
main.tsx
└─ ClerkProvider
   └─ AuthGate               login → elegir organización → app (key={orgId})
      └─ PermissionsProvider  token de Clerk + /me/permissions
         └─ App               view en useState: productos|caja|pedidos|faltantes|equipo
            ├─ Layout          navegación + OrganizationSwitcher
            ├─ useInventoryController → useProducts → api/products.ts
            ├─ CashView        → useCashRegister / useCashClosure / useSalesHistory
            ├─ OrdersView      → useOrders → api/orders.ts
            └─ ...
```

- **Patrón hooks + utils puras:** la lógica testeable vive en `src/utils/*.ts`
  (sin React), los hooks orquestan estado y llamadas, los componentes pintan.
  Los tests de `tests/*.test.mjs` prueban las utils con `node --test`.
- **Cambio de organización:** `key={orgId}` desmonta todo el árbol → no queda
  estado del negocio anterior en memoria.
- **HTTP:** todo pasa por `request()` en [api/http.ts](../src/api/http.ts), que
  adjunta el token y convierte errores en `HttpError` con `status` y `body`.
- **Sin router:** la vista activa es un `useState`; no hay URLs por sección.

---

## Aislamiento por organización

## Inventario de acceso de negocio

Todos los accesos de esta tabla pasan ahora por TenantStore. Los filtros manuales
que permanecen son redundantes; el aislamiento no depende de recordarlos.

| Grupo / archivo API | Lecturas | Escrituras y relaciones |
| --- | --- | --- |
| `products.py` | GET `/products` (filtros/búsqueda/paginación), `/products/by-barcode`, `/{id}`, `/{id}/price-history`, `/products/export/register` | POST alta e importación; PUT individual y `/bulk-price`; DELETE individual y `/bulk`. Producto, historial de precio, revisión y versión de cartel; importar compara barcode sólo dentro de la organización. |
| `labels.py` | GET `/labels/pending-count`, `/labels/batches/{id}/pdf`; selección ordenada de productos e ítems/snapshots del lote | POST `/labels/generate`, `/labels/batches/{id}/confirm`; PUT `/labels/status`. Selecciones masivas validadas antes de modificar, bloqueos y confirmación por versiones conservados. |
| `offers.py` | POST `/offers/ticket` lee un producto propio para generar PDF | No persiste datos. Un ID ajeno se trata como inexistente. |
| `missing_products.py` | GET `/missing-products`, filtros/estado/búsqueda y deduplicación de pendientes | POST alta, PUT/DELETE `/{id}`; referencia opcional a producto validada con búsqueda propia; conflicto de pendiente no expone una anotación ajena. |
| `sales.py` | GET `/sales` y total diario, búsqueda por UUID para reintentos, relación `Sale.items` | POST `/sales`: producto propio, venta y detalle atómicos; UUID único por organización. El total de cierre reutiliza esta consulta. |
| `cash_closures.py` | GET `/cash-closures/{date}` y `/{date}/history`, fotografías y revisión actual | PUT borrador, POST confirmación/reapertura; evento y estado atómicos con organización/fecha. Reapertura sigue siendo sólo admin. |
| `orders.py` | GET `/orders` (activos/anulados/todos), `/suppliers`, `/reports`, `/payments`, `/{id}/history`; consulta de clave idempotente | POST creación/pago/anulación, PUT edición, PATCH recepción, DELETE como alias de anulación. Calendario puro, importes, historial y movimientos conservan alcance y período. |
| `members.py` y `auth.py` | GET `/me/permissions`; lookup de rol local; GET `/members` combina roles con membresías de Clerk de la organización activa | PUT `/members/{user_id}/role`; limpieza masiva de roles de exmiembros sólo de esa organización. Clerk siempre recibe la organización autenticada. No se modificó Clerk. |
| `services/order_history.py` | Máxima secuencia por pedido propio | Inserta evento junto con el pedido, usando el mismo repositorio/transacción. |
| Servicios de PDF, exportación, importación y calendario | Procesan filas/copias ya seleccionadas por la API o archivos del usuario | No abren conexiones ni consultan la base por su cuenta. |

`/` y `/health` no leen datos de negocio. Los diagnósticos sintéticos
`generate_price_trace_pdf.py`, `trace_price_transaction.py`
y `verify_business_price_flow.py` también usan el repositorio para leer/escribir
productos, con su organización de diagnóstico explícita. No se ejecutan al importar
la API. Los dos últimos siguen requiriendo una base de pruebas y rollback exterior;
no deben ejecutarse contra producción como ensayo.

Excepciones administrativas deliberadas: `database.initialize_database` y
`schema_migrations/schema.py` inspeccionan metadatos; Alembic y
`scripts/migrate_database.py` evolucionan el esquema y verifican conteos globales;
`verify_organizations_migration.py` verifica snapshots/conteos/huérfanos globales;
`audit_price_database.py` inspecciona tipos/triggers/reglas. Usan conexión de
mantenimiento, no son endpoints ni repositorios de negocio. No se les aplica un
filtro que ocultaría datos a una migración. Tests/fixtures pueden crear datos con
Session sin scope para probar que las restricciones los rechazan.

## Tablas y propiedad

| Tablas | Propiedad y relaciones |
| --- | --- |
| `products`, `product_price_changes`, `missing_products` | `organization_id`; barcode y pendiente por producto únicos dentro de su organización. Historial/faltantes pueden sobrevivir al borrado del producto. |
| `print_batches`, `print_batch_items` | El lote tiene organización; los ítems la heredan por FK `batch_id`. Toda consulta de ítems incluye una subconsulta de lotes propios, incluso al acceder directamente por PK compuesta. |
| `sales`, `sale_items` | Organización explícita en ambos; FK compuesta `(organization_id, sale_id)` al padre. `Sale.items` es la única relación ORM actual; usa carga filtrada y la FK compuesta. |
| `orders`, `order_events`, `order_payments` | Organización explícita; eventos/pagos tienen FK compuesta al pedido. La anulación conserva el padre. |
| `order_creations` | PK organización/UUID. Referencia histórica sin FK: debe conservar la clave si el pedido fue físicamente borrado antes de la anulación auditable. |
| `cash_closures`, `cash_closure_events` | Organización/fecha; FK compuesta del evento al cierre actual. No se borran confirmaciones al reabrir. |
| `member_roles` | PK organización/usuario; Clerk mantiene la membresía, no existe una tabla local de organizaciones. |

No se agregaron FKs de snapshots, historial de precios, faltantes o detalle de
ventas al catálogo: romperían la conservación documentada tras borrar un producto.
La capa común rechaza nuevas referencias a productos/pedidos vivos de otra
organización. Las validaciones del endpoint siguen exigiendo existencia cuando la
operación la requiere; una referencia histórica a un producto ya borrado no se
convierte en un acceso al catálogo de otra organización.

## Garantías y límites del repositorio

- Requiere organización no vacía. No permite cambiarla en el mismo repositorio.
- `db.select(...)` agrega la condición de propiedad, también para columnas,
  agregados, mappings y snapshots. `db.get(...)` ejecuta una consulta acotada,
  incluso para PK compuestas o identidades ajenas ya presentes en la Session.
- Las sentencias pertenecen al repositorio que las creó. `execute/scalar/scalars`
  rechazan consultas sin ese contexto, SQL textual, DML directo, subconsultas sin
  scope y raíces con joins/aliases no soportados. No hay escape genérico a Session.
- `add/add_all`, `flush`, `commit`, `delete`, `refresh` verifican propiedad. Las
  filas nuevas sin organización la reciben del contexto; una organización ajena
  o un cambio de dueño se rechaza. Se validan las relaciones antes de guardar.
  `delete_where` es la operación masiva acotada usada para roles locales.
- No hay autoflush incidental al consultar. Las escrituras existentes siguen
  decidiendo flush/commit/rollback, por lo que eventos y estado permanecen atómicos.
- Cada request conserva su Session propia, cerrada al terminar. No se guarda el
  tenant en variables globales ni en parámetros persistentes de una conexión del
  pool. Las pruebas HTTP reutilizan conexiones con A/B y sesiones independientes.
- `get_owned` se conserva como adaptador al repositorio. Los helpers internos
  pueden usar `for_org`, pero sólo con una organización del contexto del servidor.

Esta es una barrera contra omisiones en código de aplicación, no un aislamiento
contra SQL administrativo, un proceso comprometido o código que deliberadamente
acceda a atributos privados. Las restricciones relacionales sí se aplican también
al SQL directo. No se añadió una promesa de inmutabilidad frente a un DBA.

## Política de respuestas

Un ID ajeno recibe la misma respuesta que un ID inexistente: 404 para recursos;
422 para referencias que ya usaban validación de existencia; listas vacías para
historiales sin recurso padre obligatorio. No se devuelve la organización real ni
sus datos. Selecciones masivas mixtas no modifican la parte propia antes de fallar.
Los IDs solicitados pueden aparecer como faltantes, nunca como «pertenecen a B».
Los errores TenantViolation son errores internos de programación/integridad y no
se usan como un nuevo contrato de existencia para el cliente.

## Cómo escribir un endpoint nuevo

```python
from fastapi import Depends, HTTPException
from app.dependencies import get_tenant_db
from app.tenancy import TenantStore
from app.auth import AuthContext, require_permission

@router.get('/{id}')
def read(id: int, db: TenantStore = Depends(get_tenant_db),
         ctx: AuthContext = Depends(require_permission(PERMISSION))):
    row = db.get(Model, id)
    if row is None:
        raise HTTPException(404, 'Registro no encontrado')
    return row
```

Para listas/agregados usar `db.scalars(db.select(Model).where(...))` o
`db.execute(db.select(Model.field, ...))`. Para una modificación, recuperar el
padre propio con el bloqueo/revisión de su dominio, modificarlo, agregar eventos
con `db.add` y confirmar una sola vez. Actor desde `ctx.user_id`; organización nunca
desde body, query, path o headers elegidos por el cliente. No usar Session.get,
Session.query, engine, SQL textual ni abrir una segunda Session dentro del servicio.

Una tabla nueva necesita organización obligatoria o una política explícita de
propiedad heredada; una relación nueva necesita filtro de carga y FK compuesta
cuando el padre debe sobrevivir. Si debe sobrevivir al borrado del padre, documentar
esa excepción y validar referencias vivas. Joins/aliases o nueva operación masiva
requieren ampliar el repositorio con pruebas negativas, no eludirlo. Agregar pruebas
A/B con datos similares, IDs ajenos e inexistentes, relaciones y error atómico.
`test_tenant_store.py` impide introducir dependencias de Session/engine/get_db o
constructores SQL directos en API/servicios y exige `Depends(get_tenant_db)`.

## Evaluación de RLS

No se incorpora RLS. No basta con agregar políticas a las tablas: PostgreSQL permite
que propietarios y roles BYPASSRLS las eludan. Habría que separar rol de migración
y rol de aplicación, decidir FORCE ROW LEVEL SECURITY, implementar contexto con
SET LOCAL después de iniciar cada transacción y garantizar que commit, rollback,
reintentos y conexiones reutilizadas no hereden una organización anterior. Las
políticas deben cubrir también cargas relacionadas, snapshots, escrituras y
propiedad heredada; el verificador actual del esquema considera RLS un cambio de
contrato que requiere migración explícita. Backups, adopción de esquemas y tareas
administrativas requieren un acceso global deliberado, separado del runtime.

La capa común evita introducir esa configuración sin resolverla y deja una frontera
única para una implementación futura. Antes de RLS se necesitan pruebas con el rol
real no propietario, dos organizaciones sobre el mismo pool, contexto ausente,
rollback/reintento y migraciones. Referencias: [PostgreSQL 17, seguridad por filas](https://www.postgresql.org/docs/17/ddl-rowsecurity.html)
y [SQLAlchemy, criterios para cargas relacionadas](https://docs.sqlalchemy.org/en/20/orm/queryguide/api.html#sqlalchemy.orm.with_loader_criteria).

## Dependencias y compatibilidad

- `products.ts` reexporta el transporte para consumidores anteriores, incluida
  la misma clase HttpError; los clientes internos usan el módulo compartido.
  `schemas.sale` conserva sus exports monetarios y `api.sales` los cálculos
  extraídos por compatibilidad. Ningún controlador importa otro controlador.
- La validación estricta de caja/pedidos sigue separada del parser del catálogo
  que admite separadores locales. No se amplían ni restringen formatos.
- Los totales reciben TenantStore y organización explícita. `for_org` verifica
  el contexto. El servicio no abre sesiones, confirma ni revierte transacciones.
  El listado conserva `read_snapshot`; cierres conserva bloqueos, revisiones,
  eventos y commit en el mismo lugar. El desborde conserva HTTP 422 y su mensaje.
- El hook se invoca incondicionalmente en App: cambiar de vista no lo desmonta.
  Conserva selección, copias de revisiones, borradores, consultas y habilitación
  del lector. Las vistas de caja/pedidos conservan sus claves por usuario/org.

## Orden de bloqueos y conflictos

Orden único sobre `products`: **id ascendente**, en bloques también ascendentes.

- Importación: (1) resuelve ids por código sin bloquear; (2) bloquea por bloques
  de 500 ids ordenados con `ORDER BY id`; (3) inserta las altas ordenadas por
  código después de terminar los bloqueos (las esperas en el índice único quedan
  en el mismo orden para todas las importaciones). Sigue siendo todo o nada; el
  parseo y la deduplicación ocurren antes de bloquear.
- Cambio masivo de precio, borrado masivo, marcado manual y confirmación de lote:
  `ORDER BY id` (la confirmación bloquea antes el lote).
- Generación de carteles y lecturas: sin bloqueos de productos.

Interbloqueo (40P01), bloqueo no disponible (55P03) o serialización (40001) en
esas operaciones: rollback completo y 409 `{"code": "lock_conflict", "sqlstate",
"retryable": true}`. No se aplica ningún cambio parcial; repetir la operación es
seguro. No hay reintento automático en el servidor.

`TenantStore` verificaba el dueño de cada `product_id`/`order_id` histórico con
una consulta por fila dentro de la transacción (≈5.000 en una importación de
5.000 filas, bajo bloqueo). Ahora agrupa por modelo en consultas `IN` de hasta
1.000 ids y omite las instancias de la sesión que ya pertenecen a la
organización. La regla y sus pruebas negativas no cambian.

## Sistema visual

Dos ejes independientes en `<html>`: modo (`data-theme="light|dark"`, ausente
para Sistema) e identidad (`data-identity="pastel"`, ausente para Actual).
Actual y Sistema son los valores predeterminados. `src/utils/appearance.ts`
valida valores cerrados y persiste cada eje en `supermercado-theme` y
`supermercado-identity`, tolerando almacenamiento bloqueado. El script de
`index.html` aplica ambas preferencias antes del primer pintado y debe conservar
los mismos valores permitidos. No hay Context ni remonte del árbol de negocio.

`ThemeToggle` abre dos grupos de radios nativos: identidad y apariencia. Incluye
muestras CSS, check y texto, navegación con flechas, Escape con devolución de foco
y cierre por clic exterior. Su estado es local. Elegir una opción conserva el
panel de configuración; el primer Escape cierra el selector y el siguiente, el
panel padre. Se reutiliza en autenticación y configuración.

Actual conserva Inter, neutros zinc e índigo. Pastel usa crema, oliva y marrones
cálidos, con bloques de tokens claros, oscuros y Sistema en `src/index.css`.
Los componentes siguen consumiendo los mismos semánticos. `--nav-active-bg` y
`--nav-active-ink` permiten la navegación oliva; `--total-bg` y `--total-padding`
destacan el total de Caja. En Actual equivalen a los valores anteriores.
Espaciado y densidad se mantienen. Los radios de Pastel son de 10, 14 y 16 px.

Nunito Sans variable (200–900, subconjunto latino que incluye español) vive en
`src/assets/fonts/nunito-sans-latin-variable.woff2`: 31.076 bytes, licencia OFL
adyacente, obtenida de Google Fonts. Usa `font-display: swap`; sólo Pastel la
solicita para renderizar. El Service Worker precachea todo `dist`, incluida esa
fuente incluso bajo Actual: disponibilidad sin red y ausencia total de descarga
en Actual no son simultáneamente posibles con este contrato de precache.
Inter conserva su import de Google Fonts; eliminar esa dependencia remota queda
como deuda. No se modifica el manifest ni la generación de PDFs o etiquetas.

Ambas identidades evitan blur, filtros y degradados; la elevación usa bordes y
una sombra corta de una capa (`--shadow-lg`). Los cambios de color son inmediatos;
las animaciones usan opacity/transform de 150–180 ms y respetan movimiento
reducido. Clerk hereda los tokens mediante `ClerkProvider.appearance`, incluidos
autenticación, organización y usuario.

Los pares críticos de texto de Pastel superan 4,5:1; foco y bordes de controles
superan 3:1 en claro y oscuro. Actual conserva una deuda previa: `--border-strong`
contra `--surface` da aproximadamente 1,48:1 en claro y 1,70:1 en oscuro. No se
certifica AA integral mientras se preserve ese contraste; corregirlo requiere
ampliar el alcance de «Actual sin cambios». Deshabilitados conservan la opacidad
vigente y no son indicadores interactivos de foco.

Para una tercera identidad: añadir sus bloques de tokens (incluido Sistema),
un valor permitido en `appearance.ts`, la validación inicial de `index.html`,
su etiqueta y muestra en el selector. Ampliar la matriz de pruebas. No agregar
condicionales de tema a pantallas ni duplicar componentes.

`src/App.css` se organiza por navegación, controles, indicadores, tablas,
faltantes, diálogos, cámara y breakpoints. Se eliminaron estilos anteriores
sin uso; no se agregaron dependencias.

### Interacción

- Marca «Supermercado» consistente, importación separada en escritorio y
  navegación inferior móvil. Se quitó la afirmación estática de conexión.
- Campos y botones consistentes, iconos SVG, indicadores de carga, skeletons,
  alertas, estados vacíos y precios con cifras tabulares.
- Encabezados de tabla sticky; tarjetas en pantallas de hasta 1000 px para
  evitar comprimir columnas; controles táctiles de al menos 44 px en móvil.
- Modales con encabezado y acciones sticky, fondo inerte, bloqueo de scroll,
  retención/restauración del foco y Escape. Bottom sheet hasta 760 px.
- Atajo Enter documentado para los códigos numéricos del buscador.
- KPI rotulado como resultados de la vista, sin afirmar que sea el total global.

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

## Datos y migraciones

La evolución del esquema usa Alembic, SQL congelado y manifest.json; el startup
verifica el esquema sin modificarlo. Los ocho SQL de backend/migrations son
fixtures de instalaciones anteriores y no se ejecutan para actualizar producción.
Procedimiento y decisiones por revisión: [MIGRACIONES.md](MIGRACIONES.md).

Clerk es la fuente de membresías. Eliminar una organización en Clerk no borra
sus datos automáticamente: no hay webhook de borrado. Una eventual purga requiere
backup, confirmar la baja y diseñar una operación que contemple todas las tablas
actuales; la antigua lista parcial de tablas no es un procedimiento vigente.

## Deuda técnica pendiente

- Extraer casos de uso de routers; sales_totals todavía usa HTTPException y
  label_state importa VISIBLE_LABEL_FIELDS del renderer.
- Generar contratos/tipos compartidos, activar TypeScript strict y agregar
  navegación con URLs. No están implementados.
- Centralizar settings y efectos al importar; evaluar caché de roles sólo con
  evidencia de carga. No cambiar la fuente de autorización.
- Faltantes descarga todas las páginas. Importación mantiene trabajo ORM bajo
  bloqueo; búsqueda textual no tiene índice específico. Medir antes de optimizar.
- Falta timeout operacional global para bloqueos. Los límites, PLU y políticas
  de borrado requieren decisiones separadas, no una limpieza mecánica.
- Mantener el monolito: no hay evidencia que justifique microservicios, una cola
  o event sourcing completo. No crear capas vacías para anticiparlos.
- Los informes representan estado actual; la auditoría es prospectiva y su
  inmutabilidad no protege contra SQL administrativo.
- Backups externos, RPO/RTO, monitoreo y ensayos de Clerk/CDN/hardware requieren
  validación operativa; ver DEPLOY_BACKEND y VALIDACION_DESPLIEGUE.

Los for_org de entrada también adaptan llamadas directas de tests/scripts con
Session y rechazan contextos incompatibles. No retirarlos por asumir que todas
las llamadas pasan por FastAPI. Dentro de un repositorio ya verificado,
select/delete_where agregan el filtro de organización automáticamente.
