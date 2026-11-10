# Aislamiento de datos por organización

## Alcance y decisión (07/11/2026)

La autenticación sigue en Clerk y `AuthContext.org_id` es la única fuente HTTP de
organización. Se conservan permisos, formatos y códigos de respuesta. El código
vigente tenía filtros manuales y `get_owned`, pero no una barrera común para
consultas, agregados, relaciones y escrituras. La auditoría se usó como antecedente;
se revisaron los ocho módulos API y los servicios/scripts que acceden a datos.

`app.dependencies.get_tenant_db` entrega un `TenantStore` ligado a la organización
verificada. `app.tenancy` centraliza consultas y escrituras. No se cambiaron las
reglas de precios, carteles, faltantes, ventas, pagos, cierres o calendarios.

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
`audit_edge_cases.py`, `generate_price_trace_pdf.py`, `trace_price_transaction.py`
y `verify_business_price_flow.py` también usan el repositorio para leer/escribir
productos, con su organización de diagnóstico explícita. No se ejecutan al importar
la API. Los dos últimos siguen requiriendo una base de pruebas y rollback exterior;
no deben ejecutarse contra producción para validar esta tarea.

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

## Migración y continuidad

`0011_tenant_relations` agrega unicidad organización/ID en ventas y pedidos y FKs
compuestas en detalle de ventas, eventos/pagos de pedidos y eventos de cierre.
Valida los datos existentes; cualquier relación cruzada o huérfana aborta la
transacción completa. No corrige, reasigna ni elimina registros automáticamente.
Si falla sobre un backup, investigar los datos con el dueño del negocio antes de
planificar una reparación. No se admite un downgrade que retire el aislamiento.
Los contratos HTTP y el frontend no requieren cambios. Actualizar el esquema con
el procedimiento autorizado antes de arrancar el backend nuevo; no se desplegó.
Resultados de pruebas y límites: ver PLAN_SANEAMIENTO.md.

## Cambios concurrentes observados al cerrar

Otra tarea agregó paginación/agregados e índices 0012 en el checkout compartido.
Incluye `/products/page`, selección de carteles por filtro y consultas específicas
de calendario, período, resumen y anulados de pedidos; ventas conserva su consulta
por día con detalle paginado. Esos accesos utilizan TenantStore y no se revirtieron.
El inventario anterior describe los grupos y operaciones de aislamiento migrados;
para las rutas y DTO de rendimiento vigentes consultar RENDIMIENTO.md.
El contrato HTTP no fue cambiado por la tarea de aislamiento; sí por esa entrega
concurrente. La última suite completa no certifica código editado mientras corría;
se repitieron al cierre las 14 pruebas focalizadas de repositorio y endpoints.
