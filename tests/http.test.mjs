/** Contrato del transporte compartido, sin Clerk ni servidor externos. */
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
import { forbiddenMessage } from "../src/utils/permissions.ts";

test("transporte conserva token, headers, 204, dinero textual y errores estructurados", async () => {
  let source = stripTypeScriptTypes(await readFile(new URL("../src/api/http.ts", import.meta.url), "utf8"));
  source = source.replace('import { getToken } from "@clerk/react";', 'const getToken = async () => "session-token";')
    .replace('import { forbiddenMessage } from "../utils/permissions";', 'const forbiddenMessage = globalThis.__httpForbidden;')
    .replace("import.meta.env.VITE_API_URL", '"/api/"');
  globalThis.__httpForbidden = forbiddenMessage;
  const original = globalThis.fetch;
  try {
    const { request, HttpError } = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
    let response = new Response(null, { status: 204 });
    globalThis.fetch = async (url, init) => {
      assert.equal(url, "/api/check");
      assert.equal(init.headers.get("Authorization"), "Bearer session-token");
      assert.equal(init.headers.get("X-Test"), "preserved");
      return response;
    };
    const send = () => request("/check", { headers: { "X-Test": "preserved" } });
    assert.equal(await send(), undefined);
    response = new Response('{"total":"0.30"}');
    assert.deepEqual(await send(), { total: "0.30" });
    for (const [status, body] of [
      [409, { detail: { code: "revision_conflict", message: "Revisar", current: { revision: 2 } } }],
      [403, { detail: { code: "missing_permission", permission: "org:products:manage" } }],
      [422, { detail: [{ msg: "Importe inválido" }] }],
    ]) {
      response = new Response(JSON.stringify(body), { status });
      await assert.rejects(send(), error => {
        assert.ok(error instanceof HttpError);
        assert.equal(error.status, status);
        assert.deepEqual(error.body, body);
        assert.equal(error.message, status === 403 ? forbiddenMessage(body) : status === 409 ? "Revisar" : "Importe inválido");
        return true;
      });
    }
    response = new Response("not JSON", { status: 500 });
    await assert.rejects(send(), error => error instanceof HttpError && error.body === null && error.message === "No se pudo completar la operación.");
  } finally {
    globalThis.fetch = original;
    delete globalThis.__httpForbidden;
  }
});
