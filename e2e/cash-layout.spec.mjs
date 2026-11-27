import { setAppearance } from "./appearance-helpers.mjs";
import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";

const products = [
  ["Yerba mate suave 1 kg", "1250"],
  ["Leche entera larga vida 1 litro", "2200"],
  ["Galletitas integrales con semillas de girasol y avena 400 g", "1800"],
  ["Pan del día", "750"],
  ["Aceite de girasol 1,5 litros", "4000"],
];

for (const identity of ["actual", "pastel"]) for (const theme of ["light", "dark"]) for (const [device, width, height] of [["desktop", 1440, 1000], ["tablet", 900, 1000], ["celular", 390, 812]]) {
  test(`Caja: capturas comparables en ${device} ${identity} ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.route(/^https:\/\//, route => route.abort());
    await page.addInitScript(org => sessionStorage.setItem("e2e-identity", JSON.stringify({ org, role: "admin" })), `org_e2e_${randomUUID().replaceAll("-", "")}_a`);
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await page.getByRole("navigation", { name: "Navegación principal" }).getByRole("button", { name: "Caja", exact: true }).click();
    await setAppearance(page, { identity, theme, system: theme });
    const capture = async state => {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: `test-results/caja-ui/${process.env.CASH_CAPTURE_STAGE || "despues"}/${device}-${identity}-${theme}-${state}.png`, fullPage: true });
    };
    await capture("vacia");
    for (const [name, price] of products) {
      await page.getByLabel("Descripción", { exact: true }).fill(name);
      await page.getByLabel("Importe", { exact: true }).fill(price);
      await page.getByRole("button", { name: "Agregar manual", exact: true }).click();
    }
    await page.getByLabel("Nombre de la venta (opcional)").fill("Pedido de mostrador");
    await capture("cinco-lineas");
    await page.getByLabel("Paga con", { exact: true }).fill("20000");
    await expect(page.getByRole("button", { name: "Finalizar venta", exact: true })).toBeEnabled();
    await capture("con-pago");
    if (process.env.CASH_CAPTURE_STAGE === "antes") return;
    const payment = page.getByRole("complementary", { name: "Total y pago" });
    const finalize = payment.getByRole("button", { name: "Finalizar venta", exact: true });
    await expect(finalize).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const smallText = await page.getByRole("region", { name: "Caja", exact: true }).evaluate(el => {
      const minimum = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--text-sm")) * parseFloat(getComputedStyle(document.documentElement).fontSize);
      return [...el.querySelectorAll("label, small, button, input")].filter(node => node.getClientRects().length && parseFloat(getComputedStyle(node).fontSize) < minimum).map(node => node.textContent);
    });
    expect(smallText).toEqual([]);
    if (width === 390) {
      for (const button of await page.getByRole("region", { name: "Caja", exact: true }).getByRole("button").all()) {
        if (await button.isVisible()) expect((await button.boundingBox()).height).toBeGreaterThanOrEqual(44);
      }
      const last = page.getByRole("article", { name: products[0][0], exact: true });
      await last.scrollIntoViewIfNeeded();
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      const lastBox = await last.boundingBox();
      expect(lastBox.y + lastBox.height).toBeLessThanOrEqual((await payment.boundingBox()).y);
      await payment.getByRole("button", { name: "Importes rápidos", exact: true }).click();
      await expect(payment.getByRole("button", { name: "Justo", exact: true })).toBeVisible();
      await expect(finalize).toBeInViewport();
      // Un área visible reducida comprueba el panel sin depender de un teclado del SO.
      await page.setViewportSize({ width, height: 450 });
      await page.getByLabel("Paga con", { exact: true }).focus();
      await expect(finalize).toBeInViewport();
      const panelBox = await payment.boundingBox();
      expect(panelBox.y).toBeGreaterThanOrEqual(0);
      expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(450);
      await page.screenshot({ path: `test-results/caja-ui/despues/celular-${identity}-${theme}-area-reducida.png` });
    } else {
      const list = await page.getByRole("region", { name: "Productos de la venta" }).boundingBox();
      expect(list.x + list.width).toBeLessThanOrEqual((await payment.boundingBox()).x);
    }
  });
}
