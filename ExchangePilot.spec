# -*- mode: python ; coding: utf-8 -*-
"""Reproducible PyInstaller --onedir specification for ExchangePilot (Windows Portable EXE).

Security & hygiene guarantees:
- Bundles ONLY required read-only runtime resources (backend/static, backend/prompts,
  data/verified/*.json excluding eval_manifest.json, and 4 runtime fixtures).
- Explicitly forbids bundling .env, *.db, *.sqlite*, or test suites.
"""

from pathlib import Path
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

REPO_ROOT = Path(SPECPATH).resolve()

# 1. Collect strictly whitelisted read-only runtime resources
datas: list[tuple[str, str]] = []
binaries: list[tuple[str, str]] = []


def _add_tree(src_dir: Path, target_prefix: str) -> None:
    if not src_dir.exists():
        raise FileNotFoundError(f"Required runtime resource directory missing: {src_dir}")
    for path in sorted(src_dir.rglob("*")):
        if not path.is_file():
            continue
        rel_parent = path.relative_to(src_dir).parent
        dest = (Path(target_prefix) / rel_parent).as_posix()
        datas.append((str(path), dest))


# Frontend prebuilt static assets (backend/static/**)
_add_tree(REPO_ROOT / "backend" / "static", "backend/static")

# Prompt templates (backend/prompts/*.txt)
for prompt_file in sorted((REPO_ROOT / "backend" / "prompts").glob("*.txt")):
    datas.append((str(prompt_file), "backend/prompts"))

# 20 human-verified real SYSU exchange records (explicitly exclude eval_manifest.json)
verified_dir = REPO_ROOT / "data" / "verified"
verified_files = [
    p
    for p in sorted(verified_dir.glob("*.json"))
    if p.name != "eval_manifest.json" and not p.name.startswith("eval_manifest")
]
if not verified_files:
    raise FileNotFoundError(f"No verified project JSON files found in {verified_dir}")
for json_file in verified_files:
    datas.append((str(json_file), "data/verified"))

# Strictly whitelisted runtime fixtures
REQUIRED_FIXTURES = (
    "default_profile.json",
    "sample_notice.txt",
    "sample_parse_result.json",
    "sample_projects.json",
)
for fixture_name in REQUIRED_FIXTURES:
    fixture_path = REPO_ROOT / "data" / "fixtures" / fixture_name
    if not fixture_path.is_file():
        raise FileNotFoundError(f"Required fixture missing: {fixture_path}")
    datas.append((str(fixture_path), "data/fixtures"))

# Third-party runtime data & native binaries (python-docx templates, certifi CA bundle, PyMuPDF DLLs)
datas += collect_data_files("docx")
datas += collect_data_files("certifi")
datas += collect_data_files("pymupdf")
binaries += collect_dynamic_libs("pymupdf")

# Hard security assertion: never bundle secrets or local databases
for src_path, _dest in datas:
    fname = Path(src_path).name.lower()
    if fname == ".env" or fname.startswith(".env.local") or fname.endswith((".db", ".sqlite", ".sqlite3")):
        raise RuntimeError(f"Refusing to bundle sensitive/runtime file: {src_path}")
    if fname.startswith("eval_manifest"):
        raise RuntimeError(f"Refusing to bundle eval manifest: {src_path}")

# 2. Hidden imports for FastAPI / Uvicorn / Pydantic v2 / document parsers / OpenAI SDK
hiddenimports: list[str] = [
    "backend.main",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "anyio._backends._asyncio",
    "h11",
    "httpx",
    "httpcore",
    "certifi",
    "dotenv",
    "multipart",
    "python_multipart",
    "fitz",
    "pymupdf",
    "docx",
    "openpyxl",
    "openai",
    "pydantic",
    "pydantic_core",
    "pydantic_settings",
    "email.mime.multipart",
    "email.mime.text",
]

for pkg in (
    "uvicorn",
    "starlette",
    "fastapi",
    "pydantic",
    "pydantic_settings",
    "docx",
    "openpyxl",
    "openai",
    "httpx",
    "httpcore",
    "python_multipart",
    "multipart",
    "anyio",
):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

hiddenimports += collect_submodules(
    "pymupdf",
    filter=lambda name: not name.startswith("pymupdf.layout"),
)

hiddenimports += collect_submodules(
    "backend",
    filter=lambda name: not name.startswith("backend.tests"),
)
hiddenimports = sorted(set(hiddenimports))

excludes = [
    "backend.tests",
    "pytest",
    "_pytest",
    "pluggy",
    "tkinter",
    "_tkinter",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
    "onnxruntime",
    "pymupdf_layout",
    "pymupdf.layout",
    "torch",
    "cv2",
    "pytesseract",
    "IPython",
    "jupyter",
    "notebook",
    "PIL",
    "playwright",
]

icon_path = REPO_ROOT / "scripts" / "assets" / "exchangepilot.ico"

a = Analysis(
    [str(REPO_ROOT / "run.py")],
    pathex=[str(REPO_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ExchangePilot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_path) if icon_path.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ExchangePilot",
)
