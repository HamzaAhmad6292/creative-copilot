"""One-command bootstrap and local launch: python scripts/start.py [--demo]."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]


def run(args, cwd=ROOT, env=None):
    subprocess.run([str(arg) for arg in args], cwd=cwd, env=env, check=True)


def digest(paths):
    value = hashlib.sha256()
    for path in sorted(paths):
        value.update(path.relative_to(ROOT).as_posix().encode())
        value.update(path.read_bytes())
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Explicit offline demonstration mode; no LLM requests")
    parser.add_argument("--check", action="store_true", help="Build UI and run local tests/evaluation, then exit")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error("Python 3.11 or newer is required")
    os.chdir(ROOT)
    environment = ROOT / ".venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        print("Creating isolated Python environment...", flush=True)
        venv.create(environment, with_pip=True)
    requirements = ROOT / "requirements.lock"
    stamp = environment / ".requirements-sha256"
    expected = digest([requirements])
    if not stamp.is_file() or stamp.read_text() != expected:
        run([python, "-m", "pip", "install", "-r", requirements])
        stamp.write_text(expected)
    env_file = ROOT / ".env"
    if not env_file.is_file():
        shutil.copyfile(ROOT / ".env.example", env_file)
        print("Created local .env. Add GEMINI_API_KEY for live AI; --demo runs offline.", flush=True)
    npm = shutil.which("npm")
    if not npm:
        parser.error("Node.js 22.12+ (or Node 24+) and npm are required for the frontend toolchain")
    frontend = ROOT / "frontend"
    npm_stamp = frontend / "node_modules" / ".copilot-lock-sha256"
    npm_hash = digest([frontend / "package.json", frontend / "package-lock.json"])
    if not npm_stamp.is_file() or npm_stamp.read_text() != npm_hash:
        run([npm, "ci", "--no-fund", "--no-audit"], cwd=frontend)
        npm_stamp.write_text(npm_hash)
    source_paths = []
    for parent, dirs, names in os.walk(frontend):
        dirs[:] = [name for name in dirs if name not in {"node_modules", "dist"}]
        source_paths.extend(Path(parent) / name for name in names if not name.endswith(".tsbuildinfo"))
    build_hash = digest(source_paths)
    build_stamp = frontend / "dist" / ".build-sha256"
    if args.check or not build_stamp.is_file() or build_stamp.read_text() != build_hash:
        run([npm, "run", "build"], cwd=frontend)
        build_stamp.write_text(build_hash)
    env = os.environ.copy()
    if args.demo:
        env["COPILOT_PROVIDER"] = "demo"
    if args.check:
        run([npm, "test", "--", "--run"], cwd=frontend)
        run([python, "-m", "pytest", "-q"], env=env)
        run([python, "-m", "evals.run", "--output", "test-results/evaluation-demo.json"], env=env)
        return
    print(f"Creative Copilot: http://127.0.0.1:{args.port}  |  API docs: /docs", flush=True)
    run([python, "-m", "uvicorn", "backend.api:create_app", "--factory", "--host", "127.0.0.1", "--port", args.port], env=env)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as exc:
        print(f"Setup or verification failed (exit {exc.returncode}). Resolve the error above and retry.", file=sys.stderr)
        raise SystemExit(exc.returncode)
