import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, existsSync } from "node:fs";
import { createServer } from "node:net";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { loadEnvFile } from "node:process";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const uv = resolve(root, "scripts/uv-local.sh");
const envFile = resolve(root, ".env");
if (existsSync(envFile)) loadEnvFile(envFile);
const data = resolve(root, process.env.KOTOBA_DATA_DIR || "data");
const env = {
  ...process.env,
  KOTOBA_DATA_DIR: data,
  NEXT_TELEMETRY_DISABLED: "1",
  HF_HUB_DISABLE_TELEMETRY: "1",
  HF_HUB_DISABLE_IMPLICIT_TOKEN: "1",
  HF_HOME: resolve(data, "models/.hub"),
  TMPDIR: resolve(data, "temp"),
};

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { cwd: root, env, stdio: "inherit", ...options });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}

function python(args, options = {}) {
  run("sh", [uv, "run", "--no-sync", "--offline", ...args], options);
}

function port(value, fallback) {
  const number = Number(value ?? fallback);
  if (!Number.isInteger(number) || number < 1 || number > 65535) throw Error("端口必须在 1–65535 之间。");
  return number;
}

function available(portNumber) {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once("error", (error) => reject(Error(
      error.code === "EADDRINUSE" ? `端口 ${portNumber} 已被占用，请在 .env 中选择可用端口。` : error.message,
    )));
    server.listen(portNumber, "127.0.0.1", () => server.close(resolve));
  });
}

async function dev() {
  const webPort = port(env.KOTOBA_WEB_PORT, 3000);
  const apiPort = port(env.KOTOBA_API_PORT, 8000);
  if (webPort === apiPort) throw Error("Web 和 API 必须使用不同端口。");
  await Promise.all([available(webPort), available(apiPort)]);
  python(["python", "-m", "app.cli", "init"]);
  const children = new Set();
  let closing = false;
  let deadline;
  function stop(code) {
    if (closing) return;
    closing = true;
    process.exitCode = code;
    for (const child of children) child.kill("SIGTERM");
    deadline = setTimeout(() => {
      for (const child of children) child.kill("SIGKILL");
    }, 45_000);
    deadline.unref();
  }
  function start(command, args, childEnv = env, cwd = root) {
    const child = spawn(command, args, { cwd, env: childEnv, stdio: "inherit" });
    children.add(child);
    child.once("error", (error) => {
      children.delete(child);
      console.error(error.message);
      stop(1);
    });
    child.once("exit", (code) => {
      children.delete(child);
      if (!closing) stop(code || 1);
      if (!children.size) clearTimeout(deadline);
    });
  }
  process.on("SIGTERM", () => stop(0));
  process.on("SIGINT", () => stop(0));
  // Launch executables directly so signals reach the worker and servers.
  const executable = resolve(root, "apps/api/.venv/bin/python");
  start(executable, ["-m", "app.workers.transcribe"], env, resolve(root, "apps/api"));
  start(executable, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(apiPort),
    "--no-access-log", "--timeout-graceful-shutdown", "3"], env, resolve(root, "apps/api"));
  start(process.execPath, [resolve(root, "apps/web/node_modules/next/dist/bin/next"), "dev", "--webpack",
    "--hostname", "127.0.0.1", "--port", String(webPort)], {
    ...env, NEXT_PUBLIC_KOTOBA_API_PORT: String(apiPort),
  }, resolve(root, "apps/web"));
  console.log(`拾音 · Kotoba Local  http://127.0.0.1:${webPort}  |  API  http://127.0.0.1:${apiPort}`);
}

try {
  mkdirSync(env.TMPDIR, { mode: 0o700, recursive: true });
  switch (process.argv[2]) {
    case "setup":
      run("pnpm", ["install", "--frozen-lockfile"]);
      run("sh", [uv, "sync", "--locked", "--python", "3.12"]);
      python(["python", "-m", "app.cli", "init"]);
      break;
    case "model:download":
      python(["python", "-m", "app.cli", "download"]);
      break;
    case "doctor":
      if (process.platform === "darwin") run("sw_vers", []);
      console.log(process.arch);
      for (const command of ["node", "pnpm", "uv", "brew", "ffmpeg", "ffprobe"]) {
        const args = command.startsWith("ff") ? ["-version"] : ["--version"];
        const result = spawnSync(command, args, { cwd: root, env, encoding: "utf8" });
        console.log(result.stdout?.split("\n")[0] || `${command} 未安装`);
      }
      if (existsSync(resolve(root, "apps/api/.venv/bin/python"))) {
        python(["python", "-m", "app.cli", "doctor"]);
      } else {
        console.log("尚未建立项目 Python 环境。");
      }
      break;
    case "test":
      python(["pytest", ...process.argv.slice(3)]);
      break;
    case "check":
      run("pnpm", ["--filter", "@kotoba/web", "lint"]);
      run("pnpm", ["--filter", "@kotoba/web", "typecheck"]);
      python(["ruff", "check", "app", "tests", "../../scripts/benchmark.py"]);
      python(["pyright"]);
      python(["pytest"]);
      break;
    case "build":
      run("pnpm", ["--filter", "@kotoba/web", "build"], {
        env: { ...env, NEXT_PUBLIC_KOTOBA_API_PORT: String(port(env.KOTOBA_API_PORT, 8000)) },
      });
      break;
    case "test:real": {
      const source = resolve(data, "temp", "kotoba-ja.aiff");
      const audio = resolve(data, "temp", "kotoba-ja.wav");
      if (process.platform !== "darwin" || process.arch !== "arm64") {
        throw Error("真实模型测试需要 Apple Silicon macOS。");
      }
      const voice = spawnSync("say", ["-v", "?"], { encoding: "utf8", env });
      if (!voice.stdout?.split("\n").some((line) => /^Kyoko\s+ja_JP\b/.test(line))) {
        throw Error("请先在 macOS 系统设置中安装 Kyoko 日语语音。");
      }
      run("say", ["-v", "Kyoko", "-o", source,
        "皆さん、お疲れ様です。本日の会議では、新しいプロジェクトについて話し合いたいと思います。"]);
      run("ffmpeg", ["-nostdin", "-v", "error", "-y", "-i", source, audio]);
      python(["python", "../../scripts/benchmark.py", audio], {
        env: { ...env, HF_HUB_OFFLINE: "1", PYTHONPATH: resolve(root, "apps/api") },
      });
      break;
    }
    case "dev":
      await dev();
      break;
    default:
      throw Error("无效的本地开发命令。");
  }
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
