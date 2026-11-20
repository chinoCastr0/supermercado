# Supermercado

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
- Ventas, cierres de caja, pedidos a proveedores y gestión del equipo.

## Documentación

- [Arquitectura y deuda técnica](docs/ARQUITECTURA.md).
- [Catálogo, precios, carteles y exportación](docs/CATALOGO.md).
- [Pedidos a proveedores](docs/PEDIDOS.md).
- [Ventas y cierres de caja](docs/caja.md).
- [Migraciones y recuperación del esquema](docs/MIGRACIONES.md).
- [Operación y despliegue del VPS](docs/DEPLOY_BACKEND.md).
- [Pruebas, CI y validaciones pendientes](docs/VALIDACION_DESPLIEGUE.md).

La historia de entregas y auditorías vive en Git. Estos documentos describen
contratos vigentes; las propuestas pendientes se identifican expresamente.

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
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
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

Copiar los ejemplos sólo para una instalación nueva; no sobrescribir un .env
existente. Usar una instancia de Clerk de desarrollo para el entorno local.

### 4. Levantar PostgreSQL

```powershell
docker compose up -d database
docker compose ps
```

Compose no publica el puerto PostgreSQL. Un backend ejecutado fuera de Docker
necesita una base local accesible, un túnel o una publicación exclusiva en loopback
configurada para desarrollo. La URL de ejemplo localhost:5433 no funciona por el
mero hecho de ejecutar Compose; ajustar DATABASE_URL al destino elegido.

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

Antes del primer arranque y de cada actualización, seguir [Migraciones](docs/MIGRACIONES.md). El arranque no aplica migraciones.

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
| PostgreSQL | Host/puerto de la base local o túnel elegido; Compose no lo publica. |

Vite recibe `/api/*`, lo redirige a `http://127.0.0.1:8000/*` y elimina el
prefijo. En un build desplegado, `VITE_API_URL` debe apuntar a la API pública; si
no se define, el frontend utiliza `/api`.

## Variables de entorno

| Variable | Servicio | Uso |
| --- | --- | --- |
| `DATABASE_URL` | Backend local | URL SQLAlchemy cuando no se define POSTGRES_HOST. |
| `ALLOWED_ORIGINS` | Backend | Lista CORS separada por comas. |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Backend/Compose | Campos separados; POSTGRES_HOST tiene precedencia sobre DATABASE_URL. |
| `VITE_API_URL` | Frontend/build | URL base de FastAPI; valor implícito `/api`. |

La aplicación usa sesiones Clerk, organización activa y permisos verificados
en el backend. `TenantStore` limita el acceso a los datos de esa organización.
El frontend requiere `VITE_CLERK_PUBLISHABLE_KEY`; el backend requiere
`CLERK_SECRET_KEY`. CORS no sustituye autenticación ni permisos. El harness
de navegador está separado de producción y no utiliza claves reales.

## Calidad

Ejecutar frontend, lint, build, check:release y pytest completo con PostgreSQL
descartable. Comandos y gate sin omisiones en
[VALIDACION_DESPLIEGUE](docs/VALIDACION_DESPLIEGUE.md).
