import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";

async function loadModule(path, globals) {
  let source = stripTypeScriptTypes(await readFile(new URL(path, import.meta.url), "utf8"));
  source = source.replace(/export \{[^}]+\} from "\.\/http";/g, "");
  source = source.replace(/import \{([^}]+)\} from "[^"]+";/g, (_, names) => `const {${names}} = globalThis.__manualLabels;`);
  source = source.replaceAll("import.meta.env.VITE_API_URL", '"/api"');
  globalThis.__manualLabels = globals;
  return import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
}

test("adaptador envía versiones observadas y conserva el 409 sin reintento", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  const detail = { code: "label_version_conflict", message: "No se modificó ningún cartel.", conflicts: [{ id: 1, expected_label_version: 3, current_label_version: 4 }] };
  globalThis.fetch = async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body) });
    return new Response(JSON.stringify({ detail }), { status: 409 });
  };
  try {
    const http = await loadModule("../src/api/http.ts", { getToken: async () => null });
    const { HttpError } = http;
    const { productsApi } = await loadModule("../src/api/products.ts", http);
    await assert.rejects(productsApi.setPrintStatus([{ id: 1, label_version: 3 }, { id: 2, label_version: 8 }], true), error => {
      assert.ok(error instanceof HttpError);
      assert.equal(error.status, 409);
      assert.deepEqual(error.body.detail, detail);
      assert.equal(error.message, detail.message);
      return true;
    });
    assert.deepEqual(calls, [{ url: "/api/labels/status", body: { products: [{ id: 1, expected_label_version: 3 }, { id: 2, expected_label_version: 8 }], printed: true } }]);
  } finally { globalThis.fetch = originalFetch; delete globalThis.__manualLabels; }
});

test("hook no reemplaza versiones ni reintenta ante conflicto; deja revisar y recargar", async () => {
  let state = [], cursor = 0, reject = true, loads = 0;
  const calls = [];
  const useState = initial => {
    const index = cursor++;
    if (!(index in state)) state[index] = typeof initial === "function" ? initial() : initial;
    return [state[index], value => { state[index] = typeof value === "function" ? value(state[index]) : value; }];
  };
  const api = {
    page: async () => { loads++; return { items: [{ id: 1, label_version: 9 }], total: 1, page: 1, page_size: 10, sort: "updated-desc", summary: { total: 1, pending: 1 } }; },
    setPrintStatus: async (products, printed) => {
      calls.push({ products, printed });
      if (reject) throw new Error("Cambió el cartel. No se modificó ningún cartel. Recargá y revisá.");
      return { updated_count: products.length };
    },
  };
  try {
    const { useProducts } = await loadModule("../src/hooks/useProducts.ts", { productsApi: api, useState, useCallback: fn => fn, useRef: value => useState(() => ({ current: value }))[0] });
    const render = () => { cursor = 0; return useProducts(); };
    await render().load();
    const observed = [{ id: 1, label_version: 2 }];
    assert.equal(await render().setPrintStatus(observed, true), false);
    assert.deepEqual(calls, [{ products: observed, printed: true }]);
    assert.equal(loads, 1); // no obtiene otra versión para confirmar automáticamente
    assert.equal(render().notice.kind, "error");
    assert.match(render().notice.message, /No se modificó ningún cartel/);
    assert.equal(render().isSaving, false);
    reject = false;
    await render().load();
    assert.equal(await render().setPrintStatus(render().products, false), true);
    assert.deepEqual(calls[1], { products: [{ id: 1, label_version: 9 }], printed: false });
    assert.equal(render().notice.kind, "success");
  } finally { delete globalThis.__manualLabels; }
});
