"""Create a source-only handoff archive; never include local secrets/runtime data."""
from pathlib import Path
import os
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = {"backend", "frontend", "docs", "evals", "samples", "scripts", "tests", ".github"}
FILES = {"README.md", ".env.example", ".gitignore", ".dockerignore", ".vercelignore", "vercel.json", "app.py", "Dockerfile", "compose.yaml", "requirements.txt", "requirements.lock"}
EXCLUDE_PARTS = {"node_modules", "dist", "__pycache__", ".pytest_cache", ".git"}


def main():
    files = []
    candidates = [ROOT / name for name in FILES]
    for directory in DIRECTORIES:
        for parent, dirs, names in os.walk(ROOT / directory):
            dirs[:] = [name for name in dirs if name not in EXCLUDE_PARTS]
            candidates.extend(Path(parent) / name for name in names)
    for path in candidates:
        relative = path.relative_to(ROOT)
        if relative.parts[0] not in DIRECTORIES | FILES:
            continue
        if any(part in EXCLUDE_PARTS for part in relative.parts) or path.suffix in {".pyc", ".tsbuildinfo", ".log"}:
            continue
        if path.is_file():
            if path.name.startswith(".env") and path.name != ".env.example":
                raise RuntimeError("Refusing to package an environment secret file")
            files.append(path)
    output = ROOT / "output" / "creative-copilot-source.zip"
    output.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, path.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Archive integrity check failed")
    print(f"Packaged {len(files)} source files: {output}")


if __name__ == "__main__":
    main()
