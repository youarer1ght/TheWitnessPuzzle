"""End-to-end verification of the GitHub Pages static bundle & Pyodide Worker Python bridge."""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path

from PIL import Image


def test_pyodide_worker_embedded_python_endpoints():
    repo_root = Path(__file__).resolve().parents[1]
    worker_js = (repo_root / "src" / "witness_solver" / "static" / "pyodide-worker.js").read_text(encoding="utf-8")
    blocks = re.findall(r"runPythonAsync\(`([\s\S]*?)`\)", worker_js)
    assert len(blocks) == 2

    # Strip only the Pyodide /tmp zip extraction lines; run everything else verbatim
    b0 = re.sub(r"with zipfile\.ZipFile[\s\S]*?sys\.path\.insert\(0, \"/app\"\)", "", blocks[0])
    ns: dict = {}
    exec(b0, ns)
    exec(blocks[1], ns)

    # 1. presets
    presets_res = json.loads(ns["_api_presets"]())
    assert len(presets_res["presets"]) == 5
    pz = presets_res["presets"][0]["puzzle"]

    # 2. solve
    solve_res = json.loads(ns["_api_solve"](json.dumps({"puzzle": pz, "record_trace": True})))
    assert solve_res["stats"]["solution_count"] == 1
    sol = solve_res["solutions"][0]

    # 3. validate
    val_res = json.loads(ns["_api_validate"](json.dumps({"puzzle": pz, "path": sol})))
    assert val_res["valid"] is True and val_res["trace_ok"] is True

    # 4. generate
    gen_res = json.loads(
        ns["_api_generate"](
            json.dumps(
                {
                    "width": 3,
                    "height": 3,
                    "enabled_elements": ["hexagon", "square", "triangle"],
                    "difficulty": "medium",
                    "seed": 42,
                }
            )
        )
    )
    assert gen_res["solution_count"] >= 1
    assert len(gen_res["secret_path"]) >= 3

    # 5. verify_cases
    ver_res = json.loads(
        ns["_api_verify_cases"](
            json.dumps([{"id": "c1", "puzzle": pz, "expected_valid": True, "reference_path": sol}])
        )
    )
    assert ver_res["total"] == 1 and ver_res["passed"] == 1 and ver_res["failed"] == 0

    # 6. vision_warp & 7. vision_recognize
    buf = io.BytesIO()
    Image.new("RGB", (120, 120), (110, 110, 110)).save(buf, format="PNG")
    durl = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    warp_res = json.loads(ns["_api_vision_warp"](json.dumps({"image_data_url": durl})))
    assert warp_res["warped_data_url"].startswith("data:image/png;base64,")
    rec_res = json.loads(ns["_api_vision_recognize"](json.dumps({"image_data_url": durl, "width": 2, "height": 2})))
    assert rec_res["width"] == 2 and rec_res["height"] == 2
