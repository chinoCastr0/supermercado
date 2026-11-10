# Extracciones sin cambios de negocio — 07/11/2026

Se revisaron README, MANTENIMIENTO, caja, PEDIDOS y AISLAMIENTO antes de editar.
La auditoría del 30/10 es un antecedente: el checkout actual ya tenía paginación
remota, TenantStore, revisiones y nuevos flujos de pedidos/cierres. Se conservaron
esos cambios y todos los archivos ajenos al alcance. No se aplicaron propuestas
de la auditoría que impliquen nuevas reglas de negocio.

## Dependencias concretas eliminadas

| Antes | Ahora |
| --- | --- |
| Ventas, cierres, pedidos, faltantes, miembros y ofertas importaban transporte de productos | `src/api/http.ts` contiene URL, token, request, lectura de errores y HttpError. Todos esos clientes importan HTTP directamente; también `useOrders`. |
| Pedidos y cierres importaban Amount/Price del esquema de ventas | `backend/app/schemas/money.py` contiene los mismos tipos y `decimal_text`. |
| El controlador de cierres importaba operaciones del controlador de ventas | `backend/app/services/sales_totals.py` contiene `bounded`, `day_totals` y `sales_total`. Ambos controladores usan el servicio. |
| App coordinaba cargas, filtros, selección, editor, lector, operaciones masivas y carteles | `src/hooks/useInventoryController.ts` conserva esa coordinación. App compone vistas y modales. |

Los adaptadores `src/api/{products,sales,cashClosures,orders,missingProducts,
members,offers}.ts`, `src/hooks/useOrders.ts`, `src/App.tsx` y los esquemas
`sale.py`, `cash_closure.py`, `order.py` cambiaron sus dependencias. Las rutas de
ventas y cierres cambiaron únicamente la ubicación de los cálculos compartidos.
No se agregó un repositorio genérico ni una nueva capa de transacciones.

## Contratos conservados

- No cambian URLs, métodos, payloads, serialización decimal, estados HTTP,
  mensajes, permisos ni esquemas de base de datos. No hay migración nueva.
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

## Verificación y continuidad

Se agregaron `tests/http.test.mjs`, `tests/inventory-controller.test.mjs` y
`backend/tests/test_shared_contracts.py`. Se adaptaron los loaders de cinco
pruebas frontend a la nueva ubicación del transporte, conservando sus aserciones.
La prueba de arquitectura rechaza imports de controladores desde API/servicios.

Resultados de esta tarea:

- `npm.cmd run test:frontend`: 104 aprobadas.
- `npm.cmd run lint` y `npm.cmd run build`: salida 0. Build conserva el aviso
  de tiempo consumido por plugins.
- `python -m pytest tests/test_shared_contracts.py tests/test_sales_closures.py
  tests/test_closure_history.py tests/test_orders.py tests/test_order_history.py
  tests/test_tenant_store.py tests/test_tenant_endpoints.py
  tests/test_growth_equivalence.py -q`: 135 aprobadas, 35 omitidas (variantes
  PostgreSQL sin TEST_POSTGRES_URL), un warning de Starlette/httpx.
- `git diff --check`: salida 0, con avisos de normalización LF/CRLF.

Backend se ejecutó con `DATABASE_URL=sqlite:///:memory:`, POSTGRES_HOST vacío,
TEST_POSTGRES_URL vacío y CLERK_SECRET_KEY ficticia. Las fixtures crean bases
SQLite descartables. Los primeros intentos dentro del sandbox se interrumpieron
al bloquearse el socket interno de asyncio/TestClient en Windows; la ejecución
final fuera del sandbox terminó con el resultado anterior. No se cambió código
del producto para evitar ese bloqueo.

Las pruebas de coordinación usan un harness de hooks sin DOM; no certifican foco,
interacción visual ni ciclo de efectos en un navegador real. No se ejecutaron
Clerk real, producción, despliegues ni migraciones. Para próximas extracciones,
importar HTTP y dinero de sus módulos compartidos, y mantener organización y
transacción explícitas. La suite PostgreSQL y sus pendientes anteriores siguen
documentados en PLAN_SANEAMIENTO; esta extracción no los resuelve.
