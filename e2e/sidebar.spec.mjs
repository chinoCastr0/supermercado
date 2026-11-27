import { test, expect } from "@playwright/test";

for (const width of [1440, 375]) {
  test(`sidebar: sesión y configuración accesibles a ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 812 });
    await page.route(/^https:\/\//, route => route.abort());
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.locator(".sidebar").getByRole("button", { name: "Importar datos", exact: true })).toHaveCount(0);
    await expect(page).toHaveTitle("Inventario de negocio");
    await expect(page.locator("header.topbar")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Sesión de prueba" })).toBeInViewport();
    await expect(page.getByText("Usuario de prueba")).toBeVisible();
    const trigger = page.getByRole("button", { name: "Configuración", exact: true });
    const panel = page.getByRole("region", { name: "Configuración del espacio" });
    await expect(trigger).toHaveAttribute("aria-expanded", "false");
    await trigger.click();
    await expect(trigger).toHaveAttribute("aria-expanded", "true");
    await expect(panel).toBeInViewport();
    await expect(page.getByLabel("Organización de prueba")).toBeVisible();
    expect((await panel.boundingBox()).y).toBeLessThan((await trigger.boundingBox()).y);
    for (const button of await panel.getByRole("button").all()) {
      expect((await button.boundingBox()).height).toBeGreaterThanOrEqual(44);
    }
    await page.screenshot({ path: `test-results/sidebar-${width}.png` });
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(trigger).toBeFocused();
    await trigger.click();
    await page.locator(".page-heading").first().click();
    await expect(panel).toBeHidden();
    await expect(trigger).toBeFocused();
    await trigger.click();
    const appearanceTrigger = panel.getByRole("button", { name: /^Tema / });
    await appearanceTrigger.click();
    await panel.getByRole("radio", { name: "Pastel", exact: true }).check();
    await expect(panel).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-identity", "pastel");
    await page.keyboard.press("Escape");
    await expect(appearanceTrigger).toBeFocused();
    await expect(panel).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(trigger).toBeFocused();
    await trigger.click();
    await panel.getByRole("button", { name: "Actualizar", exact: true }).click();
    await expect(panel).toBeHidden();
    await page.getByRole("navigation").getByRole("button", { name: "Caja", exact: true }).click();
    await trigger.click();
    await expect(panel.getByRole("button", { name: "Actualizar", exact: true })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
