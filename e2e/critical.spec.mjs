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

for (const width of [1440, 375]) {
test(`venta a ${width}px: respuesta perdida, recarga y reintento conservan una sola venta`, async ({ page, request }) => {
  await page.setViewportSize({ width, height: 900 });
  const org = await login(page);
  await manual(page);
  await page.getByLabel("Nombre de la venta (opcional)").fill("  Mesa 4  ");
  const finalize = page.getByRole("button", { name: "Finalizar venta", exact: true });
  const paid = page.getByLabel("Paga con", { exact: true });
  await expect(finalize).toBeDisabled();
  await expect(page.getByText("Ingresá el pago para calcular el vuelto.")).toBeVisible();
  await paid.fill("inválido");
  await expect(finalize).toBeDisabled();
  await expect(page.getByText("Ingresá un importe válido (ej. 1.500,50).")).toBeVisible();
  await paid.fill("99");
  await expect(finalize).toBeDisabled();
  await expect(page.locator(".cash-balance")).toContainText("Faltan");
  if (width === 375) await page.getByRole("button", { name: "Importes rápidos", exact: true }).click();
  await page.getByRole("button", { name: "Justo", exact: true }).click();
  await expect(finalize).toBeEnabled();
  await paid.fill("150");
  await expect(finalize).toBeEnabled();
  await expect(page.locator(".cash-balance")).toContainText("$ 50,00");
  let firstId;
  let retryId;
  await page.route("**/api/sales", async route => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON();
    expect(body.name).toBe("Mesa 4");
    expect(body.paid).toBe("150.00");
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
  await expect(page.getByLabel("Nombre de la venta (opcional)")).toBeDisabled();
  await page.reload();
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await expect(page.getByLabel("Nombre de la venta (opcional)")).toHaveValue("  Mesa 4  ");
  await expect(paid).toHaveValue("150");
  await expect(page.getByLabel("Nombre de la venta (opcional)")).toBeDisabled();
  await page.getByRole("button", { name: /Reintentar/ }).click();
  await expect(page.getByText(/Venta #.*registrada/)).toBeVisible();
  expect(retryId).toBe(firstId);
  const sales = await (await request.get(url("/sales"), { headers: headers(org) })).json();
  expect(sales.count).toBe(1);
  expect(sales.total).toBe("100.00");
  expect(sales.sales[0].name).toBe("Mesa 4");
  await expect(page.getByLabel("Nombre de la venta (opcional)")).toHaveCount(0);
  await page.locator(".cash-title-toggle").click();
  await page.getByRole("button", { name: "Historial", exact: true }).click();
  await expect(page.getByText("Nombre: Mesa 4", { exact: true })).toBeVisible();
  await page.locator(".cash-title-toggle").click();
  await page.getByRole("button", { name: "Cobrar", exact: true }).click();
  await manual(page);
  await expect(page.getByLabel("Nombre de la venta (opcional)")).toHaveValue("");
});
}

test("primer escaneo: el nombre aparece arriba sin perder el foco del lector", async ({ page, request }) => {
  const org = await login(page);
  expect((await request.post(url("/products"), { headers: headers(org), data: { barcode: "0077912345678", name: "Primer producto", price: "50.00" } })).status()).toBe(201);
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  const code = page.getByLabel("Código de barras", { exact: true });
  const name = page.getByLabel("Nombre de la venta (opcional)");
  for (const width of [375, 761, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(name).toHaveCount(0);
    await code.focus();
    const before = await code.boundingBox();
    await page.keyboard.type("0077912345678", { delay: 5 });
    await page.keyboard.press("Enter");
    await expect(name).toHaveCount(1);
    await expect(code).toBeFocused();
    await expect(name).toHaveValue("");
    const after = await code.boundingBox();
    const nameBox = await name.boundingBox();
    expect(after.y).toBeGreaterThan(before.y);
    expect(nameBox.y + nameBox.height).toBeLessThan(after.y);
    await page.screenshot({ path: `test-results/cash-first-scan-${width}.png`, fullPage: true });
    await page.keyboard.type("0077912345678", { delay: 5 });
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Cantidad de Primer producto")).toHaveValue("2");
    await expect(code).toBeFocused();
    await expect(name).toHaveValue("");
    await page.getByRole("button", { name: "Quitar Primer producto", exact: true }).click();
  }
});

test("nombre opcional: borrador, vaciado, atajos y lector en móvil", async ({ page, request }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const org = await login(page);
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  const name = page.getByLabel("Nombre de la venta (opcional)");
  await expect(name).toHaveCount(0);
  await manual(page);
  await name.fill("Pedido WhatsApp");
  await name.press("Enter");
  expect((await (await request.get(url("/sales"), { headers: headers(org) })).json()).count).toBe(0);
  await name.press("F2");
  await expect(page.getByLabel("Paga con", { exact: true })).toBeFocused();
  await name.focus();
  await name.press("Escape");
  await expect(page.getByLabel("Código de barras", { exact: true })).toBeFocused();
  await page.reload();
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await expect(name).toHaveValue("Pedido WhatsApp");
  expect((await request.post(url("/products"), { headers: headers(org), data: { barcode: "0077912345678", name: "Arroz lector", price: "50.00" } })).status()).toBe(201);
  await name.focus();
  await name.press("End");
  await page.keyboard.type("0077912345678", { delay: 5 });
  await page.keyboard.press("Enter");
  await expect(page.getByText("Arroz lector", { exact: true })).toBeVisible();
  await expect(name).toHaveValue("Pedido WhatsApp");
  await expect(page.getByLabel("Código de barras", { exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Quitar Arroz lector", exact: true }).click();
  await page.getByRole("button", { name: "Quitar Pan", exact: true }).click();
  await expect(name).toHaveCount(0);
  await manual(page);
  await expect(name).toHaveValue("");
  await name.fill("a".repeat(80));
  await name.press("End");
  await page.keyboard.type("b");
  await expect(name).toHaveValue("a".repeat(80));
  for (const width of [320, 375, 470, 760, 761, 900, 1050, 1051, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await name.scrollIntoViewIfNeeded();
    const box = await name.boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect(page.getByRole("region", { name: "Producto sin código", exact: true })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Total y pago" }).getByLabel("Nombre de la venta (opcional)")).toHaveCount(0);
    const scanBox = await page.getByLabel("Código de barras", { exact: true }).boundingBox();
    expect(box.y + box.height).toBeLessThanOrEqual(scanBox.y);
    const camera = page.getByRole("region", { name: "Caja", exact: true }).getByRole("button", { name: "Cámara", exact: true, includeHidden: true });
    await expect(camera).toHaveCount(1);
    if (width >= 1051) await expect(camera).toBeHidden();
    else await expect(camera).toBeVisible();
    if (width >= 761) {
      const inputBox = await page.getByLabel("Código de barras", { exact: true }).boundingBox();
      const addBox = await page.getByRole("button", { name: "Agregar", exact: true }).boundingBox();
      expect(inputBox.width).toBeGreaterThanOrEqual(180);
      if (width <= 1050) {
        expect((await camera.boundingBox()).y).toBe(addBox.y);
        expect(addBox.y).toBeGreaterThanOrEqual(inputBox.y + inputBox.height);
      } else expect(addBox.y).toBe(inputBox.y);
    }
    if (width === 375) await page.screenshot({ path: "test-results/cash-name-mobile.png", fullPage: true });
    if ([761, 1051].includes(width)) await page.screenshot({ path: `test-results/cash-layout-${width}.png`, fullPage: true });
  }
  await page.getByRole("button", { name: "Consultar precio", exact: true }).click();
  const lookup = page.getByRole("dialog");
  for (const width of [320, 761, 1050, 1051, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const camera = lookup.getByRole("button", { name: "Cámara", exact: true, includeHidden: true });
    await expect(camera).toHaveCount(1);
    if (width >= 1051) await expect(camera).toBeHidden();
    else await expect(camera).toBeVisible();
    expect(await lookup.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await lookup.getByLabel("Código de barras", { exact: true }).fill("0077912345678");
  await lookup.getByRole("button", { name: "Consultar", exact: true }).click();
  await expect(lookup.getByRole("heading", { name: "Arroz lector", exact: true })).toBeVisible();
  await lookup.getByRole("button", { name: "Cerrar", exact: true }).click();
  await expect(page.getByRole("button", { name: "Consultar precio", exact: true })).toBeFocused();
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Nueva venta", exact: true }).click();
  await expect(name).toHaveCount(0);
  await manual(page);
  await expect(name).toHaveValue("");
});

test("edición desactualizada conserva el borrador y no pisa al otro operador", async ({ page, request }) => {
  const org = await login(page);
  const created = await request.post(url("/products"), { headers: headers(org), data: { barcode: "123456", name: "Arroz", price: "100.00" } });
  expect(created.status()).toBe(201);
  const product = await created.json();
  await page.getByRole("button", { name: "Configuración", exact: true }).click();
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
  await expect(page.getByRole("button", { name: "Finalizar venta", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Justo", exact: true }).click();
  await page.getByRole("button", { name: "Finalizar venta", exact: true }).click();
  await expect(page.getByText(/Venta #.*registrada/)).toBeVisible();
  await page.locator(".cash-title-toggle").click();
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
  await expect(page.getByRole("button", { name: "Historial", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Equipo", exact: true })).toHaveCount(0);
  expect((await request.get(url("/sales"), { headers: headers(org, "member") })).status()).toBe(403);
  expect((await request.get(url("/cash-closures/2026-11-07"), { headers: headers(org, "member") })).status()).toBe(403);
  await expect(page.getByRole("button", { name: "Finalizar venta", exact: true })).toBeDisabled();
  await page.getByLabel("Paga con", { exact: true }).fill("100");
  await page.getByRole("button", { name: "Finalizar venta", exact: true }).click();
  await expect(page.getByText(/Venta #.*registrada/)).toBeVisible();
});

test("cambio de organización desmonta datos y separa borradores", async ({ page, request }) => {
  const org = await login(page);
  await manual(page, "Privado A");
  const orgB = org.slice(0, -1) + "b";
  await page.getByRole("button", { name: "Configuración", exact: true }).click();
  await page.getByLabel("Organización de prueba").selectOption(orgB);
  await expect(page.getByRole("heading", { name: "Productos", exact: true })).toBeVisible();
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await expect(page.getByText("Privado A", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Escaneá un producto para empezar" })).toBeVisible();
  await page.getByRole("button", { name: "Configuración", exact: true }).click();
  await page.getByLabel("Organización de prueba").selectOption(org);
  await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
  await expect(page.getByText("Privado A", { exact: true })).toBeVisible();
  const salesB = await (await request.get(url("/sales"), { headers: headers(orgB) })).json();
  expect(salesB.count).toBe(0);
});
