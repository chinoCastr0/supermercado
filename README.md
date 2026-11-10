# Sistema de inventario y precios para supermercado

Documentación técnica de la revisión del código:

- [Auditoría y errores prioritarios](docs/AUDITORIA.md).
- [Arquitectura, optimización y preservación](docs/MANTENIMIENTO.md).
- [Mapa completo de archivos y verificaciones](docs/MAPA_CODIGO.md).
- [CI, pruebas de navegador y preparación de despliegues](docs/VALIDACION_DESPLIEGUE.md).
- [Estado consolidado del saneamiento](docs/PLAN_SANEAMIENTO.md).

Aplicación web para administrar el catálogo de un supermercado, importar listas
de precios sin degradar información existente, generar carteles de góndola y
exportar el catálogo al formato binario `PRESUR1.DAT` utilizado por la caja.

Este repositorio contiene una SPA React instalable como PWA, una API FastAPI y
persistencia PostgreSQL. El proyecto pone especial énfasis en que un precio tenga
el mismo valor al ingresarse, persistirse, mostrarse, imprimirse y exportarse.

> **Regla crítica del negocio:** una importación sólo puede aumentar el precio de
> un producto existente. Para un barcode ya registrado no puede modificar nombre,
> estado, peso, unidad ni fechas con datos del archivo. Una fila completa sólo se
> carga cuando el barcode es nuevo.

## Qué resuelve

- Alta, consulta, edición y eliminación de productos.
- Búsqueda manual o mediante cámara por código de barras.
- Búsqueda backend por nombre, barcode y presentación con debounce.
- Filtros por estado de impresión.
- Importación masiva desde `.xlsx` y `.csv`.
- Cambio de precio y eliminación para una selección de productos.
- Comparación segura de precios durante una importación.
- Historial auditable de altas y cambios de precio.
- Protección frente a ediciones simultáneas y datos desactualizados.
- Generación de carteles PDF A4, 24 por página (3 columnas por 8 filas).
- Tickets de oferta PDF A4 apaisada, 4 por página (2 × 2), con guías de corte.
- Reimpresión determinista desde una copia inmutable del lote original.
- Confirmación segura de carteles impresos.
- Exportación de productos a `PRESUR1.DAT`.
- Interfaz responsive e instalable como PWA.

## Crear oferta

Desde **Editar producto → Crear oferta**, ingresá el texto de la promoción y la
cantidad de copias; luego elegí **Generar PDF** para previsualizarlo y descargarlo.
Podés volver a editar la promoción o regresar al borrador del producto.
El ticket usa los datos guardados: guardá primero los cambios del producto si
querés que aparezcan en el PDF. El precio por kg/L/unidad corresponde al precio
guardado; el texto libre de la promoción no recalcula ese valor. Si no hay peso
y unidad disponibles, ese dato se omite.

`POST /offers/ticket` recibe `{ "product_id": 123, "promo_text": "2x1", "copies": 2 }`
y devuelve `application/pdf` con nombre de descarga en `Content-Disposition`.
Se admiten de 1 a 1000 copias y hasta 500 caracteres de promoción no vacía.
Los productos inexistentes devuelven 404; los datos inválidos o códigos de barras
no representables devuelven 422. No se crean ofertas persistidas ni lotes de
impresión, ni se modifica el producto o su estado de impresión.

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

## Tecnologías

| Capa | Tecnología |
| --- | --- |
| Frontend | React 19, TypeScript 6, Vite 8, React Compiler |
| Escáner | ZXing Browser |
| Backend | Python 3.13, FastAPI, SQLAlchemy 2, Pydantic 2 |
| Persistencia | PostgreSQL 17 |
| Importación | pandas y openpyxl |
| Documentos | ReportLab, pypdf y PyMuPDF |
| Calidad | pytest, Node Test Runner, ESLint y TypeScript |
| Desarrollo local | Docker Compose para PostgreSQL |

## Estructura del repositorio

```text
supermercado/
|-- src/
|   |-- api/                 cliente HTTP y descargas
|   |-- components/          tabla, filtros, modales, preview y escáner
|   |-- hooks/               estado y operaciones de inventario
|   |-- types/               contratos TypeScript
|   `-- utils/               dinero, formato y descripción de PRESUR
|-- public/                  manifest, service worker e iconos PWA
|-- tests/                   pruebas unitarias del frontend
|-- backend/
|   |-- app/
|   |   |-- api/             controladores de productos y carteles
|   |   |-- models/          modelos SQLAlchemy
|   |   |-- schemas/         DTO y validación Pydantic
|   |   |-- services/        importación, PDF, estado y PRESUR
|   |   |-- database.py      engine, sesiones e inicialización del esquema
|   |   |-- main.py          composition root de FastAPI
|   |   `-- money.py         parser monetario canónico
|   |-- migrations/          SQL aditivo para instalaciones existentes
|   |-- scripts/             auditorías y verificaciones operativas
|   `-- tests/               pruebas backend e integración con SQLite
|-- output/pdf/              PDFs de muestra y trazabilidad
|-- docker-compose.yml       PostgreSQL local
`-- vite.config.ts           build y proxy `/api`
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

## Instalación local

### Requisitos

- Node.js compatible con Vite 8; el proyecto fue validado con Node.js 24.
- Python 3.13.
- Docker con Compose, o PostgreSQL accesible por una URL de conexión.
- PowerShell para ejecutar los ejemplos de Windows.

### 1. Instalar el frontend

Desde la raíz:

```powershell
npm ci
```

### 2. Crear el entorno del backend

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd ..
```

### 3. Configurar variables

```powershell
Copy-Item .env.example .env
Copy-Item backend\.env.example backend\.env
```

Elegir una contraseña propia en el `.env` de la raíz (la usa `docker-compose.yml`)
y reflejar el mismo valor en `backend\.env`. Ninguno de los dos `.env` debe
versionarse ni contener credenciales de producción; ambos están ignorados por
Git a propósito.

### 4. Levantar PostgreSQL

```powershell
docker compose up -d database
docker compose ps
```

El volumen `postgres_data` conserva la base al reiniciar o recrear el contenedor.
Postgres sólo aplica `POSTGRES_PASSWORD` la primera vez que se crea ese volumen:
si ya existe uno de una instalación anterior, cambiar el `.env` no rota la
contraseña real. Para rotarla sin perder los datos, hacerlo con `ALTER ROLE`
contra el contenedor en ejecución:

```powershell
docker compose exec database psql -U admin -d supermercado -c "ALTER ROLE admin WITH PASSWORD 'nueva-contraseña';"
```

y actualizar el mismo valor en ambos `.env`.

### 5. Migrar explícitamente e iniciar FastAPI

Antes del primer arranque y de cada actualización, seguir [Base de datos y migraciones](#base-de-datos-y-migraciones). El arranque no aplica migraciones.

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

En desarrollo, `--reload` carga automáticamente los cambios del backend y las
rutas nuevas. Si la API ya estaba iniciada sin esa opción, detenerla y ejecutar
el comando anterior: una ruta nueva como `/missing-products` devuelve `404 Not
Found` mientras siga activo el proceso con el código anterior. En producción,
omitir `--reload` y reiniciar el servicio después de desplegar cambios.

### 6. Iniciar React

En otra terminal, desde la raíz:

```powershell
npm run dev
```

Abrir `http://localhost:5173`.

## URLs locales

| Recurso | URL |
| --- | --- |
| Aplicación | `http://localhost:5173` |
| API | `http://127.0.0.1:8000` |
| Swagger | `http://127.0.0.1:8000/docs` |
| OpenAPI | `http://127.0.0.1:8000/openapi.json` |
| Health check | `http://127.0.0.1:8000/health` |
| PostgreSQL | `localhost:5433` |

Vite recibe `/api/*`, lo redirige a `http://127.0.0.1:8000/*` y elimina el
prefijo. En un build desplegado, `VITE_API_URL` debe apuntar a la API pública; si
no se define, el frontend utiliza `/api`.

## Variables de entorno

| Variable | Servicio | Uso |
| --- | --- | --- |
| `DATABASE_URL` | Backend | URL SQLAlchemy completa. Es obligatoria. |
| `ALLOWED_ORIGINS` | Backend | Lista CORS separada por comas. |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Referencia local | Alternativa documentada en `.env.example`; el código actual requiere `DATABASE_URL`. |
| `VITE_API_URL` | Frontend/build | URL base de FastAPI; valor implícito `/api`. |

La aplicación usa sesiones Clerk, organización activa y permisos verificados
en el backend. `TenantStore` limita el acceso a los datos de esa organización.
El frontend requiere `VITE_CLERK_PUBLISHABLE_KEY`; el backend requiere
`CLERK_SECRET_KEY`. CORS no sustituye autenticación ni permisos. El harness
de navegador está separado de producción y no utiliza claves reales.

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
  por id que usan también las operaciones masivas (ver docs/RENDIMIENTO.md). Un
  interbloqueo o bloqueo no disponible responde 409 `lock_conflict` sin cambios.
- La respuesta informa nuevos, existentes encontrados, precios aumentados,
  barcodes cuyo precio menor fue preservado y filas omitidas sin barcode.

## Búsqueda del inventario

El catálogo no distingue productos por actividad. Antes de iniciar esta versión
sobre una base existente, retirá la columna obsoleta con la migración explícita
versionada de [MIGRACIONES.md](docs/MIGRACIONES.md) (ver abajo).
El startup ya no elimina esa columna; se conservan todos los productos.

El buscador principal consulta `GET /products?search=...` después de 300 ms sin
nuevas pulsaciones. La búsqueda se combina en backend con `print_status`, `skip` y `limit`; el frontend pagina visualmente el conjunto
completo devuelto por esas condiciones.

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
(contrato en docs/RENDIMIENTO.md). No necesita versiones enviadas por el cliente. No se requiere migración
de esquema para el marcado manual; actualizar frontend y backend conjuntamente,
porque los clientes anteriores reciben 422. No se desplegó en esta tarea.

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

## Escáner y PWA

El escáner busca EAN-13, EAN-8, UPC-A, UPC-E y Code 128. Si encuentra el barcode,
abre el producto; si no existe, abre el alta con el código precargado.

La cámara requiere un contexto seguro:

- `http://localhost` funciona en la misma computadora.
- Una IP local servida por HTTP normalmente no habilita la cámara.
- En teléfonos debe utilizarse HTTPS.

Para regenerar los iconos:

```powershell
.\scripts\generate-pwa-icons.ps1
```

`npm run build` genera un service worker identificado por el contenido del build.
Instala HTML y todos sus recursos (incluidos chunks diferidos) como una sola
versión. Si falla una descarga, conserva la anterior. La nueva versión espera
que se cierren las pestañas anteriores: no recarga formularios ni borra borradores.
Terminá las operaciones antes de cerrar las pestañas; sessionStorage no conserva
ventas al cerrar definitivamente una pestaña. Los datos de negocio y la sesión
Clerk requieren red; el shell offline no equivale a una caja offline.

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

## Base de datos y migraciones

Alembic es el único mecanismo de evolución. El arranque de la API verifica
revisión y esquema sin crear tablas ni ejecutar ALTER. Una base sin versión,
pendiente o incompatible no arranca; no se marca como actualizada sin inspección.

Antes de iniciar la API, con backup/restauración verificados y escritores detenidos:

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.migrate_database check
.\.venv\Scripts\python.exe -m scripts.migrate_database upgrade --dry-run
.\.venv\Scripts\python.exe -m scripts.migrate_database upgrade
.\.venv\Scripts\python.exe -m scripts.migrate_database check
```

Bases pre-organizaciones con datos requieren además `--organization-id org_...`
explícito en upgrade. No usar SQL planos ni los scripts de migración retirados.
Consultar [MIGRACIONES.md](docs/MIGRACIONES.md) para estados reconocidos, configuración,
PostgreSQL descartable, backup, ejecución, verificación y recuperación ante fallos.

## Pruebas y calidad

Frontend, desde la raíz:

```powershell
npm run lint
npm run build
npm run test:frontend
```

Backend:

```powershell
cd backend
$env:PYTHONPATH="."
$env:PYTHON_DOTENV_DISABLED='1'
$env:POSTGRES_HOST=''
$env:DATABASE_URL='sqlite:///:memory:'
$env:CLERK_SECRET_KEY='sk_test_fake_offline'
$env:TEST_POSTGRES_URL=''
.\.venv\Scripts\python.exe -m pytest tests -q
```

Este comando omite PostgreSQL. Para verificar migraciones, usar la instancia
descartable y los flags de [MIGRACIONES.md](docs/MIGRACIONES.md), que también
registra los resultados actuales. Se cubren dinero decimal, importación, preservación de campos,
concurrencia, operaciones masivas, historial, barcode, PDFs, snapshots,
confirmación de lotes y exportación binaria.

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

## Guía de contexto para personas y agentes de IA

La siguiente ficha resume las decisiones que deben conocerse antes de modificar
el proyecto:

```yaml
project:
  purpose: inventario, precios, carteles PDF y exportación PRESUR1
  language_ui: es-AR
  frontend: React + TypeScript + Vite
  backend: FastAPI + SQLAlchemy + Pydantic
  database: PostgreSQL

source_of_truth:
  persisted_products: PostgreSQL products
  money_parser_backend: backend/app/money.py
  money_parser_frontend: src/utils/money.ts
  import_policy: backend/app/api/products.py::import_products
  label_rendering: backend/app/services/label_pdf.py
  register_serialization: backend/app/services/register_export.py

hard_invariants:
  - prices remain exact to two decimal places end-to-end
  - an import never lowers an existing price
  - an import updates only price for an existing barcode
  - full imported rows are used only for new barcodes
  - manual updates require the current expected_revision
  - bulk price updates validate every revision before changing any product
  - bulk delete validates every ID before deleting any product
  - inventory search runs in the backend and keeps barcodes textual
  - every persisted price change creates an audit event
  - generated label batches retain immutable printable snapshots
  - batch confirmation never marks a newer product version as printed
  - PRESUR export fails rather than silently losing cents or corrupting text

safe_change_protocol:
  - preserve Decimal/string money handling; do not introduce float/Number
  - enforce business rules in the backend, not only in React
  - keep imports transactional and row-locked
  - add regression tests for higher, equal and lower imported prices
  - test that non-price fields remain unchanged for existing barcodes
  - run backend tests, frontend tests, lint and build
  - use the rollback verification scripts for database-sensitive changes

known_boundaries:
  - authentication and authorization are not implemented
  - offline mode caches the UI shell, not inventory data
  - legacy print batches without snapshots cannot be faithfully reconstructed
  - price history begins when auditing was introduced
```

Cuando una modificación contradiga una regla de `hard_invariants`, debe tratarse
como un cambio explícito de política de negocio: requiere confirmación, pruebas y
actualización de este README.
