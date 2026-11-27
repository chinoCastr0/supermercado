# Caja

Caja registra ventas y permite consultar precios, ver ventas por fecha y guardar o confirmar el cierre diario. No descuenta stock. Anulaciones y devoluciones quedan fuera de esta etapa.

## Venta y consulta

- El encabezado reúne «Consultar precio» y «Nueva venta». La columna de productos ordena nombre opcional, lector, carga manual de productos sin código, feedback y detalle con precio, cantidad, subtotal y acción «Quitar». La venta vacía invita a escanear o cargar un producto manual.
- Desktop y tablet muestran productos y cobro en dos columnas, con el cobro sticky. El panel sigue el orden total, pago, importes rápidos («Justo» primero), vuelto/faltante y «Finalizar venta»; debajo del botón explica qué falta cuando está deshabilitado. En celular el panel es fijo: total, vuelto/faltante y finalizar permanecen visibles; el ingreso del pago tiene scroll independiente e importes rápidos plegables. Se reserva la altura real del panel al final de los productos y se adapta al área visible del teclado.
- Con líneas en el carrito, la columna de productos permite un nombre opcional de hasta 80 caracteres, inmediatamente arriba del lector de código. Se limpia al quitar la última línea, vaciar o finalizar con éxito; queda bloqueado durante envíos y reintentos inciertos. Enter no finaliza, F2 sigue enfocando el pago y Esc conserva su función. El lector restaura el nombre previo a una ráfaga y procesa el código como escaneo.
- El nombre es texto libre del cajero, no identidad: no altera cajero, totales ni cierres. Se muestra en el historial cuando existe; no se edita después, no se busca ni filtra por nombre y no se imprime en tickets.

- Cada línea tiene un `lineId` UUID. Los productos se fusionan por `productId` y conservan el primer precio; las líneas manuales nunca se fusionan. La descripción manual vacía se guarda como «Producto manual».
- Importes positivos normalizados con `normalizeMoneyInput`; cálculos con centavos BigInt. Cantidades enteras positivas. El backend aplica además sus límites de cantidad, tamaño del detalle y Numeric(12,2), rechazando desbordes.
- «Consultar precio» abre Modal. Un único handler dirige el lector a venta o consulta. El hook permite expresamente el diálogo marcado de consulta; otros diálogos conservan su protección. Cámara y teclado reutilizan el mismo destino. En venta y consulta, Cámara sólo se ofrece en tablet y celular (hasta 1050px); se oculta con CSS en desktop (desde 1051px).
- F2 enfoca el pago y Esc limpia el código o cierra consulta. Se quitaron las leyendas visibles de atajos y el botón «Aplicar pago». Enter al escribir un pago no envía ni confirma nada; una ráfaga del lector terminada en Enter conserva su comportamiento de escaneo. «Finalizar venta» requiere un pago válido mayor o igual al total: vacío, inválido o insuficiente impide finalizar y muestra qué falta. «Justo» y los importes rápidos completan el pago; vacío pide ingresarlo sin mostrar vuelto cero. El envío exige un importe explícito y el backend sigue recalculando y validando; los reintentos conservan el pago del borrador.
- Se conserva el borrador por usuario y organización en sessionStorage con líneas, pago, nombre opcional, clientId y estado de envío. La incorporación del nombre es una migración trivial: los borradores válidos previos se aceptan sin nombre y mantienen su clientId y bloqueo; los formatos antiguos incompatibles siguen descartándose.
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

- POST /sales acepta `name: string | null` opcional: hace trim, convierte vacío o espacios en null, limita el resultado a 80 caracteres y rechaza controles Unicode (categoría Cc, incluso antes del trim) con 422. GET /sales incluye `name` en cada venta. La idempotencia por organización/clientId devuelve la venta original con su nombre, aunque un reintento envíe otro.
- `0013_sale_name` agrega `sales.name VARCHAR(80) NULL` mediante SQL congelado, manifest y contrato de esquema; las ventas existentes quedan sin nombre.
- POST /sales: transacción de venta y detalle, unicidad (organization_id, client_id), recálculo de subtotales/total/pago/vuelto y validación del producto con get_owned.
- GET /sales?date=YYYY-MM-DD&page=1&page_size=50: `total` y `count` del día completo (SUM/COUNT en SQL) y la página pedida de ventas con su detalle (1–200 por página, más recientes primero). Sin fecha usa America/Argentina/Buenos_Aires. El total de ventas de los cierres también se calcula con SUM en SQL.
- GET /cash-closures/{date}: consulta, incluida `revision` (0 si no existe).
- PUT /cash-closures/{date}: `{ amounts, expected_revision }`; guarda el borrador.
- POST /cash-closures/{date}/confirm: `{ amounts, expected_revision }`; guarda y confirma esos importes atómicamente.
- POST /cash-closures/{date}/reopen: `{ expected_revision }`; exclusivo de org:admin.
- GET /cash-closures/{date}/history?after_revision=0&limit=100: fotografías históricas, con el mismo permiso `org:closures:manage` de la consulta actual.
- Las consultas de cierre filtran por organización y fecha; las escrituras usan bloqueo de fila. Crear simultáneamente el mismo cierre devuelve un conflicto recuperable.
- sales y sale_items guardan Decimal/Numeric(12,2). El detalle mantiene nombre/código históricos y precio enviado; nunca consulta precios nuevos para reescribir ventas previas.
- cash_closures guarda grupos JSON validados con strings decimales (consultables en PostgreSQL), total contado y total del sistema. No se usan números float en contratos ni cálculos de negocio.
- Migración versionada: Alembic `0004_cash` (tabla), `0007_revisions` (columna `revision`) y `0010_closure_history` (eventos), mediante [MIGRACIONES.md](MIGRACIONES.md). El SQL de 20261017 se conserva como antecedente; no ejecutarlo manualmente.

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

## Fotografías de confirmación y reapertura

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
