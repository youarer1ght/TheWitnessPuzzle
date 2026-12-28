"""Zero-dependency local HTTP server for The Witness visual solver, generator & reference library."""

from __future__ import annotations

import argparse
import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .generator import GenerateConfig, generate_puzzle
from .references import (
    DEFAULT_REFERENCES_DIR,
    decode_data_url,
    delete_reference,
    get_reference_image,
    list_references,
    save_reference,
    verify_all_references,
)
from .schema import (
    Hexagon,
    LineColor,
    Negation,
    Polyomino,
    Puzzle,
    Square,
    Star,
    SymmetryType,
    Triangle,
)
from .solver import NaiveSolver, PrunedSolver
from .symmetry import trace_path
from .validators import diagnose_solution

STATIC_DIR = Path(__file__).resolve().parent / "static"


def get_presets() -> list[dict[str, Any]]:
    """Return 5 classic Witness-style preset puzzles for quick exploration."""
    presets: list[tuple[str, str, Puzzle]] = [
        (
            "symmetry-island",
            "对称岛 · 双色六边形 + 分色",
            Puzzle(
                width=4,
                height=4,
                symmetry=SymmetryType.HORIZONTAL,
                starts=frozenset({(0, 8)}),
                exits=frozenset({(0, 0), (8, 0)}),
                hexagons=(
                    Hexagon((1, 6), LineColor.LINE_A),
                    Hexagon((7, 6), LineColor.LINE_B),
                    Hexagon((2, 3), LineColor.LINE_A),
                    Hexagon((6, 3), LineColor.LINE_B),
                    Hexagon((1, 0), LineColor.LINE_A),
                ),
                squares=(
                    Square((1, 1), "black"),
                    Square((7, 1), "white"),
                ),
            ),
        ),
        (
            "swamp-hollow",
            "沼泽 · 空心减法俄罗斯方块",
            Puzzle(
                width=3,
                height=3,
                starts=frozenset({(0, 6)}),
                exits=frozenset({(6, 0)}),
                polyominoes=(
                    Polyomino((1, 5), ((0, 0), (1, 0), (0, 1), (1, 1)), rotatable=False, negative=False),
                    Polyomino((3, 3), ((0, 0),), rotatable=False, negative=True),
                ),
                squares=(Square((1, 3), "white"), Square((5, 1), "black")),
            ),
        ),
        (
            "quarry-negation",
            "采石场 · 消除符号 + 星星",
            Puzzle(
                width=3,
                height=3,
                starts=frozenset({(0, 6)}),
                exits=frozenset({(6, 0)}),
                squares=(
                    Square((1, 1), "black"),
                    Square((3, 1), "white"),
                    Square((5, 1), "black"),
                ),
                stars=(
                    Star((1, 5), "purple"),
                    Star((3, 5), "purple"),
                ),
                negations=(Negation((3, 3)),),
                hexagons=(Hexagon((0, 3)),),
            ),
        ),
        (
            "mountain-mixed",
            "山顶 · 三角 + 星星 + 断边",
            Puzzle(
                width=4,
                height=4,
                starts=frozenset({(0, 8)}),
                exits=frozenset({(8, 0)}),
                broken_edges=frozenset({(1, 4), (5, 2)}),
                hexagons=(Hexagon((2, 5)), Hexagon((6, 3))),
                triangles=(Triangle((3, 5), 2), Triangle((5, 5), 3)),
                squares=(Square((1, 1), "white"), Square((7, 7), "black")),
                stars=(Star((3, 1), "cyan"), Star((5, 1), "cyan")),
            ),
        ),
        (
            "pillar-wrap",
            "圆柱 · 绕柱循环（单起点单终点）",
            Puzzle(
                width=5,
                height=3,
                pillar=True,
                symmetry=SymmetryType.NONE,
                starts=frozenset({(0, 6)}),
                exits=frozenset({(0, 0)}),
                broken_edges=frozenset({(0, 3)}),
                hexagons=(
                    Hexagon((5, 4), LineColor.ANY),
                    Hexagon((9, 2), LineColor.ANY),
                ),
                squares=(
                    Square((1, 1), "black"),
                    Square((3, 5), "white"),
                    Square((7, 3), "black"),
                ),
            ),
        ),
    ]
    return [
        {"id": pid, "name": label, "puzzle": p.to_dict()}
        for pid, label, p in presets
    ]


def _line_map_to_lists(line_map: dict[tuple[int, int], LineColor]) -> tuple[list[list[int]], list[list[int]]]:
    line_a: list[list[int]] = []
    line_b: list[list[int]] = []
    for (x, y), color in line_map.items():
        if color == LineColor.LINE_A:
            line_a.append([x, y])
        else:
            line_b.append([x, y])
    return line_a, line_b


class WitnessHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], ref_dir: Path) -> None:
        self.ref_dir = ref_dir
        super().__init__(server_address, _WitnessHandler)


class _WitnessHandler(BaseHTTPRequestHandler):
    server: WitnessHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        if length > 25 * 1024 * 1024:
            raise ValueError("Request body exceeds 25 MB limit.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return data

    def _serve_static(self, rel_path: str) -> None:
        target = (STATIC_DIR / rel_path).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(target.name)
        if not mime:
            mime = "application/octet-stream"
        if mime.startswith("text/") or mime == "application/javascript":
            mime += "; charset=utf-8"
        self._send_bytes(target.read_bytes(), mime)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        try:
            if path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if path.startswith("/static/"):
                self._serve_static(path[len("/static/"):])
                return
            if path == "/api/presets":
                self._send_json({"presets": get_presets()})
                return
            if path == "/api/vision/warp":
                try:
                    from .vision import warp_panel_to_data_url
                except ModuleNotFoundError as exc:
                    pkg = exc.name or "Pillow/numpy"
                    self._send_json(
                        {
                            "error": (
                                f"透视矫正需要 {pkg}，请先运行 pip install -r requirements.txt 安装依赖后重启服务。"
                            )
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                body = self._read_json_body()
                raw_bytes, _ = decode_data_url(str(body["image_data_url"]))
                res = warp_panel_to_data_url(raw_bytes, corners=body.get("corners"))
                self._send_json(res)
                return

            if path == "/api/vision/recognize":
                try:
                    from .vision import recognize_panel
                except ModuleNotFoundError as exc:
                    pkg = exc.name or "Pillow/numpy/scipy"
                    self._send_json(
                        {
                            "error": (
                                f"截图识别需要 {pkg}，请先运行 pip install -r requirements.txt 安装依赖后重启服务。"
                            )
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                body = self._read_json_body()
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
                self._send_json(res)
                return

            if path == "/api/references":
                self._send_json({"cases": list_references(self.server.ref_dir)})
                return
            if path.startswith("/api/references/") and path.endswith("/image"):
                parts = path.split("/")
                if len(parts) == 5:
                    case_id = parts[3]
                    img_bytes, mime = get_reference_image(self.server.ref_dir, case_id)
                    self._send_bytes(img_bytes, mime)
                    return
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
        except FileNotFoundError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:  # pragma: no cover
            self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        try:
            if path == "/api/solve":
                body = self._read_json_body()
                puzzle = Puzzle.from_dict(body["puzzle"])
                find_all = bool(body.get("find_all", False))
                max_solutions_raw = body.get("max_solutions")
                max_solutions = int(max_solutions_raw) if max_solutions_raw is not None else None
                record_trace = bool(body.get("record_trace", False))
                max_trace = max(1, min(int(body.get("max_trace", 400)), 2000))
                solver_kind = str(body.get("solver", "pruned")).lower()

                solver = NaiveSolver() if solver_kind == "naive" else PrunedSolver()
                report = solver.solve_with_report(
                    puzzle,
                    find_all=find_all,
                    max_solutions=max_solutions,
                    record_trace=record_trace,
                    max_trace=max_trace,
                )

                solution_lines: list[dict[str, list[list[int]]]] = []
                for sol in report.solutions:
                    traced = trace_path(puzzle, sol)
                    if traced is not None:
                        la, lb = _line_map_to_lists(traced[0])
                        solution_lines.append({"line_a": la, "line_b": lb})
                    else:
                        solution_lines.append({"line_a": [], "line_b": []})

                self._send_json(
                    {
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
                    }
                )
                return

            if path == "/api/validate":
                body = self._read_json_body()
                puzzle = Puzzle.from_dict(body["puzzle"])
                raw_path = body.get("path", [])
                path_tuple = tuple((int(x), int(y)) for x, y in raw_path)
                diag = diagnose_solution(puzzle, path_tuple)
                traced = trace_path(puzzle, path_tuple) if diag["trace_ok"] else None
                if traced is not None:
                    la, lb = _line_map_to_lists(traced[0])
                else:
                    la, lb = [], []
                self._send_json(
                    {
                        "valid": diag["valid"],
                        "trace_ok": diag["trace_ok"],
                        "line_a": la,
                        "line_b": lb,
                        "region_count": diag["region_count"],
                        "uncollected_hexagons": [[x, y] for x, y in diag["uncollected_hexagons"]],
                        "failing_positions": [[x, y] for x, y in diag["failing_positions"]],
                    }
                )
                return

            if path == "/api/generate":
                body = self._read_json_body()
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
                self._send_json(
                    {
                        "puzzle": gen.puzzle.to_dict(),
                        "secret_path": [[x, y] for x, y in gen.secret_path],
                        "secret_lines": {"line_a": la, "line_b": lb},
                        "solution_count": gen.solution_count,
                        "attempts": gen.attempts,
                        "elapsed_ms": round(gen.elapsed_ms, 2),
                    }
                )
                return

            if path == "/api/vision/warp":
                try:
                    from .vision import warp_panel_to_data_url
                except ModuleNotFoundError as exc:
                    pkg = exc.name or "Pillow/numpy"
                    self._send_json(
                        {
                            "error": (
                                f"透视矫正需要 {pkg}，请先运行 pip install -r requirements.txt 安装依赖后重启服务。"
                            )
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                body = self._read_json_body()
                raw_bytes, _ = decode_data_url(str(body["image_data_url"]))
                res = warp_panel_to_data_url(raw_bytes, corners=body.get("corners"))
                self._send_json(res)
                return

            if path == "/api/vision/recognize":
                try:
                    from .vision import recognize_panel
                except ModuleNotFoundError as exc:
                    pkg = exc.name or "Pillow/numpy/scipy"
                    self._send_json(
                        {
                            "error": (
                                f"截图识别需要 {pkg}，请先运行 pip install -r requirements.txt 安装依赖后重启服务。"
                            )
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                body = self._read_json_body()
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
                self._send_json(res)
                return

            if path == "/api/references":
                body = self._read_json_body()
                record = save_reference(
                    self.server.ref_dir,
                    name=str(body.get("name", "")),
                    area=str(body.get("area", "")),
                    notes=str(body.get("notes", "")),
                    expected_valid=bool(body.get("expected_valid", True)),
                    puzzle_dict=body["puzzle"],
                    reference_path=body.get("reference_path"),
                    screenshot_data_url=body.get("screenshot_data_url"),
                    corners=body.get("corners"),
                    case_id=body.get("id"),
                )
                self._send_json({"case": record}, status=HTTPStatus.CREATED)
                return

            if path == "/api/references/verify":
                summary = verify_all_references(self.server.ref_dir)
                self._send_json(summary)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:  # pragma: no cover
            self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path.startswith("/api/references/"):
                case_id = path[len("/api/references/"):]
                deleted = delete_reference(self.server.ref_dir, case_id)
                if not deleted:
                    self._send_json({"error": "Reference case not found"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True, "id": case_id})
                return
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    ref_dir: Path | str = DEFAULT_REFERENCES_DIR,
) -> WitnessHTTPServer:
    """Create a configured :class:`WitnessHTTPServer` instance."""
    return WitnessHTTPServer((host, port), Path(ref_dir))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run The Witness visual solver web UI.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--references-dir",
        default=str(DEFAULT_REFERENCES_DIR),
        help="Directory to store reference screenshots and case JSON files.",
    )
    args = parser.parse_args(argv)

    server = create_server(args.host, args.port, args.references_dir)
    host, port = server.server_address
    print(f"The Witness Solver UI running at http://{host}:{port}")
    print(f"Reference screenshots directory: {server.ref_dir}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
