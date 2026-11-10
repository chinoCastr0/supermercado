import { readFile, readdir } from "node:fs/promises";
import assert from "node:assert/strict";
const worker = await readFile("dist/service-worker.js", "utf8");
assert(!worker.includes("__PWA_RELEASE__") && !worker.includes("__PWA_PRECACHE__"), "PWA build step missing");
for (const file of await readdir("dist/assets")) {
  if (!file.endsWith(".js")) continue;
  const text = await readFile(`dist/assets/${file}`, "utf8");
  for (const forbidden of ["e2e-identity", "org_e2e_", "pk_test_e2e_fake"]) {
    assert(!text.includes(forbidden), `Test identity leaked into ${file}`);
  }
}
console.log("Release has versioned PWA and no E2E identity module");
