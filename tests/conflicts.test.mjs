/** Conflictos de revisión: detección, comparación de borradores y payloads con expected_revision. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import { closureConflictRows, orderConflictFields, orderDraft, revisionConflict } from "../src/utils/conflicts.ts";

const order = {
  id: 7, revision: 3, supplier: "Café Pérez", supplier_key: "cafe perez", total: "100.00", order_date: "2026-10-16",
  expected_date: "2026-10-17", original_expected_date: "2026-10-17", arrived_date: null, reschedule_count: 0,
  delivered: false, payment_status: "debt", payment_method: "cash", cash_amount: "100.00", mp_amount: "0.00",
  billing: "white", notes: "",
};
const conflictError = (detail) => Object.assign(new Error(detail.message ?? "409"), { status: 409, body: { detail } });

test("detecta sólo 409 revision_conflict y conserva el estado actual", () => {
  const found = revisionConflict(conflictError({ code: "revision_conflict", message: "Otro usuario lo cambió.", current_revision: 3, current: order }));
  assert.deepEqual(found, { message: "Otro usuario lo cambió.", currentRevision: 3, current: order });
  assert.equal(revisionConflict(conflictError({ code: "otro" })), null);
  assert.equal(revisionConflict(Object.assign(new Error("x"), { status: 409, body: { detail: "El cierre está confirmado." } })), null);
  assert.equal(revisionConflict(Object.assign(new Error("x"), { status: 422, body: { detail: { code: "revision_conflict" } } })), null);
  assert.equal(revisionConflict(new Error("red")), null);
  assert.equal(revisionConflict(null), null);
});

test("compara borrador y pedido actual con dinero normalizado, sin falsas diferencias", () => {
  const draft = { ...orderDraft(order), total: "100,00", supplier: " Café Pérez ", notes: "urgente", delivered: true };
  const fields = orderConflictFields(draft, { ...order, total: "100.00" });
  assert.deepEqual(fields.map((f) => f.key), ["delivered", "notes"]);
  assert.deepEqual(fields[0], { key: "delivered", label: "Entrega", mine: "Llegó", current: "No llegó" });
  assert.deepEqual(orderConflictFields(orderDraft(order), order), []);
  const money = orderConflictFields({ ...orderDraft(order), total: "200.00", cash_amount: "200.00" }, order);
  assert.deepEqual(money.map((f) => f.key), ["total", "cash_amount"]);
  assert.notEqual(money[0].mine, money[0].current);
});

test("filas del cierre: subtotales exactos y diferencias por grupo", () => {
  const draft = { cash: ["0.10", "0.20"], transfers: ["1.00", "2.00"], posnet: ["0.00"], orders: ["0.00"] };
  const current = { cash: ["0.30", "0.00"], transfers: ["3.00"], posnet: ["0.00"], orders: ["0.00"] };
  const rows = closureConflictRows(draft, current);
  assert.deepEqual(rows.map((r) => [r.key, r.mine, r.current]), [
    ["cash", "0.30", "0.30"], ["transfers", "3.00", "3.00"], ["posnet", "0.00", "0.00"], ["orders", "0.00", "0.00"]]);
  // Mismo subtotal con otro desglose también se señala.
  assert.deepEqual(rows.map((r) => r.differs), [true, true, false, false]);
});

async function adapter(file, exportName) {
  let source = stripTypeScriptTypes(await readFile(new URL(`../src/api/${file}`, import.meta.url), "utf8"));
  source = source.replace('import { request } from "./http";', "const { request } = globalThis.__adapterTest;");
  const calls = [];
  globalThis.__adapterTest = { request: async (path, init) => { calls.push({ path, method: init?.method ?? "GET", body: init?.body ? JSON.parse(init.body) : null }); return {}; } };
  const module = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64") + "#" + crypto.randomUUID());
  return { api: module[exportName], calls };
}

test("pedidos: editar, entregar y anular envían la revisión esperada", async () => {
  try {
    const { api, calls } = await adapter("orders.ts", "ordersApi");
    await api.update(7, orderDraft(order), 3);
    await api.delivery(7, true, 3);
    await api.remove(7, 3);
    const clientId = crypto.randomUUID();
    await api.create(orderDraft(order), clientId);
    assert.deepEqual(calls.map((c) => [c.method, c.path]), [["PUT", "/orders/7"], ["PATCH", "/orders/7/delivery"],
      ["POST", "/orders/7/cancel"], ["POST", "/orders"]]);
    assert.deepEqual(calls[2].body, { expected_revision: 3 });
    assert.equal(calls[0].body.expected_revision, 3);
    assert.deepEqual(calls[1].body, { delivered: true, expected_revision: 3 });
    assert.equal("expected_revision" in calls[3].body, false);
    assert.equal(calls[3].body.client_id, clientId);
  } finally { delete globalThis.__adapterTest; }
});

test("pago es una acción explícita con revisión; lecturas acotadas: ventana, resumen y páginas", async () => {
  try {
    const { api, calls } = await adapter("orders.ts", "ordersApi");
    await api.pay(7, 3);
    await api.history(7, 100);
    await api.cancelled(2);
    await api.list("2026-10-01", "2026-10-31");
    await api.summary();
    await api.period("2026-10-01", "2026-10-31", 3);
    assert.deepEqual(calls, [
      { path: "/orders/7/pay", method: "POST", body: { expected_revision: 3 } },
      { path: "/orders/7/history?after_sequence=100&limit=100", method: "GET", body: null },
      { path: "/orders/cancelled?page=2&page_size=20", method: "GET", body: null },
      { path: "/orders?expected_from=2026-10-01&expected_to=2026-10-31", method: "GET", body: null },
      { path: "/orders/summary", method: "GET", body: null },
      { path: "/orders/period?start=2026-10-01&end=2026-10-31&page=3&page_size=20", method: "GET", body: null },
    ]);
  } finally { delete globalThis.__adapterTest; }
});

test("cierres: confirmar envía importes revisados y revisión en una sola petición", async () => {
  try {
    const { api, calls } = await adapter("cashClosures.ts", "closuresApi");
    const amounts = { cash: ["1.00", "0.00"], transfers: ["0.00"], posnet: ["0.00"], orders: ["0.00"] };
    await api.confirm("2026-10-17", amounts, 0);
    await api.save("2026-10-17", amounts, 2);
    await api.reopen("2026-10-17", 4);
    await api.history("2026-10-17", 5);
    assert.deepEqual(calls, [
      { path: "/cash-closures/2026-10-17/confirm", method: "POST", body: { amounts, expected_revision: 0 } },
      { path: "/cash-closures/2026-10-17", method: "PUT", body: { amounts, expected_revision: 2 } },
      { path: "/cash-closures/2026-10-17/reopen", method: "POST", body: { expected_revision: 4 } },
      { path: "/cash-closures/2026-10-17/history?after_revision=5&limit=100", method: "GET", body: null },
    ]);
  } finally { delete globalThis.__adapterTest; }
});
