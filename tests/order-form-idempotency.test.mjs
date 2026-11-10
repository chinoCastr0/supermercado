/** Ejecuta el formulario con hooks/JSX mínimos: sin navegador ni sesión Clerk. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
import * as creation from "../src/utils/orderCreation.ts";
import * as conflicts from "../src/utils/conflicts.ts";
import * as orders from "../src/utils/orders.ts";
import * as money from "../src/utils/money.ts";

test("formulario conserva intento bloqueado al recargar y genera otro ID al completar", async () => {
  let slots = [], cursor = 0;
  const useState = initial => {
    const index = cursor++;
    if (!(index in slots)) slots[index] = typeof initial === "function" ? initial() : initial;
    return [slots[index], value => { slots[index] = typeof value === "function" ? value(slots[index]) : value; }];
  };
  const jsx = (type, props) => ({ type, props });
  const values = new Map();
  const previous = globalThis.sessionStorage;
  globalThis.sessionStorage = { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k) };
  globalThis.__orderForm = { ...creation, ...conflicts, ...orders, ...money, businessToday: () => "2026-11-06", useState, useRef: value => useState(() => ({ current: value }))[0], jsx, jsxs: jsx, Fragment: "fragment", Modal: "modal", OrderDatePicker: "date-picker" };
  try {
    let source = ts.transpileModule(await readFile(new URL("../src/components/OrderForm.tsx", import.meta.url), "utf8"), { compilerOptions: { module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 } }).outputText;
    source = source.replace(/import \{([^}]+)\} from "[^"]+";/g, (_, names) => `const {${names.replaceAll(" as ", ": ")}} = globalThis.__orderForm;`);
    const { OrderForm } = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
    const calls = [];
    let ok = false, closed = 0;
    const props = { order: null, storageKey: "order-create:v1:user:org", suppliers: [], busy: false, error: "", onClose: () => closed++, onSave: async (body, base, id) => { calls.push({ body, base, id }); return ok ? { ok: true } : { ok: false, conflict: null }; } };
    const render = () => { cursor = 0; return OrderForm(props); };
    const all = (node) => !node || typeof node !== "object" ? [] : Array.isArray(node) ? node.flatMap(all) : [node, ...all(node.props?.children)];
    const find = (predicate) => all(render()).find(predicate);
    const fill = () => {
      find(n => n.type === "input" && n.props.list === "order-suppliers").props.onChange({ target: { value: "Proveedor" } });
      find(n => n.type === "input" && n.props.inputMode === "decimal").props.onChange({ target: { value: "100" } });
      find(n => n.type === "date-picker").props.onChange("2026-11-07");
    };
    const submit = () => find(n => n.type === "form").props.onSubmit({ preventDefault() {} });
    fill();
    assert.equal(creation.restoreOrderAttempt(sessionStorage, props.storageKey).draft.supplier, "Proveedor");
    await submit();
    assert.equal(calls.length, 1);
    assert.equal(find(n => n.type === "fieldset").props.disabled, true);
    assert.equal(creation.restoreOrderAttempt(sessionStorage, props.storageKey).submitted, true);
    // Recarga: todos los hooks se reconstruyen desde sessionStorage.
    slots = [];
    assert.equal(find(n => n.type === "fieldset").props.disabled, true);
    assert.equal(find(n => n.type === "input" && n.props.list === "order-suppliers").props.value, "Proveedor");
    ok = true;
    await submit();
    assert.deepEqual(calls[1], calls[0]);
    assert.equal(closed, 1);
    assert.equal(creation.restoreOrderAttempt(sessionStorage, props.storageKey), null);
    slots = [];
    fill();
    // Dos submits del mismo render antes de resolver: sólo una llamada.
    const submitHandler = find(n => n.type === "form").props.onSubmit;
    await Promise.all([submitHandler({ preventDefault() {} }), submitHandler({ preventDefault() {} })]);
    assert.equal(calls.length, 3);
    assert.notEqual(calls[2].id, calls[0].id);
    assert.equal(closed, 2);
  } finally {
    if (previous === undefined) delete globalThis.sessionStorage;
    else globalThis.sessionStorage = previous;
    delete globalThis.__orderForm;
  }
});
