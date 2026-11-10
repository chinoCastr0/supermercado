/** Selección entre páginas, consulta paginada y pedido de carteles sin descargar el catálogo. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import {
  canToggle, emptySelection, explicitProducts, isSelected, labelRequest, selectAllPending,
  selectionCount, syncWithFilters, toggleMany, toggleProduct, withoutIds,
} from "../src/utils/productSelection.ts";
import { buildProductPageQuery } from "../src/utils/productSearch.ts";

const product = (id, printed = false, revision = 1) => ({ id, printed, revision, label_version: revision, name: `P${id}`, barcode: String(id) });
const filters = { search: "leche", printStatus: "all" };

test("selección manual: conserva copias observadas entre páginas y filtros", () => {
  let selection = toggleProduct(emptySelection, product(1, false, 3));
  selection = toggleMany(selection, [product(11), product(12, true)], true); // otra página
  assert.equal(selectionCount(selection), 3);
  assert.equal(isSelected(selection, product(12, true)), true);
  // La copia observada (revision 3) es la que viaja como precondición.
  assert.equal(explicitProducts(selection).find((p) => p.id === 1).revision, 3);
  // Cambiar filtros no descarta la selección manual.
  assert.equal(syncWithFilters(selection, { search: "pan", printStatus: "pending" }), selection);
  selection = toggleMany(selection, [product(11), product(12, true)], false);
  assert.deepEqual(explicitProducts(selection).map((p) => p.id), [1]);
  assert.deepEqual(labelRequest(selection, filters, "name"), { kind: "ids", productIds: [1] });
  assert.equal(selectionCount(withoutIds(selection, [1])), 0);
});

test("todos los pendientes: el servidor resuelve el filtro; exclusiones explícitas", () => {
  let selection = selectAllPending(filters, 1500);
  assert.equal(selectionCount(selection), 1500);
  assert.equal(isSelected(selection, product(5)), true);
  assert.equal(isSelected(selection, product(6, true)), false); // impreso: fuera del conjunto
  assert.equal(canToggle(selection, product(6, true)), false);
  selection = toggleProduct(selection, product(5));
  selection = toggleMany(selection, [product(7), product(8, true)], false);
  assert.equal(selectionCount(selection), 1498);
  assert.equal(isSelected(selection, product(5)), false);
  // No hay copias observadas: precio, borrado y marcado quedan deshabilitados.
  assert.deepEqual(explicitProducts(selection), []);
  assert.deepEqual(labelRequest(selection, { search: "otro", printStatus: "all" }, "price-asc"),
    { kind: "filter", filters, sort: "price-asc", excludeIds: [5, 7] });
  selection = toggleProduct(selection, product(5));
  assert.equal(selectionCount(selection), 1499);
  // Cambiar búsqueda o estado descarta la selección por filtro.
  assert.equal(syncWithFilters(selection, { search: "leche ", printStatus: "all" }), selection);
  assert.equal(syncWithFilters(selection, { search: "leche", printStatus: "pending" }), emptySelection);
  const remaining = withoutIds(selection, [1, 1]);
  assert.deepEqual([...remaining.excluded], [7, 1]);
  assert.equal(selectionCount(remaining), 1498);
  assert.equal(isSelected(remaining, product(2)), true);
});

test("sin selección, generar carteles pide los pendientes del filtro visible al servidor", () => {
  assert.deepEqual(labelRequest(emptySelection, filters, "updated-desc"),
    { kind: "filter", filters, sort: "updated-desc", excludeIds: [] });
});

test("la página se pide con orden, tamaño y filtros; sin skip/limit del catálogo", () => {
  const query = new URLSearchParams(buildProductPageQuery({ search: " coca 500 ml ", printStatus: "pending", sort: "price-desc", page: 3, pageSize: 10 }));
  assert.deepEqual(Object.fromEntries(query), { page: "3", page_size: "10", sort: "price-desc", print_status: "pending", search: "coca 500 ml" });
  assert.equal(new URLSearchParams(buildProductPageQuery({ search: "", printStatus: "all", sort: "name", page: 1, pageSize: 10 })).has("search"), false);
});

async function productsModule(fetchImpl) {
  let source = stripTypeScriptTypes(await readFile(new URL("../src/api/products.ts", import.meta.url), "utf8"));
  const http = stripTypeScriptTypes(await readFile(new URL("../src/api/http.ts", import.meta.url), "utf8"));
  source = http + source.replace(/import \{[^}]+\} from "\.\/http";/g, "").replace(/export \{[^}]+\} from "\.\/http";/g, "");
  source = source.replace('import { getToken } from "@clerk/react";', "const getToken = async () => null;")
    .replace('import { forbiddenMessage } from "../utils/permissions";', "const forbiddenMessage = () => 'Prohibido';")
    .replace('import { buildProductPageQuery } from "../utils/productSearch";', "const buildProductPageQuery = () => '';")
    .replaceAll("import.meta.env.VITE_API_URL", '"/api"');
  globalThis.fetch = fetchImpl;
  return import("data:text/javascript;base64," + Buffer.from(source).toString("base64") + "#" + crypto.randomUUID());
}

test("carteles por filtro envían el criterio; un render fallido reintenta el mismo lote", async () => {
  const original = globalThis.fetch;
  const calls = [];
  const pdf = () => new Response("PDF", { status: 200, headers: { "X-Print-Batch-Id": "lote-1", "X-Print-Product-Count": "2" } });
  try {
    const { productsApi } = await productsModule(async (url, init) => {
      calls.push({ url: String(url), method: init?.method ?? "GET", body: init?.body ? JSON.parse(init.body) : null });
      if (String(url).endsWith("/labels/generate"))
        return new Response(JSON.stringify({ detail: { code: "label_render_failed", batch_id: "lote-1" } }), { status: 500 });
      return pdf();
    });
    const result = await productsApi.generateLabels({ kind: "filter", filters: { search: " leche ", printStatus: "pending" }, sort: "name", excludeIds: [4] });
    assert.equal(result.batchId, "lote-1");
    assert.equal(result.productCount, 2);
    assert.deepEqual(calls.map((c) => [c.method, c.url.replace(/^.*\/api/, "")]), [["POST", "/labels/generate"], ["GET", "/labels/batches/lote-1/pdf"]]);
    assert.deepEqual(calls[0].body, { selection: { filter: { search: "leche", print_status: "pending" }, sort: "name", exclude_ids: [4] } });
  } finally { globalThis.fetch = original; }
});

test("carteles por IDs mantienen el contrato explícito y no reintentan otros errores", async () => {
  const original = globalThis.fetch;
  let count = 0;
  try {
    const { productsApi } = await productsModule(async () => {
      count++;
      return new Response(JSON.stringify({ detail: "Ningún producto tiene un código de barras representable." }), { status: 422 });
    });
    await assert.rejects(productsApi.generateLabels({ kind: "ids", productIds: [1, 2] }), /representable/);
    assert.equal(count, 1);
  } finally { globalThis.fetch = original; }
});
