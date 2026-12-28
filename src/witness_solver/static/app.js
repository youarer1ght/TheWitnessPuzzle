(() => {
  "use strict";

  const THEMES = {
    symmetry: { plate: "#0e313e", plateEdge: "#21657d", plateHi: "rgba(125,211,252,0.14)", groove: "#071a22", lineA: "#38bdf8", lineB: "#facc15" },
    swamp: { plate: "#203329", plateEdge: "#385b49", plateHi: "rgba(134,239,172,0.12)", groove: "#101b15", lineA: "#86efac", lineB: "#fde047" },
    quarry: { plate: "#2b2622", plateEdge: "#4e443b", plateHi: "rgba(255,255,255,0.1)", groove: "#15120f", lineA: "#f8fafc", lineB: "#fb923c" },
    mountain: { plate: "#1d2433", plateEdge: "#364561", plateHi: "rgba(147,197,253,0.12)", groove: "#0d111a", lineA: "#38bdf8", lineB: "#facc15" },
    town: { plate: "#302820", plateEdge: "#594939", plateHi: "rgba(251,191,36,0.12)", groove: "#17130f", lineA: "#fbbf24", lineB: "#fb7185" },
  };

  const COLOR_MAP = {
    black: "#111827",
    white: "#f8fafc",
    yellow: "#facc15",
    orange: "#fb923c",
    purple: "#c084fc",
    cyan: "#22d3ee",
    blue: "#3b82f6",
    green: "#34d399",
    red: "#f87171",
  };

  const SWATCH_COLORS = ["black", "white", "yellow", "purple", "cyan", "green", "red", "blue", "orange"];

  const KEY_TO_TOOL = {
    "1": "draw",
    "2": "erase",
    "3": "start",
    "4": "exit",
    "5": "broken",
    "6": "hexagon",
    "7": "square",
    "8": "star",
    "9": "triangle",
    "0": "polyomino",
    "-": "negation",
    "=": "missing",
  };

  const TOOL_HINTS = {
    draw: "从发光起点按住拖拽或点击同行/同列顶点直线连过去；右键取消路径，Space 求解，Esc 清空。",
    erase: "点击任意顶点、边或格子清除其上的符号。",
    start: "点击顶点切换起点 (S)；右键快捷擦除，Ctrl+Z 撤销。",
    exit: "点击顶点切换终点 (E)；外延圆头凸起表示出口。",
    broken: "点击边切换断边；右键快捷擦除。",
    hexagon: "点击顶点或边放置/移除六边形；右键快捷擦除。",
    square: "点击格子放置/移除色块；右键快捷擦除。",
    star: "点击格子放置/移除星星；右键快捷擦除。",
    triangle: "点击格子放置/移除三角形；右键快捷擦除。",
    polyomino: "在左侧 4×4 小网格定义形状后点击棋盘格子放置；右键快捷擦除。",
    negation: "点击格子放置/移除消除符号 (白色三叉)；右键快捷擦除。",
    missing: "点击格子挖空/恢复（用于非矩形异形面板，挖空格不计入区域面积）。",
  };

  const state = {
    theme: "mountain",
    soundEnabled: true,
    audioCtx: null,
    puzzle: createEmptyPuzzle(4, 4),
    undoStack: [],
    tool: "draw",
    selectedColor: "black",
    polyShape: new Set(["0,0", "1,0"]),
    currentPath: [],
    lineA: [],
    lineB: [],
    isDraggingPath: false,
    dragPointerId: null,
    failingPositions: new Set(),
    errorBlinkStart: 0,
    errorBlinkUntil: 0,
    victoryStart: 0,
    victoryUntil: 0,
    animFrame: null,
    solutions: [],
    solutionLines: [],
    solutionIndex: 0,
    trace: [],
    traceIndex: 0,
    traceTimer: null,
    presets: [],
    references: [],
    verifyMap: {},
    secretPath: null,
    secretLines: null,
    hintLength: 1,
    // Multi-screenshot reference strip + quad warp + overlay transform
    screenshots: [], // [{src, isDataUrl}]
    activeShotIdx: -1,
    quadImg: null,
    quadCorners: [[0.05, 0.05], [0.95, 0.05], [0.95, 0.95], [0.05, 0.95]],
    draggingCorner: -1,
    overlayImg: null,
    overlayIsWarped: false,
    overlayOpacity: 0.4,
    overlayScale: 1.0,
    overlayOffsetX: 0,
    overlayOffsetY: 0,
    showOverlay: false,
    lowConfPositions: new Set(),
    hoverPos: null,
  };

  const $ = (id) => document.getElementById(id);
  const canvas = $("boardCanvas");
  const ctx = canvas.getContext("2d");
  const quadCanvas = $("quadCanvas");
  const qctx = quadCanvas.getContext("2d");

  let toastTimer = null;
  function showToast(msg, kind = "") {
    const el = $("statusToast");
    el.textContent = msg;
    el.className = "toast" + (kind ? ` ${kind}` : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  // WebAudio Witness-style synthesizer
  function getAudioCtx() {
    if (!state.soundEnabled) return null;
    if (!state.audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) state.audioCtx = new AC();
    }
    return state.audioCtx;
  }

  function playTone(freq, dur, type = "sine", vol = 0.065, delay = 0) {
    const ac = getAudioCtx();
    if (!ac) return;
    if (ac.state === "suspended") ac.resume().catch(() => {});
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, ac.currentTime + delay);
    gain.gain.setValueAtTime(0.0001, ac.currentTime + delay);
    gain.gain.exponentialRampToValueAtTime(vol, ac.currentTime + delay + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, ac.currentTime + delay + dur);
    osc.connect(gain);
    gain.connect(ac.destination);
    osc.start(ac.currentTime + delay);
    osc.stop(ac.currentTime + delay + dur + 0.02);
  }

  function sfxStart() { playTone(320, 0.11, "sine", 0.065); }
  function sfxStep() { playTone(430 + Math.random() * 40, 0.055, "triangle", 0.038); }
  function sfxBack() { playTone(340, 0.05, "triangle", 0.032); }
  function sfxSuccess() {
    playTone(523.25, 0.32, "sine", 0.075, 0);
    playTone(659.25, 0.36, "sine", 0.065, 0.085);
    playTone(783.99, 0.5, "sine", 0.075, 0.17);
  }
  function sfxError() {
    playTone(150, 0.24, "sawtooth", 0.055, 0);
    playTone(116, 0.34, "sawtooth", 0.055, 0.13);
  }

  function createEmptyPuzzle(w, h) {
    return {
      width: w,
      height: h,
      pillar: false,
      symmetry: "none",
      starts: [[0, 2 * h]],
      exits: [[2 * w, 0]],
      broken_edges: [],
      missing_cells: [],
      hexagons: [],
      squares: [],
      stars: [],
      triangles: [],
      polyominoes: [],
      negations: [],
    };
  }

  function normalizePuzzle(p) {
    return {
      width: p.width,
      height: p.height,
      pillar: Boolean(p.pillar),
      symmetry: p.symmetry || "none",
      starts: p.starts || [],
      exits: p.exits || [],
      broken_edges: p.broken_edges || [],
      missing_cells: p.missing_cells || [],
      hexagons: p.hexagons || [],
      squares: p.squares || [],
      stars: p.stars || [],
      triangles: p.triangles || [],
      polyominoes: p.polyominoes || [],
      negations: p.negations || [],
    };
  }

  function pushUndo() {
    state.undoStack.push(JSON.stringify(state.puzzle));
    if (state.undoStack.length > 40) state.undoStack.shift();
  }

  function performUndo() {
    if (state.undoStack.length === 0) {
      showToast("没有可撤销的编辑操作", "");
      return;
    }
    const prev = state.undoStack.pop();
    clearSolveArtifacts();
    clearPlayMode();
    state.puzzle = normalizePuzzle(JSON.parse(prev));
    syncControlsFromPuzzle();
    clearPath();
    render();
    showToast("已撤销上一步棋盘编辑", "ok");
  }

  function posEq(a, b) { return a && b && a[0] === b[0] && a[1] === b[1]; }
  function posKey(p) { return `${p[0]},${p[1]}`; }

  function wrapX(x) {
    const w2 = 2 * state.puzzle.width;
    return state.puzzle.pillar ? ((x % w2) + w2) % w2 : x;
  }

  function inBounds(x, y) {
    const h2 = 2 * state.puzzle.height;
    if (y < 0 || y > h2) return false;
    if (state.puzzle.pillar) return true;
    return x >= 0 && x <= 2 * state.puzzle.width;
  }

  function symCoord([x, y]) {
    const w2 = 2 * state.puzzle.width;
    const h2 = 2 * state.puzzle.height;
    switch (state.puzzle.symmetry) {
      case "horizontal": return [wrapX(w2 - x), y];
      case "vertical": return [x, h2 - y];
      case "rotational": return [wrapX(w2 - x), h2 - y];
      case "pillar_parallel": return [wrapX(x + state.puzzle.width), y];
      default: return [x, y];
    }
  }

  function symDir([dx, dy]) {
    switch (state.puzzle.symmetry) {
      case "horizontal": return [-dx, dy];
      case "vertical": return [dx, -dy];
      case "rotational": return [-dx, -dy];
      case "pillar_parallel": return [dx, dy];
      default: return [dx, dy];
    }
  }

  function boardMetrics() {
    const dpr = window.devicePixelRatio || 1;
    const cssW = Math.max(240, canvas.clientWidth || 520);
    const cssH = Math.max(240, canvas.clientHeight || 480);
    if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(cssH * dpr);
    }
    const drawW = 2 * state.puzzle.width;
    const drawH = 2 * state.puzzle.height;
    const pad = 46;
    const step = Math.min(
      Math.max(80, cssW - pad * 2) / Math.max(1, drawW),
      Math.max(80, cssH - pad * 2) / Math.max(1, drawH)
    );
    const totalW = step * drawW;
    const totalH = step * drawH;
    const originX = (cssW - totalW) / 2;
    const originY = (cssH - totalH) / 2;
    return { dpr, cssW, cssH, step, originX, originY, totalW, totalH };
  }

  function gx(x, m) { return m.originX + x * m.step; }
  function gy(y, m) { return m.originY + y * m.step; }

  function hitTest(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const m = boardMetrics();
    const fx = (clientX - rect.left - m.originX) / m.step;
    const fy = (clientY - rect.top - m.originY) / m.step;
    const maxGX = 2 * state.puzzle.width;
    const maxGY = 2 * state.puzzle.height;
    if (fx < -0.65 || fx > maxGX + 0.65 || fy < -0.65 || fy > maxGY + 0.65) return null;
    const rx = Math.round(fx);
    const ry = Math.round(fy);
    if (ry < 0 || ry > maxGY || rx < 0 || rx > maxGX) return null;
    const normX = wrapX(rx);
    const kind = normX % 2 === 0 && ry % 2 === 0 ? "vertex" : normX % 2 === 1 && ry % 2 === 1 ? "cell" : "edge";
    return { x: normX, y: ry, rawX: rx, kind };
  }

  function exitStubDir(ex, ey) {
    const w2 = 2 * state.puzzle.width;
    const h2 = 2 * state.puzzle.height;
    if (ey === 0) return [0, -1];
    if (ey === h2) return [0, 1];
    if (!state.puzzle.pillar && ex === 0) return [-1, 0];
    if (!state.puzzle.pillar && ex === w2) return [1, 0];
    return [0, -1];
  }

  function resolveColor(name) {
    return COLOR_MAP[String(name).toLowerCase()] || name || "#e2e8f0";
  }

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function ensureAnimLoop() {
    if (state.animFrame) return;
    const tick = () => {
      const now = performance.now();
      const active = now < state.errorBlinkUntil || now < state.victoryUntil;
      render();
      if (active) {
        state.animFrame = requestAnimationFrame(tick);
      } else {
        state.animFrame = null;
        if (state.failingPositions.size > 0 && now >= state.errorBlinkUntil) {
          state.failingPositions.clear();
          clearPath();
        }
      }
    };
    state.animFrame = requestAnimationFrame(tick);
  }

  function render() {
    const m = boardMetrics();
    const theme = THEMES[state.theme] || THEMES.mountain;
    const now = performance.now();
    const inError = now < state.errorBlinkUntil;
    const isBlinkingError = inError && Math.floor((now - state.errorBlinkStart) / 180) % 2 === 0;
    const errorFade = inError
      ? Math.max(0.15, (state.errorBlinkUntil - now) / Math.max(1, state.errorBlinkUntil - state.errorBlinkStart))
      : 1.0;
    const inVictory = now < state.victoryUntil;
    const victoryProgress = inVictory
      ? Math.min(1, (now - state.victoryStart) / Math.max(1, state.victoryUntil - state.victoryStart))
      : 0;

    ctx.save();
    ctx.scale(m.dpr, m.dpr);

    ctx.fillStyle = theme.groove;
    ctx.fillRect(0, 0, m.cssW, m.cssH);

    // Raised beveled panel plate
    const platePad = Math.max(22, m.step * 0.62);
    const px0 = m.originX - platePad;
    const py0 = m.originY - platePad;
    const pw = m.totalW + platePad * 2;
    const ph = m.totalH + platePad * 2;

    ctx.save();
    ctx.fillStyle = theme.plate;
    ctx.shadowColor = "rgba(0,0,0,0.7)";
    ctx.shadowBlur = 24;
    ctx.shadowOffsetY = 9;
    roundRect(px0, py0, pw, ph, 16);
    ctx.fill();
    ctx.restore();

    const grad = ctx.createLinearGradient(px0, py0, px0 + pw, py0 + ph);
    grad.addColorStop(0, theme.plateHi);
    grad.addColorStop(0.5, "rgba(0,0,0,0)");
    grad.addColorStop(1, "rgba(0,0,0,0.22)");
    ctx.fillStyle = grad;
    roundRect(px0, py0, pw, ph, 16);
    ctx.fill();

    ctx.strokeStyle = theme.plateEdge;
    ctx.lineWidth = 2.5;
    roundRect(px0, py0, pw, ph, 16);
    ctx.stroke();

    // Missing/cutout cells rendered as recessed voids
    const cellSpan = m.step * 2;
    for (const [mx, my] of state.puzzle.missing_cells || []) {
      const s = cellSpan * 0.92;
      ctx.save();
      ctx.fillStyle = theme.groove;
      roundRect(gx(mx, m) - s / 2, gy(my, m) - s / 2, s, s, 6);
      ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,0.08)";
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.restore();
    }

    // Optional reference screenshot overlay (supports perspective-warped exact fit + scale/pan!)
    if (state.showOverlay && state.overlayImg && state.overlayImg.complete) {
      ctx.save();
      ctx.globalAlpha = state.overlayOpacity;
      const img = state.overlayImg;
      let baseW;
      let baseH;
      if (state.overlayIsWarped) {
        // Warped panel aligns directly with the board's outer grid frame
        baseW = m.totalW * 1.08;
        baseH = m.totalH * 1.08;
      } else {
        const fit = Math.min(m.totalW / img.width, m.totalH / img.height);
        baseW = img.width * fit;
        baseH = img.height * fit;
      }
      const iw = baseW * state.overlayScale;
      const ih = baseH * state.overlayScale;
      const ox = (m.cssW - iw) / 2 + state.overlayOffsetX;
      const oy = (m.cssH - ih) / 2 + state.overlayOffsetY;
      ctx.drawImage(img, ox, oy, iw, ih);
      ctx.restore();
    }

    // Symmetry guide axis
    if (state.puzzle.symmetry === "horizontal" || state.puzzle.symmetry === "rotational") {
      ctx.save();
      ctx.setLineDash([4, 6]);
      ctx.strokeStyle = "rgba(255,255,255,0.14)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(gx(state.puzzle.width, m), gy(-0.2, m));
      ctx.lineTo(gx(state.puzzle.width, m), gy(2 * state.puzzle.height + 0.2, m));
      ctx.stroke();
      ctx.restore();
    }
    if (state.puzzle.symmetry === "vertical" || state.puzzle.symmetry === "rotational") {
      ctx.save();
      ctx.setLineDash([4, 6]);
      ctx.strokeStyle = "rgba(255,255,255,0.14)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(gx(-0.2, m), gy(state.puzzle.height, m));
      ctx.lineTo(gx(2 * state.puzzle.width + 0.2, m), gy(state.puzzle.height, m));
      ctx.stroke();
      ctx.restore();
    }

    const edgeThick = Math.max(9, m.step * 0.27);
    const stubLen = Math.max(12, edgeThick * 1.15);
    const vMaxX = 2 * state.puzzle.width;

    // Protruding exit stubs (groove layer)
    for (const [ex, ey] of state.puzzle.exits) {
      const [dx, dy] = exitStubDir(ex, ey);
      const pts = state.puzzle.pillar && ex === 0 ? [ex, vMaxX] : [ex];
      for (const px of pts) {
        ctx.save();
        ctx.strokeStyle = theme.groove;
        ctx.lineCap = "round";
        ctx.lineWidth = edgeThick;
        ctx.beginPath();
        ctx.moveTo(gx(px, m), gy(ey, m));
        ctx.lineTo(gx(px, m) + dx * stubLen, gy(ey, m) + dy * stubLen);
        ctx.stroke();
        ctx.restore();
      }
    }

    // Grid grooves
    const brokenSet = new Set(state.puzzle.broken_edges.map(posKey));
    ctx.strokeStyle = theme.groove;
    ctx.lineCap = "round";
    ctx.lineWidth = edgeThick;

    for (let y = 0; y <= 2 * state.puzzle.height; y += 2) {
      for (let x = 1; x < 2 * state.puzzle.width; x += 2) {
        if (brokenSet.has(posKey([x, y]))) {
          drawBrokenSegment(gx(x - 1, m), gy(y, m), gx(x + 1, m), gy(y, m), edgeThick, theme.groove);
        } else {
          ctx.beginPath();
          ctx.moveTo(gx(x - 1, m), gy(y, m));
          ctx.lineTo(gx(x + 1, m), gy(y, m));
          ctx.stroke();
        }
      }
    }

    for (let x = 0; x <= vMaxX; x += 2) {
      const logicalX = wrapX(x);
      const isSeam = state.puzzle.pillar && x === vMaxX;
      ctx.save();
      if (isSeam) ctx.globalAlpha = 0.52;
      for (let y = 1; y < 2 * state.puzzle.height; y += 2) {
        if (brokenSet.has(posKey([logicalX, y]))) {
          drawBrokenSegment(gx(x, m), gy(y - 1, m), gx(x, m), gy(y + 1, m), edgeThick, theme.groove);
        } else {
          ctx.beginPath();
          ctx.moveTo(gx(x, m), gy(y - 1, m));
          ctx.lineTo(gx(x, m), gy(y + 1, m));
          ctx.stroke();
        }
      }
      ctx.restore();
    }

    for (let y = 0; y <= 2 * state.puzzle.height; y += 2) {
      for (let x = 0; x <= vMaxX; x += 2) {
        ctx.fillStyle = theme.groove;
        ctx.beginPath();
        ctx.arc(gx(x, m), gy(y, m), edgeThick * 0.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    if (state.puzzle.pillar) {
      ctx.save();
      ctx.setLineDash([6, 6]);
      ctx.strokeStyle = "rgba(240, 165, 0, 0.5)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(gx(vMaxX, m), gy(-0.25, m));
      ctx.lineTo(gx(vMaxX, m), gy(2 * state.puzzle.height + 0.25, m));
      ctx.stroke();
      ctx.restore();
    }

    // Highlight low-confidence recognized cells for fast user verification
    for (const key of state.lowConfPositions) {
      const [cx, cy] = key.split(",").map(Number);
      ctx.save();
      ctx.strokeStyle = "rgba(240, 165, 0, 0.85)";
      ctx.setLineDash([4, 3]);
      ctx.lineWidth = 2;
      const s = cellSpan * 0.82;
      ctx.strokeRect(gx(cx, m) - s / 2, gy(cy, m) - s / 2, s, s);
      ctx.restore();
    }

    // Cell symbols
    const isFail = (pos) => isBlinkingError && state.failingPositions.has(posKey(pos));
    const drawWithErrorHalo = (pos, fn) => {
      ctx.save();
      if (isFail(pos)) {
        ctx.shadowColor = "#ff3b3b";
        ctx.shadowBlur = 16;
      }
      fn(isFail(pos));
      ctx.restore();
    };

    for (const sq of state.puzzle.squares) {
      drawWithErrorHalo(sq.pos, (err) => {
        const s = cellSpan * 0.34;
        ctx.fillStyle = err ? "#ff3b3b" : resolveColor(sq.color);
        roundRect(gx(sq.pos[0], m) - s / 2, gy(sq.pos[1], m) - s / 2, s, s, s * 0.22);
        ctx.fill();
        ctx.strokeStyle = "rgba(255,255,255,0.2)";
        ctx.lineWidth = 1.2;
        ctx.stroke();
      });
    }

    for (const st of state.puzzle.stars) {
      drawWithErrorHalo(st.pos, (err) => {
        drawStar(gx(st.pos[0], m), gy(st.pos[1], m), cellSpan * 0.22, err ? "#ff3b3b" : resolveColor(st.color));
      });
    }

    for (const tr of state.puzzle.triangles) {
      drawWithErrorHalo(tr.pos, (err) => {
        drawTriangleGroup(
          gx(tr.pos[0], m),
          gy(tr.pos[1], m),
          cellSpan,
          tr.count,
          err ? "#ff3b3b" : resolveColor(tr.color || "orange")
        );
      });
    }

    for (const po of state.puzzle.polyominoes) {
      drawWithErrorHalo(po.pos, (err) => {
        drawPolyominoSymbol(gx(po.pos[0], m), gy(po.pos[1], m), cellSpan, po, err);
      });
    }

    for (const ng of state.puzzle.negations) {
      drawWithErrorHalo(ng.pos, (err) => {
        drawNegation(gx(ng.pos[0], m), gy(ng.pos[1], m), cellSpan * 0.19, err ? "#ff3b3b" : resolveColor(ng.color || "white"));
      });
    }

    // Start bulbs (paired for symmetry)
    const startBulbs = [];
    for (const s of state.puzzle.starts) {
      startBulbs.push({ pos: s, color: theme.lineA });
      if (state.puzzle.symmetry !== "none") {
        const twin = symCoord(s);
        if (!posEq(twin, s)) startBulbs.push({ pos: twin, color: theme.lineB });
      }
    }
    for (const { pos: [sx, sy], color } of startBulbs) {
      const pts = state.puzzle.pillar && sx === 0 ? [sx, vMaxX] : [sx];
      for (const px of pts) {
        ctx.save();
        ctx.fillStyle = state.currentPath.length === 0 ? "#e2e8f0" : color;
        ctx.shadowColor = color;
        ctx.shadowBlur = state.currentPath.length === 0 ? 12 : 16;
        ctx.beginPath();
        ctx.arc(gx(px, m), gy(sy, m), edgeThick * 1.02, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }

    // Glowing lines
    const lineW = Math.max(8, edgeThick * 0.84);
    const glowBoost = inVictory ? 20 : 12;
    ctx.save();
    ctx.globalAlpha = errorFade;
    drawGlowingLineSet(m, state.lineA, theme.lineA, lineW, glowBoost);
    drawGlowingLineSet(m, state.lineB, theme.lineB, lineW, glowBoost);
    ctx.restore();

    if (inVictory && state.currentPath.length >= 2) {
      const idx = Math.min(state.currentPath.length - 1, Math.floor(victoryProgress * state.currentPath.length));
      const [vx, vy] = state.currentPath[idx];
      ctx.save();
      ctx.fillStyle = "#ffffff";
      ctx.shadowColor = "#ffffff";
      ctx.shadowBlur = 24;
      ctx.beginPath();
      ctx.arc(gx(vx, m), gy(vy, m), lineW * 0.72, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    if (state.isDraggingPath && state.currentPath.length > 0) {
      const [tx, ty] = state.currentPath[state.currentPath.length - 1];
      ctx.save();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2.5;
      ctx.shadowColor = theme.lineA;
      ctx.shadowBlur = 14;
      ctx.beginPath();
      ctx.arc(gx(tx, m), gy(ty, m), lineW * 0.75, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // Lit exit stubs
    const lineASet = new Set(state.lineA.map(posKey));
    const lineBSet = new Set(state.lineB.map(posKey));
    for (const [ex, ey] of state.puzzle.exits) {
      const [dx, dy] = exitStubDir(ex, ey);
      const pts = state.puzzle.pillar && ex === 0 ? [ex, vMaxX] : [ex];
      const hitA = lineASet.has(posKey([ex, ey]));
      const hitB = lineBSet.has(posKey([ex, ey]));
      for (const px of pts) {
        if (hitA || hitB) {
          ctx.save();
          ctx.globalAlpha = errorFade;
          const lc = hitA ? theme.lineA : theme.lineB;
          ctx.strokeStyle = lc;
          ctx.shadowColor = lc;
          ctx.shadowBlur = 14;
          ctx.lineCap = "round";
          ctx.lineWidth = lineW;
          ctx.beginPath();
          ctx.moveTo(gx(px, m), gy(ey, m));
          ctx.lineTo(gx(px, m) + dx * stubLen, gy(ey, m) + dy * stubLen);
          ctx.stroke();
          ctx.restore();
        } else {
          ctx.save();
          ctx.fillStyle = "rgba(52, 211, 153, 0.55)";
          ctx.beginPath();
          ctx.arc(gx(px, m) + dx * stubLen, gy(ey, m) + dy * stubLen, 3.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
      }
    }

    // Hexagons
    for (const h of state.puzzle.hexagons) {
      drawWithErrorHalo(h.pos, (err) => {
        const fill = err
          ? "#ff3b3b"
          : h.line_color === "line_a"
          ? theme.lineA
          : h.line_color === "line_b"
          ? theme.lineB
          : "#0f172a";
        drawHexagon(gx(h.pos[0], m), gy(h.pos[1], m), edgeThick * 0.56, fill);
        if (state.puzzle.pillar && h.pos[0] === 0) {
          drawHexagon(gx(vMaxX, m), gy(h.pos[1], m), edgeThick * 0.56, fill);
        }
      });
    }

    if (state.hoverPos && !state.isDraggingPath) {
      const { rawX, y, kind } = state.hoverPos;
      ctx.save();
      ctx.strokeStyle = "rgba(255,255,255,0.55)";
      ctx.lineWidth = 2;
      if (kind === "cell") {
        const s = cellSpan * 0.86;
        ctx.strokeRect(gx(rawX, m) - s / 2, gy(y, m) - s / 2, s, s);
      } else {
        ctx.beginPath();
        ctx.arc(gx(rawX, m), gy(y, m), edgeThick * 0.85, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.restore();
    }

    ctx.restore();
  }

  function drawGlowingLineSet(m, coords, color, width, blur) {
    if (!coords || coords.length === 0) return;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.shadowColor = color;
    ctx.shadowBlur = blur;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = width;
    for (const [x, y] of coords) {
      if ((x + y) % 2 === 1) {
        if (x % 2 === 1) {
          ctx.beginPath();
          ctx.moveTo(gx(x - 1, m), gy(y, m));
          ctx.lineTo(gx(x + 1, m), gy(y, m));
          ctx.stroke();
        } else {
          ctx.beginPath();
          ctx.moveTo(gx(x, m), gy(y - 1, m));
          ctx.lineTo(gx(x, m), gy(y + 1, m));
          ctx.stroke();
          if (state.puzzle.pillar && x === 0) {
            const sx = 2 * state.puzzle.width;
            ctx.beginPath();
            ctx.moveTo(gx(sx, m), gy(y - 1, m));
            ctx.lineTo(gx(sx, m), gy(y + 1, m));
            ctx.stroke();
          }
        }
      }
    }
    for (const [x, y] of coords) {
      if (x % 2 === 0 && y % 2 === 0) {
        ctx.beginPath();
        ctx.arc(gx(x, m), gy(y, m), width * 0.52, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.restore();
  }

  function drawBrokenSegment(x1, y1, x2, y2, w, col) {
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    ctx.strokeStyle = col;
    ctx.lineWidth = w;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x1 + (mx - x1) * 0.56, y1 + (my - y1) * 0.56);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 + (mx - x2) * 0.56, y2 + (my - y2) * 0.56);
    ctx.stroke();
  }

  function drawHexagon(cx, cy, r, fill) {
    ctx.beginPath();
    for (let i = 0; i < 6; i++) {
      const ang = (Math.PI / 3) * i;
      const px = cx + Math.cos(ang) * r;
      const py = cy + Math.sin(ang) * r;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.25)";
    ctx.lineWidth = 1.4;
    ctx.stroke();
  }

  function drawStar(cx, cy, r, fill) {
    ctx.beginPath();
    for (let i = 0; i < 16; i++) {
      const rad = i % 2 === 0 ? r : r * 0.62;
      const ang = (Math.PI / 8) * i - Math.PI / 8;
      const px = cx + Math.cos(ang) * rad;
      const py = cy + Math.sin(ang) * rad;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
  }

  function drawTriangleGroup(cx, cy, cellSpan, count, fill) {
    const triR = cellSpan * 0.14;
    const spacing = triR * 2.1;
    const startX = cx - ((count - 1) * spacing) / 2;
    ctx.fillStyle = fill;
    for (let i = 0; i < count; i++) {
      const tx = startX + i * spacing;
      ctx.beginPath();
      ctx.moveTo(tx, cy - triR);
      ctx.lineTo(tx + triR * 0.95, cy + triR * 0.85);
      ctx.lineTo(tx - triR * 0.95, cy + triR * 0.85);
      ctx.closePath();
      ctx.fill();
    }
  }

  function drawPolyominoSymbol(cx, cy, cellSpan, poly, blinkErr) {
    const shape = poly.shape || [[0, 0]];
    const maxX = Math.max(...shape.map((p) => p[0]));
    const maxY = Math.max(...shape.map((p) => p[1]));
    const cols = maxX + 1;
    const rows = maxY + 1;
    const sq = Math.min((cellSpan * 0.66) / Math.max(cols, rows), cellSpan * 0.22);
    const gap = Math.max(1.5, sq * 0.16);
    const ox = -(cols * sq + (cols - 1) * gap) / 2;
    const oy = -(rows * sq + (rows - 1) * gap) / 2;
    ctx.save();
    ctx.translate(cx, cy);
    if (poly.rotatable) ctx.rotate(-0.32);
    const col = blinkErr ? "#ff3b3b" : resolveColor(poly.color || "yellow");
    for (const [dx, dy] of shape) {
      const rx = ox + dx * (sq + gap);
      const ry = oy + dy * (sq + gap);
      if (poly.negative) {
        ctx.strokeStyle = blinkErr ? "#ff3b3b" : "#60a5fa";
        ctx.lineWidth = Math.max(2, sq * 0.22);
        ctx.strokeRect(rx, ry, sq, sq);
      } else {
        ctx.fillStyle = col;
        ctx.fillRect(rx, ry, sq, sq);
      }
    }
    ctx.restore();
  }

  function drawNegation(cx, cy, r, fill) {
    ctx.save();
    ctx.strokeStyle = fill;
    ctx.lineWidth = Math.max(3, r * 0.34);
    ctx.lineCap = "round";
    for (let i = 0; i < 3; i++) {
      const ang = -Math.PI / 2 + (i * Math.PI * 2) / 3;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(ang) * r, cy + Math.sin(ang) * r);
      ctx.stroke();
    }
    ctx.restore();
  }

  // Board editing & drawing
  function clearSolveArtifacts() {
    stopTrace();
    state.solutions = [];
    state.solutionLines = [];
    state.solutionIndex = 0;
    state.trace = [];
    state.traceIndex = 0;
    state.failingPositions.clear();
    state.errorBlinkUntil = 0;
    $("solutionBar").classList.add("hidden");
    $("traceBar").classList.add("hidden");
  }

  function clearPlayMode() {
    state.secretPath = null;
    state.secretLines = null;
    state.hintLength = 1;
    $("playBar").classList.add("hidden");
  }

  function clearPath() {
    state.currentPath = [];
    state.lineA = [];
    state.lineB = [];
    state.isDraggingPath = false;
    state.failingPositions.clear();
    updateRefPathLabel();
    render();
  }

  function toggleInArray(arr, pos) {
    const idx = arr.findIndex((p) => posEq(p, pos));
    if (idx >= 0) { arr.splice(idx, 1); return false; }
    arr.push(pos);
    return true;
  }

  function removeCellSymbols(pos) {
    state.lowConfPositions.delete(posKey(pos));
    state.puzzle.squares = state.puzzle.squares.filter((s) => !posEq(s.pos, pos));
    state.puzzle.stars = state.puzzle.stars.filter((s) => !posEq(s.pos, pos));
    state.puzzle.triangles = state.puzzle.triangles.filter((t) => !posEq(t.pos, pos));
    state.puzzle.polyominoes = state.puzzle.polyominoes.filter((p) => !posEq(p.pos, pos));
    state.puzzle.negations = state.puzzle.negations.filter((n) => !posEq(n.pos, pos));
    state.puzzle.missing_cells = (state.puzzle.missing_cells || []).filter((c) => !posEq(c, pos));
  }

  function eraseAtHit(hit) {
    if (!hit) return;
    pushUndo();
    clearSolveArtifacts();
    clearPlayMode();
    const pos = [hit.x, hit.y];
    if (hit.kind === "vertex") {
      state.puzzle.starts = state.puzzle.starts.filter((p) => !posEq(p, pos));
      state.puzzle.exits = state.puzzle.exits.filter((p) => !posEq(p, pos));
      state.puzzle.hexagons = state.puzzle.hexagons.filter((h) => !posEq(h.pos, pos));
    } else if (hit.kind === "edge") {
      state.puzzle.broken_edges = state.puzzle.broken_edges.filter((p) => !posEq(p, pos));
      state.puzzle.hexagons = state.puzzle.hexagons.filter((h) => !posEq(h.pos, pos));
    } else {
      removeCellSymbols(pos);
    }
    render();
  }

  function getPolyShapeList() {
    const pts = Array.from(state.polyShape).map((s) => s.split(",").map(Number));
    if (pts.length === 0) return [[0, 0]];
    const minX = Math.min(...pts.map((p) => p[0]));
    const minY = Math.min(...pts.map((p) => p[1]));
    return pts.map(([x, y]) => [x - minX, y - minY]);
  }

  function handleEditClick(hit) {
    if (!hit) return;
    if (state.tool === "erase") {
      eraseAtHit(hit);
      return;
    }
    const pos = [hit.x, hit.y];
    let changed = false;

    const mutate = (fn) => {
      pushUndo();
      clearSolveArtifacts();
      clearPlayMode();
      fn();
      changed = true;
    };

    if (state.tool === "start" && hit.kind === "vertex") {
      mutate(() => toggleInArray(state.puzzle.starts, pos));
    } else if (state.tool === "exit" && hit.kind === "vertex") {
      mutate(() => toggleInArray(state.puzzle.exits, pos));
    } else if (state.tool === "broken" && hit.kind === "edge") {
      mutate(() => toggleInArray(state.puzzle.broken_edges, pos));
    } else if (state.tool === "hexagon" && (hit.kind === "vertex" || hit.kind === "edge")) {
      mutate(() => {
        const idx = state.puzzle.hexagons.findIndex((h) => posEq(h.pos, pos));
        if (idx >= 0) state.puzzle.hexagons.splice(idx, 1);
        else state.puzzle.hexagons.push({ pos, line_color: $("hexLineColor").value });
      });
    } else if (state.tool === "missing" && hit.kind === "cell") {
      mutate(() => {
        const had = (state.puzzle.missing_cells || []).some((c) => posEq(c, pos));
        removeCellSymbols(pos);
        if (!had) state.puzzle.missing_cells.push(pos);
      });
    } else if (state.tool === "square" && hit.kind === "cell") {
      mutate(() => {
        const had = state.puzzle.squares.some((s) => posEq(s.pos, pos));
        removeCellSymbols(pos);
        if (!had) state.puzzle.squares.push({ pos, color: state.selectedColor });
      });
    } else if (state.tool === "star" && hit.kind === "cell") {
      mutate(() => {
        const had = state.puzzle.stars.some((s) => posEq(s.pos, pos));
        removeCellSymbols(pos);
        if (!had) state.puzzle.stars.push({ pos, color: state.selectedColor });
      });
    } else if (state.tool === "triangle" && hit.kind === "cell") {
      mutate(() => {
        const had = state.puzzle.triangles.some((t) => posEq(t.pos, pos));
        removeCellSymbols(pos);
        if (!had) state.puzzle.triangles.push({ pos, count: Number($("triangleCount").value), color: "orange" });
      });
    } else if (state.tool === "polyomino" && hit.kind === "cell") {
      mutate(() => {
        const had = state.puzzle.polyominoes.some((p) => posEq(p.pos, pos));
        removeCellSymbols(pos);
        if (!had) {
          state.puzzle.polyominoes.push({
            pos,
            color: state.selectedColor === "black" ? "yellow" : state.selectedColor,
            shape: getPolyShapeList(),
            rotatable: $("polyRotatable").checked,
            negative: $("polyNegative").checked,
          });
        }
      });
    } else if (state.tool === "negation" && hit.kind === "cell") {
      mutate(() => {
        const had = state.puzzle.negations.some((n) => posEq(n.pos, pos));
        removeCellSymbols(pos);
        if (!had) state.puzzle.negations.push({ pos, color: "white" });
      });
    }
    if (changed) render();
  }

  function tryStepDirection(dx, dy) {
    const last = state.currentPath[state.currentPath.length - 1];
    const nxRaw = last[0] + dx;
    const ny = last[1] + dy;
    if (!inBounds(nxRaw, ny)) return null;
    const nextV = [wrapX(nxRaw), ny];
    const e1 = [wrapX(last[0] + dx / 2), last[1] + dy / 2];

    if (
      state.currentPath.length >= 3 &&
      posEq(state.currentPath[state.currentPath.length - 3], nextV) &&
      posEq(state.currentPath[state.currentPath.length - 2], e1)
    ) {
      state.currentPath.pop();
      state.currentPath.pop();
      syncPreviewFromCurrentPath();
      return "back";
    }

    const occupied = new Set([...state.lineA.map(posKey), ...state.lineB.map(posKey)]);
    const broken = new Set(state.puzzle.broken_edges.map(posKey));
    if (broken.has(posKey(e1)) || occupied.has(posKey(e1)) || occupied.has(posKey(nextV))) {
      return null;
    }

    if (state.puzzle.symmetry !== "none") {
      const p2 = symCoord(last);
      const [sdx, sdy] = symDir([dx, dy]);
      const n2RawX = p2[0] + sdx;
      const n2Y = p2[1] + sdy;
      if (!inBounds(n2RawX, n2Y)) return null;
      const n2 = [wrapX(n2RawX), n2Y];
      const e2 = [wrapX(p2[0] + sdx / 2), p2[1] + sdy / 2];
      if (broken.has(posKey(e2)) || occupied.has(posKey(e2)) || occupied.has(posKey(n2))) {
        return null;
      }
      if (posEq(nextV, n2) || posEq(e1, e2)) return null;
    }

    state.currentPath.push(e1, nextV);
    syncPreviewFromCurrentPath();
    return "step";
  }

  function tryAdvanceOrBacktrack(hit) {
    if (!hit || hit.kind !== "vertex" || state.currentPath.length === 0) return false;
    const target = [hit.x, hit.y];
    const last = state.currentPath[state.currentPath.length - 1];

    let dx = 0;
    let dy = 0;
    let steps = 0;

    if (target[0] === last[0] && target[1] !== last[1]) {
      dy = target[1] > last[1] ? 2 : -2;
      steps = Math.abs(target[1] - last[1]) / 2;
    } else if (target[1] === last[1] && (target[0] !== last[0] || hit.rawX !== last[0])) {
      const dxRaw = hit.rawX - last[0];
      if (dxRaw === 0) return false;
      dx = dxRaw > 0 ? 2 : -2;
      steps = Math.abs(dxRaw) / 2;
    } else {
      return false;
    }

    let moved = 0;
    let lastAction = null;
    for (let i = 0; i < steps; i++) {
      const action = tryStepDirection(dx, dy);
      if (!action) break;
      lastAction = action;
      moved += 1;
    }

    if (moved === 0) return false;
    if (lastAction === "back") sfxBack();
    else sfxStep();
    render();
    return true;
  }

  function isPathAtValidExit() {
    if (state.currentPath.length === 0) return false;
    const tip = state.currentPath[state.currentPath.length - 1];
    if (!state.puzzle.exits.some((e) => posEq(e, tip))) return false;
    if (state.puzzle.symmetry !== "none") {
      const twin = symCoord(tip);
      if (!state.puzzle.exits.some((e) => posEq(e, twin))) return false;
    }
    return true;
  }

  function handlePointerDown(e) {
    if (e.button === 2) return;
    const hit = hitTest(e.clientX, e.clientY);
    if (!hit) return;

    if (state.tool !== "draw") {
      handleEditClick(hit);
      return;
    }
    if (hit.kind !== "vertex") return;

    stopTrace();
    state.failingPositions.clear();
    state.errorBlinkUntil = 0;
    const target = [hit.x, hit.y];
    const onStart = state.puzzle.starts.some((s) => posEq(s, target));
    const onTip = state.currentPath.length > 0 && posEq(state.currentPath[state.currentPath.length - 1], target);

    if (state.currentPath.length === 0) {
      if (!onStart) {
        showToast("请从发光起点开始画线", "err");
        return;
      }
      if (state.puzzle.symmetry !== "none" && posEq(symCoord(target), target)) {
        showToast("该起点位于对称中心上，双线会立即碰撞", "err");
        return;
      }
      state.currentPath = [target];
      state.isDraggingPath = true;
      state.dragPointerId = e.pointerId;
      canvas.setPointerCapture(e.pointerId);
      sfxStart();
      syncPreviewFromCurrentPath();
      render();
      return;
    }

    if (onTip) {
      state.isDraggingPath = true;
      state.dragPointerId = e.pointerId;
      canvas.setPointerCapture(e.pointerId);
      render();
      return;
    }

    if (tryAdvanceOrBacktrack(hit)) {
      state.isDraggingPath = true;
      state.dragPointerId = e.pointerId;
      canvas.setPointerCapture(e.pointerId);
      return;
    }

    if (onStart) {
      state.currentPath = [target];
      state.isDraggingPath = true;
      state.dragPointerId = e.pointerId;
      canvas.setPointerCapture(e.pointerId);
      sfxStart();
      syncPreviewFromCurrentPath();
      render();
    }
  }

  function handlePointerMove(e) {
    const hit = hitTest(e.clientX, e.clientY);
    state.hoverPos = hit;
    $("coordReadout").textContent = hit ? `(${hit.x},${hit.y}) ${hit.kind}` : "坐标: -";
    if (state.isDraggingPath && state.tool === "draw" && hit) {
      tryAdvanceOrBacktrack(hit);
    } else {
      render();
    }
  }

  function handlePointerUp() {
    if (!state.isDraggingPath) return;
    state.isDraggingPath = false;
    if (state.dragPointerId !== null) {
      try { canvas.releasePointerCapture(state.dragPointerId); } catch {}
      state.dragPointerId = null;
    }
    render();
    if (isPathAtValidExit()) validateCurrentPath();
  }

  function syncPreviewFromCurrentPath() {
    state.lineA = [...state.currentPath];
    state.lineB = state.puzzle.symmetry === "none" ? [] : state.currentPath.map(symCoord);
    updateRefPathLabel();
  }

  function updateRefPathLabel() {
    const steps = state.currentPath.length > 0 ? Math.floor((state.currentPath.length - 1) / 2) : 0;
    $("refPathLabel").textContent = `附带当前路径作为参考 (${steps} 步)`;
  }

  // Adaptive backend: uses local Python server when available, else seamlessly falls back
  // to in-browser Pyodide Web Worker (for GitHub Pages static deployment).
  let backendMode = null; // null | "http" | "pyodide"
  let backendProbePromise = null;
  let pyWorker = null;
  let pyReqId = 0;
  const pyPending = new Map();
  const LS_REF_KEY = "witness_solver_refs_v1";

  function loadLocalRefs() {
    try {
      const raw = localStorage.getItem(LS_REF_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (_) {
      return [];
    }
  }

  function saveLocalRefs(list) {
    try {
      localStorage.setItem(LS_REF_KEY, JSON.stringify(list));
    } catch (_) {
      showToast("浏览器本地存储空间已满，请删除部分带截图的旧案例", "err");
    }
  }

  function ensurePyWorker() {
    if (pyWorker) return pyWorker;
    pyWorker = new Worker("./pyodide-worker.js");
    pyWorker.onmessage = (e) => {
      const msg = e.data || {};
      if (msg.type === "status") {
        showToast(msg.message, "");
        return;
      }
      const p = pyPending.get(msg.id);
      if (!p) return;
      pyPending.delete(msg.id);
      if (msg.ok) p.resolve(msg.data);
      else p.reject(new Error(msg.error || "Pyodide 执行失败"));
    };
    pyWorker.onerror = (err) => {
      for (const p of pyPending.values()) p.reject(new Error(err.message || "Pyodide Worker 加载失败"));
      pyPending.clear();
    };
    return pyWorker;
  }

  function callPyWorker(action, payload = {}) {
    const w = ensurePyWorker();
    const id = ++pyReqId;
    return new Promise((resolve, reject) => {
      pyPending.set(id, { resolve, reject });
      w.postMessage({ id, action, payload });
    });
  }

  async function detectBackend() {
    if (backendMode) return backendMode;
    if (backendProbePromise) return backendProbePromise;
    backendProbePromise = (async () => {
      try {
        const r = await fetch("/api/presets", { method: "GET" });
        const ct = (r.headers.get("content-type") || "").toLowerCase();
        if (r.ok && ct.includes("application/json")) {
          backendMode = "http";
          return "http";
        }
      } catch (_) {
        // No local Python server -> use browser Pyodide mode
      }
      backendMode = "pyodide";
      return "pyodide";
    })();
    return backendProbePromise;
  }

  async function apiViaPyodide(url, opts = {}) {
    const method = (opts.method || "GET").toUpperCase();
    const body = opts.body ? JSON.parse(opts.body) : {};

    if (url === "/api/presets") return callPyWorker("presets");
    if (url === "/api/solve") return callPyWorker("solve", body);
    if (url === "/api/validate") return callPyWorker("validate", body);
    if (url === "/api/generate") return callPyWorker("generate", body);
    if (url === "/api/vision/warp") return callPyWorker("vision_warp", body);
    if (url === "/api/vision/recognize") return callPyWorker("vision_recognize", body);

    if (url === "/api/references" && method === "GET") {
      return { cases: loadLocalRefs() };
    }
    if (url === "/api/references" && method === "POST") {
      const list = loadLocalRefs();
      const cid = body.id || `case-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
      const rec = {
        id: cid,
        name: (body.name || "").trim() || cid,
        area: (body.area || "").trim(),
        notes: (body.notes || "").trim(),
        expected_valid: Boolean(body.expected_valid !== undefined ? body.expected_valid : true),
        puzzle: body.puzzle,
        reference_path: body.reference_path || null,
        corners: body.corners || null,
        image_url: body.screenshot_data_url || null,
        created_at: new Date().toISOString(),
      };
      const idx = list.findIndex((c) => c.id === cid);
      if (idx >= 0) list[idx] = rec;
      else list.unshift(rec);
      saveLocalRefs(list);
      return { case: rec };
    }
    if (url === "/api/references/verify" && method === "POST") {
      return callPyWorker("verify_cases", loadLocalRefs());
    }
    if (url.startsWith("/api/references/") && method === "DELETE") {
      const cid = decodeURIComponent(url.slice("/api/references/".length));
      const next = loadLocalRefs().filter((c) => c.id !== cid);
      saveLocalRefs(next);
      return { deleted: cid };
    }
    throw new Error(`静态模式不支持接口: ${method} ${url}`);
  }

  async function api(url, opts = {}) {
    const mode = await detectBackend();
    if (mode === "pyodide") {
      return apiViaPyodide(url, opts);
    }
    const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function runSolve({ findAll = false, recordTrace = false } = {}) {
    clearSolveArtifacts();
    try {
      const data = await api("/api/solve", {
        method: "POST",
        body: JSON.stringify({
          puzzle: state.puzzle,
          find_all: findAll,
          max_solutions: findAll ? 30 : null,
          record_trace: recordTrace,
          max_trace: 500,
          solver: $("solverSelect").value,
        }),
      });
      const st = data.stats;
      $("statTime").textContent = `${st.elapsed_ms.toFixed(1)}ms`;
      $("statNodes").textContent = String(st.nodes_visited);
      $("statPruned").textContent = String(st.pruned_count);
      $("statSolutions").textContent = String(st.solution_count);
      const r = st.prune_reasons || {};
      $("statReasons").textContent = `出口 ${r.exit_unreachable || 0} / 六边 ${r.hexagon || 0} / 三角 ${r.triangle || 0} / 区域 ${r.region || 0}`;

      state.solutions = data.solutions;
      state.solutionLines = data.solution_lines;
      state.trace = data.trace || [];

      if (data.solutions.length > 0) {
        showSolution(0);
        $("solutionBar").classList.remove("hidden");
        state.victoryStart = performance.now();
        state.victoryUntil = state.victoryStart + 1100;
        sfxSuccess();
        ensureAnimLoop();
        showToast(`找到 ${data.solutions.length} 个解 (${st.elapsed_ms.toFixed(2)} ms)`, "ok");
      } else {
        clearPath();
        sfxError();
        showToast("当前谜题无解", "err");
      }

      if (recordTrace && state.trace.length > 0) {
        $("traceBar").classList.remove("hidden");
        $("traceScrubber").max = String(state.trace.length - 1);
        showTraceFrame(0);
      }
    } catch (err) {
      showToast(`求解失败: ${err.message}`, "err");
    }
  }

  function showSolution(idx) {
    if (state.solutions.length === 0) return;
    state.solutionIndex = (idx + state.solutions.length) % state.solutions.length;
    state.currentPath = state.solutions[state.solutionIndex];
    const lines = state.solutionLines[state.solutionIndex] || { line_a: [], line_b: [] };
    state.lineA = lines.line_a;
    state.lineB = lines.line_b;
    state.failingPositions.clear();
    $("solCounter").textContent = `解 ${state.solutionIndex + 1} / ${state.solutions.length}`;
    updateRefPathLabel();
    render();
  }

  async function validateCurrentPath() {
    if (state.currentPath.length === 0) {
      showToast("请先绘制或求解一条路径", "err");
      return;
    }
    try {
      const data = await api("/api/validate", {
        method: "POST",
        body: JSON.stringify({ puzzle: state.puzzle, path: state.currentPath }),
      });
      state.lineA = data.line_a;
      state.lineB = data.line_b;
      state.failingPositions = new Set((data.failing_positions || []).map(posKey));

      if (data.valid) {
        state.victoryStart = performance.now();
        state.victoryUntil = state.victoryStart + 1300;
        sfxSuccess();
        ensureAnimLoop();
        if (state.secretPath) $("playStatus").textContent = "🎉 恭喜通关！谜题已解开";
        showToast(`通关！切分 ${data.region_count} 个区域`, "ok");
      } else {
        state.errorBlinkStart = performance.now();
        state.errorBlinkUntil = state.errorBlinkStart + 2200;
        sfxError();
        ensureAnimLoop();
        const cnt = (data.failing_positions || []).length;
        showToast(data.trace_ok ? `规则未通过：${cnt} 个符号违规（红灯闪烁）` : "路径未到终点或发生碰撞", "err");
      }
    } catch (err) {
      showToast(`校验失败: ${err.message}`, "err");
    }
  }

  // Trace replay
  function showTraceFrame(idx) {
    if (state.trace.length === 0) return;
    state.traceIndex = Math.max(0, Math.min(idx, state.trace.length - 1));
    const frame = state.trace[state.traceIndex];
    state.lineA = frame.line_a;
    state.lineB = frame.line_b;
    $("traceScrubber").value = String(state.traceIndex);
    $("traceCounter").textContent = `${state.traceIndex + 1}/${state.trace.length}`;
    const badge = $("traceEventBadge");
    if (frame.event === "solution") {
      badge.className = "badge badge-ok";
      badge.textContent = "SOLVED";
    } else if (frame.event === "prune") {
      badge.className = "badge badge-fail";
      badge.textContent = `PRUNE:${frame.reason}`;
    } else {
      badge.className = "badge badge-neutral";
      badge.textContent = "VISIT";
    }
    render();
  }

  function stopTrace() {
    if (state.traceTimer) { clearInterval(state.traceTimer); state.traceTimer = null; }
    $("btnTracePlay").textContent = "▶ 播放";
  }

  function toggleTracePlay() {
    if (state.traceTimer) { stopTrace(); return; }
    if (state.trace.length === 0) return;
    if (state.traceIndex >= state.trace.length - 1) state.traceIndex = 0;
    $("btnTracePlay").textContent = "⏸ 暂停";
    state.traceTimer = setInterval(() => {
      if (state.traceIndex >= state.trace.length - 1) { stopTrace(); return; }
      showTraceFrame(state.traceIndex + 1);
    }, Number($("traceSpeed").value));
  }

  // Quad 4-corner canvas & multi-screenshot strip
  function renderQuadCanvas() {
    if (!state.quadImg || !state.quadImg.complete) return;
    const w = quadCanvas.clientWidth || 300;
    const ratio = state.quadImg.height / Math.max(1, state.quadImg.width);
    const h = Math.round(Math.min(220, w * ratio));
    quadCanvas.width = w;
    quadCanvas.height = h;
    qctx.drawImage(state.quadImg, 0, 0, w, h);

    qctx.strokeStyle = "#f0a500";
    qctx.lineWidth = 2;
    qctx.beginPath();
    state.quadCorners.forEach(([nx, ny], i) => {
      if (i === 0) qctx.moveTo(nx * w, ny * h);
      else qctx.lineTo(nx * w, ny * h);
    });
    qctx.closePath();
    qctx.stroke();

    state.quadCorners.forEach(([nx, ny]) => {
      qctx.fillStyle = "#f0a500";
      qctx.beginPath();
      qctx.arc(nx * w, ny * h, 6, 0, Math.PI * 2);
      qctx.fill();
      qctx.strokeStyle = "#000";
      qctx.lineWidth = 1.5;
      qctx.stroke();
    });
  }

  function setOverlayImage(src, isWarped = false) {
    state.overlayIsWarped = isWarped;
    if (!src) {
      state.overlayImg = null;
      render();
      return;
    }
    const img = new Image();
    img.onload = () => {
      state.overlayImg = img;
      render();
    };
    img.src = src;
  }

  function resetOverlayTransform() {
    state.overlayScale = 1.0;
    state.overlayOffsetX = 0;
    state.overlayOffsetY = 0;
    $("rangeOverlayScale").value = "100";
    $("overlayScaleVal").textContent = "100%";
    $("rangeOverlayX").value = "0";
    $("rangeOverlayY").value = "0";
    render();
  }

  function selectScreenshot(idx) {
    if (idx < 0 || idx >= state.screenshots.length) {
      state.activeShotIdx = -1;
      state.quadImg = null;
      setOverlayImage(null, false);
      $("screenshotPreviewWrap").classList.add("hidden");
      $("recResultBox").classList.add("hidden");
      return;
    }
    state.activeShotIdx = idx;
    const shot = state.screenshots[idx];
    $("screenshotPreviewWrap").classList.remove("hidden");

    const img = new Image();
    img.onload = () => {
      state.quadImg = img;
      state.quadCorners = [[0.04, 0.04], [0.96, 0.04], [0.96, 0.96], [0.04, 0.96]];
      renderQuadCanvas();
      setOverlayImage(shot.src, false);
    };
    img.src = shot.src;

    const strip = $("multiThumbStrip");
    if (state.screenshots.length > 1) {
      strip.classList.remove("hidden");
      strip.innerHTML = "";
      state.screenshots.forEach((s, i) => {
        const th = document.createElement("img");
        th.src = s.src;
        if (i === idx) th.classList.add("active");
        th.onclick = () => selectScreenshot(i);
        strip.appendChild(th);
      });
    } else {
      strip.classList.add("hidden");
    }
  }

  function activeShotDataUrl() {
    if (state.activeShotIdx < 0) return null;
    const shot = state.screenshots[state.activeShotIdx];
    return shot && shot.isDataUrl ? shot.src : null;
  }

  async function runWarpOverlay() {
    const dataUrl = activeShotDataUrl();
    if (!dataUrl) {
      showToast("请先上传或粘贴一张本地截图", "err");
      return;
    }
    try {
      const res = await api("/api/vision/warp", {
        method: "POST",
        body: JSON.stringify({ image_data_url: dataUrl, corners: state.quadCorners }),
      });
      state.quadCorners = res.corners;
      renderQuadCanvas();
      setOverlayImage(res.warped_data_url, true);
      state.showOverlay = true;
      $("checkOverlay").checked = true;
      resetOverlayTransform();
      showToast("已透视矫正并精准叠放到底图！", "ok");
    } catch (err) {
      showToast(`透视矫正失败: ${err.message}`, "err");
    }
  }

  async function runRecognize() {
    const dataUrl = activeShotDataUrl();
    if (!dataUrl) {
      showToast("请先上传或粘贴一张本地截图", "err");
      return;
    }
    const btn = $("btnRecognize");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "识别中…";
    try {
      const res = await api("/api/vision/recognize", {
        method: "POST",
        body: JSON.stringify({
          image_data_url: dataUrl,
          corners: state.quadCorners,
          width: $("recHintW").value || null,
          height: $("recHintH").value || null,
          pillar: $("checkPillar").checked,
          symmetry: $("selectSymmetry").value,
          keep_path: $("recKeepPath") ? $("recKeepPath").checked : false,
        }),
      });
      pushUndo();
      clearSolveArtifacts();
      clearPlayMode();
      state.puzzle = normalizePuzzle(res.puzzle);
      state.quadCorners = res.corners;
      state.lowConfPositions = new Set((res.low_confidence || []).map((x) => posKey(x.pos)));
      syncControlsFromPuzzle();
      if (res.detected_path && res.detected_path.length >= 3) {
        state.currentPath = res.detected_path.map((p) => [p[0], p[1]]);
        syncPreviewFromCurrentPath();
      } else {
        clearPath();
      }
      renderQuadCanvas();
      if (res.warped_data_url) {
        setOverlayImage(res.warped_data_url, true);
        state.showOverlay = true;
        $("checkOverlay").checked = true;
        resetOverlayTransform();
      }
      render();
      const box = $("recResultBox");
      box.classList.remove("hidden");
      const eng = res.engine === "cnn_v2" ? "CNN 混合引擎" : "基础引擎";
      const lines = [`[${eng}] 已识别 ${res.width}×${res.height} 网格并自动对齐底图（橙色虚线框为低置信度待确认格）`];
      for (const w of res.warnings || []) lines.push(`• ${w}`);
      box.textContent = lines.join("\n");
      showToast("识别完成，核对微调后按 Space 求解", "ok");
    } catch (err) {
      showToast(`识别失败: ${err.message}`, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  }

  function addScreenshotFile(file) {
    if (!file || !file.type.startsWith("image/")) {
      showToast("请选择 PNG / JPEG / WebP 图片", "err");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.screenshots.push({ src: String(reader.result), isDataUrl: true });
      selectScreenshot(state.screenshots.length - 1);
      showToast("截图已载入（可开启底图叠加对照录题）", "ok");
    };
    reader.readAsDataURL(file);
  }

  // Generator
  async function runGenerate() {
    const elems = Array.from(document.querySelectorAll(".gen-elem:checked")).map((c) => c.value);
    if (elems.length === 0) {
      showToast("请至少勾选一种元素", "err");
      return;
    }
    const btn = $("btnGenerate");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "正在生成…";
    try {
      const res = await api("/api/generate", {
        method: "POST",
        body: JSON.stringify({
          width: Number($("genW").value) || 3,
          height: Number($("genH").value) || 3,
          pillar: $("genPillar").checked,
          symmetry: $("genSym").value,
          difficulty: $("genDiff").value,
          enabled_elements: elems,
        }),
      });
      pushUndo();
      clearSolveArtifacts();
      state.puzzle = normalizePuzzle(res.puzzle);
      state.secretPath = res.secret_path;
      state.secretLines = res.secret_lines;
      state.hintLength = 1;
      syncControlsFromPuzzle();
      clearPath();
      $("playBar").classList.remove("hidden");
      $("playStatus").textContent = `🎮 游玩模式 · 解数: ${res.solution_count}`;
      const box = $("genResultBox");
      box.classList.remove("hidden");
      box.textContent = `生成成功！${res.puzzle.width}×${res.puzzle.height}，解数=${res.solution_count}，耗时 ${res.elapsed_ms} ms`;
      showToast(`已生成 ${res.puzzle.width}×${res.puzzle.height} 谜题（答案已隐藏）`, "ok");
    } catch (err) {
      showToast(`生成失败: ${err.message}`, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  }

  // References
  async function loadReferences() {
    try {
      const data = await api("/api/references");
      state.references = data.cases || [];
      renderReferenceList();
    } catch (err) {
      showToast(`读取参考库失败: ${err.message}`, "err");
    }
  }

  function renderReferenceList() {
    $("refCount").textContent = String(state.references.length);
    const list = $("refList");
    if (state.references.length === 0) {
      list.innerHTML = `<p class="empty-hint">暂无参考案例。</p>`;
      return;
    }
    list.innerHTML = "";
    for (const c of state.references) {
      const item = document.createElement("div");
      item.className = "ref-item";
      const thumb = c.image_url
        ? Object.assign(document.createElement("img"), {
            className: "ref-thumb", src: c.image_url, alt: c.name,
            onclick: () => openLightbox(c.image_url),
          })
        : Object.assign(document.createElement("div"), { className: "ref-thumb ref-thumb-empty", textContent: "无图" });

      const body = document.createElement("div");
      body.className = "ref-body";
      const title = document.createElement("div");
      title.className = "ref-title";
      title.textContent = c.name;
      const meta = document.createElement("div");
      meta.className = "ref-meta";
      const exp = document.createElement("span");
      exp.className = c.expected_valid ? "badge badge-ok" : "badge badge-warn";
      exp.textContent = c.expected_valid ? "正例" : "反例";
      meta.appendChild(exp);
      if (c.area) {
        const a = document.createElement("span");
        a.textContent = c.area;
        meta.appendChild(a);
      }
      const v = state.verifyMap[c.id];
      if (v) {
        const vb = document.createElement("span");
        vb.className = v.passed ? "badge badge-ok" : "badge badge-fail";
        vb.textContent = v.passed ? "PASS" : "FAIL";
        meta.appendChild(vb);
      }
      body.append(title, meta);
      if (v) {
        const msg = document.createElement("div");
        msg.className = "ref-msg";
        msg.textContent = v.message;
        body.appendChild(msg);
      }
      const actions = document.createElement("div");
      actions.className = "ref-actions";
      const bLoad = Object.assign(document.createElement("button"), { className: "btn btn-sm", textContent: "载入" });
      bLoad.onclick = () => loadCaseIntoEditor(c);
      const bDel = Object.assign(document.createElement("button"), { className: "btn btn-sm btn-danger", textContent: "删除" });
      bDel.onclick = () => deleteCase(c.id);
      actions.append(bLoad, bDel);
      body.appendChild(actions);
      item.append(thumb, body);
      list.appendChild(item);
    }
  }

  function loadCaseIntoEditor(c) {
    pushUndo();
    clearSolveArtifacts();
    clearPlayMode();
    state.puzzle = normalizePuzzle(JSON.parse(JSON.stringify(c.puzzle)));
    syncControlsFromPuzzle();
    $("refName").value = c.name || "";
    $("refArea").value = c.area || "";
    $("refNotes").value = c.notes || "";
    $("refExpected").value = c.expected_valid ? "true" : "false";
    if (c.image_url) {
      state.screenshots = [{ src: c.image_url, isDataUrl: false }];
      selectScreenshot(0);
    } else {
      state.screenshots = [];
      selectScreenshot(-1);
    }
    if (c.reference_path && c.reference_path.length > 0) {
      state.currentPath = c.reference_path.map((p) => [p[0], p[1]]);
      syncPreviewFromCurrentPath();
    } else {
      clearPath();
    }
    render();
    showToast(`已载入：${c.name}`, "ok");
  }

  async function saveCurrentReference() {
    const includePath = $("refIncludePath").checked && state.currentPath.length > 0;
    const activeShot = state.activeShotIdx >= 0 ? state.screenshots[state.activeShotIdx] : null;
    try {
      const data = await api("/api/references", {
        method: "POST",
        body: JSON.stringify({
          name: $("refName").value.trim() || "未命名参考案例",
          area: $("refArea").value.trim(),
          notes: $("refNotes").value.trim(),
          expected_valid: $("refExpected").value === "true",
          puzzle: state.puzzle,
          reference_path: includePath ? state.currentPath : null,
          screenshot_data_url: activeShot && activeShot.isDataUrl ? activeShot.src : null,
          corners: activeShot ? state.quadCorners : null,
        }),
      });
      showToast(`已保存：${data.case.name}`, "ok");
      await loadReferences();
    } catch (err) {
      showToast(`保存失败: ${err.message}`, "err");
    }
  }

  async function deleteCase(id) {
    try {
      await api(`/api/references/${encodeURIComponent(id)}`, { method: "DELETE" });
      delete state.verifyMap[id];
      await loadReferences();
    } catch (err) {
      showToast(`删除失败: ${err.message}`, "err");
    }
  }

  async function verifyAllReferences() {
    try {
      const data = await api("/api/references/verify", { method: "POST" });
      state.verifyMap = {};
      for (const r of data.results) state.verifyMap[r.id] = r;
      const sum = $("verifySummary");
      sum.classList.remove("hidden", "has-fail");
      if (data.failed > 0) sum.classList.add("has-fail");
      sum.textContent = `回测完成：共 ${data.total} 题，通过 ${data.passed}，失败 ${data.failed}`;
      renderReferenceList();
    } catch (err) {
      showToast(`回测失败: ${err.message}`, "err");
    }
  }

  function syncControlsFromPuzzle() {
    $("inputWidth").value = String(state.puzzle.width);
    $("inputHeight").value = String(state.puzzle.height);
    $("checkPillar").checked = Boolean(state.puzzle.pillar);
    $("selectSymmetry").value = state.puzzle.symmetry || "none";
  }

  function selectTool(toolName) {
    state.tool = toolName;
    document.querySelectorAll(".tool-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tool === toolName);
    });
    $("toolHint").textContent = TOOL_HINTS[toolName] || "";
    $("optHex").classList.toggle("hidden", toolName !== "hexagon");
    $("optColor").classList.toggle("hidden", !["square", "star", "polyomino"].includes(toolName));
    $("optTriangle").classList.toggle("hidden", toolName !== "triangle");
    $("optPoly").classList.toggle("hidden", toolName !== "polyomino");
  }

  function openLightbox(src) {
    $("lightboxImg").src = src;
    $("imgModal").classList.remove("hidden");
  }

  function initUI() {
    $("themeSelect").onchange = (e) => {
      state.theme = e.target.value;
      document.body.dataset.theme = state.theme;
      render();
    };
    $("btnSoundToggle").onclick = () => {
      state.soundEnabled = !state.soundEnabled;
      $("btnSoundToggle").textContent = state.soundEnabled ? "🔊 音效" : "🔇 静音";
    };

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const tab = btn.dataset.tab;
        document.querySelectorAll(".tab-pane").forEach((p) => p.classList.add("hidden"));
        $(`tab-${tab}`).classList.remove("hidden");
      };
    });

    const swWrap = $("colorSwatches");
    for (const c of SWATCH_COLORS) {
      const el = document.createElement("button");
      el.type = "button";
      el.className = "swatch" + (c === state.selectedColor ? " active" : "");
      el.style.background = COLOR_MAP[c];
      el.onclick = () => {
        state.selectedColor = c;
        $("customColor").value = c;
        swWrap.querySelectorAll(".swatch").forEach((b) => b.classList.remove("active"));
        el.classList.add("active");
      };
      swWrap.appendChild(el);
    }
    $("customColor").addEventListener("input", (e) => {
      state.selectedColor = e.target.value.trim() || "black";
    });

    const polyGrid = $("polyEditorGrid");
    for (let y = 0; y < 4; y++) {
      for (let x = 0; x < 4; x++) {
        const key = `${x},${y}`;
        const cell = document.createElement("button");
        cell.type = "button";
        cell.className = "poly-cell" + (state.polyShape.has(key) ? " active" : "");
        cell.onclick = () => {
          if (state.polyShape.has(key) && state.polyShape.size > 1) {
            state.polyShape.delete(key);
            cell.classList.remove("active");
          } else {
            state.polyShape.add(key);
            cell.classList.add("active");
          }
        };
        polyGrid.appendChild(cell);
      }
    }
    $("btnPolyClear").onclick = () => {
      state.polyShape = new Set(["0,0"]);
      polyGrid.querySelectorAll(".poly-cell").forEach((c, idx) => c.classList.toggle("active", idx === 0));
    };

    document.querySelectorAll(".tool-btn").forEach((btn) => {
      btn.onclick = () => selectTool(btn.dataset.tool);
    });

    const resizeBoard = () => {
      pushUndo();
      const w = Math.max(1, Math.min(7, Number($("inputWidth").value) || 3));
      const h = Math.max(1, Math.min(7, Number($("inputHeight").value) || 3));
      const keepPillar = $("checkPillar").checked;
      const keepSym = $("selectSymmetry").value;
      clearSolveArtifacts();
      clearPlayMode();
      state.puzzle = createEmptyPuzzle(w, h);
      state.puzzle.pillar = keepPillar;
      state.puzzle.symmetry = keepSym;
      clearPath();
      render();
    };
    $("inputWidth").addEventListener("change", resizeBoard);
    $("inputHeight").addEventListener("change", resizeBoard);
    $("checkPillar").addEventListener("change", (e) => { pushUndo(); state.puzzle.pillar = e.target.checked; render(); });
    $("selectSymmetry").addEventListener("change", (e) => { pushUndo(); state.puzzle.symmetry = e.target.value; render(); });
    $("btnClearBoard").onclick = resizeBoard;
    $("btnUndo").onclick = performUndo;

    // Keyboard shortcuts for rapid transcription & solving
    window.addEventListener("keydown", (e) => {
      const tag = (document.activeElement && document.activeElement.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        performUndo();
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (KEY_TO_TOOL[e.key]) {
        e.preventDefault();
        selectTool(KEY_TO_TOOL[e.key]);
      } else if (e.code === "Space") {
        e.preventDefault();
        runSolve({ findAll: false, recordTrace: false });
      } else if (e.key === "Escape") {
        clearSolveArtifacts();
        clearPath();
      }
    });

    // Main canvas events
    canvas.addEventListener("pointerdown", handlePointerDown);
    canvas.addEventListener("pointermove", handlePointerMove);
    canvas.addEventListener("pointerup", handlePointerUp);
    canvas.addEventListener("pointercancel", handlePointerUp);
    canvas.addEventListener("pointerleave", () => {
      if (!state.isDraggingPath) { state.hoverPos = null; render(); }
    });
    canvas.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      if (state.tool === "draw") clearPath();
      else eraseAtHit(hitTest(e.clientX, e.clientY));
    });

    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => render()).observe($("canvasStage"));
    }
    window.addEventListener("resize", render);

    // Solver & Play controls
    $("btnSolveFirst").onclick = () => runSolve({ findAll: false, recordTrace: false });
    $("btnSolveAll").onclick = () => runSolve({ findAll: true, recordTrace: false });
    $("btnSolveTrace").onclick = () => runSolve({ findAll: false, recordTrace: true });
    $("btnValidatePath").onclick = validateCurrentPath;
    $("btnClearPath").onclick = () => { clearSolveArtifacts(); clearPath(); };
    $("btnPrevSol").onclick = () => showSolution(state.solutionIndex - 1);
    $("btnNextSol").onclick = () => showSolution(state.solutionIndex + 1);
    $("btnUseSolAsPath").onclick = () => {
      if (state.solutions[state.solutionIndex]) {
        state.currentPath = state.solutions[state.solutionIndex];
        updateRefPathLabel();
        showToast("已设为当前参考路径", "ok");
      }
    };
    $("btnHintStep").onclick = () => {
      if (!state.secretPath) return;
      state.hintLength = Math.min(state.secretPath.length, state.hintLength + 4);
      state.currentPath = state.secretPath.slice(0, state.hintLength);
      syncPreviewFromCurrentPath();
      render();
      showToast(`已提示至第 ${Math.floor((state.hintLength - 1) / 2)} 步`, "ok");
    };
    $("btnRevealAnswer").onclick = () => {
      if (!state.secretPath) return;
      state.currentPath = state.secretPath;
      state.lineA = state.secretLines ? state.secretLines.line_a : state.secretPath;
      state.lineB = state.secretLines ? state.secretLines.line_b : [];
      state.victoryStart = performance.now();
      state.victoryUntil = state.victoryStart + 1200;
      sfxSuccess();
      ensureAnimLoop();
      updateRefPathLabel();
    };

    // Trace controls
    $("btnTracePlay").onclick = toggleTracePlay;
    $("btnTracePrev").onclick = () => { stopTrace(); showTraceFrame(state.traceIndex - 1); };
    $("btnTraceNext").onclick = () => { stopTrace(); showTraceFrame(state.traceIndex + 1); };
    $("traceScrubber").addEventListener("input", (e) => { stopTrace(); showTraceFrame(Number(e.target.value)); });

    // Overlay controls (opacity + scale + X/Y pan + reset)
    $("checkOverlay").addEventListener("change", (e) => { state.showOverlay = e.target.checked; render(); });
    $("rangeOverlay").addEventListener("input", (e) => {
      state.overlayOpacity = Number(e.target.value) / 100;
      $("overlayVal").textContent = `${e.target.value}%`;
      render();
    });
    $("rangeOverlayScale").addEventListener("input", (e) => {
      state.overlayScale = Number(e.target.value) / 100;
      $("overlayScaleVal").textContent = `${e.target.value}%`;
      render();
    });
    $("rangeOverlayX").addEventListener("input", (e) => {
      state.overlayOffsetX = Number(e.target.value);
      render();
    });
    $("rangeOverlayY").addEventListener("input", (e) => {
      state.overlayOffsetY = Number(e.target.value);
      render();
    });
    $("btnResetOverlay").onclick = resetOverlayTransform;

    // Quad canvas corner dragging
    quadCanvas.addEventListener("mousedown", (e) => {
      const rect = quadCanvas.getBoundingClientRect();
      const nx = (e.clientX - rect.left) / rect.width;
      const ny = (e.clientY - rect.top) / rect.height;
      let best = -1;
      let bestD = 0.12;
      state.quadCorners.forEach(([cx, cy], i) => {
        const d = Math.hypot(cx - nx, cy - ny);
        if (d < bestD) { bestD = d; best = i; }
      });
      state.draggingCorner = best;
    });
    window.addEventListener("mousemove", (e) => {
      if (state.draggingCorner < 0) return;
      const rect = quadCanvas.getBoundingClientRect();
      const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
      state.quadCorners[state.draggingCorner] = [Number(nx.toFixed(4)), Number(ny.toFixed(4))];
      renderQuadCanvas();
    });
    window.addEventListener("mouseup", () => { state.draggingCorner = -1; });

    $("btnResetQuad").onclick = () => {
      state.quadCorners = [[0.04, 0.04], [0.96, 0.04], [0.96, 0.96], [0.04, 0.96]];
      renderQuadCanvas();
    };
    $("btnZoomShot").onclick = () => {
      if (state.activeShotIdx >= 0 && state.screenshots[state.activeShotIdx]) {
        openLightbox(state.screenshots[state.activeShotIdx].src);
      }
    };
    $("btnWarpOverlay").onclick = runWarpOverlay;
    $("btnRecognize").onclick = runRecognize;

    // Multi-screenshot upload, drag-drop, Ctrl+V
    const dropZone = $("dropZone");
    const fileInput = $("fileInput");
    dropZone.onclick = () => fileInput.click();
    fileInput.onchange = (e) => {
      Array.from(e.target.files || []).forEach(addScreenshotFile);
      fileInput.value = "";
    };
    dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("dragover"); });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
    dropZone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragover");
      Array.from((e.dataTransfer && e.dataTransfer.files) || []).forEach(addScreenshotFile);
    });
    window.addEventListener("paste", (e) => {
      const items = e.clipboardData && e.clipboardData.items;
      if (!items) return;
      for (const item of items) {
        if (item.type.startsWith("image/")) { addScreenshotFile(item.getAsFile()); break; }
      }
    });
    $("btnClearScreenshot").onclick = () => {
      state.screenshots = [];
      selectScreenshot(-1);
    };

    // Generator & References
    $("btnGenerate").onclick = runGenerate;
    $("btnSaveRef").onclick = saveCurrentReference;
    $("btnVerifyAll").onclick = verifyAllReferences;

    // Presets & Modals
    $("presetSelect").onchange = (e) => {
      const preset = state.presets.find((p) => p.id === e.target.value);
      if (!preset) return;
      pushUndo();
      clearSolveArtifacts();
      clearPlayMode();
      state.puzzle = normalizePuzzle(JSON.parse(JSON.stringify(preset.puzzle)));
      syncControlsFromPuzzle();
      clearPath();
      $("refName").value = preset.name;
      render();
      showToast(`已载入预设：${preset.name}`, "ok");
    };
    $("btnJsonModal").onclick = () => {
      $("jsonTextarea").value = JSON.stringify(state.puzzle, null, 2);
      $("jsonModal").classList.remove("hidden");
    };
    $("btnCloseJson").onclick = () => $("jsonModal").classList.add("hidden");
    $("btnCopyJson").onclick = async () => {
      try { await navigator.clipboard.writeText($("jsonTextarea").value); showToast("已复制", "ok"); } catch {}
    };
    $("btnApplyJson").onclick = () => {
      try {
        const parsed = JSON.parse($("jsonTextarea").value);
        pushUndo();
        clearSolveArtifacts();
        clearPlayMode();
        state.puzzle = normalizePuzzle(parsed);
        syncControlsFromPuzzle();
        clearPath();
        $("jsonModal").classList.add("hidden");
        render();
        showToast("JSON 已应用", "ok");
      } catch (err) {
        showToast(`JSON 错误: ${err.message}`, "err");
      }
    };
    $("btnCloseImg").onclick = () => $("imgModal").classList.add("hidden");
    $("imgModal").addEventListener("click", (e) => { if (e.target === $("imgModal")) $("imgModal").classList.add("hidden"); });

    api("/api/presets").then((data) => {
      state.presets = data.presets || [];
      const sel = $("presetSelect");
      for (const p of state.presets) {
        const opt = document.createElement("option");
        opt.value = p.id;
        opt.textContent = p.name;
        sel.appendChild(opt);
      }
      if (state.presets.length > 0) {
        const initial = state.presets.find((p) => p.id === "mountain-mixed") || state.presets[0];
        state.puzzle = normalizePuzzle(JSON.parse(JSON.stringify(initial.puzzle)));
        syncControlsFromPuzzle();
        render();
      }
    }).catch(() => {});

    loadReferences();
    render();
  }

  initUI();
})();
