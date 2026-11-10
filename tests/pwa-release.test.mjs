import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, writeFile, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { buildServiceWorker } from "../scripts/build-service-worker.mjs";
import e2eConfig from "../e2e/vite.config.mjs";

test("release cambia por contenido y el harness E2E rechaza builds", async () => {
  assert.throws(() => e2eConfig({ command: "build" }), /cannot be built/);
  const directory = await mkdtemp(join(tmpdir(), "pwa-unit-"));
  try {
    await writeFile(join(directory, "index.html"), "release one");
    await writeFile(join(directory, "lazy.js"), "export const value=1");
    const first = await buildServiceWorker(directory);
    assert.equal(await buildServiceWorker(directory), first);
    const worker = await readFile(join(directory, "service-worker.js"), "utf8");
    assert(worker.includes('"/lazy.js"'));
    await writeFile(join(directory, "lazy.js"), "export const value=2");
    assert.notEqual(await buildServiceWorker(directory), first);
  } finally { await rm(directory, { recursive: true, force: true }); }
});
