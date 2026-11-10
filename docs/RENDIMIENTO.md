# Crecimiento: paginación, agregados, carteles y bloqueos (07/11/2026)

Resuelve los hallazgos 8 (descargas completas y agregaciones en memoria) y 9
(trabajo pesado en transacciones y orden de bloqueos) de
[PLAN_SANEAMIENTO.md](PLAN_SANEAMIENTO.md) para inventario, pedidos, ventas,
carteles e importación. Faltantes (`missingProducts.list`) sigue descargando
todas sus páginas: quedó fuera del alcance pedido.

No cambian las reglas de negocio: dinero exacto, importación increase-only,
historial de precios, snapshots de carteles, versiones esperadas, calendario e
imputación de pedidos, informes de estado actual, fotos de cierres, permisos y
aislamiento por organización.

## Contratos HTTP

Clientes anteriores (PWA en caché) reciben 422 en los GET cuyo contrato cambió:
desplegar backend, frontend y la migración 0012 juntos.

### Inventario

`GET /products/page?page=1&page_size=10&sort=updated-desc&print_status=all&search=`

- `page` ≥ 1, `page_size` 1–100, `sort` ∈ `updated-desc` (predeterminado),
  `name`, `price-asc`, `price-desc`, `relevance` (sin búsqueda equivale a `name`).
- Orden total y estable: cada criterio termina en `id` (descendente cuando el
  criterio es descendente). `name` usa la intercalación de PostgreSQL; antes el
  navegador usaba `localeCompare("es")` sobre lo descargado.
- Respuesta: `{ items, total, page, page_size, sort, summary: { total, pending } }`.
  `summary` cuenta el **conjunto filtrado completo** (búsqueda + estado) con una
  agregación `COUNT … FILTER`; no depende de la página. Una página posterior al
  final devuelve `items: []` con el total real (el cliente pide la última).
- Página, total e indicadores se leen en una única foto (REPEATABLE READ READ
  ONLY, ver `TenantStore.read_snapshot`).

`GET /products` se mantiene como búsqueda acotada (máx. 500, por relevancia) para
el selector de producto de referencia; la pantalla ya no lo recorre completo.

### Selección entre páginas y «seleccionar todos»

Definida en `src/utils/productSelection.ts`. Dos modos excluyentes:

| | Selección manual | «Seleccionar todos los pendientes» |
| --- | --- | --- |
| Qué guarda el cliente | Copia observada de cada fila marcada (id, `revision`, `label_version`) | Filtro vigente, cantidad informada por el servidor y exclusiones |
| Entre páginas / orden | Se conserva | Se conserva |
| Cambio de búsqueda o estado | Se conserva | Se descarta |
| Acciones | Cambiar precio, eliminar, marcar impreso/pendiente, generar carteles | **Sólo** generar carteles |
| Precondición enviada | Versiones observadas (sin cambios de contrato) | Ninguna: el lote congela qué se imprimió |

Seleccionar todos **no descarga IDs**: `POST /labels/generate` recibe
`{"selection": {"filter": {"search", "print_status"}, "sort", "exclude_ids"}}` y
el servidor resuelve, en un único SELECT, los pendientes del filtro (con estado
«impresos» el conjunto es vacío) menos los excluidos, en el orden pedido. El
conjunto se evalúa al generar: si alguien agrega pendientes entre la selección y
la generación, entran en el lote, y la vista previa informa la cantidad exacta
antes de confirmar. Máximo 20.000 carteles (422 `label_selection_too_large`);
vacío: 422 `label_selection_empty`. `product_ids` y `selection` son excluyentes.
Si ya había una selección manual, «Seleccionar todos» pide confirmación y la
reemplaza. Cambiar precios, borrar o marcar sin haber visto cada versión no se
habilita desde un filtro: es la regla vigente de precondiciones por producto.
Sin selección, «Generar carteles» equivale a «todos los pendientes» del filtro.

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

### Ventas y cierres

- `GET /sales?date=&page=1&page_size=50` (1–200): `total` y `count` son del día
  completo (SUM/COUNT en SQL); `sales` es sólo la página, con su detalle.
- El total de ventas de cierres (borrador y foto al confirmar) se calcula con
  `SUM` en SQL; no hidrata ventas ni ítems. Mismo límite de importe.

### Carteles

`POST /labels/generate` ya no bloquea productos ni renderiza dentro de la
transacción:

1. Un SELECT sin `FOR UPDATE` lee la selección (estado consistente del catálogo).
2. Se separan los códigos no representables y se insertan lote e ítems con los
   valores leídos; **commit**. La transacción dura sólo esas escrituras.
3. Se renderiza el PDF desde el snapshot, sin transacción abierta.

Si el render falla, el lote ya existe (`generated`) y la respuesta es 500
`{"code": "label_render_failed", "batch_id"}`. El cliente reintenta una vez
`GET /labels/batches/{id}/pdf` (mismo contenido, nunca un segundo lote). Una
edición durante el render no espera: la confirmación posterior compara versiones
y deja el producto como modificado.

`POST /labels/batches/{id}/confirm` ahora bloquea el lote y luego sus productos
por id ascendente (`populate_existing`): una edición en curso se espera y una
versión nueva nunca se marca impresa. Contrato de respuesta sin cambios.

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

## Índices (Alembic `0012_growth_indexes`)

| Índice | Consulta que lo justifica |
| --- | --- |
| `products (organization_id, last_updated, id)` | Página por actualización (recorrido hacia atrás) |
| `products (organization_id, name, id)` / `(…, price, id)` | Páginas por nombre y precio |
| `products (organization_id, last_updated, id) WHERE pendiente` | Conteo y página de pendientes |
| `orders (organization_id, expected_date) WHERE delivered IS FALSE AND cancelled_at IS NULL` | Pendientes vencidos (ventana, panel, alertas) |
| `orders (organization_id, cancelled_at, id) WHERE cancelled_at IS NOT NULL` | Anulados paginados |
| `sales (organization_id, date, created_at, id)` | Total/conteo del día y página ordenada |

Planes reales (`EXPLAIN ANALYZE`, 100.000 filas): página por actualización
*Index Only Scan Backward* 0,04 ms; página de ventas 0,04 ms; pendientes vencidos
*Index Scan* parcial 0,24 ms. El índice parcial de carteles se verificó con una
distribución realista (1 % pendiente, 100.000 productos): conteo 0,50 ms con el
índice vs 7,90 ms sin él; página de pendientes 0,17 vs 8,0 ms. Con 37 % de
pendientes (datos del benchmark) PostgreSQL elige correctamente un seq scan
(≈10 ms). La búsqueda por texto (`ILIKE '%…%'`) sigue sin índice: 157 ms de
petición con 100.000 productos; `pg_trgm` queda como opción (requiere extensión).

Migración: sólo `CREATE INDEX` en la transacción del runner (bloquea escrituras
mientras construye; segundos con estos volúmenes). No modifica filas. El ORM
declara los mismos índices; un esquema ORM de 0011 se reconoce y se actualiza.

## Mediciones

Script reproducible: `python -m scripts.benchmark_growth 1000 20000 100000`
desde `backend`, sólo contra PostgreSQL descartable (mismas salvaguardas que las
pruebas). Para cada N: N productos (1/3 pendientes), N pedidos en 730 días (2 %
anulados, 30 % recibidos recientes), N ventas de 3 ítems en 100 días. Mediana de
3 corridas por TestClient en proceso (incluye ~20–40 ms fijos por petición), pico
de memoria Python con tracemalloc. Antes: árbol de trabajo al iniciar la tarea,
con el mismo seed y escenarios equivalentes a lo que pedía la interfaz anterior.

PostgreSQL 17 en Docker Desktop (Windows), contenedor exclusivo con tmpfs. La
máquina tuvo carga variable: comparar peticiones, bytes, sentencias, memoria y
duración de transacciones/bloqueos; los milisegundos absolutos tienen ruido
(por ejemplo, el render aislado de 500 carteles midió entre 4,3 y 12 s en distintos
momentos posteriores, mientras que en la línea base toda la generación, render
incluido, tomó ≈2,1 s; el código de render no cambió). Por eso no se comparan
tiempos totales de carteles: lo que cambió es que el render ya no ocurre con
transacción abierta ni filas bloqueadas.

| Escenario | N | Antes | Después |
| --- | --- | --- | --- |
| Inventario (todos) | 1.000 | 3 peticiones, 228 KB, 106 ms | 1 petición, 2,4 KB, 38 ms |
| | 20.000 | 41 peticiones, 4,6 MB, 2,5 s | 1 petición, 2,4 KB, 49 ms |
| | 100.000 | 201 peticiones, 23,0 MB, 26,2 s | 1 petición, 2,4 KB, 51 ms |
| Inventario (pendientes) | 100.000 | 67 peticiones, 7,2 MB, 5,6 s | 1 petición, 2,3 KB, 64 ms |
| Pantalla de pedidos | 1.000 | 403 KB, 3,0 MiB, 95 ms | 8 KB, 0,2 MiB, 136 ms |
| | 20.000 | 8,1 MB, 59 MiB, 1,0 s | 131 KB, 0,8 MiB, 226 ms |
| | 100.000 | 40,5 MB, 297 MiB, 13,4 s | 653 KB, 3,9 MiB, 304 ms |
| Informe mensual (+1.ª página de detalle) | 20.000 | 364 KB, 32 MiB, 589 ms | 20 KB, 0,4 MiB, 284 ms |
| | 100.000 | 1,76 MB, 159 MiB, 3,1 s | 20 KB, 0,4 MiB, 760 ms |
| Ventas del día | 100.000 (1.000/día) | 542 KB, 11,8 MiB, 296 ms | 27 KB (50), 0,6 MiB, 76 ms |
| Cierre (borrador) | 100.000 | 7,8 MiB, 94 ms | 0,1 MiB, 68 ms |
| Carteles, 500 productos | 1.000 / 20.000 / 100.000 | filas bloqueadas 2,05 / 1,92 / 2,10 s (todo el render) | 0 s bloqueadas; transacción 0,33 / 0,41 / 0,64 s |
| Importación, 5.000 filas | 1.000 / 20.000 / 100.000 | bloqueo 7,9 / 11,5 / 9,6 s | bloqueo 5,1 / 7,3 / 5,3 s |

Observaciones:

- La pantalla de pedidos con 100.000 pedidos en dos años (≈4.100 por mes, carga
  de estrés) sigue trayendo el mes visible completo: es el contenido del
  calendario. Con volúmenes reales (decenas por día) son pocos KB.
- La importación bajó el tiempo bajo bloqueo, pero no lo eliminó: el costo
  restante es trabajo ORM por fila (validación de pertenencia, UPDATE en lotes
  fragmentados por columnas distintas). Lo esencial resuelto es el orden único,
  verificado con dos conexiones (ver pruebas). Optimizar ese tramo es trabajo
  aparte.
- El tiempo total de generar carteles está dominado por ReportLab (render), que
  ya no ocurre con transacción abierta ni filas bloqueadas.
