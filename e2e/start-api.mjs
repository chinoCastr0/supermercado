import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
const local = process.platform === "win32" ? "backend/.venv/Scripts/python.exe" : "backend/.venv/bin/python";
const child = spawn(existsSync(local) ? local : "python", ["e2e/server.py"], { stdio: "inherit" });
child.on("exit", code => process.exit(code ?? 1));
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
