import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { validTheme, validIdentity, readAppearance, applyPreference } from "../src/utils/appearance.ts";
test("preferencias: valores cerrados y predeterminados", () => {
  for (const value of ["system", "light", "dark"]) assert.equal(validTheme(value), value);
  for (const value of ["actual", "pastel"]) assert.equal(validIdentity(value), value);
  for (const value of [null, undefined, "", "other", {}, 1]) {
    assert.equal(validTheme(value), "system"); assert.equal(validIdentity(value), "actual");
  }
});
test("almacenamiento inaccesible: conserva valores predeterminados y aplicación local", () => {
  const blocked = { getItem() { throw Error("bloqueado"); }, setItem() { throw Error("bloqueado"); } };
  assert.deepEqual(readAppearance(blocked), { theme: "system", identity: "actual" });
  const attributes = { theme: "dark" };
  applyPreference("identity", "pastel", attributes, blocked);
  assert.deepEqual(attributes, { theme: "dark", identity: "pastel" });
  applyPreference("theme", "system", attributes, blocked);
  assert.deepEqual(attributes, { identity: "pastel" });
});
test("persistencia y ejes independientes; Actual elimina data-identity", () => {
  const values = new Map(), storage = { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) };
  const attributes = {};
  applyPreference("theme", "light", attributes, storage);
  applyPreference("identity", "pastel", attributes, storage);
  assert.deepEqual(readAppearance(storage), { theme: "light", identity: "pastel" });
  applyPreference("identity", "actual", attributes, storage);
  assert.deepEqual(attributes, { theme: "light" });
  applyPreference("theme", "invalid", attributes, storage);
  assert.deepEqual(attributes, {});
  assert.deepEqual(readAppearance(storage), { theme: "system", identity: "actual" });
});
test("arranque previo a React mantiene el contrato del módulo, incluso sin almacenamiento", () => {
  const script = readFileSync(new URL("../index.html", import.meta.url), "utf8").match(/<script>([\s\S]*?)<\/script>/)[1];
  for (const theme of ["system", "light", "dark", "invalid", null]) {
    for (const identity of ["actual", "pastel", "invalid", null]) {
      const dataset = {};
      const localStorage = { getItem: key => key === "supermercado-theme" ? theme : identity };
      runInNewContext(script, { document: { documentElement: { dataset } }, localStorage });
      assert.equal(validTheme(dataset.theme), validTheme(theme));
      assert.equal(validIdentity(dataset.identity), validIdentity(identity));
    }
  }
  const dataset = {};
  runInNewContext(script, { document: { documentElement: { dataset } }, get localStorage() { throw Error("bloqueado"); } });
  assert.deepEqual(dataset, {});
});
