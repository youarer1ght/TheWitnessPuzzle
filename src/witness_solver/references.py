"""Ground-truth reference screenshot & puzzle case store."""

from __future__ import annotations

import base64
import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .schema import Puzzle
from .solver import PrunedSolver
from .validators import validate_solution

DEFAULT_REFERENCES_DIR = Path(__file__).resolve().parents[2] / "references"

_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
_DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", re.DOTALL | re.IGNORECASE)

_EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def sanitize_case_id(raw_id: str | None) -> str:
    """Return a filesystem-safe case ID (or generate one when blank)."""
    if raw_id:
        cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_id.strip()).strip("-_")[:64]
        if cleaned and _SAFE_ID_RE.match(cleaned):
            return cleaned
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"case-{stamp}-{uuid.uuid4().hex[:6]}"


def decode_data_url(data_url: str) -> tuple[bytes, str]:
    """Decode a base64 image data URL into ``(raw_bytes, ext_without_dot)``."""
    match = _DATA_URL_RE.match(data_url.strip())
    if not match:
        raise ValueError("Unsupported image format; expected PNG, JPEG, or WebP data URL.")
    fmt = match.group(1).lower()
    ext = "jpg" if fmt == "jpeg" else fmt
    payload = re.sub(r"\s+", "", match.group(2))
    raw = base64.b64decode(payload, validate=True)
    if not raw:
        raise ValueError("Decoded screenshot image is empty.")
    return raw, ext


def _case_dir(ref_dir: Path, case_id: str) -> Path:
    if not _SAFE_ID_RE.match(case_id):
        raise ValueError(f"Invalid case ID: {case_id!r}")
    return ref_dir / case_id


def list_references(ref_dir: Path = DEFAULT_REFERENCES_DIR) -> list[dict[str, Any]]:
    """Return all saved reference cases sorted newest-first."""
    if not ref_dir.exists():
        return []
    cases: list[dict[str, Any]] = []
    for child in ref_dir.iterdir():
        if not child.is_dir():
            continue
        meta_file = child / "case.json"
        if not meta_file.is_file():
            continue
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        case_id = str(data.get("id", child.name))
        screenshot = data.get("screenshot")
        data["image_url"] = (
            f"/api/references/{case_id}/image"
            if screenshot and (child / str(screenshot)).is_file()
            else None
        )
        cases.append(data)
    cases.sort(key=lambda c: str(c.get("created_at", "")), reverse=True)
    return cases


def load_reference(ref_dir: Path, case_id: str) -> dict[str, Any]:
    """Load a single saved reference case by ID."""
    cdir = _case_dir(ref_dir, case_id)
    meta_file = cdir / "case.json"
    if not meta_file.is_file():
        raise FileNotFoundError(f"Reference case not found: {case_id}")
    data = json.loads(meta_file.read_text(encoding="utf-8-sig"))
    screenshot = data.get("screenshot")
    data["image_url"] = (
        f"/api/references/{case_id}/image"
        if screenshot and (cdir / str(screenshot)).is_file()
        else None
    )
    return data


def get_reference_image(ref_dir: Path, case_id: str) -> tuple[bytes, str]:
    """Return ``(image_bytes, mime_type)`` for a reference case screenshot."""
    cdir = _case_dir(ref_dir, case_id)
    data = load_reference(ref_dir, case_id)
    screenshot = data.get("screenshot")
    if not screenshot:
        raise FileNotFoundError(f"Reference case {case_id} has no screenshot.")
    img_path = (cdir / str(screenshot)).resolve()
    if img_path.parent != cdir.resolve() or not img_path.is_file():
        raise FileNotFoundError(f"Screenshot file missing for {case_id}.")
    mime = _EXT_TO_MIME.get(img_path.suffix.lower(), "application/octet-stream")
    return img_path.read_bytes(), mime


def save_reference(
    ref_dir: Path,
    *,
    name: str,
    puzzle_dict: dict[str, Any],
    area: str = "",
    notes: str = "",
    expected_valid: bool = True,
    reference_path: list[list[int]] | None = None,
    screenshot_data_url: str | None = None,
    screenshot_bytes: bytes | None = None,
    screenshot_ext: str = "png",
    corners: list[list[float]] | None = None,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Persist a reference screenshot case to ``<ref_dir>/<case_id>/``."""
    # Validate puzzle schema before writing to disk.
    puzzle = Puzzle.from_dict(puzzle_dict)
    normalized_puzzle = puzzle.to_dict()

    cid = sanitize_case_id(case_id)
    cdir = _case_dir(ref_dir, cid)
    ref_dir.mkdir(parents=True, exist_ok=True)
    cdir.mkdir(parents=True, exist_ok=True)

    existing_screenshot: str | None = None
    existing_meta = cdir / "case.json"
    if existing_meta.is_file():
        try:
            old = json.loads(existing_meta.read_text(encoding="utf-8-sig"))
            existing_screenshot = old.get("screenshot")
        except (OSError, json.JSONDecodeError):
            existing_screenshot = None

    screenshot_filename = existing_screenshot
    raw_bytes: bytes | None = screenshot_bytes
    ext = screenshot_ext.lstrip(".").lower() or "png"
    if screenshot_data_url:
        raw_bytes, ext = decode_data_url(screenshot_data_url)

    if raw_bytes is not None:
        # Remove previous screenshot if extension changed.
        if existing_screenshot and existing_screenshot != f"screenshot.{ext}":
            old_img = cdir / existing_screenshot
            if old_img.is_file():
                old_img.unlink()
        screenshot_filename = f"screenshot.{ext}"
        (cdir / screenshot_filename).write_bytes(raw_bytes)

    norm_path: list[list[int]] | None = None
    if reference_path:
        norm_path = [[int(x), int(y)] for x, y in reference_path]

    norm_corners: list[list[float]] | None = None
    if corners and len(corners) == 4:
        norm_corners = [[round(float(c[0]), 4), round(float(c[1]), 4)] for c in corners]

    record: dict[str, Any] = {
        "id": cid,
        "name": name.strip() or cid,
        "area": area.strip(),
        "notes": notes.strip(),
        "expected_valid": bool(expected_valid),
        "screenshot": screenshot_filename,
        "corners": norm_corners,
        "puzzle": normalized_puzzle,
        "reference_path": norm_path,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (cdir / "case.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    record["image_url"] = f"/api/references/{cid}/image" if screenshot_filename else None
    return record


def delete_reference(ref_dir: Path, case_id: str) -> bool:
    """Delete a saved reference case directory; return True if it existed."""
    cdir = _case_dir(ref_dir, case_id)
    if not cdir.exists():
        return False
    shutil.rmtree(cdir)
    return True


def verify_reference(case: dict[str, Any]) -> dict[str, Any]:
    """Verify one reference case against both ``validate_solution`` and ``PrunedSolver``."""
    cid = str(case.get("id", ""))
    name = str(case.get("name", cid))
    area = str(case.get("area", ""))
    expected_valid = bool(case.get("expected_valid", True))
    puzzle = Puzzle.from_dict(case["puzzle"])

    ref_path_raw = case.get("reference_path")
    has_ref_path = bool(ref_path_raw)
    validator_result: bool | None = None
    validator_ok: bool | None = None

    if has_ref_path:
        path_tuple = tuple((int(x), int(y)) for x, y in ref_path_raw)
        validator_result = validate_solution(puzzle, path_tuple)
        validator_ok = validator_result == expected_valid

    report = PrunedSolver().solve_with_report(puzzle, find_all=False, record_trace=False)
    solvable = len(report.solutions) > 0

    if has_ref_path:
        if expected_valid:
            passed = bool(validator_ok and solvable)
            if passed:
                message = "参考正例通过校验，且求解器成功求出解"
            elif not validator_ok:
                message = "参考正例未通过 validate_solution 校验（规则可能存在偏差）"
            else:
                message = "参考正例通过校验，但求解器未找到解（剪枝可能存在漏解）"
        else:
            passed = bool(validator_ok)
            message = (
                "参考反例被正确拒绝"
                if passed
                else "参考反例竟被 validate_solution 判定为合法（规则可能过松）"
            )
    else:
        passed = solvable == expected_valid
        if passed:
            message = "求解器可解性与预期一致（未附带参考路径）"
        else:
            message = (
                "预期有解但求解器未找到解"
                if expected_valid
                else "预期无解但求解器找到了解"
            )

    return {
        "id": cid,
        "name": name,
        "area": area,
        "expected_valid": expected_valid,
        "has_reference_path": has_ref_path,
        "validator_result": validator_result,
        "validator_ok": validator_ok,
        "solvable": solvable,
        "elapsed_ms": round(report.elapsed_ms, 3),
        "nodes_visited": report.nodes_visited,
        "pruned_count": report.pruned_count,
        "solution_count": len(report.solutions),
        "passed": passed,
        "message": message,
    }


def verify_all_references(ref_dir: Path = DEFAULT_REFERENCES_DIR) -> dict[str, Any]:
    """Batch-verify every saved reference case in ``ref_dir``."""
    cases = list_references(ref_dir)
    results = [verify_reference(c) for c in cases]
    passed = sum(1 for r in results if r["passed"])
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "results": results,
    }
