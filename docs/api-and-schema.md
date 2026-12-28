# Web API 与 JSON 协议手册

## 一、标准 `Puzzle` JSON 协议

坐标约定：`y = 0` 为面板顶部，向下递增；`x = 0` 为左侧，向右递增。

- **顶点坐标**（`starts`, `exits`, 顶点六边形）：`(偶, 偶)`
- **边坐标**（`broken_edges`, 边上六边形）：水平边 `(奇, 偶)`，垂直边 `(偶, 奇)`
- **格子坐标**（`squares`, `stars`, `triangles`, `polyominoes`, `negations`, `missing_cells`）：`(奇, 奇)`

### 完整示例

```json
{
  "width": 4,
  "height": 4,
  "pillar": false,
  "symmetry": "none",
  "starts": [[0, 8]],
  "exits": [[8, 0]],
  "broken_edges": [[1, 4]],
  "missing_cells": [],
  "hexagons": [
    {"pos": [2, 5], "line_color": "any"}
  ],
  "squares": [
    {"pos": [1, 1], "color": "white"},
    {"pos": [7, 7], "color": "black"}
  ],
  "stars": [
    {"pos": [3, 1], "color": "purple"},
    {"pos": [5, 1], "color": "purple"}
  ],
  "triangles": [
    {"pos": [3, 5], "count": 2, "color": "orange"}
  ],
  "polyominoes": [
    {
      "pos": [1, 7],
      "color": "yellow",
      "shape": [[0, 0], [0, 1], [0, 2], [1, 2]],
      "rotatable": false,
      "negative": false
    }
  ],
  "negations": [
    {"pos": [3, 3], "color": "white"}
  ]
}
```

### 字段枚举值
- `symmetry`: `"none"` | `"horizontal"` | `"vertical"` | `"rotational"` | `"pillar_parallel"`
- `hexagons[].line_color`: `"any"` | `"line_a"` | `"line_b"`
- `triangles[].count`: `1` | `2` | `3`
- 标准颜色名：`"black"`, `"white"`, `"yellow"`, `"orange"`, `"purple"`, `"cyan"`, `"blue"`, `"green"`, `"red"`（校验器同时支持任意自定义颜色字符串）

---

## 二、Web 工作台 HTTP API (`web.py`)

默认监听 `http://127.0.0.1:8765`，所有接口均使用 `application/json`（除静态资源与图片二进制接口）。

### 1. 预设与求解

| 方法与路径 | 说明 | 核心请求体 / 响应字段 |
| :--- | :--- | :--- |
| `GET /api/presets` | 获取 5 道内置经典预设题 | 返回 `{ presets: [{ id, name, puzzle }] }` |
| `POST /api/solve` | 求解谜题并可选记录搜索回放 | 请求：`{ puzzle, solver?: "pruned"\|"naive", find_all?: bool, max_solutions?: int, record_trace?: bool, max_trace?: int }`<br>响应：`{ solutions, solution_lines, stats, trace }` |
| `POST /api/validate` | 校验一条路径并定位所有报错符号 | 请求：`{ puzzle, path: [[x,y], ...] }`<br>响应：`{ valid, trace_ok, line_a, line_b, region_count, uncollected_hexagons, failing_positions }` |
| `POST /api/generate` | 反向路径生成可解谜题 | 请求：`{ width, height, pillar, symmetry, enabled_elements, difficulty: "easy"\|"medium"\|"hard", seed? }`<br>响应：`{ puzzle, secret_path, secret_lines, solution_count, attempts, elapsed_ms }` |

### 2. 截图透视与双 CNN 识别

| 方法与路径 | 说明 | 核心请求体 / 响应字段 |
| :--- | :--- | :--- |
| `POST /api/vision/warp` | 仅对截图做 4 角点透视矫正作底图 | 请求：`{ image_data_url, corners?: [[x,y]×4] }`<br>响应：`{ corners, warped_data_url }` |
| `POST /api/vision/recognize` | 透视矫正 + 双 CNN 自动识别全盘符号 | 请求：`{ image_data_url, corners?, width?, height?, pillar?, symmetry?, keep_path?: bool }`<br>响应：`{ puzzle, corners, width, height, engine, drawn_edges_count, detected_path, low_confidence, warnings, warped_data_url }` |

### 3. 参考截图与真值回测库

| 方法与路径 | 说明 | 核心请求体 / 响应字段 |
| :--- | :--- | :--- |
| `GET /api/references` | 列出所有已保存的参考案例 | 返回 `{ cases: [...] }` |
| `POST /api/references` | 保存/更新参考案例（含截图与 4 角点） | 请求：`{ name, area?, notes?, expected_valid, puzzle, reference_path?, screenshot_data_url?, corners?, id? }`<br>响应：`{ case }` (HTTP 201) |
| `GET /api/references/<id>/image` | 获取案例原始截图二进制 | 返回对应 MIME 类型的图片字节流 |
| `DELETE /api/references/<id>` | 删除指定参考案例 | 返回 `{ deleted: id }` |
| `POST /api/references/verify` | 用当前求解器一键回测全部参考案例 | 返回 `{ total, passed, failed, results: [{ id, name, passed, message }] }` |
