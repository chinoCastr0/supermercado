/** Payload exacto, reintento idempotente y errores definitivos/ambiguos. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import { normalizeMoneyInput } from "../src/utils/money.ts";
test("reintenta el mismo client_id sin confiar en totales del cliente", async () => {
  let source = stripTypeScriptTypes(await readFile(new URL("../src/api/sales.ts", import.meta.url), "utf8"));
  source = source.replace('import { API_URL, authFetch, readError, request } from "./http";',
    "const { API_URL, authFetch, readError, request } = globalThis.__salesTest;");
  source = source.replace('import { normalizeMoneyInput } from "../utils/money";',
    "const { normalizeMoneyInput } = globalThis.__salesTest;");
  const bodies = [];
  let status = 500;
  globalThis.__salesTest = {
    API_URL: "https://example.invalid", normalizeMoneyInput, request() {},
    readError: async () => "Error de prueba",
    authFetch: async (_, options) => {
      bodies.push(JSON.parse(options.body));
      return new Response(JSON.stringify({ id: 1, total: "0.30", change: "0.70" }), { status });
    },
  };
  try {
    const { salesApi, SaleRejectedError } = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
    const sale = { clientId: crypto.randomUUID(), name: "  Mesa 4  ", paid: "1,00", lines: [
      { kind: "manual", lineId: crypto.randomUUID(), name: "Pan", price: "0.10", quantity: 3 },
    ] };
    await assert.rejects(salesApi.create(sale), (error) => !(error instanceof SaleRejectedError));
    status = 201;
    assert.equal((await salesApi.create(sale)).id, 1);
    assert.deepEqual(bodies[0], bodies[1]);
    assert.equal(bodies[0].paid, "1.00");
    assert.equal(bodies[0].name, "Mesa 4");
    assert.equal(bodies[0].client_id, sale.clientId);
    assert.equal("total" in bodies[0], false);
    status = 422;
    await assert.rejects(salesApi.create(sale), SaleRejectedError);
    status = 201;
    const sent = bodies.length;
    for (const paid of ["", "   ", "inválido"]) {
      await assert.rejects(salesApi.create({ ...sale, paid }), SaleRejectedError);
    }
    assert.equal(bodies.length, sent);
    for (const name of [undefined, null, "", "   "]) {
      await salesApi.create({ ...sale, name });
      assert.equal(bodies.at(-1).name, null);
    }
  } finally { delete globalThis.__salesTest; }
});

test("historial de ventas pide una página; total y cantidad vienen del día completo", async () => {
  let source = stripTypeScriptTypes(await readFile(new URL("../src/api/sales.ts", import.meta.url), "utf8"));
  source = source.replace('import { API_URL, authFetch, readError, request } from "./http";',
    "const { API_URL, authFetch, readError, request } = globalThis.__salesTest;");
  source = source.replace('import { normalizeMoneyInput } from "../utils/money";',
    "const { normalizeMoneyInput } = globalThis.__salesTest;");
  const paths = [];
  globalThis.__salesTest = { API_URL: "", normalizeMoneyInput, authFetch() {}, readError() {}, request: async (path) => { paths.push(path); return {}; } };
  try {
    const { salesApi } = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64") + "#list");
    await salesApi.list("2026-10-17", 3, 50);
    await salesApi.list();
    assert.deepEqual(paths, ["/sales?date=2026-10-17&page=3&page_size=50", "/sales?page=1&page_size=50"]);
  } finally { delete globalThis.__salesTest; }
});
