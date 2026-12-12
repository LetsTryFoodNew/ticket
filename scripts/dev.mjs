// Start backend, frontend and website together, cross-platform.
import { spawn } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const isWin = process.platform === "win32";
const venvPy = isWin
  ? join(root, "backend", ".venv", "Scripts", "python.exe")
  : join(root, "backend", ".venv", "bin", "python");

const jobs = [
  { name: "backend ", cmd: venvPy, args: ["-m", "uvicorn", "app.main:app", "--reload", "--port", "8000"], cwd: join(root, "backend") },
  { name: "frontend", cmd: "npm", args: ["run", "dev"], cwd: join(root, "frontend"), shell: isWin },
  { name: "website ", cmd: venvPy, args: ["-m", "http.server", "3000", "--directory", join(root, "website")], cwd: root },
];

const children = jobs.map(({ name, cmd, args, cwd, shell }) => {
  const child = spawn(cmd, args, { cwd, shell: Boolean(shell), stdio: ["ignore", "pipe", "pipe"] });
  const tag = `[${name}] `;
  const pipe = (stream, out) =>
    stream.on("data", (buf) => {
      for (const line of buf.toString().split("\n")) {
        if (line.trim()) out.write(tag + line + "\n");
      }
    });
  pipe(child.stdout, process.stdout);
  pipe(child.stderr, process.stderr);
  child.on("error", (err) => console.error(`${tag}${err.message}`));
  child.on("exit", (code) => {
    if (code !== 0 && code !== null) console.error(`${tag}exited with code ${code}`);
  });
  return child;
});

function stop() {
  for (const child of children) child.kill("SIGTERM");
  process.exit(0);
}
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
