# Pedidos a proveedores

La sección Pedidos permite altas, edición, anulación con confirmación, recepción,
pagos, calendario mensual (lista en pantallas pequeñas) e informes semanales/mensuales.
Los importes HTTP son strings decimales; SQL usa Numeric(12,2), Python Decimal y
el frontend centavos BigInt. Las barras SVG incluyen valores y porcentajes en texto:
no se agrega una dependencia para tres comparaciones simples.

## Criterios del informe

- Gastado significa compra comprometida según fecha del pedido, no flujo de caja.
  Reprogramar la entrega no mueve el gasto entre períodos ni lo cuenta dos veces.
- Un pedido fechado en domingo se imputa al lunes siguiente. Las semanas son lunes
  a sábado; los meses incluyen sólo los días imputables de ese mes. Las semanas que
  cruzan un mes muestran únicamente el tramo incluido en el mes seleccionado.
- Pagado y adeudado reflejan el estado actual: editar o anular modifica los totales
  del período del pedido. El historial y los movimientos de pago se consultan por separado.
- La alerta del sábado se calcula al vencer una entrega pendiente y se conserva
  al editar o recibir el pedido. Permanece después de recibirlo. Muestra la fecha original y el contador acumulado actual,
  no una fotografía histórica del contador. Anular excluye su alerta operativa, pero conserva los cierres en el historial.
- La plata lista incluye deudas según llegada prevista, incluso entregas recibidas
  aún sin pagar. Las deudas recibidas de días anteriores se muestran por separado.
- No se calcula ganancia bruta: las compras no son costo de mercadería vendida,
  las ventas registradas pueden ser parciales y los cierres pueden incluir otros
  cobros. El contrato deja `income` y `estimated_profit` en null, con `income_note`.
  Para habilitarlo hay que conciliar ventas completas, inventario y pagos; nunca
  sumar ventas y cierres como dos fuentes independientes de ingreso.

## Calendario y permisos

`is_business_day` en backend y `isBusinessDay` en frontend centralizan los domingos.
La fecha civil se obtiene en America/Argentina/Buenos_Aires. La llegada original
es inmutable; la llegada real se registra al marcar recibido. No se puede registrar
una llegada real en domingo. Las fechas originales de pedido pueden ser domingo.

Al consultar pedidos o informes, el servidor proyecta el calendario en copias
independientes de las filas, usando una sola fecha civil para toda la respuesta.
Los GET no hacen DML, flush, commit ni SELECT FOR UPDATE. La llegada prevista y
el contador devueltos incluyen el avance de los pendientes al día hábil actual
o siguiente, aunque ese avance todavía no esté materializado en la base.
Sábado→lunes cuenta una reprogramación. Repetir una consulta no acumula avances.
Una reprogramación manual también suma uno. Un domingo legado se trata como lunes
sin sumar una transición por el día cerrado.

`calendar_state` es el cálculo puro compartido por lecturas y escrituras.
`reschedule` materializa su resultado únicamente dentro de las mutaciones,
con el pedido bloqueado: **antes** de editar fechas o registrar/revertir una
entrega se conservan los avances y cierres vencidos. Después se aplica el cambio
del usuario y se normaliza otra vez. Crear también normaliza el calendario.
Anular conserva el pedido y sus cierres; los excluye de las vistas operativas.
La concurrencia de escrituras utiliza bloqueos de PostgreSQL; SQLite se usa sólo
en pruebas. Una lectura usa la foto de su SELECT y no bloquea ediciones/recepciones.

Administradores crean, editan, anulan, registran pagos y ven informes/historial (require_admin). Empleados y
encargados reciben `org:orders:read` y `org:orders:deliver` como extras del rol:
pueden consultar importes/entregas, mantener un pedido pendiente y marcarlo recibido.
Sólo administradores pueden revertir una entrega. No hace falta configurar permisos
nuevos en Clerk. Toda consulta se limita a organization_id y las búsquedas por ID
usan get_owned; otra organización recibe 404.

## Concurrencia: revisiones

Cada pedido tiene `revision` (empieza en 1). Editar, registrar o revertir una
entrega y anular exigen la revisión que vio el operador. El servidor bloquea
la fila y recién entonces compara: si no coincide responde **409** sin aplicar
ningún cambio, con `detail = { code: "revision_conflict", message,
current_revision, current }`, donde `current` es el pedido vigente. Un pedido
anulado devuelve 409 y no admite cambios; un ID inexistente o ajeno responde 404.

Toda escritura del usuario que cambia el pedido incrementa la revisión. Marcar
como recibido un pedido ya recibido (o «No llegó» uno pendiente) no cambia nada
ni la incrementa, pero igual exige la revisión vigente. La reprogramación
automática al consultar **no** la incrementa: es una proyección sin persistencia
del calendario, cuyo cálculo también se aplica en cada escritura; si la incrementara,
cada formulario abierto antes de medianoche fallaría sin cambios humanos.

El formulario conserva el borrador ante un conflicto, muestra las diferencias
campo por campo con los datos actuales y exige una decisión explícita:
descartar el borrador y cargar lo actual, o mantenerlo sobre la revisión actual
(y volver a guardar). Nunca se reintenta ni se fusiona automáticamente. Para
entrega, pago y anulación no hay borrador: se explica el conflicto y se recarga la lista.

## Contrato y despliegue

- GET /orders?expected_from=YYYY-MM-DD&expected_to=YYYY-MM-DD: sólo lectura;
  ventana obligatoria (hasta 63 días) sobre la llegada prevista proyectada;
  pedidos activos con vencimientos y contadores calculados a la fecha de
  consulta; incluye `revision` persistida y `cancelled_at`. Desde el 07/11/2026
  ya no acepta `state` (ver los límites de consulta abajo).
- GET /orders/summary: panel agregado en SQL (llegan hoy, plata a tener lista en
  los próximos 6 días hábiles, deudas de entregas anteriores, cantidad de anulados).
- GET /orders/cancelled?page=&page_size=: anulados paginados, más recientes primero.
- GET /orders/period?start=&end=&page=&page_size=: detalle paginado del informe (admin).
- GET /orders/suppliers: nombres usados, deduplicados por trim, minúsculas y acentos.
- POST /orders: crear o recuperar (201), sin revisión esperada; `client_id` UUID
  y `order_date` explícitos obligatorios. Ver idempotencia abajo.
- PUT /orders/{id}: reemplazar los datos editables, conservando fecha original;
  body con `expected_revision` obligatorio.
- PATCH /orders/{id}/delivery: `{ "delivered": true | false, "expected_revision": n }`.
- POST /orders/{id}/pay: confirmar pago completo con `{ "expected_revision": n }` (200).
- POST /orders/{id}/cancel: anular con `{ "expected_revision": n }` (200).
- DELETE /orders/{id}?expected_revision=n: compatibilidad; ahora anula (204), nunca borra.
- GET /orders/{id}/history?after_sequence=0&limit=100: eventos inmutables, sólo admin.
- GET /orders/payments?start=YYYY-MM-DD&end=YYYY-MM-DD: movimientos registrados, sólo admin.
- GET /orders/reports?period=week|month&date=YYYY-MM-DD: sólo lectura; totales
  (agregaciones SQL), `order_count`, reparto por medio/facturación/proveedor,
  semanas y alertas de sábados. El detalle se pide a /orders/period.

Modelo en `backend/app/models/order.py`, contrato en `backend/app/schemas/order.py`.
El SQL `backend/migrations/20261022_add_orders.sql` es un antecedente histórico.
La tabla se incorpora mediante Alembic (revisión `0005_orders`; `revision` en
`0007_revisions`; claves de creación en `0008_order_idempotency`; historial y pagos
en `0009_order_history`); seguir
[MIGRACIONES.md](MIGRACIONES.md) antes de iniciar la API. El arranque sólo verifica
el esquema.

Pruebas: `python -m pytest tests/test_orders.py` desde backend (contrato HTTP en
SQLite), `tests/test_concurrency_postgres.py` con PostgreSQL descartable (carreras
reales con dos sesiones; ver [MIGRACIONES.md](MIGRACIONES.md)), y
`npm run test:frontend`, `npm run build`, `npm run lint` desde la raíz.

## Idempotencia de creación

El cliente genera un UUID por intento lógico. El servidor toma la organización
del contexto autenticado, nunca del body. La tabla `order_creations` tiene clave
primaria `(organization_id, client_id)`, `order_id` y una huella SHA-256 del
contenido validado inicial. Pedido y clave se confirman en una sola transacción;
una carrera por la clave revierte también el pedido del perdedor.

- Igual clave y contenido: 201 con la misma identidad, en su estado actual.
  No vuelve a persistir la creación, la entrega ni la reprogramación; presenta
  el calendario calculado como los GET. Editar,
  recibir o reprogramar después no cambia la huella original.
- Igual clave y otro contenido válido: 409 con
  `detail = { code: "idempotency_conflict", message }`.
- Pedido anulado: la clave sigue asociada al mismo pedido y el reintento devuelve
  su identidad con `cancelled_at`; nunca lo reactiva ni crea otra fila.
- Pedido eliminado físicamente antes de la anulación auditable: se conserva la clave, sin FK. Reenviar
  su contenido original responde 409 `order_deleted`, sin recrearlo. Esta
  conservación fue confirmada expresamente por el usuario.
- Otra organización puede usar el mismo UUID independientemente.
- Nueva creación: UUID nuevo, aunque los datos coincidan con un pedido previo.

La equivalencia usa los defaults y la normalización del DTO: proveedor con trim,
dinero con dos decimales y reparto efectivo/MP completo. No se ignoran notas,
fechas, mayúsculas ni acentos del proveedor. Importes HTTP con punto decimal;
`order_date` es obligatorio en altas para que un reintento no dependa del reloj.
Los pedidos históricos no reciben claves inventadas ni se deduplican por contenido.

El borrador se guarda en `sessionStorage`, convención de caja, bajo
`order-create:v1:<usuario>:<organización>`. Se restaura al volver a Pedidos o abrir
Nuevo pedido; cerrar el formulario lo conserva. Antes de enviar se persiste
sincrónicamente el UUID y el payload normalizado, marcado como enviado. Si falla
la red, la lectura de la respuesta o hay un error ambiguo, los campos quedan
bloqueados y «Reintentar creación» envía exactamente ese intento. Una recarga
restaura el mismo estado. No se permite enviar si no se puede guardar el intento.
Un rechazo inicial 400/401/403/422 permite corregir; uno posterior a una respuesta
incierta no desbloquea ni cambia la clave. Un 409 nunca provoca un UUID nuevo
automático. `order_deleted` permite iniciar explícitamente otro pedido.

Tras éxito se elimina el borrador guardado y el próximo pedido genera otro UUID.
`sessionStorage` conserva recargas y navegación en la misma pestaña; no promete
recuperación tras cerrar la pestaña o borrar los datos del navegador. Los borradores
de edición conservan el comportamiento anterior, sin persistencia adicional.

No purgar order_creations: habilitaría duplicados tardíos.

## Calendario calculado y alertas conservadas

La fila guardada es el último punto de partida materializado: `expected_date`,
`reschedule_count` y `missed_closures`. Una lectura calcula desde ese punto hasta
hoy, sin cambiarlo. No se agregan columnas ni cambia el formato de respuesta.
`original_expected_date` siempre conserva el valor inicial. Los informes imputan
compras por `business_day(order_date)` y muestran el estado actual de pago/entrega;
consultar un período pasado no reconstruye una foto contable de aquel momento.

Los cierres de sábado vencidos aún calculables se combinan con los ya guardados.
Mientras un pedido permanece pendiente, se pueden volver a calcular incluso si
nadie consultó durante semanas. Antes de que una escritura reemplace su fecha
o entrega, el mismo cálculo materializa esos cierres en `missed_closures` dentro
de la transacción. Así sobreviven a una recepción o reprogramación futura.
Un pedido recibido no genera nuevos cierres por el mero paso del tiempo.
Se conservan las alertas anteriores al cambio; los eventos nuevos registran la
materialización, sin atribuir una escritura a cada día transcurrido.

Ejemplo: previsto sábado 17/10, consultado domingo 25/10 → llegada calculada
lunes 26/10, siete reprogramaciones y alertas 17/10 y 24/10. La fila sigue igual.
Al recibirlo el 26/10, esos valores y alertas se guardan junto con la recepción.
Si en lugar de recibirlo se mueve manualmente al 03/11, se guarda además una
reprogramación manual; las dos alertas de octubre siguen disponibles.

La alternativa de un scheduler o un endpoint que deba llamarse diariamente
agregaría coordinación innecesaria: los avances son deterministas desde el último
punto guardado. La persistencia se necesita cuando una escritura va a cambiar
ese punto, y se hace allí. No hay nuevos jobs, endpoints ni migraciones.

Para consumidores SQL: los campos persistidos pueden ir detrás de los mostrados
por la API. Usar la proyección para consultar el calendario actual; no ejecutar
una sincronización como efecto de un GET. Desde el 07/11/2026 las lecturas
ya no cargan el historial: ventana, panel e informes agregan en SQL con la misma
proyección (ver ARQUITECTURA.md). No se cambió el aislamiento ni los permisos existentes.

## Trazabilidad y pagos explícitos

Son tres conceptos separados:

- **Estado actual:** `orders` contiene los datos vigentes; las lecturas proyectan el
  calendario. Los informes semanales/mensuales son compras comprometidas por fecha
  del pedido y estado actual, no fotos históricas ni movimientos de caja.
- **Historial:** `order_events` conserva snapshots `before`/`after`, tipo de operación,
  actor autenticado y fecha del servidor. La secuencia por pedido ordena los cambios;
  no depende de diferencias entre timestamps. Registra creación, edición, recepción,
  reversión, pago, anulación y materialización de calendario cuando corresponda.
- **Movimientos de pago:** `order_payments` registra la confirmación explícita del
  administrador de un pago completo, con importe y reparto congelados. No ejecuta
  transferencias bancarias ni prueba una operación bancaria externa. La fecha es la
  del registro en el servidor; nunca se infiere de la fecha del pedido o su recepción.

Decisiones confirmadas por el usuario: crear exige `payment_status=debt`; una
edición no registra pagos y no puede alternar deuda/pagado. El pago se confirma
mediante `POST /orders/{id}/pay` con la revisión observada. Se registra una sola vez
por organización/pedido. No hay pagos parciales, devoluciones ni fecha retroactiva.
Un pedido pagado no permite cambiar total, medio o reparto, volver a deuda ni
anularse; sí admite cambios no financieros y las reglas existentes de recepción.
Estas restricciones también se aplican a pedidos legados que figuran pagados.

La fila se bloquea por organización/ID antes de validar revisión y reglas. Estado,
evento y pago (si corresponde) se confirman en una única transacción. Un fallo al
guardar el evento revierte la operación. Dos acciones sobre la misma revisión no
pueden registrar dos movimientos. Un reintento con revisión anterior recibe 409:
el cliente debe recargar y consultar el historial, sin repetir automáticamente.
Los eventos y pagos no tienen operaciones HTTP de modificación o borrado. Esto no
pretende impedir intervenciones SQL de un administrador de base de datos.

Anular conserva fila, alertas previas, eventos y clave de creación; congela el
calendario y rechaza nuevas mutaciones. No permite reactivar. Listados, proveedores
e informes operativos excluyen anulados; `GET /orders/cancelled` (paginado,
desde el 07/11/2026; antes `GET /orders?state=cancelled`) permite consultarlos con
el permiso de lectura existente. El historial
requiere administrador, incluso para anulados. Repetir una creación idempotente
anulada recupera el mismo pedido con `cancelled_at`; nunca lo recrea. El alias
DELETE ahora anula y mantiene su respuesta 204.

`GET /orders/{id}/history` devuelve páginas ordenadas por `sequence`, con
`after_sequence` exclusivo (0 inicialmente) y `limit` entre 1 y 500 (100 por defecto).
Los snapshots permiten reconstruir los estados persistidos desde el primer evento;
los avances diarios calculados se reconstruyen con las reglas de calendario, no
con eventos ficticios por cada día. La interfaz muestra historial y pedidos anulados.

`GET /orders/payments?start=YYYY-MM-DD&end=YYYY-MM-DD` es un informe histórico de
pagos registrados, sólo para administradores y su organización. Incluye ambos días
civiles de Buenos Aires; rechaza rangos invertidos. `after_id` exclusivo y `limit`
1–500 paginan los movimientos. `total`, `cash` y `mp` suman todo el período, no sólo
la página. Cada movimiento contiene pedido, actor, fecha, importe, medio y reparto.
Este informe está disponible por API; no se agregó una pantalla agregada de pagos.

La migración 0009 crea un único evento `legacy` por pedido existente: actor null,
`before` null y fecha del servidor al migrar. Su `after` es el estado encontrado,
no evidencia de quién lo creó o cuándo se recibió/pagó. Los pagados legados no
crean movimientos; por eso el informe de pagos puede diferir del total actualmente
pagado. Los pedidos borrados antes de esta migración no pueden recuperarse.

Desplegar backend y frontend compatibles de forma coordinada; un cliente que
crea directamente pagado recibe 422 y uno que alterna el estado al editar, 409.
## Límites de consulta y agregaciones

### Pedidos

- `GET /orders?expected_from=YYYY-MM-DD&expected_to=YYYY-MM-DD` (**obligatorio**,
  hasta 63 días): activos cuya llegada prevista *proyectada* cae en la ventana,
  ordenados por esa fecha e id. El calendario pide su mes. Más de 5.000 pedidos
  en la ventana: 422. Ya no acepta `state`.
- `GET /orders/summary`: panel calculado en SQL sobre todos los activos:
  `due` (pendientes que llegan hoy, con detalle), `ready` (deuda en efectivo/MP
  de los próximos 6 días hábiles), `overdue` (`count`, `cash`, `mp` de recibidos
  con deuda y llegada anterior a hoy) y `cancelled_count`. Reemplaza los cálculos
  que hacía el cliente sobre el historial completo, con las mismas reglas.
- `GET /orders/cancelled?page=&page_size=` (1–100): `{ items, total, page, page_size }`,
  más recientes primero. Reemplaza `GET /orders?state=cancelled`.
- `GET /orders/reports`: mismos totales, semanas, proveedores y alertas, ahora
  con agregaciones SQL; **ya no incluye `orders`** y agrega `order_count`.
- `GET /orders/period?start=&end=&page=&page_size=` (admin, período ≤ 32 días):
  detalle paginado de los pedidos imputados al período (fecha del pedido, id).
- `GET /orders/suppliers`: igual resultado; agrupa en SQL.

La proyección de calendario sigue en `services/orders.calendar_state`. En SQL se
usa la fecha proyectada *cruda* (`CASE` pendiente vencido → día hábil de hoy) y
los límites `raw_from`/`raw_to` traducen rangos de días hábiles (domingo → lunes)
a rangos sobre la columna, para usar índices sin replicar el calendario.
