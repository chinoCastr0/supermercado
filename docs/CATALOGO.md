# Catálogo, precios y carteles

## Crear oferta

Desde **Editar producto ? Crear oferta**, complet? la promoci?n y las copias y
seleccion? **Agregar a la cola**. No se genera un PDF todav?a. Producto y texto
id?nticos (sin espacios extremos) se fusionan sumando copias; textos distintos
conservan entradas separadas. **Ofertas pendientes (N)** muestra el total de tickets.

La cola permite editar y guardar cada entrada, quitarla o vaciarla. Indica el total
de hojas (ceil(tickets / 4)). **Generar PDF** muestra un ?nico documento A4 apaisado,
2 ? 2, en orden y mezclando productos. Descargar o cerrar la vista previa conserva
la cola; solo **S?, se imprimieron** la vac?a despu?s de la pregunta
**?Se imprimieron las ofertas?**. Guard? las ediciones antes de generar.

Se persiste ?nicamente en localStorage, con clave `offer-queue:v1:<orgId>`.
AuthGate remonta al cambiar de organizaci?n. Un fallo de almacenamiento se informa;
no se simula un guardado ni se sobrescribe una cola ilegible. No se sincroniza entre
dispositivos. El PDF usa los datos actuales guardados del producto; el texto libre
no modifica el precio por kg/L/unidad, que se omite si falta presentaci?n.

`POST /offers/tickets` recibe:
`{ "items": [{ "product_id": 123, "promo_text": "2x1", "copies": 2 }] }`.
Admite de 1 a 100 entradas, promociones no vac?as de hasta 500 caracteres,
1?1000 copias por entrada y como m?ximo 1000 tickets totales. Devuelve
`application/pdf` y `Content-Disposition`. Requiere LABELS_PRINT y consulta cada
producto con get_owned y for_org. Un producto inexistente o ajeno devuelve 404;
un c?digo no representable devuelve 422. El detalle identifica `item_index`
(base cero), `product_id` y `message`; la UI marca la entrada y conserva la cola.
Los errores de esquema/l?mites devuelven 422. No se crean tablas, ofertas, lotes ni
se modifica el estado de impresi?n de productos. El endpoint singular fue retirado.

## Reglas que no deben romperse

Estas reglas son parte del dominio, no detalles de interfaz.

### 1. El dinero es decimal exacto

- PostgreSQL guarda `products.price` como `NUMERIC(12, 2)`.
- Python usa `Decimal`; no se usa `float` para cálculos monetarios internos.
- El frontend mantiene el precio como texto y compara centavos enteros; no lo
  convierte a `Number`.
- La API acepta formatos como `1234.56`, `1234,56`, `1.234,56` y `1,234.56`.
- Se rechazan valores ambiguos, no finitos o con más de dos decimales.
- La API serializa el precio como string decimal, por ejemplo `"1234.56"`.

La implementación canónica está en:

- Backend: `backend/app/money.py`.
- Frontend: `src/utils/money.ts`.

### 2. Una importación nunca reduce un precio

Para cada barcode del archivo se consulta y bloquea el registro correspondiente
antes de decidir. Todos los cambios se confirman juntos en una única transacción.

| Situación | Resultado |
| --- | --- |
| El barcode no existe | Se crea el producto con todos los campos válidos del archivo. |
| Precio importado mayor | Se actualiza únicamente `price`. |
| Precio importado igual | No se modifica el producto. |
| Precio importado menor | No se modifica el producto y el barcode se informa como preservado. |

Ejemplo:

```text
Guardado 5300 + importado 7000 -> queda 7000
Guardado 7000 + importado 6000 -> queda 7000
Guardado 7000 + importado 7000 -> queda 7000 sin escritura
```

En productos existentes, los valores importados de `name`, `weight`,
`weight_unit` y `last_updated` se ignoran siempre. Al aumentar el precio sólo
cambian además metadatos internos necesarios para auditoría, concurrencia y
estado del cartel.

La política se aplica en el backend (`backend/app/api/products.py`), por lo que
no depende de una casilla del frontend ni puede eludirse agregando parámetros a
la petición HTTP.

### 3. Las ediciones manuales detectan conflictos

Cada producto tiene un número `revision`. Un `PUT /products/{id}` debe enviar
`expected_revision`. El servidor bloquea la fila y devuelve HTTP `409` si otra
operación la modificó desde que el usuario abrió el formulario. El usuario debe
recargar y revisar el valor vigente antes de volver a guardar.

Una edición manual sí puede bajar deliberadamente un precio. Esta posibilidad es
distinta de la importación automática y requiere trabajar sobre la revisión
vigente.

### 4. Cada cambio de precio deja historial

`product_price_changes` registra:

- producto y barcode;
- precio anterior y precio nuevo;
- origen (`manual_create`, `manual_update`, `bulk_manual_update`,
  `import_create` o `import_update`);
- fecha del servidor.

El historial se consulta con `GET /products/{id}/price-history`. Es prospectivo:
no intenta reconstruir cambios ocurridos antes de que existiera esta tabla.

### 5. Un lote de carteles conserva lo que se imprimió

Al generar un PDF, cada elemento del lote guarda una copia de su posición,
barcode, nombre, precio, peso y unidad. `GET /labels/batches/{id}/pdf` reconstruye
el PDF desde esa copia, aunque el producto actual haya cambiado.

Los lotes históricos creados antes de incorporar snapshots se rechazan con HTTP
`409`, porque no es posible garantizar cuál era su contenido original.

## Flujo funcional de punta a punta

```text
Formulario / Excel / CSV
          |
          v
Validación de texto, barcode y Decimal
          |
          v
Reglas de creación, edición o importación
          |
          v
Transacción SQLAlchemy -> PostgreSQL NUMERIC(12,2)
          |
          +--> historial de precios
          +--> nueva versión de cartel pendiente
          |
          v
Respuesta API con precio decimal como string
          |
          +--> inventario React
          +--> snapshot y PDF de carteles
          +--> validación y exportación PRESUR1.DAT
```

## Modelo de datos

### `products`

| Campo | Función |
| --- | --- |
| `id` | Identidad interna y candidato a PLU. |
| `barcode` | Identificador único del producto. |
| `name` | Nombre visible y exportable. |
| `price` | `NUMERIC(12,2)`, positivo y exacto. |
| `weight`, `weight_unit` | Presentación opcional: `g`, `kg`, `ml`, `l` o `u`. |
| `revision` | Control optimista para evitar escrituras obsoletas. |
| `label_version` | Versión vigente de los datos visibles en el cartel. |
| `printed_label_version` | Versión confirmada como impresa. |
| `printed_at` | Fecha de confirmación del cartel vigente. |
| `last_updated` | Fecha administrada por el servidor. |

`printed` no es una columna: es verdadero cuando existe `printed_at` y
`printed_label_version == label_version`.

### `product_price_changes`

Historial append-only de precios. Conserva el barcode además del `product_id`
para que el evento siga siendo interpretable si el producto se elimina.

### `print_batches` y `print_batch_items`

Representan una generación de carteles y los productos incluidos. Cada item
guarda la versión visible y el snapshot inmutable usado para crear el PDF.

### `missing_products`

Lista operativa de productos que faltan reponer o comprar. Es independiente del
catálogo: ninguna operación sobre un faltante modifica `products`. `product_id`
es una referencia opcional y sin FK (igual que en el historial de precios), por
lo que un faltante puede existir sin producto cargado y sobrevive a su borrado.
`quantity` se guarda como texto para conservar expresiones como "media caja".
`status` es `pending` o `resolved`; al resolver se completa `resolved_at`.

## Importación de productos

La interfaz admite `.xlsx` y `.csv`. Los `.xls` antiguos deben convertirse a
`.xlsx`. `name` y `price` son columnas obligatorias para validar una fila; una
fila sin barcode se informa como omitida.

| Dato | Encabezados reconocidos |
| --- | --- |
| Barcode | `barcode`, `codigo`, `codigo de barras`, `codigobarras` |
| Nombre | `name`, `nombre`, `producto`, `descripcion` |
| Precio | `price`, `precio`, `valor`, `importe` |
| Peso | `weight`, `peso`, `contenido`, `cantidad` |
| Unidad | `weightunit`, `unidad`, `unidadmedida`, `unidadpeso` |
| Fecha | `lastupdated`, `fecha`, `ultimaactualizacion` |

Ejemplo:

```csv
codigo,nombre,precio,peso,unidad,fecha
7790001000011,Arroz largo fino,"1.850,50",1,kg,04/09/2026
7790001000028,Gaseosa cola,2400,1.5,l,04/09/2026
7790001000035,Jabón blanco,950,200,g,04/09/2026
```

Detalles relevantes:

- Si el archivo repite un barcode, prevalece la última fila de ese archivo.
- Los barcodes numéricos se normalizan sin agregar `.0`.
- El peso puede escribirse como `500 g`, `1,5 l` o en columnas separadas.
- Para un producto nuevo se validan y cargan todos los campos disponibles.
- Para uno existente sólo se evalúa si el precio es mayor; ningún otro dato del
  archivo se copia.
- La selección de existentes se realiza con bloqueo de fila, en el orden global
  por id que usan también las operaciones masivas (ver docs/ARQUITECTURA.md). Un
  interbloqueo o bloqueo no disponible responde 409 `lock_conflict` sin cambios.
- La respuesta informa nuevos, existentes encontrados, precios aumentados,
  barcodes cuyo precio menor fue preservado y filas omitidas sin barcode.

## Búsqueda del inventario

El catálogo no distingue productos por actividad. Antes de iniciar esta versión
sobre una base existente, retirá la columna obsoleta con la migración explícita
versionada de [MIGRACIONES.md](MIGRACIONES.md).
El startup ya no elimina esa columna; se conservan todos los productos.

El buscador principal consulta `GET /products/page` después de 300 ms sin
nuevas pulsaciones. Búsqueda, estado, orden e indicadores se calculan en backend;
el frontend solicita una página, no descarga el conjunto completo.

Admite coincidencias parciales y case-insensitive por nombre, barcode textual y
presentación. Ejemplos válidos: `coca`, `coca zero`, `coca 500`, `coca 500 ml`,
`galletita 300 g`, `1.5l` y `1,5 l`. Cuando se detecta peso, se compara como
`Decimal` contra `weight`; si se incluye unidad también debe coincidir
`weight_unit`. No se convierten barcodes a números ni pesos a `float`.

Las coincidencias exactas de barcode se ordenan primero, luego los nombres que
comienzan con el texto buscado y finalmente las coincidencias parciales. El
endpoint separado `GET /products/by-barcode` conserva su coincidencia exacta y
sigue siendo el utilizado por el escáner.

## Edición manual

El frontend abre un producto con su `revision` actual. Al guardar, incluye esa
revisión como `expected_revision`. Un conflicto HTTP `409` significa que el
producto cambió entretanto y que debe recargarse antes de decidir qué valor
conservar.

Modificar barcode, nombre, precio, peso o unidad incrementa `label_version` y
devuelve el cartel al estado pendiente. Cambiar el precio agrega además una fila
al historial.

El cambio masivo utiliza un precio absoluto y conserva la `expected_revision` de
cada producto seleccionado. Antes de enviar muestra nombre, barcode, precio
actual y precio nuevo de todos los productos. Si una sola revisión está obsoleta,
el backend responde HTTP 409 y revierte el lote completo. Los productos que ya
tienen el precio solicitado no generan escrituras ni eventos de historial.

La eliminación masiva valida primero todos los IDs y se confirma en una única
transacción. Conserva el historial de precios y los snapshots de lotes con la
misma semántica que la eliminación individual.

## Carteles de precios

El PDF usa A4 vertical y una matriz fija de 3 × 8. Puede mostrar nombre, precio,
presentación, precio comparable y código de barras EAN-13, EAN-8, UPC-A, UPC-E o
Code 128 cuando el valor es representable.

Flujo operativo recomendado:

1. Seleccionar productos pendientes.
2. Generar el PDF.
3. Revisar visualmente el documento.
4. Imprimir.
5. Confirmar el lote sólo después de que la impresión física termine.

La generación bloquea los productos, toma snapshots y persiste el lote. La
confirmación compara `label_version` contra la versión capturada: los productos
modificados o eliminados posteriormente se informan y no se marcan por error
como impresos.

### Marcado manual y selecciones

`PUT /labels/status` recibe las versiones de cartel que vio el operador:

```json
{
  "products": [{ "id": 123, "expected_label_version": 4 }],
  "printed": true
}
```

La selección manual es **atómica: todos o ninguno**, tanto para marcar impreso
como para volver a pendiente. El servidor bloquea los productos de la organización
en orden de ID, verifica todas las versiones y recién entonces modifica el estado
en esa misma transacción. Se compara `label_version`, no la revisión general.

- Éxito: 200 `{ "updated_count": n }`.
- Algún contenido cambió: 409 con `detail.code = "label_version_conflict"`,
  mensaje y `conflicts` con ID, versión esperada y versión actual.
- Algún producto fue eliminado o no pertenece a la organización: 404 con
  `detail.code = "label_products_missing"` y `missing_product_ids`. Ambos casos
  son indistinguibles; no se exponen datos de otra organización. Si además hay
  versiones obsoletas, tiene prioridad este 404.
- IDs repetidos, versiones ausentes/no positivas o el contrato anterior con
  `product_ids`: 422. Se admiten entre 1 y 20.000 productos únicos.

Ante 409/404 no cambia ningún cartel. La interfaz conserva la selección, muestra
el mensaje y exige recargar y revisar antes de volver a confirmar. No reemplaza
versiones ni reintenta automáticamente. Un marcado con la versión todavía vigente
puede repetirse; actualiza la fecha del marcado sin cambiar el contenido ni sus
versiones. Un cambio posterior de contenido vuelve a dejar el cartel pendiente.

Esto no cambia la confirmación **por lote**: sigue usando las versiones de sus
snapshots y confirma las coincidencias, informando modificados y ausentes por
separado; desde el 07/11/2026 compara bajo bloqueo (lote y productos por id).
La selección puede abarcar varias páginas; «Seleccionar todos los pendientes» es
una selección por filtro que sólo genera carteles y la resuelve el servidor
(contrato de selección entre páginas abajo). No necesita versiones enviadas por el cliente. No se requiere migración
de esquema para el marcado manual; actualizar frontend y backend conjuntamente,
porque los clientes anteriores reciben 422.

## Exportación `PRESUR1.DAT`

Se exportan únicamente productos. El archivo contiene exactamente
20.000 registros de 58 bytes (`1.160.000` bytes en total).

Restricciones:

- Máximo de 20.000 productos.
- Barcode de hasta 15 bytes CP1252.
- Nombre validado para la caja y campo binario de 18 bytes CP1252.
- Sin caracteres de control ni caracteres incompatibles con CP1252.
- Precio positivo y representable como `float32` sin alterar sus centavos.
- IDs entre `0` y `19999` se usan como PLU si están libres; los demás reciben un
  hueco disponible.
- El peso se utiliza en carteles, pero no forma parte de este formato.

La exportación falla completa y explícitamente si algún producto no puede
representarse sin pérdida. No se genera un archivo parcialmente corrupto.

## API HTTP

Las rutas de FastAPI no llevan `/api`; ese prefijo sólo pertenece al proxy de
Vite.

| Método | Ruta | Función |
| --- | --- | --- |
| `GET` | `/health`, `/health/live` | Proceso vivo, sin consultar dependencias. |
| `GET` | `/health/ready` | Conexión PostgreSQL y revisión Alembic esperada; 503 genérico ante fallo. |
| `GET` | `/products` | Búsqueda acotada (máx. 500) por relevancia; acepta `search`, `print_status`, `skip` y `limit`. |
| `GET` | `/products/page` | Página ordenada en servidor con `total` e indicadores del filtro completo (`page`, `page_size`, `sort`, `print_status`, `search`). |
| `POST` | `/products` | Crea un producto y su primer evento de precio. |
| `GET` | `/products/by-barcode?barcode=...` | Busca el barcode textual exacto. |
| `GET` | `/products/{id}` | Obtiene un producto. |
| `GET` | `/products/{id}/price-history` | Devuelve el historial de precios. |
| `PUT` | `/products/{id}` | Edición manual con `expected_revision`. |
| `DELETE` | `/products/{id}` | Elimina un producto. |
| `PUT` | `/products/bulk-price` | Aplica atómicamente un precio absoluto a una selección. |
| `DELETE` | `/products/bulk` | Elimina atómicamente una selección. |
| `POST` | `/products/import` | Importa Excel o CSV con política increase-only. |
| `GET` | `/products/export/register` | Descarga `PRESUR1.DAT`. |
| `GET` | `/labels/pending-count` | Cuenta carteles pendientes. |
| `PUT` | `/labels/status` | Marca productos impresos o pendientes. |
| `POST` | `/labels/generate` | Persiste el lote (snapshot) y luego genera el PDF; acepta `product_ids` o `selection` por filtro. |
| `GET` | `/labels/batches/{id}/pdf` | Reimprime desde el snapshot. |
| `POST` | `/labels/batches/{id}/confirm` | Confirma las versiones aún vigentes. |
| `GET` | `/missing-products` | Lista faltantes; acepta `search`, `status`, `skip` y `limit`. |
| `POST` | `/missing-products` | Anota un faltante; 409 si ya hay uno pendiente para el mismo `product_id`. |
| `PUT` | `/missing-products/{id}` | Edita nombre, cantidad, nota, vínculo o estado. |
| `DELETE` | `/missing-products/{id}` | Elimina una anotación. |

Los contratos ejecutables y ejemplos están en `/docs` y `/openapi.json`.

## Solución de problemas

### El inventario queda cargando

1. Ejecutar `Invoke-WebRequest http://127.0.0.1:8000/health`.
2. Confirmar que `backend/.env` contiene una `DATABASE_URL` correcta.
3. Ejecutar `docker compose ps` y revisar PostgreSQL.
4. Verificar que los puertos `5173`, `8000` y `5433` estén libres.
5. Revisar la consola del backend antes de reiniciar procesos.

### Una importación no cambió un producto

- Confirmar que el barcode coincide exactamente.
- Si el producto ya existe, sólo cambiará cuando el precio importado sea mayor.
- El resto de los campos del archivo se ignora intencionalmente.
- Revisar `price_updated_count`, `preserved_price_barcodes` y
  `skipped_barcodes` en la respuesta.

### Una edición devuelve HTTP 409

Otra operación cambió el producto. Recargarlo, revisar especialmente el precio y
volver a guardar utilizando la nueva revisión.

### Un cartel vuelve a pendiente

Es esperado cuando cambia barcode, nombre, precio, peso o unidad. Debe generarse
y confirmarse una nueva versión.

### Un lote antiguo no puede reimprimirse

Los lotes previos a los snapshots no conservan suficiente información. El
servidor devuelve HTTP 409 en vez de generar un PDF potencialmente incorrecto.

### La exportación de caja falla

El mensaje identifica el producto que no puede representarse. Revisar longitud y
codificación de nombre/barcode, caracteres de control y representación exacta
del precio.

### La cámara no aparece

Usar `localhost` o HTTPS, conceder permiso al navegador y cerrar otras
aplicaciones que estén utilizando la cámara.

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
