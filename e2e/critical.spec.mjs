import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";

async function login(page, role = "admin") {
  const org = `org_e2e_${randomUUID().replaceAll("-", "")}_a`;
  await page.addInitScript(identity => {
    if (!sessionStorage.getItem("e2e-identity")) sessionStorage.setItem("e2e-identity", JSON.stringify(identity));
  }, { org, role });
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("heading", { name: "Productos", exact: true })).toBeVisible();
  return org;
}
const headers = (org, role = "admin") => ({ Authorization: `Bearer e2e:${org}:${role}` });
const url = path => `http://127.0.0.1:8019${path}`;
test.beforeEach(async ({ page }) => {
  // The suite is local and deterministic; fonts/analytics must not hold load.
  await page.route(/^https:\/\//, route => route.abort());
});
async function manual(page, name = "Pan") {
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await page.getByLabel("Descripción", { exact: true }).fill(name);
  await page.getByLabel("Importe", { exact: true }).fill("100");
  await page.getByRole("button", { name: "Agregar manual" }).click();
}

test("venta: respuesta perdida, recarga y reintento conservan una sola venta", async ({ page, request }) => {
  const org = await login(page);
  await manual(page);
  let firstId;
  let retryId;
  await page.route("**/api/sales", async route => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON();
    if (!firstId) {
      firstId = body.client_id;
      const stored = await route.fetch();
      expect(stored.status()).toBe(201);
      await route.abort("connectionreset");
    } else {
      retryId = body.client_id;
      await route.continue();
    }
  });
  await page.getByRole("button", { name: "Finalizar venta", exact: true }).click();
  await expect(page.getByRole("button", { name: /Reintentar/ })).toBeVisible();
  await page.reload();
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await page.getByRole("button", { name: /Reintentar/ }).click();
  await expect(page.getByText(/Venta #.*registrada/)).toBeVisible();
  expect(retryId).toBe(firstId);
  const sales = await (await request.get(url("/sales"), { headers: headers(org) })).json();
  expect(sales.count).toBe(1);
  expect(sales.total).toBe("100.00");
});

test("edición desactualizada conserva el borrador y no pisa al otro operador", async ({ page, request }) => {
  const org = await login(page);
  const created = await request.post(url("/products"), { headers: headers(org), data: { barcode: "123456", name: "Arroz", price: "100.00" } });
  expect(created.status()).toBe(201);
  const product = await created.json();
  await page.getByRole("button", { name: "Actualizar", exact: true }).click();
  await page.getByRole("button", { name: /Editar.*Arroz/ }).click();
  await page.getByLabel("Precio final", { exact: true }).fill("150");
  const changed = await request.put(url(`/products/${product.id}`), { headers: headers(org), data: { expected_revision: product.revision, price: "200.00" } });
  expect(changed.status()).toBe(200);
  const conflict = page.waitForResponse(response => response.url().endsWith(`/products/${product.id}`) && response.request().method() === "PUT");
  await page.getByRole("button", { name: "Guardar cambios" }).click();
  expect((await conflict).status()).toBe(409);
  await expect(page.getByLabel("Precio final", { exact: true })).toHaveValue("150");
  const current = await (await request.get(url("/products/by-barcode?barcode=123456"), { headers: headers(org) })).json();
  expect(current.price).toBe("200.00");
});

test("cierre: confirma importes en una solicitud y permite consultar la foto", async ({ page, request }) => {
  const org = await login(page);
  await manual(page);
  await page.getByRole("button", { name: "Finalizar venta", exact: true }).click();
  await expect(page.getByText(/Venta #.*registrada/)).toBeVisible();
  await page.getByRole("button", { name: "Cierre", exact: true }).click();
  await page.getByLabel("Efectivo día", { exact: true }).fill("100");
  const writes = [];
  page.on("request", req => { if (req.url().includes("/cash-closures/") && req.method() !== "GET") writes.push(req); });
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Confirmar cierre", exact: true }).click();
  await expect(page.getByText("Cierre confirmado · importes bloqueados", { exact: false })).toBeVisible();
  await expect(page.getByLabel("Efectivo día", { exact: true })).toBeDisabled();
  expect(writes).toHaveLength(1);
  expect(writes[0].url()).toMatch(/\/confirm$/);
  expect(writes[0].postDataJSON().amounts.cash[0]).toBe("100.00");
  const day = (await (await request.get(url("/sales"), { headers: headers(org) })).json()).date;
  const closed = await (await request.get(url(`/cash-closures/${day}`), { headers: headers(org) })).json();
  expect(closed.total).toBe("100.00");
  expect(closed.sales_total).toBe("100.00");
});

test("empleado: UI y backend restringen cierres e historial", async ({ page, request }) => {
  const org = await login(page, "member");
  await manual(page);
  await expect(page.getByRole("button", { name: "Cierre", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Ventas", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Equipo", exact: true })).toHaveCount(0);
  expect((await request.get(url("/sales"), { headers: headers(org, "member") })).status()).toBe(403);
  expect((await request.get(url("/cash-closures/2026-11-07"), { headers: headers(org, "member") })).status()).toBe(403);
  await page.getByRole("button", { name: "Finalizar venta", exact: true }).click();
  await expect(page.getByText(/Venta #.*registrada/)).toBeVisible();
});

test("cambio de organización desmonta datos y separa borradores", async ({ page, request }) => {
  const org = await login(page);
  await manual(page, "Privado A");
  const orgB = org.slice(0, -1) + "b";
  await page.getByLabel("Organización de prueba").selectOption(orgB);
  await expect(page.getByRole("heading", { name: "Productos", exact: true })).toBeVisible();
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await expect(page.getByText("Privado A", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Tu próxima venta empieza acá")).toBeVisible();
  await page.getByLabel("Organización de prueba").selectOption(org);
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await expect(page.getByText("Privado A", { exact: true })).toBeVisible();
  const salesB = await (await request.get(url("/sales"), { headers: headers(orgB) })).json();
  expect(salesB.count).toBe(0);
});
