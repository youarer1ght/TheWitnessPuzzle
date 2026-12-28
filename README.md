# The Witness Core Solver & Workbench

> **在线体验（GitHub Pages 浏览器离线版，无需安装）**：https://youarer1ght.github.io/TheWitnessPuzzle/
> *(基于 Pyodide WebAssembly 在浏览器本地直接运行完整 Python 求解器与按需加载的双 CNN 视觉识别，首次打开需加载数秒)*

重构后的 *The Witness*（见证者）面板谜题**四层解耦符号求解器 + 双 CNN 离线截图识别工作台**。核心求解器零第三方依赖，截图识别基于纯 `numpy` 折叠权重（零 PyTorch 运行时依赖），支持从游戏截图一键识别、搜索过程可视化回放、参考库真图微调飞轮与程序化谜题生成。

## 核心特性

- **四层解耦符号求解内核（零第三方依赖）**：统一 `(2W+1)×(2H+1)` 半整数网格，完整支持普通平面、圆柱卷绕（`pillar`）、异形挖空（`missing_cells`）、4 种对称模式及全套游戏规则（含沼泽空心减法方块净面积为 0 抵消、采石场保留消除符号计为白色元素等原版边界特例）。
- **分支定界剪枝 + 差分模糊验证**：`PrunedSolver` 结合出口可达性、局部三角形上限、相邻异色块必经边与 `O(cells)` 增量封闭区域剪枝，并通过 180 题随机差分测试严格保证与暴力枚举 `NaiveSolver` 完全一致。
- **双 CNN 离线截图识别引擎（纯 `numpy`，零 PyTorch 运行时依赖）**：
  - Stage 1：4 角点 8-DOF 透视矫正 + 逐线波峰吸附 + 拓扑/色差双判据自动剥离已通关亮线。
  - Stage 2：轻量多头格子 CNN（`cell_cnn.npz`, 421 KB）+ 边/顶点 CNN（`edge_cnn.npz`, 179 KB）+ 专用俄罗斯方块子块几何解析器（自动去倾斜、空心填孔并还原精确 `(dx, dy)` 形状），采用“宁缺毋滥”高置信度门槛避免误报。
- **参考库真图数据飞轮**：网页端可将修正后的真实截图连同 4 角点与参考路径保存为案例，一行 CUDA 脚本即可自动将真机截图混入训练集微调双模型。
- **单屏 Web 工作台 & 谜题生成器**：内置 5 套 *The Witness* 区域主题与 WebAudio 音效、同行/同列直线直连画线、DFS 搜索逐帧回放、以及带隐藏答案游玩模式的反向路径谜题生成器。

## 文档导航

| 文档 | 内容说明 |
| :--- | :--- |
| [架构与规则说明](docs/architecture.md) | 四层解耦架构、坐标体系、对称状态机、俄罗斯方块与消除元校验器规则边界、剪枝策略与测试体系 |
| [视觉识别与模型微调指南](docs/vision-and-training.md) | 双 CNN 离线识别流水线、已通关亮线剥离、俄罗斯方块子块解析、参考库真图飞轮与 GPU 重训命令 |
| [Web API 与 JSON 协议](docs/api-and-schema.md) | 标准 `Puzzle` JSON 协议字段约定、坐标规范与 Web 工作台全部 HTTP API 请求/响应格式 |

## 项目结构

```text
theWitness/
├── README.md
├── pyproject.toml
├── requirements.txt                # 零 PyTorch 运行依赖（Pillow / numpy / scipy / pytest）
├── docs/
│   ├── architecture.md             # 四层求解架构与规则边界
│   ├── vision-and-training.md      # 双 CNN 视觉引擎与真图微调指南
│   └── api-and-schema.md           # JSON 协议与 HTTP API 手册
├── scripts/
│   ├── train_vision_cnn.py         # CUDA 训练格子 CNN 并导出纯 numpy 权重
│   └── train_edge_cnn.py           # CUDA 训练边/顶点 CNN 并导出纯 numpy 权重
├── src/witness_solver/
│   ├── schema.py                   # 统一数据模型与 JSON 序列化
│   ├── grid.py                     # Layer 1: 半整数拓扑与圆柱卷绕
│   ├── symmetry.py                 # Layer 2: 对称状态机与路径追踪
│   ├── regions.py                  # Layer 3: 封闭区域提取
│   ├── polyomino.py                # Layer 3: 位掩码精确覆盖与空心减法校验
│   ├── validators.py               # Layer 3: 纯函数校验器与消除元校验器
│   ├── solver.py                   # Layer 4: NaiveSolver & PrunedSolver
│   ├── generator.py                # 反向路径程序化谜题生成器
│   ├── vision.py                   # 两阶段截图识别 + 俄罗斯方块子块解析器
│   ├── vision_cnn.py               # 纯 numpy 折叠 CNN 推理引擎
│   ├── models/
│   │   ├── cell_cnn.npz            # 格子多头 CNN 折叠权重 (421 KB)
│   │   └── edge_cnn.npz            # 边/顶点 CNN 折叠权重 (179 KB)
│   ├── references.py               # 参考截图与真值案例库存储/回测
│   ├── web.py                      # 零依赖 ThreadingHTTPServer 工作台后端
│   ├── cli.py                      # 命令行求解入口
│   └── static/                     # 单屏 Web 工作台前端 (index.html / style.css / app.js)
└── tests/                          # 50 项自动化单元测试与 180 题差分模糊测试
```

## 快速开始

### 1. 安装依赖

仅使用核心求解器与 Web 编辑器时**无需任何第三方库**；如需启用截图透视对齐与双 CNN 自动识别，在仓库根目录安装轻量运行依赖（无需 PyTorch / OpenCV）：

```bash
pip install -r requirements.txt
# 可选：以可编辑模式安装，之后在任意目录都可直接运行 witness_solver
pip install -e .
```

### 2. 启动 Web 工作台

在仓库根目录执行：

```powershell
# Windows (PowerShell)
$env:PYTHONPATH = "src"
python -m witness_solver.web --port 8765
```

```bash
# Linux / macOS (bash/zsh)
PYTHONPATH=src python -m witness_solver.web --port 8765
```

*(若已执行 `pip install -e .`，可省略 `PYTHONPATH`，直接运行 `python -m witness_solver.web --port 8765`。)*

浏览器打开 `http://127.0.0.1:8765` 即可使用。

**工作台常用快捷键：**
- `1`–`0` / `-` / `=`：快速切换画线、擦除、起点、终点、断边、六边形、色块、星星、三角、俄罗斯方块、消除、挖空工具
- **画线**：按住拖拽，或直接点击同行/同列顶点自动直线连过去；右键取消/擦除
- `Space`：立即求解当前棋盘 ｜ `Ctrl+Z`：撤销（40 步） ｜ `Esc`：清空当前路径

### 3. 命令行求解

```powershell
# Windows (PowerShell)
$env:PYTHONPATH = "src"
python -m witness_solver.cli path/to/puzzle.json
```

```bash
# Linux / macOS
PYTHONPATH=src python -m witness_solver.cli path/to/puzzle.json
```

### 4. 运行测试

```powershell
python -m pytest -q
```
