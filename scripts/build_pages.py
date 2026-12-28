"""Build static GitHub Pages bundle (with Pyodide Web Worker + lazy-loaded CNN weights).

Usage:
    python scripts/build_pages.py --out site
"""

from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path


def build_pages(out_dir: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    pkg_dir = repo_root / "src" / "witness_solver"
    static_dir = pkg_dir / "static"
    models_dir = pkg_dir / "models"

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copy static frontend files and rewrite /static/ paths to relative ./ for GitHub Pages subpath
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    html = html.replace('href="/static/', 'href="./').replace('src="/static/', 'src="./')
    (out_dir / "index.html").write_text(html, encoding="utf-8")

    for fname in ("style.css", "app.js", "pyodide-worker.js"):
        shutil.copy2(static_dir / fname, out_dir / fname)

    # 2. Bundle pure-Python package into a lightweight zip (~40 KB) for fast Pyodide boot
    zip_path = out_dir / "witness_solver_pkg.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for py_file in sorted(pkg_dir.glob("*.py")):
            zf.write(py_file, arcname=f"witness_solver/{py_file.name}")

    # 3. Copy folded pure-numpy CNN weights for on-demand lazy loading
    out_models = out_dir / "models"
    out_models.mkdir(parents=True, exist_ok=True)
    for npz_file in sorted(models_dir.glob("*.npz")):
        shutil.copy2(npz_file, out_models / npz_file.name)

    # Disable Jekyll processing on GitHub Pages
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    total_kb = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file()) / 1024.0
    print(f"Built GitHub Pages bundle at {out_dir} ({total_kb:.1f} KB total)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build static GitHub Pages bundle for The Witness Solver")
    parser.add_argument("--out", default="site", help="Output directory (default: site)")
    args = parser.parse_args()
    build_pages(Path(args.out))


if __name__ == "__main__":
    main()
