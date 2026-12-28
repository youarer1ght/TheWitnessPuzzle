"""Tests for SolveReport, reference screenshot store, and local HTTP API."""

from __future__ import annotations

import base64
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from witness_solver import (
    Hexagon,
    NaiveSolver,
    PrunedSolver,
    Puzzle,
    Square,
    Triangle,
)
from witness_solver.references import (
    DEFAULT_REFERENCES_DIR,
    delete_reference,
    get_reference_image,
    list_references,
    load_reference,
    save_reference,
    verify_all_references,
)
from witness_solver.web import create_server

# Valid 1x1 transparent PNG
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
_TINY_PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(_TINY_PNG).decode("ascii")


def _sample_puzzle() -> Puzzle:
    return Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        squares=(Square((1, 1), "white"), Square((3, 3), "black")),
        triangles=(Triangle((1, 3), 2),),
        hexagons=(Hexagon((0, 3)),),
    )


def test_solve_with_report_and_trace():
    puzzle = _sample_puzzle()
    pruned = PrunedSolver().solve_with_report(puzzle, find_all=True, record_trace=True, max_trace=200)
    naive = NaiveSolver().solve_with_report(puzzle, find_all=True, record_trace=True, max_trace=200)

    assert len(pruned.solutions) >= 1
    assert set(pruned.solutions) == set(naive.solutions)
    assert pruned.elapsed_ms >= 0
    assert pruned.nodes_visited >= 1
    assert pruned.pruned_count >= 1
    assert sum(pruned.prune_reasons.values()) == pruned.pruned_count
    assert pruned.nodes_visited <= naive.nodes_visited

    events = {frame["event"] for frame in pruned.trace}
    assert "visit" in events
    assert "solution" in events
    assert all("line_a" in f and "line_b" in f and "path" in f for f in pruned.trace)


def test_references_store_round_trip(tmp_path: Path):
    puzzle = _sample_puzzle()
    sol = PrunedSolver().solve(puzzle)[0]

    saved = save_reference(
        tmp_path,
        name="Sample Positive",
        area="Mountain",
        notes="Basic check",
        expected_valid=True,
        puzzle_dict=puzzle.to_dict(),
        reference_path=[[x, y] for x, y in sol],
        screenshot_data_url=_TINY_PNG_DATA_URL,
    )
    cid = saved["id"]
    assert saved["image_url"] == f"/api/references/{cid}/image"

    items = list_references(tmp_path)
    assert len(items) == 1
    assert items[0]["id"] == cid

    loaded = load_reference(tmp_path, cid)
    assert loaded["name"] == "Sample Positive"
    img_bytes, mime = get_reference_image(tmp_path, cid)
    assert img_bytes == _TINY_PNG
    assert mime == "image/png"

    summary = verify_all_references(tmp_path)
    assert summary["total"] == 1
    assert summary["passed"] == 1
    assert summary["failed"] == 0
    assert summary["results"][0]["passed"] is True

    # Negative case with an intentionally invalid path should also PASS verification.
    wrong_path = [[0, 4], [1, 4], [2, 4], [3, 4], [4, 4], [4, 3], [4, 2], [4, 1], [4, 0]]
    neg = save_reference(
        tmp_path,
        name="Sample Negative",
        expected_valid=False,
        puzzle_dict=puzzle.to_dict(),
        reference_path=wrong_path,
    )
    summary2 = verify_all_references(tmp_path)
    assert summary2["total"] == 2
    assert summary2["passed"] == 2
    assert summary2["failed"] == 0

    assert delete_reference(tmp_path, cid) is True
    assert delete_reference(tmp_path, neg["id"]) is True
    assert delete_reference(tmp_path, cid) is False
    assert list_references(tmp_path) == []


def test_http_api_end_to_end(tmp_path: Path):
    server = create_server("127.0.0.1", 0, tmp_path)
    host, port = server.server_address
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def req(method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        r = urllib.request.Request(base + path, data=data, headers=headers, method=method)
        with opener.open(r, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    try:
        # 1. Index and static assets
        st, ct, html = req("GET", "/")
        assert st == 200 and "text/html" in ct and b"The Witness" in html
        st, ct, js = req("GET", "/static/app.js")
        assert st == 200 and "javascript" in ct and len(js) > 500

        # 2. Presets
        st, _, raw = req("GET", "/api/presets")
        assert st == 200
        presets = json.loads(raw)["presets"]
        assert len(presets) == 5

        # 3. Solve with trace
        puzzle_dict = presets[0]["puzzle"]
        st, _, raw = req(
            "POST",
            "/api/solve",
            {"puzzle": puzzle_dict, "find_all": False, "record_trace": True, "max_trace": 100},
        )
        assert st == 200
        solve_data = json.loads(raw)
        assert solve_data["stats"]["solution_count"] == 1
        assert len(solve_data["solution_lines"][0]["line_a"]) > 0
        assert len(solve_data["solution_lines"][0]["line_b"]) > 0
        assert len(solve_data["trace"]) > 0

        # 4. Validate solution
        sol_path = solve_data["solutions"][0]
        st, _, raw = req("POST", "/api/validate", {"puzzle": puzzle_dict, "path": sol_path})
        assert st == 200
        val_data = json.loads(raw)
        assert val_data["valid"] is True
        assert val_data["trace_ok"] is True
        assert val_data["failing_positions"] == []

        # 4b. Generate puzzle endpoint
        st, _, raw = req(
            "POST",
            "/api/generate",
            {"width": 3, "height": 3, "enabled_elements": ["hexagon", "square"], "difficulty": "easy"},
        )
        assert st == 200
        gen_data = json.loads(raw)
        assert gen_data["solution_count"] >= 1
        assert len(gen_data["secret_path"]) >= 3

        # 4c. Vision warp & recognize endpoints
        st, _, raw = req(
            "POST",
            "/api/vision/warp",
            {"image_data_url": _TINY_PNG_DATA_URL, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]},
        )
        assert st == 200 and json.loads(raw)["warped_data_url"].startswith("data:image/png;base64,")

        st, _, raw = req(
            "POST",
            "/api/vision/recognize",
            {"image_data_url": _TINY_PNG_DATA_URL, "width": 2, "height": 2},
        )
        rec = json.loads(raw)
        assert st == 200 and rec["width"] == 2 and rec["warped_data_url"].startswith("data:image/png;base64,")

        # 5. Save reference with screenshot
        st, _, raw = req(
            "POST",
            "/api/references",
            {
                "name": "Symmetry Test",
                "area": "Symmetry Island",
                "expected_valid": True,
                "puzzle": puzzle_dict,
                "reference_path": sol_path,
                "screenshot_data_url": _TINY_PNG_DATA_URL,
            },
        )
        assert st == 201
        cid = json.loads(raw)["case"]["id"]

        # 6. Fetch image
        st, ct, img = req("GET", f"/api/references/{cid}/image")
        assert st == 200 and ct == "image/png" and img == _TINY_PNG

        # 7. Batch verify
        st, _, raw = req("POST", "/api/references/verify", {})
        assert st == 200
        ver = json.loads(raw)
        assert ver["total"] == 1 and ver["passed"] == 1 and ver["failed"] == 0

        # 8. Delete
        st, _, raw = req("DELETE", f"/api/references/{cid}")
        assert st == 200 and json.loads(raw)["deleted"] is True

        # 9. Deleting again returns 404
        try:
            req("DELETE", f"/api/references/{cid}")
            assert False, "Expected 404"
        except urllib.error.HTTPError as err:
            assert err.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_saved_project_references_pass():
    """Automatically verify any ground-truth screenshots saved in references/."""
    summary = verify_all_references(DEFAULT_REFERENCES_DIR)
    assert summary["failed"] == 0, f"Reference failures: {summary}"
