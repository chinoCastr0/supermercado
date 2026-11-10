/** Coordinación sin DOM: navegación, selección observada y acceso al escáner. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import * as selection from "../src/utils/productSelection.ts";
import * as modal from "../src/utils/productModal.ts";
import * as permissions from "../src/utils/permissions.ts";

test("cambiar de vista conserva borrador y revisiones; lector respeta acceso", async () => {
  let state = [], cursor = 0, scannerEnabled;
  const useState = initial => {
    const index = cursor++;
    if (!(index in state)) state[index] = typeof initial === "function" ? initial() : initial;
    return [state[index], value => { state[index] = typeof value === "function" ? value(state[index]) : value; }];
  };
  const can = { canManageProducts: true, canEditPrices: true };
  let found = null, notice;
  const inventory = {
    page: { summary: { pending: 2 }, total: 2 }, products: [], load() {},
    findByBarcode: async () => found, setNotice(value) { notice = value; },
  };
  globalThis.__inventoryTest = {
    ...selection, ...modal, ...permissions, useState,
    useRef: value => useState(() => ({ current: value }))[0], useEffect() {},
    useProducts: () => inventory, usePermissions: () => can, PRODUCT_PAGE_SIZE: 10,
    useBarcodeKeyboard: enabled => { scannerEnabled = enabled; }, scheduleDebouncedSearch() {},
  };
  let source = stripTypeScriptTypes(await readFile(new URL("../src/hooks/useInventoryController.ts", import.meta.url), "utf8"));
  source = source.replace(/import \{([^}]+)\} from "[^"]+";/g,
    (_, names) => `const {${names.replace(/\bas\b/g, ":")}} = globalThis.__inventoryTest;`);
  try {
    const { useInventoryController } = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
    const render = view => { cursor = 0; return useInventoryController(view); };
    const product = { id: 4, revision: 3, label_version: 2, name: "Pan" };
    let controller = render("productos");
    assert.equal(scannerEnabled, true);
    controller.toggleSelected(product);
    controller.editProduct(product);
    controller = render("caja");
    assert.equal(scannerEnabled, false);
    assert.equal(controller.modal, "product");
    assert.equal(controller.editing, product);
    assert.equal(controller.selectedCount, 1);
    controller.openBulkPrice();
    controller = render("productos");
    assert.deepEqual(controller.bulkPriceProducts, [product]);
    assert.notEqual(controller.bulkPriceProducts[0], product);
    assert.equal(controller.bulkPriceProducts[0].revision, 3);
    can.canManageProducts = false;
    can.canEditPrices = false;
    assert.equal(await controller.handleScannedBarcode("123"), "not-found");
    assert.equal(notice.kind, "error");
    found = undefined;
    assert.equal(await controller.handleScannedBarcode("123"), "error");
    found = product;
    assert.equal(await controller.handleScannedBarcode("123"), "found");
    assert.equal(notice.kind, "success");
  } finally { delete globalThis.__inventoryTest; }
});

// Ejecuta el hook con estado persistente y efectos, sin necesitar un navegador.
async function controllerHarness(inventoryChanges = {}) {
  const state = [], dependencies = [], cleanups = [];
  let cursor = 0, effects = [];
  const useState = initial => {
    const index = cursor++;
    if (!(index in state)) state[index] = typeof initial === "function" ? initial() : initial;
    return [state[index], value => { state[index] = typeof value === "function" ? value(state[index]) : value; }];
  };
  globalThis.__inventoryTest = {
    ...selection, ...modal, ...permissions, useState,
    useRef: value => useState(() => ({ current: value }))[0],
    useEffect(effect, deps) {
      const index = cursor++;
      if (!dependencies[index] || deps.some((value, i) => !Object.is(value, dependencies[index][i]))) {
        dependencies[index] = deps;
        effects.push(() => { cleanups[index]?.(); cleanups[index] = effect(); });
      }
    },
    useProducts: () => inventory,
    usePermissions: () => ({ canManageProducts: true }), PRODUCT_PAGE_SIZE: 10,
    useBarcodeKeyboard() {}, scheduleDebouncedSearch(query, update) { update(query); },
  };
  const inventory = {
    page: { summary: { pending: 5 }, total: 20 }, products: [], load() {},
    ...inventoryChanges,
  };
  let source = stripTypeScriptTypes(await readFile(new URL("../src/hooks/useInventoryController.ts", import.meta.url), "utf8"));
  source = source.replace(/import \{([^}]+)\} from "[^"]+";/g,
    (_, names) => `const {${names.replace(/\bas\b/g, ":")}} = globalThis.__inventoryTest;`);
  const { useInventoryController } = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64") + "#" + crypto.randomUUID());
  delete globalThis.__inventoryTest;
  return () => {
    let controller;
    do {
      cursor = 0;
      controller = useInventoryController("productos");
      const pending = effects;
      effects = [];
      pending.forEach(effect => effect());
      if (!pending.length) return controller;
    } while (true);
  };
}

for (const filter of ["query", "printStatus"]) {
  test(`cambiar ${filter} descarta todos los pendientes y sus exclusiones definitivamente`, async () => {
    const render = await controllerHarness();
    let controller = render();
    controller.selectAllPending();
    controller = render();
    controller.toggleSelected({ id: 1, printed: false });
    controller = render();
    assert.equal(controller.selectedCount, 4);
    const setter = filter === "query" ? "setQuery" : "setPrintStatus";
    const original = controller[filter];
    controller[setter](filter === "query" ? "pan" : "pending");
    controller = render();
    assert.equal(controller.selectedCount, 0);
    controller[setter](original);
    controller = render();
    assert.equal(controller.selection.mode, "ids");
    assert.equal(controller.selectedCount, 0);
    controller.selectAllPending();
    controller = render();
    assert.equal(controller.selectedCount, 5);
    assert.deepEqual([...controller.selection.excluded], []);
  });
}

test("la selección manual conserva productos y revisiones entre páginas y filtros", async () => {
  const render = await controllerHarness();
  const product = { id: 1, revision: 7, printed: false };
  let controller = render();
  controller.toggleSelected(product);
  controller = render();
  controller.setPage(2);
  controller.setQuery("otro");
  controller.setPrintStatus("printed");
  controller = render();
  assert.deepEqual(selection.explicitProducts(controller.selection), [product]);
  controller.setQuery("");
  controller.setPrintStatus("all");
  assert.deepEqual(selection.explicitProducts(render().selection), [product]);
});

for (const mode of ["ids", "filter"]) {
  test(`confirmar lote en modo ${mode} conserva omitidos, obsoletos, faltantes y ajenos`, async () => {
    const originalWindow = globalThis.window;
    globalThis.window = { confirm: () => true };
    try {
      const render = await controllerHarness({
        generateLabels: async () => ({ blob: new Blob(["PDF"]), batchId: "batch", productCount: 3, warnings: [{ product_id: 2 }] }),
        confirmLabelBatch: async id => {
          assert.equal(id, "batch");
          return { confirmed_product_ids: [1], marked_count: 1, stale_product_ids: [3], missing_product_ids: [4] };
        },
      });
      const products = [1, 2, 3, 4, 5].map(id => ({ id, printed: false }));
      let controller = render();
      if (mode === "filter") controller.selectAllPending();
      else controller.togglePage(products.slice(0, 4), true);
      controller = render();
      await controller.generateLabels();
      controller = render();
      if (mode === "ids") controller.toggleSelected(products[4]);
      controller = render();
      await controller.confirmLabelBatch();
      controller = render();
      assert.equal(controller.labelPreview, null);
      assert.deepEqual(products.filter(p => selection.isSelected(controller.selection, p)).map(p => p.id), [2, 3, 4, 5]);
      assert.equal(controller.selectedCount, 4);
    } finally { globalThis.window = originalWindow; }
  });
}
