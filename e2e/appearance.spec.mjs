import { test, expect } from "@playwright/test";
import { appearances, setAppearance } from "./appearance-helpers.mjs";

test.beforeEach(async ({ page, request }) => {
  const org = `org_e2e_appearance_${crypto.randomUUID().replaceAll("-", "")}_a`;
  const seeded = await request.post("http://127.0.0.1:8019/products", {
    headers: { Authorization: `Bearer e2e:${org}:admin` },
    data: { barcode: "7790001234567", name: "Producto prueba", price: "1234.50" },
  });
  expect(seeded.status(), await seeded.text()).toBe(201);
  await page.addInitScript(org => sessionStorage.setItem("e2e-identity", JSON.stringify({ org, role: "admin" })), org);
  await page.route(/^https:\/\//, route => route.abort());
  await page.goto("/");
  await expect(page.getByRole("checkbox", { name: "Seleccionar Producto prueba", exact: true })).toBeVisible();
});
async function openAppearance(page) {
  await page.getByRole("button", { name: "Configuración", exact: true }).click();
  const trigger = page.getByRole("button", { name: /^Tema / });
  await trigger.click();
  return trigger;
}
test("selector: teclado, Escape, persistencia y modo Sistema", async ({ page }) => {
  const trigger = await openAppearance(page);
  await expect(page.getByRole("radio", { name: "Actual", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("radio", { name: "Pastel", exact: true })).toBeChecked();
  await page.getByRole("radio", { name: "Oscuro", exact: true }).check();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await expect(page.getByRole("region", { name: "Configuración del espacio" })).toBeVisible();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-identity", "pastel");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await openAppearance(page);
  await page.getByRole("radio", { name: "Sistema", exact: true }).check();
  await expect(page.locator("html")).not.toHaveAttribute("data-theme");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(31, 26, 22)");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(244, 238, 227)");
  await page.locator(".page-heading").first().click();
  await expect(page.getByRole("region", { name: "Preferencias visuales" })).toBeHidden();
});
test("cambiar preferencias conserva el ticket y el pago sin remontar la venta", async ({ page }) => {
  await page.getByRole("navigation").getByRole("button", { name: "Caja", exact: true }).click();
  await page.getByLabel("Descripción", { exact: true }).fill("Venta conservada");
  await page.getByLabel("Importe", { exact: true }).fill("125");
  await page.getByRole("button", { name: "Agregar manual" }).click();
  await page.getByLabel("Nombre de la venta (opcional)").fill("Mesa Pastel");
  await page.getByLabel("Paga con", { exact: true }).fill("200");
  const line = await page.locator(".cash-line").elementHandle();
  await openAppearance(page);
  for (const name of ["Pastel", "Oscuro", "Actual", "Sistema"]) {
    await page.getByRole("radio", { name, exact: true }).check();
    await expect(page.getByLabel("Nombre de la venta (opcional)")).toHaveValue("Mesa Pastel");
    await expect(page.getByLabel("Paga con", { exact: true })).toHaveValue("200");
    await expect(page.locator(".cash-line")).toContainText("Venta conservada");
    expect(await line.evaluate(el => el.isConnected)).toBe(true);
    await expect(page.locator(".cash-total")).toContainText("125,00");
  }
});
test("formulario abierto conserva datos y nodo al cambiar atributos visuales", async ({ page }) => {
  await page.locator(".product-heading-actions").getByRole("button", { name: "Nuevo producto", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const field = dialog.getByPlaceholder("Ej. Yerba mate 1 kg");
  await field.fill("Borrador guardado");
  const node = await field.elementHandle();
  // El modal bloquea la configuración: verificamos el mismo contrato de atributos sin saltar el foco.
  for (const appearance of appearances) {
    await setAppearance(page, appearance);
    await expect(field).toHaveValue("Borrador guardado");
    expect(await node.evaluate(el => el.isConnected)).toBe(true);
    await expect(dialog).toBeVisible();
  }
});
for (const width of [390, 768, 1024, 1366, 1920]) {
  test(`apariencias y superficies a ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    for (const appearance of appearances) {
      await setAppearance(page, appearance);
      for (const name of ["Productos", "Caja", "Pedidos", "Faltantes", "Equipo"]) {
        await page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        if (appearance.theme !== "system") await page.screenshot({ path: `test-results/appearance-${width}-${appearance.identity}-${appearance.theme}-${name}.png`, fullPage: true });
      }
      await openAppearance(page);
      const panel = page.getByRole("region", { name: "Preferencias visuales" });
      await expect(panel).toBeInViewport();
      await expect(panel.locator(`input[value="${appearance.identity}"]`)).toBeChecked();
      await expect(panel.locator(`input[value="${appearance.theme}"]`)).toBeChecked();
      if (appearance.theme !== "system") await page.screenshot({ path: `test-results/appearance-${width}-${appearance.identity}-${appearance.theme}-selector.png` });
      for (const option of await panel.locator("label").all()) {
        const bounds = await option.boundingBox();
        expect(bounds.height).toBeGreaterThanOrEqual(44);
        expect(bounds.x).toBeGreaterThanOrEqual(0);
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
      }
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
      await page.getByRole("navigation").getByRole("button", { name: "Productos", exact: true }).click();
      await page.locator(".product-heading-actions").getByRole("button", { name: "Nuevo producto", exact: true }).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await expect(dialog).toHaveCSS("opacity", "1");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      if (appearance.theme !== "system") await page.screenshot({ path: `test-results/appearance-${width}-${appearance.identity}-${appearance.theme}-modal.png` });
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
    }
  });
}
