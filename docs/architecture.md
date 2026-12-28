# 四层解耦架构与规则边界说明

本求解器将 *The Witness* 面板谜题严格划分为 4 个单向依赖的纯 Python 层，核心求解模块不依赖任何第三方库。

```text
schema.py (数据结构 / JSON 协议)
   │
   ▼
Layer 1: grid.py        ── 半整数网格拓扑、圆柱卷绕、异形挖空
   │
   ▼
Layer 2: symmetry.py    ── 对称图自同构、双指针原子推进、路径追踪
   │
   ▼
Layer 3: regions.py / polyomino.py / validators.py
                        ── 区域切分、位掩码精确覆盖、消除元校验器
   │
   ▼
Layer 4: solver.py / generator.py
                        ── NaiveSolver / PrunedSolver / 反向谜题生成器
```

---

## Layer 1 — 统一半整数网格与拓扑 (`grid.py`)

逻辑尺寸为 `W × H` 格的面板统一映射为 `(2W + 1) × (2H + 1)` 整数坐标系（`y = 0` 在顶部，向下递增；`x = 0` 在左侧，向右递增）：

| 坐标奇偶性 | 语义 | 可放置元素 |
| :--- | :--- | :--- |
| `(偶, 偶)` | 顶点（交叉点） | `starts`、`exits`、顶点六边形 |
| `(奇, 偶)` / `(偶, 奇)` | 水平边 / 垂直边 | `broken_edges`、边上六边形 |
| `(奇, 奇)` | 格子中心 | `squares`、`stars`、`triangles`、`polyominoes`、`negations`、`missing_cells` |

- **圆柱卷绕（`pillar=True`）**：横向网格宽度收缩为 `2W`（`x` 在 `mod 2W` 下首尾相连），边界不再封闭。
- **异形挖空（`missing_cells`）**：缺失格子不参与区域归属，也不被俄罗斯方块覆盖。
- **无歧义路径表示（`SolutionPath`）**：求解器统一输出顶点与边交替的完整序列 `(v0, e0, v1, e1, ..., vk)`，彻底消除 `width <= 2` 窄圆柱上同一对顶点间存在两条平行边的歧义；`trace_path` 与 `validate_solution` 同时兼容仅含顶点的简写路径。

---

## Layer 2 — 对称状态机 (`symmetry.py`)

所有对称变体统一抽象为图自同构坐标映射 `sym_coord(pos)` 与方向映射 `sym_dir(dx, dy)`：

| 模式 (`SymmetryType`) | 对称变换 | 说明 |
| :--- | :--- | :--- |
| `none` | 无 | 单线模式 |
| `horizontal` | 左右轴对称 | 镜像 x 坐标 |
| `vertical` | 上下轴对称 | 镜像 y 坐标 |
| `rotational` | 180° 中心对称 | 同时反转 x、y |
| `pillar_parallel` | 圆柱平行双线 | 仅偶数宽度 `pillar=True` 有效，副线横向偏移 `W` 格（半周） |

- 主线标记为 `LineColor.LINE_A`，副线标记为 `LineColor.LINE_B`；在切分封闭区域时，双线同等视为不可穿越的边界墙。
- 每一步推进原子检查双线越界、断边、自交与双线互撞。

---

## Layer 3 — 纯函数规则校验与消除元校验器

### 1. 区域切分 (`regions.py`)
`extract_regions(topo, line_map, missing_cells)` 在去除 `missing_cells` 后，对未被路径占据的格子做四邻域 BFS，产出互不相交的连通区域集合。

### 2. 俄罗斯方块位掩码精确覆盖 (`polyomino.py`)
- 将区域内格子压缩为紧凑位掩码，对所有正方块预生成去重后的平移/旋转（`rotatable=True`）位掩码候选集，采用按面积降序（FFD）+ 启发式回溯求解精确覆盖。
- **空心蓝色减法方块（`negative=True`）**：允许正方块与负方块在区域外/内通过叠加相消，并忠实实现 *The Witness* **沼泽净面积为 0 特例**——当区域内存在负方块且正负总面积恰好抵消为 `0` 时，视为该区域方块约束直接满足。

### 3. 全元素校验与消除元校验器 (`validators.py`)
- **六边形 (`Hexagon`)**：必须被路径经过；`LINE_A` / `LINE_B` 必须由对应颜色线条收集，`ANY` 任意线均可。
- **色块 (`Square`)**：同一封闭区域内不能出现两种不同颜色的色块。
- **星星 (`Star`)**：同一封闭区域内，与该星星同色的**所有带色符号**（含色块、星星、三角、方块、以及未触发抵消的同色消除符号）总数必须恰好为 `2`。
- **三角形 (`Triangle`)**：格子四条邻边中被路径经过的边数必须严格等于 `count`（1、2 或 3）。
- **消除符号 (`Negation`)**：作为**元校验器**处理——区域内每个消除符号必须恰好抵消 1 个报错元素（区域内违规符号、该区域边界上未收集的六边形、或另一个消除符号）；拒绝无错误可消的“空转”。同时忠实实现**采石场特例**：当多个消除符号中存在被保留未抵消的白色消除符号时，它会计入该区域的白色符号数量参与白色星星配对校验。
- `diagnose_solution` 返回细粒度诊断结果（`failing_positions`、`uncollected_hexagons`、`region_count`），直接驱动前端红灯闪烁报错。

---

## Layer 4 — 求解引擎与谜题生成器

### 1. 双求解器与剪枝策略 (`solver.py`)
- **`NaiveSolver`**：无剪枝纯回溯枚举，作为差分模糊测试的权威真值（Oracle）。
- **`PrunedSolver`**：生产级分支定界 DFS，核心优化包括：
  1. **预计算顶点邻接表 (`vertex_adj`)** 与轻量栈式出口可达性检查；
  2. **相邻异色块必经分隔边**：预处理相邻两格含不同颜色色块时的强制分隔边，并结合 `O(cells)` 精确守卫仅在路径真正封闭新区域时才触发 flood-fill（跳过约 85% 冗余区域切分）；
  3. **局部三角形上限与不可达六边形剪枝**；
  4. **软节点预算 (`max_nodes`)** 防止极端退化大棋盘卡死，支持 `SolveReport` 输出搜索统计与逐帧回放 `trace`。

### 2. 反向路径谜题生成器 (`generator.py`)
先生成合法随机一笔画路径（含对称与圆柱支持），按路径切分后的真实区域反向放置目标符号，再用 `PrunedSolver` 迭代精简冗余提示并按解数筛选 `easy` / `medium` / `hard` 难度，内置 0.6s 软预算以保证 2×2 ~ 6×6 面板流畅响应。

---

## 自动化测试体系 (`tests/`)

共 50 项自动化测试，运行 `python -m pytest -q` 约 2 秒完成全量验证：
- `test_grid_and_symmetry.py`：半整数拓扑、窄圆柱、4 种对称变换与双线碰撞。
- `test_polyomino.py` / `test_negation.py` / `test_validators.py`：俄罗斯方块旋转/减法/净面积 0、采石场消除特例与全符号校验。
- `test_golden_puzzles.py`：手写经典面板真值回归集。
- `test_fuzz_differential.py`：**180 题随机差分模糊测试**，严格断言 `PrunedSolver` 与 `NaiveSolver` 解集完全等价。
- `test_generator.py` / `test_web_and_references.py` / `test_vision_cnn.py`：生成器合法性、HTTP API 端到端链路与双 CNN 视觉识别验证。
