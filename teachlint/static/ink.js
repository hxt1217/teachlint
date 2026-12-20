/* teachlint 手写圈画标注层
 * 纯前端、零依赖、无构建步骤：<script src="/static/ink.js"></script> 后用 window.Ink。
 * 绝对定位的透明 canvas 覆盖在文档表格上，enabled 时接管指针事件，把"圈出要改的地方"的成本降到最低。
 */
(function () {
    "use strict";

    var HL_FACTOR = 4;      // 荧光笔线宽 = 画笔 × 4
    var HL_ALPHA = 0.32;    // 荧光笔透明度
    var ERASE_PAD = 6;      // 橡皮命中余量(px)
    var MIN_STEP = 0.8;     // 抽稀阈值：位移小于它就不记点，控制点数
    var MAX_DPR = 3;

    /* 运行时状态：模块级变量 + 闭包，不挂到 window 上 */
    var host = null;        // 挂载容器（position:relative 由调用方保证）
    var canvas = null, ctx = null, off = null, offCtx = null;  // off=离屏缓存（已提交笔画）
    var strokes = [], undoOps = [];  // undoOps 支持撤销"擦除"和"清空"，不只是最后一笔
    var tool = "pen", color = "#e5484d", width = 3, enabled = true;
    var findingKey = "", cbs = [];   // 当前绑定的问题 key / onChange 订阅者
    var current = null, raw = [], pts = [];  // 在画的笔画 / 滤波窗口 / 滤波后点
    var raf = 0, size = { w: 0, h: 0 }, dpr = 1, erasing = false;
    var ro = null, mo = null, onStart = null, onEnd = null;

    /* ---------------- 基础工具 ---------------- */

    function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }

    function median(arr) {
        var s = arr.slice().sort(function (a, b) { return a - b; });
        return s[Math.floor(s.length / 2)];
    }

    // 压感：只有 pen 设备的 pressure 可信，其它一律 0.5
    function pressureOf(e) {
        return (e.pointerType === "pen" && e.pressure > 0) ? clamp(e.pressure, 0, 1) : 0.5;
    }

    function distToSeg(px, py, x1, y1, x2, y2) {
        var dx = x2 - x1, dy = y2 - y1, len2 = dx * dx + dy * dy;
        var t = len2 ? ((px - x1) * dx + (py - y1) * dy) / len2 : 0;
        t = clamp(t, 0, 1);
        return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
    }

    /* ---------------- 坐标与尺寸 ---------------- */

    // 事件坐标 → 容器内容坐标系。规范给的是 clientX - rect.left；这里额外补 clientLeft（边框）与 scrollLeft（容器内滚动），容器不滚动时与规范公式完全一致，滚动时才不会错位。
    function localPoint(e) {
        var r = host.getBoundingClientRect();
        return { x: e.clientX - r.left - host.clientLeft + host.scrollLeft,
                 y: e.clientY - r.top - host.clientTop + host.scrollTop };
    }

    // 量容器内容尺寸。不能用 scrollHeight：canvas 自己是子节点，会形成"量到谁就长大谁"的死循环，所以改为遍历子元素的布局盒子（canvas 自身除外）。
    function measure() {
        var w = host.clientWidth, h = host.clientHeight;
        for (var i = 0; i < host.children.length; i++) {
            var el = host.children[i];
            if (el === canvas) continue;
            w = Math.max(w, el.offsetLeft + el.offsetWidth);
            h = Math.max(h, el.offsetTop + el.offsetHeight);
        }
        return { w: Math.max(1, Math.ceil(w)), h: Math.max(1, Math.ceil(h)) };
    }

    function resize() {
        var m = measure();
        if (m.w === size.w && m.h === size.h) return;
        size = m;
        dpr = Math.min(MAX_DPR, window.devicePixelRatio || 1);
        [canvas, off].forEach(function (c) {
            c.width = Math.round(size.w * dpr); c.height = Math.round(size.h * dpr);
            c.style.width = size.w + "px"; c.style.height = size.h + "px"; });
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        offCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        redrawBase(); scheduleRender();
    }

    /* ---------------- 绘制 ---------------- */

    // 笔画坐标是"画这条线时的容器尺寸"下的像素；容器后来变大/变小（表格重排）时按比例映射回去
    function scaleOf(stroke) {
        var b = stroke.box || {};
        return { sx: size.w / (b.w || size.w || 1), sy: size.h / (b.h || size.h || 1) };
    }

    function mapped(stroke) {
        var sc = scaleOf(stroke);
        return (stroke.points || []).map(function (p) {
            return { x: p.x * sc.sx, y: p.y * sc.sy, p: p.p == null ? 0.5 : p.p };
        });
    }

    // 相邻三点走二次贝塞尔：端点取中点，中间点做控制点，避免折线锯齿
    function drawStroke(c, stroke) {
        var m = mapped(stroke);
        if (!m.length) return;
        var isHl = stroke.mode === "highlighter";
        var base = stroke.width > 0 ? stroke.width : 3;
        c.save();
        c.lineCap = "round"; c.lineJoin = "round";
        c.strokeStyle = stroke.color || color;
        // multiply 让荧光笔与已有墨迹相乘，视觉上像真荧光笔叠在字上
        c.globalCompositeOperation = isHl ? "multiply" : "source-over";
        c.globalAlpha = isHl ? HL_ALPHA : 1;
        if (m.length === 1) {           // 单点：补一个圆点
            c.beginPath(); c.arc(m[0].x, m[0].y, (isHl ? base * HL_FACTOR : base) / 2, 0, Math.PI * 2);
            c.fillStyle = c.strokeStyle; c.fill(); c.restore(); return;
        }
        var anchors = [{ x: m[0].x, y: m[0].y }];
        for (var i = 0; i < m.length - 1; i++) {
            anchors.push({ x: (m[i].x + m[i + 1].x) / 2, y: (m[i].y + m[i + 1].y) / 2 });
        }
        anchors.push({ x: m[m.length - 1].x, y: m[m.length - 1].y });
        for (var k = 1; k < anchors.length; k++) {
            var ctrl = m[Math.min(k, m.length - 1)];
            // 画笔随压力变宽（0.5→1.5 倍），荧光笔宽度固定
            c.lineWidth = isHl ? base * HL_FACTOR : base * (0.5 + ctrl.p);
            c.beginPath();
            c.moveTo(anchors[k - 1].x, anchors[k - 1].y);
            c.quadraticCurveTo(ctrl.x, ctrl.y, anchors[k].x, anchors[k].y);
            c.stroke();
        }
        c.restore();
    }

    // 离屏缓存里放已提交的笔画：每次 pointermove 只需 drawImage 一次，不必重画全部历史
    function redrawBase() {
        offCtx.clearRect(0, 0, size.w, size.h);
        strokes.forEach(function (s) { drawStroke(offCtx, s); });
    }

    function render() {
        raf = 0;
        ctx.clearRect(0, 0, size.w, size.h);
        ctx.drawImage(off, 0, 0, size.w, size.h);
        if (current) drawStroke(ctx, current);
    }

    function scheduleRender() {
        if (!raf) raf = window.requestAnimationFrame(render);
    }

    /* ---------------- 指针事件 ---------------- */

    function onPointerDown(e) {
        if (!host || !enabled) return;
        if (e.pointerType === "mouse" && e.button !== 0) return;
        e.preventDefault();
        resize();
        var p = localPoint(e);
        if (tool === "eraser") { erasing = true; eraseAt(p); return; }
        if (canvas.setPointerCapture) {
            try { canvas.setPointerCapture(e.pointerId); } catch (err) { /* 某些环境不支持捕获 */ }
        }
        current = { mode: tool === "highlighter" ? "highlighter" : "pen",
                    color: color, width: width, findingKey: findingKey,
                    points: [], box: { w: size.w, h: size.h } };
        raw = [];
        pts = current.points;
        pts.push(filterPoint({ x: p.x, y: p.y, p: pressureOf(e) }));
        if (onStart) onStart(current, e);
        scheduleRender();
    }

    function onPointerMove(e) {
        if (!host || !enabled) return;
        if (tool === "eraser") {
            if (!erasing) return;
            e.preventDefault();
            eraseAt(localPoint(e));
            return;
        }
        if (!current) return;
        e.preventDefault();
        var p = localPoint(e);
        var last = pts[pts.length - 1];
        if (last && Math.abs(p.x - last.x) < MIN_STEP && Math.abs(p.y - last.y) < MIN_STEP) return;
        pts.push(filterPoint({ x: p.x, y: p.y, p: pressureOf(e) }));
        scheduleRender();
    }

    function onPointerUp(e) {
        if (tool === "eraser") { erasing = false; return; }
        if (!current) return;
        var s = current;
        current = null;
        if (s.points.length) {
            strokes.push(s);
            drawStroke(offCtx, s);      // 直接追加到缓存，结束时不必重画全部历史
            undoOps.push({ type: "add", stroke: s });
            if (onEnd) onEnd(s, e);
            emit();
        }
        scheduleRender();
    }

    function onPointerCancel() {
        erasing = false; current = null; scheduleRender();
    }

    // 中值滤波：去掉手抖，同时保留尖角
    function filterPoint(pt) {
        raw.push(pt);
        if (raw.length > 3) raw.shift();
        var col = function (k) { return raw.map(function (r) { return r[k]; }); };
        return { x: median(col("x")), y: median(col("y")), p: median(col("p")) };
    }

    /* ---------------- 橡皮 ---------------- */

    // 命中检测：点到笔画任何线段的距离 < 笔画宽/2 + 6px
    function hitStroke(stroke, x, y) {
        var w = stroke.width > 0 ? stroke.width : 3;
        if (stroke.mode === "highlighter") w *= HL_FACTOR;
        var limit = w / 2 + ERASE_PAD;
        var p = stroke.points || [];
        for (var i = 0; i < p.length; i++) {
            if (Math.hypot(p[i].x - x, p[i].y - y) <= limit) return true;
            if (i > 0 && distToSeg(x, y, p[i - 1].x, p[i - 1].y, p[i].x, p[i].y) <= limit) return true;
        }
        return false;
    }

    function eraseAt(p) {
        var items = [];
        for (var i = strokes.length - 1; i >= 0; i--) {
            var sc = scaleOf(strokes[i]);
            if (hitStroke(strokes[i], p.x * sc.sx, p.y * sc.sy)) {
                items.push({ index: i, stroke: strokes.splice(i, 1)[0] });
            }
        }
        if (!items.length) return;
        undoOps.push({ type: "erase", items: items });
        redrawBase(); scheduleRender(); emit();
    }

    /* ---------------- 数据进出 ---------------- */

    function getStrokes() {
        return strokes.map(function (s) {
            return { mode: s.mode, color: s.color, width: s.width, findingKey: s.findingKey || "",
                     points: s.points.map(function (p) { return { x: p.x, y: p.y, p: p.p }; }),
                     box: { w: s.box.w, h: s.box.h } };
        });
    }

    function normalizeStroke(s) {
        if (!s || !Array.isArray(s.points)) return null;
        var src = s.points.filter(function (p) { return p && typeof p.x === "number" && typeof p.y === "number"; });
        if (!src.length) return null;
        return { mode: s.mode === "highlighter" ? "highlighter" : "pen",
                 color: s.color || color,
                 width: Number(s.width) > 0 ? Number(s.width) : width,
                 findingKey: s.findingKey == null ? "" : String(s.findingKey),
                 points: src.map(function (p) {
                     return { x: p.x, y: p.y, p: typeof p.p === "number" ? clamp(p.p, 0, 1) : 0.5 }; }),
                 box: { w: (s.box && s.box.w) || size.w || 1, h: (s.box && s.box.h) || size.h || 1 } };
    }

    function setStrokes(list) {
        strokes = (list || []).map(normalizeStroke).filter(Boolean);
        undoOps = [];
        redrawBase(); scheduleRender(); emit();
    }

    function clear() {
        if (strokes.length) {
            undoOps.push({ type: "clear", items: strokes.map(function (s, i) { return { index: i, stroke: s }; }) });
        }
        strokes = [];
        redrawBase(); scheduleRender(); emit();
    }

    function undo() {
        var op = undoOps.pop();
        if (!op) return;
        if (op.type === "add") {
            var i = strokes.indexOf(op.stroke);
            if (i >= 0) strokes.splice(i, 1);
        } else {
            // 按原下标升序插回，笔画回到原来的位置
            op.items.slice().sort(function (a, b) { return a.index - b.index; })
                .forEach(function (it) { strokes.splice(it.index, 0, it.stroke); });
        }
        redrawBase(); scheduleRender(); emit();
    }

    function emit() {
        var snap = getStrokes();
        cbs.slice().forEach(function (cb) { try { cb(snap); } catch (err) { console.error(err); } });
    }

    function onChange(cb) {
        if (typeof cb !== "function") return function () {};
        cbs.push(cb);
        return function () { var i = cbs.indexOf(cb); if (i >= 0) cbs.splice(i, 1); };
    }

    /* ---------------- 状态设置 ---------------- */

    function setTool(mode) {
        if (mode === "pen" || mode === "highlighter" || mode === "eraser") tool = mode;
    }

    function setColor(hex) { if (typeof hex === "string" && hex) color = hex; }

    function setWidth(px) { var n = Number(px); if (isFinite(n) && n > 0) width = n; }

    function setEnabled(on) {
        enabled = !!on;
        if (canvas) canvas.style.pointerEvents = enabled ? "auto" : "none";
    }

    function setActiveFinding(key) { findingKey = key == null ? "" : String(key); }

    /* ---------------- 挂载 ---------------- */

    function mount(el, opts) {
        if (!el) return api;
        if (host) unmount();
        host = el;
        opts = opts || {};
        if (opts.color) color = opts.color;
        if (opts.width) width = opts.width;
        if (opts.tool) setTool(opts.tool);
        onStart = typeof opts.onStrokeStart === "function" ? opts.onStrokeStart : null;
        onEnd = typeof opts.onStrokeEnd === "function" ? opts.onStrokeEnd : null;

        // 调用方应保证 position:relative；万一是 static 就补上，否则绝对定位会跑偏
        if (getComputedStyle(host).position === "static") host.style.position = "relative";

        canvas = document.createElement("canvas");
        canvas.className = "teachlint-ink";
        var st = canvas.style;
        st.position = "absolute"; st.left = "0"; st.top = "0"; st.zIndex = "20";
        st.background = "transparent"; st.touchAction = "none";  // 触控时把手势交给画笔
        st.pointerEvents = enabled ? "auto" : "none";
        host.appendChild(canvas);
        ctx = canvas.getContext("2d");
        off = document.createElement("canvas");
        offCtx = off.getContext("2d");

        canvas.addEventListener("pointerdown", onPointerDown);
        canvas.addEventListener("pointermove", onPointerMove);
        canvas.addEventListener("pointerup", onPointerUp);
        canvas.addEventListener("pointercancel", onPointerCancel);
        canvas.addEventListener("contextmenu", function (e) { e.preventDefault(); });
        window.addEventListener("resize", resize);

        resize();
        if (window.ResizeObserver) {
            ro = new ResizeObserver(resize);
            ro.observe(host);
        }
        // 表格被重新渲染（"一键应用修复"）后内容高度会变，靠 MutationObserver 补一次量尺寸
        if (window.MutationObserver) {
            mo = new MutationObserver(function () { resize(); });
            mo.observe(host, { childList: true, subtree: true });
        }
        return api;
    }

    function unmount() {
        if (raf) { window.cancelAnimationFrame(raf); raf = 0; }
        if (canvas) {
            canvas.removeEventListener("pointerdown", onPointerDown);
            canvas.removeEventListener("pointermove", onPointerMove);
            canvas.removeEventListener("pointerup", onPointerUp);
            canvas.removeEventListener("pointercancel", onPointerCancel);
            if (canvas.parentNode) canvas.parentNode.removeChild(canvas);
        }
        window.removeEventListener("resize", resize);
        if (ro) { ro.disconnect(); ro = null; }
        if (mo) { mo.disconnect(); mo = null; }
        canvas = null; ctx = null; off = null; offCtx = null; host = null;
        current = null; raw = []; pts = []; strokes = []; undoOps = [];
        erasing = false; size = { w: 0, h: 0 };
    }

    /* ---------------- 导出 ---------------- */

    var api = {
        mount: mount, unmount: unmount, setTool: setTool, setColor: setColor,
        setWidth: setWidth, setEnabled: setEnabled, clear: clear, undo: undo,
        getStrokes: getStrokes, setStrokes: setStrokes, onChange: onChange,
        setActiveFinding: setActiveFinding
    };
    window.Ink = api;
})();
