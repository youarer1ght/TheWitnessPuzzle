/* Browser-side Pyodide Web Worker for GitHub Pages static deployment.
 *
 * Stage 1 (fast boot ~2-4s): loads pure-Python witness_solver_pkg.zip (solver, validator, generator, presets).
 * Stage 2 (lazy on demand): loads numpy + scipy + pillow + dual-CNN .npz weights only when vision is used.
 */

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/";
importScripts(PYODIDE_INDEX + "pyodide.js");

let pyodide = null;
let coreReady = null;
let visionReady = null;

function postStatus(message) {
  self.postMessage({ type: "status", message });
}

async function ensureCore() {
  if (coreReady) return coreReady;
  coreReady = (async () => {
    postStatus("正在初始化浏览器 Python 求解引擎 (Pyodide)...");
    pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });

    const resp = await fetch("./witness_solver_pkg.zip");
    if (!resp.ok) {
      throw new Error(`无法加载核心包 witness_solver_pkg.zip (HTTP ${resp.status})`);
    }
    const zipBuf = new Uint8Array(await resp.arrayBuffer());
    pyodide.FS.writeFile("/tmp/witness_solver_pkg.zip", zipBuf);

    await pyodide.runPythonAsync(`
import json, sys, zipfile
with zipfile.ZipFile("/tmp/witness_solver_pkg.zip", "r") as zf:
    zf.extractall("/app")
if "/app" not in sys.path:
    sys.path.insert(0, "/app")

from witness_solver.generator import GenerateConfig, generate_puzzle
from witness_solver.schema import LineColor, Puzzle, SymmetryType
from witness_solver.solver import NaiveSolver, PrunedSolver
from witness_solver.symmetry import trace_path
from witness_solver.validators import diagnose_solution, validate_solution
from witness_solver.web import get_presets, _line_map_to_lists

def _api_presets():
    return json.dumps({"presets": get_presets()})

def _api_solve(body_json):
    body = json.loads(body_json)
    puzzle = Puzzle.from_dict(body["puzzle"])
    solver_kind = body.get("solver", "pruned")
    find_all = bool(body.get("find_all", False))
    max_solutions = body.get("max_solutions")
    if max_solutions is not None:
        max_solutions = max(1, min(int(max_solutions), 200))
    record_trace = bool(body.get("record_trace", False))
    max_trace = max(100, min(int(body.get("max_trace", 3000)), 10000))

    solver = NaiveSolver() if solver_kind == "naive" else PrunedSolver()
    report = solver.solve_with_report(
        puzzle,
        find_all=find_all,
        max_solutions=max_solutions,
        record_trace=record_trace,
        max_trace=max_trace,
    )
    solution_lines = []
    for sol in report.solutions:
        traced = trace_path(puzzle, sol)
        if traced is not None:
            la, lb = _line_map_to_lists(traced[0])
            solution_lines.append({"line_a": la, "line_b": lb})
        else:
            solution_lines.append({"line_a": [], "line_b": []})
    return json.dumps({
        "solutions": [[[x, y] for x, y in sol] for sol in report.solutions],
        "solution_lines": solution_lines,
        "stats": {
            "solver": solver_kind,
            "elapsed_ms": round(report.elapsed_ms, 3),
            "nodes_visited": report.nodes_visited,
            "pruned_count": report.pruned_count,
            "prune_reasons": report.prune_reasons,
            "solution_count": len(report.solutions),
            "trace_truncated": record_trace and len(report.trace) >= max_trace,
        },
        "trace": report.trace,
    })

def _api_validate(body_json):
    body = json.loads(body_json)
    puzzle = Puzzle.from_dict(body["puzzle"])
    path_tuple = tuple((int(x), int(y)) for x, y in body.get("path", []))
    diag = diagnose_solution(puzzle, path_tuple)
    traced = trace_path(puzzle, path_tuple) if diag["trace_ok"] else None
    la, lb = _line_map_to_lists(traced[0]) if traced is not None else ([], [])
    return json.dumps({
        "valid": diag["valid"],
        "trace_ok": diag["trace_ok"],
        "line_a": la,
        "line_b": lb,
        "region_count": diag["region_count"],
        "uncollected_hexagons": [[x, y] for x, y in diag["uncollected_hexagons"]],
        "failing_positions": [[x, y] for x, y in diag["failing_positions"]],
    })

def _api_generate(body_json):
    body = json.loads(body_json)
    elements = tuple(str(e) for e in body.get("enabled_elements", ["hexagon", "square", "triangle"]))
    seed_raw = body.get("seed")
    cfg = GenerateConfig(
        width=max(2, min(6, int(body.get("width", 3)))),
        height=max(2, min(6, int(body.get("height", 3)))),
        pillar=bool(body.get("pillar", False)),
        symmetry=SymmetryType(body.get("symmetry", "none")),
        enabled_elements=elements,
        difficulty=str(body.get("difficulty", "medium")),
        seed=int(seed_raw) if seed_raw not in (None, "") else None,
    )
    gen = generate_puzzle(cfg)
    traced = trace_path(gen.puzzle, gen.secret_path)
    la, lb = _line_map_to_lists(traced[0]) if traced is not None else ([], [])
    return json.dumps({
        "puzzle": gen.puzzle.to_dict(),
        "secret_path": [[x, y] for x, y in gen.secret_path],
        "secret_lines": {"line_a": la, "line_b": lb},
        "solution_count": gen.solution_count,
        "attempts": gen.attempts,
        "elapsed_ms": round(gen.elapsed_ms, 2),
    })

def _api_verify_cases(cases_json):
    cases = json.loads(cases_json)
    results = []
    passed = 0
    for c in cases:
        pz = Puzzle.from_dict(c["puzzle"])
        exp = bool(c.get("expected_valid", True))
        rpath = c.get("reference_path")
        if rpath:
            actual = validate_solution(pz, tuple((int(x), int(y)) for x, y in rpath))
            ok = (actual == exp)
            msg = f"参考路径校验={actual}（预期={exp}）"
        else:
            sols = PrunedSolver().solve(pz, find_all=False)
            has_sol = len(sols) > 0
            ok = (has_sol == exp)
            msg = f"求解器有解={has_sol}（预期={exp}）"
        if ok:
            passed += 1
        results.append({"id": c["id"], "passed": ok, "message": msg})
    return json.dumps({"total": len(cases), "passed": passed, "failed": len(cases) - passed, "results": results})
`);
    postStatus("浏览器离线求解引擎已就绪！");
  })().catch((err) => {
    coreReady = null;
    throw err;
  });
  return coreReady;
}

async function ensureVision() {
  await ensureCore();
  if (visionReady) return visionReady;
  visionReady = (async () => {
    postStatus("首次使用截图识别，正在按需加载 Pillow / numpy / scipy 与双 CNN 权重...");
    await pyodide.loadPackage(["pillow", "numpy", "scipy"]);

    try {
      pyodide.FS.mkdir("/app/witness_solver/models");
    } catch (_) {
      // Directory already exists
    }
    for (const fname of ["cell_cnn.npz", "edge_cnn.npz"]) {
      const r = await fetch(`./models/${fname}`);
      if (r.ok) {
        pyodide.FS.writeFile(`/app/witness_solver/models/${fname}`, new Uint8Array(await r.arrayBuffer()));
      }
    }

    await pyodide.runPythonAsync(`
from witness_solver.references import decode_data_url
from witness_solver.vision import recognize_panel, warp_panel_to_data_url

def _api_vision_warp(body_json):
    body = json.loads(body_json)
    raw_bytes, _ = decode_data_url(str(body["image_data_url"]))
    return json.dumps(warp_panel_to_data_url(raw_bytes, corners=body.get("corners")))

def _api_vision_recognize(body_json):
    body = json.loads(body_json)
    raw_bytes, _ = decode_data_url(str(body["image_data_url"]))
    res = recognize_panel(
        raw_bytes,
        corners=body.get("corners"),
        width=int(body["width"]) if body.get("width") not in (None, "", 0) else None,
        height=int(body["height"]) if body.get("height") not in (None, "", 0) else None,
        pillar=bool(body.get("pillar", False)),
        symmetry=str(body.get("symmetry", "none")),
        keep_path=bool(body.get("keep_path", False)),
    )
    return json.dumps(res)
`);
    postStatus("双 CNN 浏览器视觉识别引擎已就绪！");
  })().catch((err) => {
    visionReady = null;
    throw err;
  });
  return visionReady;
}

self.onmessage = async (event) => {
  const { id, action, payload } = event.data;
  try {
    let resultJson;
    if (action === "init") {
      await ensureCore();
      resultJson = JSON.stringify({ ok: true });
    } else if (action === "presets") {
      await ensureCore();
      resultJson = pyodide.globals.get("_api_presets")();
    } else if (action === "solve") {
      await ensureCore();
      resultJson = pyodide.globals.get("_api_solve")(JSON.stringify(payload));
    } else if (action === "validate") {
      await ensureCore();
      resultJson = pyodide.globals.get("_api_validate")(JSON.stringify(payload));
    } else if (action === "generate") {
      await ensureCore();
      resultJson = pyodide.globals.get("_api_generate")(JSON.stringify(payload));
    } else if (action === "verify_cases") {
      await ensureCore();
      resultJson = pyodide.globals.get("_api_verify_cases")(JSON.stringify(payload));
    } else if (action === "vision_warp") {
      await ensureVision();
      resultJson = pyodide.globals.get("_api_vision_warp")(JSON.stringify(payload));
    } else if (action === "vision_recognize") {
      await ensureVision();
      resultJson = pyodide.globals.get("_api_vision_recognize")(JSON.stringify(payload));
    } else {
      throw new Error(`Unknown worker action: ${action}`);
    }
    self.postMessage({ id, ok: true, data: JSON.parse(resultJson) });
  } catch (err) {
    self.postMessage({ id, ok: false, error: err && err.message ? err.message : String(err) });
  }
};
