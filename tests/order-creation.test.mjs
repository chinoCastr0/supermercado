import test from "node:test";
import assert from "node:assert/strict";
import { restoreOrderAttempt, persistOrderAttempt, submitOrderAttempt } from "../src/utils/orderCreation.ts";

const draft = { supplier: "Pan", total: "100.00", order_date: "2026-11-06", expected_date: "2026-11-07", delivered: false, payment_status: "debt", payment_method: "cash", cash_amount: "100.00", mp_amount: "0.00", billing: "white", notes: "" };
const attempt = () => ({ clientId: crypto.randomUUID(), draft: { ...draft }, submitted: false });
function storage() {
  const values = new Map();
  return { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) };
}

test("respuesta perdida, recarga, reintento exacto y creación realmente nueva", async () => {
  const store = storage(), original = attempt(), calls = [];
  persistOrderAttempt(store, "user:org-a", original);
  assert.deepEqual(restoreOrderAttempt(store, "user:org-a"), original);
  await assert.rejects(submitOrderAttempt(store, "user:org-a", original, async (body, id) => {
    calls.push({ body, id });
    assert.equal(restoreOrderAttempt(store, "user:org-a").submitted, true);
    throw new TypeError("La respuesta se perdió después del commit");
  }));
  const restored = restoreOrderAttempt(store, "user:org-a");
  assert.equal(restored.submitted, true);
  assert.equal(restoreOrderAttempt(store, "user:org-b"), null);
  assert.equal(restoreOrderAttempt(store, "other:org-a"), null);
  await submitOrderAttempt(store, "user:org-a", restored, async (body, id) => {
    calls.push({ body, id }); return { ok: true };
  });
  assert.deepEqual(calls[0], calls[1]);
  assert.equal(restoreOrderAttempt(store, "user:org-a"), null);
  const fresh = attempt();
  assert.notEqual(fresh.clientId, original.clientId);
  await submitOrderAttempt(store, "user:org-a", fresh, async () => ({ ok: true }));
});

test("rechazo inicial permite corregir; rechazo posterior no borra incertidumbre", async () => {
  const store = storage(), original = attempt();
  const first = await submitOrderAttempt(store, "key", original, async () => ({ ok: false, rejected: true }));
  assert.equal(first.attempt.submitted, false);
  const ambiguous = await submitOrderAttempt(store, "key", original, async () => ({ ok: false }));
  const later = await submitOrderAttempt(store, "key", ambiguous.attempt, async () => ({ ok: false, rejected: true }));
  assert.equal(later.attempt.submitted, true);
  assert.equal(later.attempt.clientId, original.clientId);
});

test("almacenamiento no disponible impide enviar; borrador corrupto no genera clave nueva", async () => {
  let calls = 0;
  await assert.rejects(submitOrderAttempt({ setItem() { throw new Error("quota"); } }, "key", attempt(), async () => { calls++; return { ok: true }; }));
  assert.equal(calls, 0);
  const store = storage(); store.setItem("key", "{}");
  assert.throws(() => restoreOrderAttempt(store, "key"));
});
