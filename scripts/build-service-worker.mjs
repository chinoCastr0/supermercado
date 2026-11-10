import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export async function buildServiceWorker(directory) {
  const root = resolve(directory);
  const files = (await readdir(root, { recursive: true, withFileTypes: true }))
    .filter(entry => entry.isFile() && entry.name !== "service-worker.js" && !entry.name.endsWith(".map"))
    .map(entry => relative(root, join(entry.parentPath, entry.name)).replaceAll("\\", "/")).sort();
  if (!files.includes("index.html")) throw new Error("Missing built index.html");
  const hash = createHash("sha256");
  for (const file of files) hash.update(file).update(await readFile(join(root, file)));
  const template = await readFile(new URL("../public/service-worker.js", import.meta.url), "utf8");
  hash.update(template);
  const release = hash.digest("hex").slice(0, 20);
  await writeFile(join(root, "service-worker.js"), template
    .replace("__PWA_RELEASE__", release)
    .replace("__PWA_PRECACHE__", JSON.stringify(files.map(file => `/${file}`))));
  return release;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  console.log(`PWA release ${await buildServiceWorker("dist")}`);
}
