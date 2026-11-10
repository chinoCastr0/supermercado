import { test, expect } from "@playwright/test";
import { createServer } from "node:http";
import { mkdtemp, mkdir, writeFile, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { buildServiceWorker } from "../scripts/build-service-worker.mjs";

test("PWA: dos releases, actualización interrumpida, lazy offline y borrador intacto", async ({ browser }) => {
  const root = await mkdtemp(join(tmpdir(), "supermercado-pwa-"));
  let release = "a";
  let failLazy = false;
  let server;
  let context;
  try {
    for (const version of ["a", "b"]) {
      const directory = join(root, version);
      await mkdir(join(directory, "assets"), { recursive: true });
      await writeFile(join(directory, "index.html"), `<html><body><h1>Release ${version}</h1><button id="lazy">Lazy</button><p id="result"></p><script type="module" src="/assets/app-${version}.js"></script></body></html>`);
      await writeFile(join(directory, `assets/app-${version}.js`), `navigator.serviceWorker.register('/service-worker.js', {updateViaCache:'none'}); document.querySelector('#lazy').onclick=async()=>{document.querySelector('#result').textContent=(await import('./lazy-${version}.js')).value};`);
      await writeFile(join(directory, `assets/lazy-${version}.js`), `export const value='lazy ${version}';`);
      await buildServiceWorker(directory);
    }
    server = createServer(async (req, res) => {
      const path = new URL(req.url, "http://localhost").pathname;
      res.setHeader("Cache-Control", "no-store");
      if (failLazy && path === "/assets/lazy-b.js") { res.writeHead(503); res.end(); return; }
      if (path.startsWith("/api/")) { res.end("private"); return; }
      try {
        const content = await readFile(join(root, release, path === "/" ? "index.html" : path));
        res.setHeader("Content-Type", path.endsWith(".js") ? "text/javascript" : "text/html");
        res.end(content);
      } catch { res.writeHead(404); res.end(); }
    });
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    const origin = `http://127.0.0.1:${server.address().port}`;
    context = await browser.newContext();
    const page = await context.newPage();
    await page.goto(origin);
    await page.evaluate(() => navigator.serviceWorker.ready);
    await page.reload();
    await expect.poll(() => page.evaluate(() => Boolean(navigator.serviceWorker.controller))).toBe(true);
    await page.evaluate(async () => {
      sessionStorage.setItem("cash-register:v1:user:org", "pending-sale");
      await caches.open("unrelated-cache");
      await fetch("/api/private");
    });
    await context.setOffline(true);
    await page.reload();
    await expect(page.getByRole("heading")).toHaveText("Release a");
    await page.getByRole("button", { name: "Lazy" }).click();
    await expect(page.locator("#result")).toHaveText("lazy a");
    expect(await page.evaluate(() => fetch("/api/private").then(() => true, () => false))).toBe(false);
    await context.setOffline(false);
    release = "b"; failLazy = true;
    await page.evaluate(async () => {
      const registration = await navigator.serviceWorker.getRegistration();
      await registration.update();
      const worker = registration.installing;
      if (worker) await new Promise(resolve => {
        if (worker.state === "redundant") resolve();
        else worker.addEventListener("statechange", () => { if (worker.state === "redundant") resolve(); });
      });
    });
    await page.reload();
    await expect(page.getByRole("heading")).toHaveText("Release a");
    failLazy = false;
    await page.evaluate(async () => { await (await navigator.serviceWorker.getRegistration()).update(); });
    await expect.poll(() => page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting))).toBe(true);
    await page.reload();
    await expect(page.getByRole("heading")).toHaveText("Release a");
    expect(await page.evaluate(() => sessionStorage.getItem("cash-register:v1:user:org"))).toBe("pending-sale");
    await page.close();
    const next = await context.newPage();
    await next.goto(origin);
    await expect.poll(async () => {
      await next.reload();
      return next.getByRole("heading").textContent();
    }).toBe("Release b");
    await context.setOffline(true);
    await next.getByRole("button", { name: "Lazy" }).click();
    await expect(next.locator("#result")).toHaveText("lazy b");
    const names = await next.evaluate(() => caches.keys());
    expect(names).toContain("unrelated-cache");
    expect(names.filter(name => name.startsWith("inventario-release-"))).toHaveLength(1);
  } finally {
    await context?.close();
    if (server) await new Promise(resolve => server.close(resolve));
    await rm(root, { recursive: true, force: true });
  }
});
