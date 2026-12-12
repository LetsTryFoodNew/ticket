// Run a Python module inside backend/.venv, cross-platform.
// Usage: node scripts/py.mjs [--cwd <dir>] <module> [args...]
import { spawnSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const isWin = process.platform === "win32";
const venvPy = isWin
  ? join(root, "backend", ".venv", "Scripts", "python.exe")
  : join(root, "backend", ".venv", "bin", "python");

const argv = process.argv.slice(2);
let cwd = root;
if (argv[0] === "--cwd") {
  cwd = resolve(root, argv[1]);
  argv.splice(0, 2);
}

const r = spawnSync(venvPy, ["-m", ...argv], { cwd, stdio: "inherit" });
if (r.error) {
  console.error(`Cannot run ${venvPy}. Run "npm run setup" first.`);
  process.exit(1);
}
process.exit(r.status ?? 1);
