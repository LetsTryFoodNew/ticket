// One-command install: Python venv + backend deps + frontend deps.
// The website is plain static files, so it has nothing to install.
import { spawnSync } from "node:child_process";
import { existsSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const backend = join(root, "backend");
const isWin = process.platform === "win32";
const venvPy = isWin
  ? join(backend, ".venv", "Scripts", "python.exe")
  : join(backend, ".venv", "bin", "python");

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, { stdio: "inherit", ...opts });
  if (r.error) {
    console.error(`Failed to run ${cmd}: ${r.error.message}`);
    process.exit(1);
  }
  if (r.status !== 0) process.exit(r.status ?? 1);
}

// AGENTS.md requires Python 3.11+. `python3` is often older, so probe first.
function findPython() {
  const candidates = isWin
    ? ["py", "python3", "python"]
    : ["python3.13", "python3.12", "python3.11", "python3", "python"];
  for (const cmd of candidates) {
    const args = cmd === "py" ? ["-3", "-c", "import sys;print(sys.version_info[1])"] : ["-c", "import sys;print(sys.version_info[1])"];
    const r = spawnSync(cmd, args, { encoding: "utf8" });
    if (r.status === 0) {
      const minor = Number(r.stdout.trim());
      if (minor >= 11) return { cmd, args: cmd === "py" ? ["-3"] : [] };
    }
  }
  return null;
}

function venvMinor() {
  if (!existsSync(venvPy)) return null;
  const r = spawnSync(venvPy, ["-c", "import sys;print(sys.version_info[1])"], { encoding: "utf8" });
  return r.status === 0 ? Number(r.stdout.trim()) : null;
}

const existing = venvMinor();
if (existing !== null && existing < 11) {
  console.log(`backend/.venv uses Python 3.${existing}. Recreating it with 3.11+ ...`);
  rmSync(join(backend, ".venv"), { recursive: true, force: true });
}

if (!existsSync(venvPy)) {
  const py = findPython();
  if (!py) {
    console.error("Python 3.11 or newer not found. Install it, then run this again.");
    process.exit(1);
  }
  console.log(`Creating backend/.venv with ${py.cmd} ...`);
  run(py.cmd, [...py.args, "-m", "venv", join(backend, ".venv")]);
}

console.log("Installing backend dependencies ...");
run(venvPy, ["-m", "pip", "install", "--upgrade", "pip"]);
run(venvPy, ["-m", "pip", "install", "-r", join(backend, "requirements.txt")]);

console.log("Installing frontend dependencies ...");
run("npm", ["install"], { cwd: join(root, "frontend"), shell: isWin });

console.log("\nDone. Next: npm run dev");
