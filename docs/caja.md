# Caja

Caja registra ventas y permite consultar precios, ver ventas por fecha y guardar o confirmar el cierre diario. No descuenta stock. Anulaciones y devoluciones quedan fuera de esta etapa.

## Venta y consulta

- Cada línea tiene un `lineId` UUID. Los productos se fusionan por `productId` y conservan el primer precio; las líneas manuales nunca se fusionan. La descripción manual vacía se guarda como «Producto manual».
- Importes positivos normalizados con `normalizeMoneyInput`; cálculos con centavos BigInt. Cantidades enteras positivas. El backend aplica además sus límites de cantidad, tamaño del detalle y Numeric(12,2), rechazando desbordes.
- «Consultar precio» abre Modal. Un único handler dirige el lector a venta o consulta. El hook permite expresamente el diálogo marcado de consulta; otros diálogos conservan su protección. Cámara y teclado reutilizan el mismo destino.
- F2 enfoca el pago y Esc limpia el código o cierra consulta. Se quitaron las leyendas visibles de atajos y el botón «Aplicar pago». Enter al escribir un pago no envía ni confirma nada; una ráfaga del lector terminada en Enter conserva su comportamiento de escaneo. «Finalizar venta» registra; pago vacío significa pago justo.
- Se conserva el borrador por usuario y organización en sessionStorage. Los borradores de la versión anterior se descartan; los nuevos conservan líneas, pago, clientId y el estado de envío.
- Cada venta mantiene un clientId UUID, reenviado al reintentar. El borrador se vacía únicamente después de una respuesta exitosa. Ante fallo de red o servidor, se bloquean las ediciones y se ofrece reintentar la misma venta. Ante un rechazo HTTP definitivo del primer intento se conservan los datos y se permite corregirlos. Si hubo un intento previo de resultado incierto, sigue bloqueada hasta recuperar la confirmación para no modificar una venta posiblemente registrada.
- Sin sessionStorage la venta funciona en memoria; cerrar o recargar esa pestaña pierde la capacidad de recuperar el borrador.
- El cajero se guarda como el ID de usuario autenticado de Clerk, mostrado en el historial. No se toma una identidad enviada por el cliente.

## Historial y cierre

Ventas muestra hora de Buenos Aires, artículos, total, cajero y detalle histórico expandible. El total del día se calcula en el backend. La fecha inicial viene del servidor.

Cierre tiene efectivo día/noche y grupos repetibles de transferencias, posnet y pedidos. AmountGroup se reutiliza para todos los grupos. Vacíos y cero valen cero; los inválidos se señalan y se excluyen del cálculo provisional sin impedir editar los demás campos. Guardar exige corregirlos.

closureSummary calcula subtotales, total y diferencia con dinero exacto. «Faltan», «Sobran» y «Cuadra» incluyen texto e icono además del color.

Hay un único cierre por organización y fecha. Guardar conserva un borrador editable; confirmar guarda el total de ventas de ese momento y bloquea los importes. Ventas posteriores no alteran la foto confirmada. Un admin puede reabrirlo; la próxima confirmación toma una nueva foto. Recargar descarta cambios locales tras confirmación del usuario.

### Revisiones y confirmación atómica

Cada cierre tiene `revision`; la API informa 0 si todavía no existe. Guardar, confirmar y reabrir envían la revisión que vio el operador y cada uno la incrementa. Confirmar ya no depende de un guardado previo: envía los importes que el operador revisó y el servidor, en una única transacción con la fila bloqueada, verifica la revisión, guarda esos importes, toma la foto de ventas y congela. Si otro usuario guardó, confirmó o reabrió entre la carga y la acción, responde 409 `revision_conflict` sin cambios, con el cierre vigente en `current`.

Reintentos: repetir una confirmación con la misma revisión esperada y los mismos importes, cuando esa confirmación fue la única escritura posterior, devuelve el cierre ya confirmado sin otra foto ni otra revisión. Repetir una reapertura ya aplicada devuelve el borrador reabierto. Creación simultánea con revisión 0: la unicidad (organización, fecha) deja una sola y la otra recibe el mismo 409.

Ante un conflicto la pantalla conserva los importes locales, los compara por grupo con los actuales y ofrece descartarlos (cargar lo actual) o, si el cierre sigue en borrador, mantenerlos sobre la revisión actual para revisar y volver a guardar o confirmar. Guardar y confirmar quedan deshabilitados hasta decidir. La confirmación pide aceptar el total de caja que se enviará.

La foto de ventas sigue siendo la del momento de confirmar, como antes: la confirmación no exige que el total de ventas del sistema sea el que el operador vio en pantalla.

## API y persistencia

- POST /sales: transacción de venta y detalle, unicidad (organization_id, client_id), recálculo de subtotales/total/pago/vuelto y validación del producto con get_owned.
- GET /sales?date=YYYY-MM-DD&page=1&page_size=50: `total` y `count` del día completo (SUM/COUNT en SQL) y la página pedida de ventas con su detalle (1–200 por página, más recientes primero). Sin fecha usa America/Argentina/Buenos_Aires. El total de ventas de los cierres también se calcula con SUM en SQL (07/11/2026, ver RENDIMIENTO.md).
- GET /cash-closures/{date}: consulta, incluida `revision` (0 si no existe).
- PUT /cash-closures/{date}: `{ amounts, expected_revision }`; guarda el borrador.
- POST /cash-closures/{date}/confirm: `{ amounts, expected_revision }`; guarda y confirma esos importes atómicamente.
- POST /cash-closures/{date}/reopen: `{ expected_revision }`; exclusivo de org:admin.
- GET /cash-closures/{date}/history?after_revision=0&limit=100: fotografías históricas, con el mismo permiso `org:closures:manage` de la consulta actual.
- Las consultas de cierre filtran por organización y fecha; las escrituras usan bloqueo de fila. Crear simultáneamente el mismo cierre devuelve un conflicto recuperable.
- sales y sale_items guardan Decimal/Numeric(12,2). El detalle mantiene nombre/código históricos y precio enviado; nunca consulta precios nuevos para reescribir ventas previas.
- cash_closures guarda grupos JSON validados con strings decimales (consultables en PostgreSQL), total contado y total del sistema. No se usan números float en contratos ni cálculos de negocio.
- Migración versionada: Alembic `0004_cash` (tabla), `0007_revisions` (columna `revision`) y `0010_closure_history` (eventos), mediante [MIGRACIONES.md](MIGRACIONES.md). El SQL de 20261017 se conserva como antecedente; no ejecutarlo manualmente. No se aplicó a producción en esta tarea.

## Permisos

| Permiso | Empleado | Encargado | Admin |
|---|---|---|---|
| org:products:read (consulta del catálogo) | Según permisos explícitos | Según permisos explícitos | Sí |
| org:sales:create | Sí | Sí | Sí |
| org:sales:read | No | Sí | Sí |
| org:closures:manage | No | Sí, mediante ENCARGADO_EXTRA | Sí |
| Reabrir | No | No | Sí, por rol |

ROLE_EXTRAS es idéntica en app/permissions.py y src/utils/permissions.ts: admin recibe todas las capacidades de aplicación; member recibe sales:create; encargado recibe sales:create, sales:read y closures:manage además de products:manage, prices:edit y export:register. Los permisos explícitos existentes se conservan. Reabrir y administrar miembros exige org:admin; no se infiere de un permiso de cierre. Caja se puede abrir con products:read o sales:create.

No hace falta crear estos permisos nuevos en Clerk. No se modificaron permisos ni roles de Clerk de producción. El rol encargado es local y requiere la respuesta del backend; no se lo deduce de un token member. PermissionsProvider repite /me/permissions al cambiar usuario, organización o rol, ignora respuestas anteriores y muestra un aviso con reintento si la consulta falla. Admin y empleado pueden vender mientras esperan esa respuesta.

## Diagnóstico del bloqueo y espaciado

Antes de corregir, una reproducción HTTP aislada (SQLite en memoria, identidad admin de organización de prueba sin permisos Clerk) devolvió /me/permissions 200 con los tres permisos de Caja y POST /sales 201. En cambio, la función usada por el frontend devolvía canCreateSales=false sin respuesta del servidor. Esto confirma la discrepancia local; no prueba qué versión está desplegada en el VPS ni reemplaza una sesión real de Clerk.

El espaciado compartido usa --page-gutter, --card-padding, --section-gap y --form-gap, derivados de la escala base 4:

| Ancho | Gutter | Tarjeta | Secciones | Formularios |
|---|---|---|---|---|
| >1050 | 32 | 24 | 24 | 16 |
| ≤1050 | 24 | 20 | 20 | 12 |
| ≤760 | 20 | 16 | 20 | 12 |
| ≤470 | 16 | 16 | 16 | 12 |

Se aplican a Productos, Faltantes, Equipo, Caja y modales. El calculador deja de ser una tarjeta anidada; se reducen bordes secundarios y los pagos rápidos se distribuyen en una grilla sin scroll horizontal. Se conservan avisos de error, restricciones del rol y contadores de límites del catálogo porque comunican estados o validaciones, no instrucciones de botones.

## Verificación de esta ampliación

- npm run lint y npm run build.
- npm run test:frontend: 78 pruebas aprobadas; incluye demora/error de permisos, cambio de organización, matriz por rol, líneas manuales, restauración, dinero exacto, diferencias, lector en diálogo y adaptador HTTP con reintentos.
- Backend: 176 pruebas aprobadas; suite con SQLite, incluyendo admin de organización nueva y empleado vendiendo sin permisos Clerk, empleado sin historial/cierre, encargado con cierre pero sin reapertura, idempotencia, aislamiento y snapshots.
- La suite backend omite 5 pruebas que requieren configuración adicional; no se verificó la migración ni concurrencia real contra PostgreSQL.
- **No verificado visualmente:** capturas antes/después a 375, 768, 1050 y 1440 px en claro y oscuro. El inventario de la herramienta devuelve apps y browsers vacíos; no se generaron capturas ni se certifica ausencia de desbordes. Tampoco se verificaron cámara/lector físicos ni una sesión autenticada de producción. Los comandos de diagnóstico/despliegue están en docs/VPS_COMMANDS.md y requieren autorización antes de ejecutarlos en producción.

## Fotografías de confirmación y reapertura (07/11/2026)

`cash_closures` sigue siendo el estado actual, con una fila por organización y
fecha. `cash_closure_events` es un historial separado: cada confirmación agrega
un evento `confirmed` con grupos de importes, total contado, total del sistema,
diferencia, estado, fecha de confirmación y revisión resultante. Actor y fecha del
evento provienen del servidor, no del payload. La fotografía JSON es independiente
del borrador mutable y utiliza importes decimales como strings.

Reabrir agrega un evento `reopened` y deja la fila actual en borrador; no borra ni
actualiza ninguna fotografía anterior. Su snapshot registra el estado reabierto
con los totales guardados de la confirmación anterior, sin recalcular ventas. La
respuesta habitual del borrador sí muestra las ventas actuales, como antes.
Guardar un borrador no crea eventos de confirmación: puede haber saltos entre las
revisiones del historial. La próxima confirmación toma otra foto independiente.

Estado y evento se confirman en la misma transacción, bajo el bloqueo/revisión
existente. La unicidad `(organization_id, date, revision)` impide dos eventos de
la misma transición. Los reintentos reconocidos no agregan eventos ni revisiones.
Para reconocer un reintento de reapertura ahora se comprueba el evento `reopened`;
un simple guardado de borrador no puede confundirse con una reapertura exitosa.
No existen endpoints para editar o borrar eventos. La inmutabilidad corresponde a
las operaciones de la aplicación; no protege contra un administrador con SQL directo.

La consulta de historial exige `org:closures:manage`, igual que el cierre actual:
admin y encargado pueden inspeccionarlo; sólo admin puede reabrir. Siempre filtra
organización autenticada y fecha. Devuelve una lista ordenada por revisión, paginada
con `after_revision` exclusivo (0 inicialmente) y `limit` entre 1 y 500 (100 por
defecto). Sin eventos responde `[]`, también si sólo hay datos de otra organización.
Cada elemento incluye `id`, `kind`, `actor_id`, `occurred_at`, `revision`, `snapshot`.
No escribe ni bloquea filas. La pantalla permite desplegar cada fotografía y cargar
más; al cambiar fecha o revisión actual vuelve a consultar el historial solicitado.
Los contratos existentes de guardar, confirmar, reabrir y leer el actual se conservan.

La migración `0010_closure_history` guarda un evento `legacy` por cierre existente,
confirmado o borrador. Es sólo el estado encontrado al migrar: actor desconocido,
fecha del evento igual a la migración; conserva `confirmed_at` si aún existe. No
lo presenta como una confirmación nueva ni reconstruye confirmaciones/reaperturas
perdidas. Un borrador legado no permite inferir cuántas veces fue confirmado.

Validación local: 28 pruebas focalizadas de caja/historial aprobadas; suite completa
sin PostgreSQL: 244 aprobadas, 69 omitidas y 14 subtests aprobados. Frontend: 96
aprobadas; lint y build correctos. La comparación de fecha del test SQLite reconoce
que ese motor pierde la zona horaria al recargar; la comparación exacta se exige en
las pruebas PostgreSQL. Docker no pudo iniciar (también confirmado por el usuario):
no se ejecutaron migración ni concurrencia reales. No se probó la pantalla en un
navegador real. Ver MIGRACIONES.md y PLAN_SANEAMIENTO.md antes de desplegar.
