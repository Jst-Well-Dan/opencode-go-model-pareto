#!/usr/bin/env python3
"""Generate social-share cards (1080px vertical) for latest snapshot — 3 graphs.

Unified card generator for OpenCode Go Pareto / Command GOAT Pareto / Comparison dumbbell.
Only latest snapshot is rendered; output is flat in cards/ as *-card.png.

Usage:
  python scripts/generate_card.py              # 生成 3 张 cards/*-card.png（默认）
  python scripts/generate_card.py --type oc    # 仅 OC
  python scripts/generate_card.py --type goat  # 仅 GOAT
  python scripts/generate_card.py --type cmp   # 仅对比
  python scripts/generate_card.py --keep-html  # 同时保留中间 HTML 供调试
  python scripts/generate_card.py --no-image   # 仅生成 HTML，不截图
"""
import argparse
import json
import math
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "template/opencode-go-model-pareto.template.html"

def _load_json_strict_card(path: Path, name: str):
    if not path.exists():
        raise RuntimeError(f"missing required data file {path} ({name})")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise RuntimeError(f"failed to load {path}: {e}")

MODEL_META = _load_json_strict_card(ROOT / "data" / "registry" / "model-meta.json", "model-meta")
ICONS_JSON = _load_json_strict_card(ROOT / "data" / "registry" / "icons.json", "icons")
CURATED_DEFS = _load_json_strict_card(ROOT / "data" / "registry" / "curated-defs.json", "curated-defs")
SLUG_ALIAS_CARD = _load_json_strict_card(ROOT / "data" / "registry" / "slug-alias.json", "slug-alias")

def _slug_for_model_card(m: str) -> str:
    if m in SLUG_ALIAS_CARD:
        return SLUG_ALIAS_CARD[m]
    c = m.lower().replace(" ", "-").replace(".", "-").replace("_", "-")
    while "--" in c:
        c = c.replace("--", "-")
    return c.strip("-")

def _get_model_meta_strict_card(m: str) -> dict:
    if m not in MODEL_META:
        raise RuntimeError(f"model {m!r} not found in data/model-meta.json — 请先通过 fetch_data 自动写入或手工追加")
    v = MODEL_META[m]
    if v.get("modality") not in ("多模态", "纯文字", "未知"):
        raise RuntimeError(f"data/model-meta.json modality for {m!r} invalid: {v}")
    return v


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())



METRIC_DEFS = {
    "aa": {
        "label": "AA 智力", "stat": "AA 智力", "short": "AA", "unit": "AA Intelligence Index",
        "path": ROOT / "data" / "snapshots" / "aa-scores.json",
        "field": "intelligence",
        "fmt": lambda v: f"{v:.1f}",
        "fmt_axis": lambda v: f"{v:g}",
        "source": ("AA Index", "https://artificialanalysis.ai/leaderboards/models"),
        "missing": "AA 分",
        # 卡片身份：指标名当主标题，配一套独立强调色（不与 M/T 模态徽标抢色）
        "headline": "AA 智力",
        "accent": "#0f766e",
        "accent_soft": "#f0fdfa",
        "accent_line": "#99f6e4",
        "pill": "AA Index 榜单",
    },
    "lm": {
        "label": "Agent 分", "stat": "Agent 分", "short": "LMArena", "unit": "LMArena Agent Score",
        "path": ROOT / "data" / "snapshots" / "lmarena-scores.json",
        "field": "rating",
        "fmt": lambda v: f"{v:+.4f}",
        "fmt_axis": lambda v: ("0.000" if abs(v) < 5e-4 else f"{v:+.3f}"),
        "source": ("LMArena", "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset"),
        "missing": "Agent 分",
        "headline": "LMArena Agent",
        "accent": "#4338ca",
        "accent_soft": "#eef2ff",
        "accent_line": "#c7d2fe",
        "pill": "LMArena Agent 榜",
    },
    "aihot": {
        "label": "AIHOT 评分", "stat": "AIHOT 评分", "short": "AIHOT", "unit": "AIHOT 综合评分",
        "path": ROOT / "data" / "snapshots" / "aihot-scores.json",
        "field": "score",
        "fmt": lambda v: f"{v:.1f}",
        "fmt_axis": lambda v: f"{v:g}",
        "source": ("AIHOT 榜", "https://aihot.news/leaderboard"),
        "missing": "AIHOT 分",
        "headline": "AIHOT 综合",
        "accent": "#b45309",
        "accent_soft": "#fffbeb",
        "accent_line": "#fde68a",
        "pill": "AIHOT 综合榜",
    },
}
METRIC_ORDER = ["aa", "lm", "aihot"]


def load_metric_doc(metric: str):
    path = METRIC_DEFS[metric]["path"]
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def metric_rows(doc: dict, day: str) -> list[dict]:
    """取 <= day 的最近一期快照模型行（与网页同样的回溯规则）。"""
    snapshots = doc.get("snapshots")
    if not isinstance(snapshots, dict):
        return doc.get("models", [])
    dates = sorted(snapshots)
    candidates = [d for d in dates if d <= day]
    chosen = max(candidates) if candidates else dates[0]
    return snapshots[chosen].get("models", [])


def metric_values(doc: dict, day: str, metric: str) -> dict:
    """model -> {value, stale, asof, coverage, rank}"""
    out = {}
    if not doc:
        return out
    field = METRIC_DEFS[metric]["field"]
    for row in metric_rows(doc, day):
        val = row.get(field)
        out[row["model"]] = {
            "value": val if isinstance(val, (int, float)) else None,
            "stale": bool(row.get("stale")),
            "asof": row.get("asof"),
            "coverage": row.get("coverage"),
            "rank": row.get("rank"),
        }
    return out


def _nice_step(raw: float) -> float:
    if raw <= 0:
        return 1.0
    exp = math.floor(math.log10(raw))
    base = raw / (10 ** exp)
    for m in (1, 2, 2.5, 5, 10):
        if base <= m:
            return m * (10 ** exp)
    return 10 ** (exp + 1)


def metric_y_range(values: list[float]):
    """按当前口径的数值分布算 (ymin, ymax, ticks)，AA / Agent 分 / AIHOT 分都适用。"""
    lo, hi = min(values), max(values)
    span = hi - lo
    if span <= 0:
        span = max(abs(hi) * 0.1, 1e-3)
    pad = span * 0.14
    step = _nice_step((span + 2 * pad) / 5)
    ymin = math.floor((lo - pad) / step) * step
    ymax = math.ceil((hi + pad) / step) * step
    if ymax - ymin < step * 2:
        ymax = ymin + step * 2
    ticks, v = [], ymin
    while v <= ymax + step * 1e-9:
        ticks.append(round(v, 10))
        v += step
    return ymin, ymax, ticks


def aa_models_for_date(aa: dict, day: str) -> list[dict]:
    return metric_rows(aa, day)


def load_icons() -> dict:
    return dict(ICONS_JSON)



def is_pareto(p, allpts):
    for q in allpts:
        if q is p:
            continue
        if q["intel"] >= p["intel"] and q["cost"] <= p["cost"] and (q["intel"] > p["intel"] or q["cost"] < p["cost"]):
            return False
    return True


def _infer_goat_brand(m: str) -> str:
    low = m.lower()
    if low.startswith("grok"):
        return "grok"
    if low.startswith("glm"):
        return "zhipu"
    if "muse" in low:
        return "muse"
    if low.startswith("qwen"):
        return "qwen"
    if low.startswith("deepseek"):
        return "deepseek"
    if low.startswith("kimi"):
        return "kimi"
    if low.startswith("mimo"):
        return "xiaomimimo"
    if low.startswith("minimax"):
        return "minimax"
    if "hy3" in low or "hunyuan" in low:
        return "hunyuan"
    if low.startswith("gpt"):
        return "openai"
    if "inkling" in low:
        return "inkling"
    if "nemotron" in low:
        return "nemotron"
    if low.startswith("step"):
        return "step"
    if low.startswith("gemini"):
        return "gemini"
    return "unknown"


# ---------- SVG helpers ----------
def _log_ticks(lo: float, hi: float) -> list:
    """1-2-5 阶梯的对数刻度，落在 [lo, hi] 内。"""
    out, exp = [], math.floor(math.log10(lo))
    while 10 ** exp <= hi * 1.0000001:
        for m in (1, 2, 5):
            v = m * 10 ** exp
            if lo * 0.98 <= v <= hi * 1.02:
                out.append(int(v))
        exp += 1
    return sorted(set(out))


def fmt_requests(v: float) -> str:
    if v >= 10000:
        return f"{v / 1000:g}k"
    if v >= 1000:
        return f"{v / 1000:g}k"
    return f"{int(v)}"


def fmt_usd(v):
    """月额度：官网给的是整数美元，缺值写 —，避免 'None' 露到图上。"""
    if v is None:
        return "—"
    return f"${v:g}"


def build_pareto_svg(pts, stale_pts, frontier, refs, xMax, icons, ycfg, axis_label, fmt_value, missing_label, W=1000, H=420, xcfg=None, ideal=True):
    """xcfg=None 时按「相对成本」画（1 → xMax 对数列）；给 dict 则按给定定义域画绝对值：
    {"key": "requests", "lo": .., "hi": .., "ticks": [..], "fmt": fn}。"""
    # 右/下留白要盖住 17px 圆圈 + 右下角 7px 模态徽标，否则最右侧点被 viewBox 裁掉
    M = {"l": 74, "r": 38, "t": 26, "b": 42}
    yMin, yMax, ticks = ycfg
    x_label = xcfg["label"] if xcfg else "相对配额成本（越低越好 · 对数刻度）"
    fmt_axis = None
    for d in METRIC_DEFS.values():
        if d["unit"] == axis_label:
            fmt_axis = d["fmt_axis"]
    fmt_axis = fmt_axis or (lambda v: f"{v:g}")

    if xcfg:
        x_key, x_lo, x_hi = xcfg["key"], xcfg["lo"], xcfg["hi"]
        x_ticks, x_fmt = xcfg["ticks"], xcfg["fmt"]

        def x(v):
            span = math.log10(x_hi) - math.log10(x_lo)
            return M["l"] + (math.log10(v) - math.log10(x_lo)) / span * (W - M["l"] - M["r"])
    else:
        x_key, x_ticks = "cost", [1, 2, 5, 10, 20, 50, 100, 200, 400]
        x_fmt = lambda v: f"{v:g}"  # noqa: E731

        def x(v):
            return M["l"] + math.log10(v) / math.log10(xMax) * (W - M["l"] - M["r"])

    def y(v):
        return H - M["b"] - (v - yMin) / (yMax - yMin) * (H - M["t"] - M["b"])

    svg_parts = []
    svg_parts.append(f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" role="img">')
    svg_parts.append('<defs><marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#0f766e"/></marker></defs>')
    for v in ticks:
        svg_parts.append(f'<line x1="{M["l"]}" y1="{y(v):.1f}" x2="{W-M["r"]}" y2="{y(v):.1f}" stroke="#e8eef5" stroke-width="1"/>')
        svg_parts.append(f'<text x="{M["l"]-10}" y="{y(v)+4:.1f}" text-anchor="end" font-size="11" fill="#64748b" font-family="system-ui">{fmt_axis(v)}</text>')
    for v in x_ticks:
        if not xcfg and v > xMax * 1.02:
            continue
        svg_parts.append(f'<line x1="{x(v):.1f}" y1="{M["t"]}" x2="{x(v):.1f}" y2="{H-M["b"]}" stroke="#e8eef5" stroke-width="1"/>')
        svg_parts.append(f'<text x="{x(v):.1f}" y="{H-M["b"]+18}" text-anchor="middle" font-size="11" fill="#64748b" font-family="system-ui">{x_fmt(v)}</text>')
    svg_parts.append(f'<line x1="{M["l"]}" y1="{H-M["b"]}" x2="{W-M["r"]}" y2="{H-M["b"]}" stroke="#94a3b8" stroke-width="1.3"/>')
    svg_parts.append(f'<line x1="{M["l"]}" y1="{M["t"]}" x2="{M["l"]}" y2="{H-M["b"]}" stroke="#94a3b8" stroke-width="1.3"/>')
    svg_parts.append(f'<text x="{(M["l"]+W-M["r"])/2:.0f}" y="{H-6}" text-anchor="middle" font-size="12.5" fill="#334155" font-weight="650">{x_label}</text>')
    svg_parts.append(f'<text x="16" y="{(M["t"]+H-M["b"])/2:.0f}" transform="rotate(-90 16 {(M["t"]+H-M["b"])/2:.0f})" text-anchor="middle" font-size="12.5" fill="#334155" font-weight="650">{axis_label}</text>')
    if ideal:
        svg_parts.append('<line x1="150" y1="78" x2="92" y2="42" stroke="#0f766e" stroke-width="1.6" marker-end="url(#arrow)"/>')
        svg_parts.append('<text x="156" y="82" font-size="11.5" fill="#0f766e" font-weight="700">理想方向：左上 ↖</text>')
    if frontier:
        pts_str = " ".join(f'{x(d[x_key]):.1f},{y(d["intel"]):.1f}' for d in frontier)
        svg_parts.append(f'<polyline points="{pts_str}" fill="none" stroke="#ea580c" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>')
    for p in stale_pts:
        cx, cy = x(p[x_key]), y(p["intel"])
        href = icons.get(p["brand"], icons.get("unknown", ""))
        svg_parts.append(f'<g transform="translate({cx:.1f} {cy:.1f})" opacity="0.85">')
        svg_parts.append('<circle r="15" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.6" stroke-dasharray="4 3"/>')
        svg_parts.append(f'<image href="{href}" x="-10" y="-10" width="20" height="20" opacity="0.45" preserveAspectRatio="xMidYMid meet"/>')
        svg_parts.append("</g>")
    ordered = [p for p in pts if not p["pareto"]] + frontier
    for p in ordered:
        cx, cy = x(p[x_key]), y(p["intel"])
        stroke = "#ea580c" if p["pareto"] else "#cbd5e1"
        sw = "3.6" if p["pareto"] else "1.4"
        badge_color = {"多模态": "#2563eb", "纯文字": "#0f766e"}.get(p["modality"], "#94a3b8")
        badge_mark = {"多模态": "M", "纯文字": "T"}.get(p["modality"], "?")
        href = icons.get(p["brand"], icons.get("unknown", ""))
        svg_parts.append(f'<g transform="translate({cx:.1f} {cy:.1f})">')
        svg_parts.append(f'<circle r="17" fill="#fff" stroke="{stroke}" stroke-width="{sw}"/>')
        svg_parts.append(f'<image href="{href}" x="-11" y="-11" width="22" height="22" preserveAspectRatio="xMidYMid meet"/>')
        svg_parts.append(f'<circle cx="12" cy="12" r="7.2" fill="{badge_color}" stroke="#fff" stroke-width="1.4"/>')
        svg_parts.append(f'<text x="12" y="12" text-anchor="middle" dominant-baseline="central" font-size="8.5" font-weight="800" fill="#fff" font-family="system-ui">{badge_mark}</text>')
        svg_parts.append("</g>")
    # 免费/不限的模型没有成本坐标：在图内左下角单独一条“泳道”，不与坐标轴标签打架
    free_refs = [r for r in refs if r["free"]]
    if free_refs:
        fy = H - M["b"] - 26
        for i, d in enumerate(free_refs):
            cx = M["l"] + 26 + i * 34
            svg_parts.append(f'<g transform="translate({cx:.1f} {fy:.1f})">')
            svg_parts.append('<circle r="12" fill="#fff" stroke="#cbd5e1" stroke-width="1.2" stroke-dasharray="3 3"/>')
            svg_parts.append(f'<image href="{icons.get(d["brand"], icons.get("unknown",""))}" x="-7.5" y="-7.5" width="15" height="15" opacity="0.55" preserveAspectRatio="xMidYMid meet"/>')
            svg_parts.append("</g>")
        label_x = M["l"] + 26 + len(free_refs) * 34 + 4
        svg_parts.append(f'<text x="{label_x:.0f}" y="{fy + 4:.1f}" font-size="10.5" font-weight="600" fill="#94a3b8" font-family="system-ui">免费 · 不限（无配额成本）</text>')
    svg_parts.append("</svg>")
    return "\n".join(svg_parts)


def build_cmp_svg(rows, icons, W=1000, MT=18, MB=42, ROWH=52):
    ML, MR = 164, 96
    H = MT + len(rows) * ROWH + MB
    # log scale
    allM = [v for r in rows for v in [r["oc_m"], r["goat_m"]] if v and v > 0]
    LO, HI = min(allM), max(allM)
    Y0 = math.pow(10, math.log10(LO) - 0.15)
    Y1 = math.pow(10, math.log10(HI) + 0.12)

    def xLog(v):
        return (math.log10(v) - math.log10(Y0)) / (math.log10(Y1) - math.log10(Y0)) * (W - ML - MR) + ML

    def fmt(v):
        if v is None:
            return "—"
        if v >= 1e6:
            return f"{v/1e6:.2f}M"
        if v >= 1e3:
            return f"{v/1e3:.1f}k" if v < 1e5 else f"{v/1e3:.0f}k"
        return str(v)

    def logTicks(lo, hi):
        out, seen = [], set()
        p = math.floor(math.log10(lo))
        guard = 0
        while p <= math.ceil(math.log10(hi)) and guard < 200:
            guard += 1
            for b in [1, 2, 5]:
                v = b * math.pow(10, p)
                if v > hi:
                    break
                if v >= lo and round(v * 1e4) not in seen:
                    out.append(v)
                    seen.add(round(v * 1e4))
            p += 1
        return out

    svg_parts = []
    svg_parts.append(f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg">')
    # x grid
    for v in logTicks(Y0, Y1):
        xx = xLog(v)
        svg_parts.append(f'<line x1="{xx:.1f}" y1="{MT}" x2="{xx:.1f}" y2="{H-MB}" stroke="#dce4ed" stroke-width="1"/>')
        svg_parts.append(f'<text x="{xx:.1f}" y="{H-MB+18}" text-anchor="middle" fill="#64748b" font-size="11" font-family="system-ui">{fmt(v)}</text>')
    for i, d in enumerate(rows):
        yc = MT + i * ROWH + ROWH / 2
        xo = xLog(d["oc_m"])
        xg = xLog(d["goat_m"] or d["oc_m"])
        # row line
        svg_parts.append(f'<line x1="{ML}" y1="{yc}" x2="{W-MR}" y2="{yc}" stroke="#dce4ed" stroke-width="1"/>')
        # icon + name + IQ
        svg_parts.append(f'<image href="{icons.get(d["brand"], icons.get("unknown",""))}" x="12" y="{yc-19}" width="16" height="16" preserveAspectRatio="xMidYMid meet"/>')
        svg_parts.append(f'<text x="34" y="{yc-2:.1f}" fill="#172235" font-size="11.5" font-weight="700" font-family="system-ui">{d["short"]}</text>')
        iq_txt = f'IQ {d["iq"]:.1f}' if isinstance(d["iq"], (int, float)) else "IQ —"
        svg_parts.append(f'<text x="34" y="{yc+13:.1f}" fill="#64748b" font-size="9.5" font-family="system-ui">{iq_txt}</text>')
        # segment
        stroke = "#ea580c" if (d["goat_m"] or 0) > (d["oc_m"] or 0) else "#2563eb"
        svg_parts.append(f'<line x1="{xo:.1f}" y1="{yc}" x2="{xg:.1f}" y2="{yc}" stroke="{stroke}" stroke-width="1.7" stroke-dasharray="5 4"/>')
        # OC dot
        svg_parts.append(f'<circle cx="{xo:.1f}" cy="{yc}" r="6.5" fill="#2563eb" stroke="#fff" stroke-width="1.4"/>')
        # GOAT diamond
        r = 7.5
        svg_parts.append(f'<path d="M {xg:.1f} {yc-r:.1f} L {xg+r:.1f} {yc:.1f} L {xg:.1f} {yc+r:.1f} L {xg-r:.1f} {yc:.1f} Z" fill="#ea580c" stroke="#fff" stroke-width="1.4"/>')
        # winner tag
        ratio = (d["goat_m"] / d["oc_m"]) if d["goat_m"] and d["oc_m"] else None
        if ratio is not None:
            if ratio >= 1.05:
                txt, col = f"GOAT +{(ratio-1)*100:.0f}%", "#ea580c"
            elif ratio <= 0.95:
                txt, col = f"OC +{(1/ratio-1)*100:.0f}%", "#2563eb"
            else:
                txt, col = "≈", "#94a3b8"
            svg_parts.append(f'<text x="{W-MR+12}" y="{yc+4:.1f}" fill="{col}" font-size="11" font-weight="750" font-family="system-ui">{txt}</text>')
    svg_parts.append(f'<text x="{(ML+W-MR)/2:.0f}" y="{H-10}" text-anchor="middle" fill="#64748b" font-size="12" font-weight="600" font-family="system-ui">每月请求数 (log) →</text>')
    svg_parts.append("</svg>")
    return "\n".join(svg_parts), H


# ---------- card builders ----------

def build_oc_dataset(date, quota, metric, mdoc):
    latest = max(quota["snapshots"])
    baseline = quota["snapshots"][latest]["models"]
    tracked = [r["requests_per_5h"] for r in baseline if r["requests_per_5h"]]
    ref = max(tracked)
    x_max = ref / min(tracked)
    mval = metric_values(mdoc, date, metric)
    snap_by = {r["model"]: r for r in quota["snapshots"][date]["models"]}
    pts, stale_pts, refs = [], [], []
    for model in [r["model"] for r in baseline]:
        r = snap_by.get(model)
        meta = _get_model_meta_strict_card(model)
        info = mval.get(model) or {}
        val = info.get("value")
        requests = r["requests_per_5h"] if r else 0
        cost = (ref / requests) if requests else None
        # 无配额行（requests_per_5h 为空，如 Beam Free）即使有分也没有横轴坐标，
        # 按「免费 · 不限」泳道处理，不能进 pts（cost=None 会让帕累托比较崩）
        if r is None or val is None or not requests:
            refs.append({"model": model, "cost": cost, "free": not requests, "brand": meta["brand"]})
            continue
        item = {"model": model, "requests": requests, "intel": val, "cost": cost,
                "brand": meta["brand"], "modality": meta["modality"], "asof": info.get("asof"),
                "budget": r.get("monthly_limit_usd")}
        (stale_pts if info.get("stale") else pts).append(item)
    # 旧口径/未返回分值不参与帕累托判定（与网页同一口径）
    for p in pts:
        p["pareto"] = is_pareto(p, pts)
    frontier = sorted([p for p in pts if p["pareto"]], key=lambda x: x["cost"])
    base_model = max((r for r in baseline if r["requests_per_5h"]), key=lambda r: r["requests_per_5h"])
    return pts, stale_pts, frontier, refs, x_max, base_model


def build_oc_card(date, quota, metric, mdoc, icons):
    metric_def = METRIC_DEFS[metric]
    unit_label = metric_def["unit"]
    headline = metric_def["headline"]
    fmt_value, missing_label = metric_def["fmt"], metric_def["missing"]
    stat_label = metric_def["stat"]
    src_name, src_url = metric_def["source"]
    pts, stale_pts, frontier, refs, xMax_global, base_model = build_oc_dataset(date, quota, metric, mdoc)
    # 横轴直接画「每 5 小时请求数」（真实数值，不再归一化）：两轴都是越大越好，右上为优
    # 定义域取整份快照的配额范围（而不是本口径有分的那些），保证三张卡横轴完全一致
    quota_vals = [r["requests_per_5h"] for r in quota["snapshots"][max(quota["snapshots"])]["models"] if r["requests_per_5h"]]
    # 两端各留一点余量，避免 98 次这种贴近整十倍的极值把定义域撑出一整段空白
    x_lo = min(quota_vals) / 1.3
    x_hi = max(quota_vals) * 1.35
    xcfg = {"key": "requests", "lo": x_lo, "hi": x_hi,
            "ticks": _log_ticks(x_lo, x_hi), "fmt": fmt_requests,
            "label": "每 5 小时请求数（越多越好 · 对数刻度）"}
    # 卡片是静态图：旧口径分（旧指数版本，与当期不可比）不画点、也不进纵轴范围，
    # 只在计数行注明数量与 asof；数据仍在快照/主图（主图可勾选「显示旧口径」查看）
    y_values = [p["intel"] for p in pts] or [p["intel"] for p in stale_pts] or [0]
    ycfg = metric_y_range(y_values)
    stale_asof = max((s.get("asof") or "" for s in stale_pts), default="")
    stale_badge = f" · {len(stale_pts)} 个旧口径未显示（截至 {stale_asof}）" if stale_pts else ""
    stale_legend = ""
    label = quota["snapshots"][date].get("label", "")
    snapshot_tag = " · 今日快照" if label == "今日" else ""
    count, fcount = len(pts), len(frontier)
    svg_str = build_pareto_svg(pts, [], frontier, refs, xMax_global, icons, ycfg, unit_label, fmt_value, missing_label, xcfg=xcfg, ideal=False)
    missing = sorted(r["model"] for r in refs if not r["free"])
    # 分榜名单不在卡面罗列（AIHOT 一挂就是 18 个名字），只留计数，细节看站点
    no_score_badge = f" · {len(missing)} 个无分" if missing else ""
    # winners
    brand_meta = {"muse": "Meta", "zhipu": "智谱", "kimi": "月之暗面", "qwen": "阿里", "deepseek": "深度求索", "grok": "xAI", "openai": "OpenAI", "xiaomimimo": "小米", "minimax": "MiniMax", "hunyuan": "腾讯"}
    podium = frontier[:3]
    bench = frontier[3:]
    bench_html = ""
    if bench:
        items = "".join(
            f'<span class="bench-item"><img src="{icons.get(p["brand"], icons.get("unknown",""))}" alt="">'
            f'<b>{p["model"]}</b><i>{p["requests"]:,} 次 · {fmt_usd(p.get("budget"))}</i><em>{fmt_value(p["intel"])}</em></span>'
            for p in bench
        )
        bench_html = f'<div class="bench"><span class="bench-label">前沿其余 {len(bench)} 个</span>{items}</div>'
    winners_html = ""
    for i, p in enumerate(podium):
        bname = brand_meta.get(p["brand"], p["brand"])
        mod_cls = "m" if p["modality"] == "多模态" else ("t" if p["modality"] == "纯文字" else "u")
        mod_glyph = {"多模态": "M", "纯文字": "T"}.get(p["modality"], "?")
        winners_html += f'''
  <div class="winner optimal">
    <div class="rank gold">0{i+1}</div>
    <div class="winner-head">
      <div class="avatar"><img src="{icons.get(p["brand"], icons.get("unknown",""))}" alt="{p["model"]}"></div>
      <div><div class="winner-name">{p["model"]}</div><div class="winner-meta"><span class="tag {mod_cls}">{mod_glyph}</span> {bname}</div></div>
    </div>
    <div class="winner-stats"><div class="stat quota"><label>每 5 小时</label><strong>{p["requests"]:,}<span class="unit">次</span></strong></div><div class="stat budget"><label>月额度</label><strong>{fmt_usd(p.get("budget"))}</strong></div><div class="stat intel"><label>{stat_label}</label><strong>{fmt_value(p["intel"])}</strong></div></div>
  </div>'''
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenCode Go 帕累托最优 · {date} · {metric_def["short"]} · 分享卡片</title>
<meta property="og:title" content="OpenCode Go 模型帕累托最优 · {date}">
<meta property="og:description" content="{frontier[0]["model"] if frontier else ""} 以成本 {frontier[0]["cost"]:.2f} 领跑，{fcount} 模型构成帕累托最优">
<style>
:root{{color-scheme:light;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--teal:#0f766e;--orange:#ea580c;--blue:#2563eb}}
*{{box-sizing:border-box}}html,body{{margin:0;background:#eef2f7}}
body{{font:14px/1.6 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink);display:flex;justify-content:center;padding:28px 16px}}
.shell{{width:min(1080px,100%)}}.hint{{text-align:center;color:#94a3b8;font-size:13px;margin:0 0 14px;letter-spacing:.02em}}
.card{{width:1080px;max-width:100%;background:#fff;border-radius:28px;overflow:hidden;box-shadow:0 24px 64px rgba(15,23,42,.14),0 2px 10px rgba(15,23,42,.06);border:1px solid #e6eef6}}
.card-top{{height:6px;background:linear-gradient(90deg,#0f766e 0%,#2563eb 55%,#ea580c 100%)}}
.card-head{{padding:36px 40px 0;display:flex;justify-content:space-between;gap:24px;align-items:flex-start}}
.eyebrow{{font-size:12.5px;letter-spacing:.13em;text-transform:uppercase;color:var(--teal);font-weight:800}}
h1{{margin:9px 0 0;font-size:41px;line-height:1.08;letter-spacing:-.035em;font-weight:850;color:var(--ink);white-space:nowrap}}
h1 .metric{{color:var(--accent)}}
h1 .times{{color:#cbd5e1;font-weight:600;padding:0 11px}}
h1 .dim{{color:#334155;font-weight:800}}
.stat-line{{margin:11px 0 0;color:#64748b;font-size:13.5px;font-weight:600;letter-spacing:.01em}}
.stat-line b{{color:#0f172a;font-weight:800}}
.badge-metric{{display:inline-flex;align-items:center;gap:8px;background:var(--accent-soft);border:1px solid var(--accent-line);color:var(--accent);border-radius:999px;padding:10px 16px;font-size:13px;font-weight:750;letter-spacing:.02em;flex:none;white-space:nowrap;margin-top:6px}}
.badge-metric i{{width:7px;height:7px;border-radius:50%;background:var(--accent);display:inline-block}}
.chart-box{{margin:24px 40px 0}}
.chart-legend{{display:flex;gap:20px;flex-wrap:wrap;align-items:center;padding:0 0 6px;color:#475569;font-size:12.5px;font-weight:600}}
.legend-front{{display:inline-flex;align-items:center;gap:5px;margin-right:6px}}
.legend-hint{{margin-left:auto;color:#94a3b8;font-weight:600}}
.dot{{width:14px;height:14px;border-radius:50%;border:2.5px solid var(--orange);background:#fff;display:inline-block}}.line{{width:18px;height:3px;border-radius:2px;background:var(--orange);display:inline-block}}.dot-stale{{width:14px;height:14px;border-radius:50%;border:2px dashed #94a3b8;background:#fff;display:inline-block}}
.legend-m{{width:16px;height:16px;border-radius:50%;background:var(--blue);color:#fff;display:grid;place-items:center;font-size:10px;font-weight:800}}
.legend-t{{width:16px;height:16px;border-radius:50%;background:var(--teal);color:#fff;display:grid;place-items:center;font-size:10px;font-weight:800}}
.legend-u{{width:16px;height:16px;border-radius:50%;background:#94a3b8;color:#fff;display:grid;place-items:center;font-size:10px;font-weight:800}}
.bench{{margin:16px 40px 0;padding-top:14px;border-top:1px solid #eef2f7;display:flex;flex-wrap:wrap;align-items:center;gap:9px 22px}}
.bench-label{{font-size:12px;font-weight:800;color:#94a3b8;letter-spacing:.02em}}
.bench-item{{display:inline-flex;align-items:center;gap:7px;font-size:12.5px;color:#334155;font-weight:650}}
.bench-item img{{width:18px;height:18px;object-fit:contain;flex:none}}
.bench-item i{{font-style:normal;font-weight:600;color:#94a3b8;font-variant-numeric:tabular-nums}}
.bench-item em{{font-style:normal;font-weight:800;color:var(--accent);font-variant-numeric:tabular-nums}}
.winners{{padding:18px 32px 0;display:grid;grid-template-columns:repeat({max(1, min(fcount, 3))},1fr);gap:14px}}
.winner{{position:relative;background:#fff;border:1px solid #e8eef5;border-radius:16px;padding:16px 16px 15px}}
.winner.optimal{{border-color:#f3d7bd;box-shadow:0 1px 2px rgba(15,23,42,.04)}}
.rank{{position:absolute;top:12px;right:12px;width:28px;height:28px;border-radius:50%;background:#0f172a;color:#fff;display:grid;place-items:center;font-size:12px;font-weight:800}}.rank.gold{{background:linear-gradient(135deg,#ea580c,#f59e0b)}}
.winner-head{{display:flex;gap:12px;align-items:center}}.avatar{{width:44px;height:44px;border-radius:50%;background:#fff;border:1.5px solid #e2e8f0;display:grid;place-items:center;overflow:hidden;flex:none;padding:6px}}.avatar img{{width:100%;height:100%;object-fit:contain}}
.winner-name{{font-weight:800;font-size:15px;line-height:1.25}}.winner-meta{{font-size:12px;color:var(--muted);display:flex;gap:6px;align-items:center;margin-top:3px;white-space:nowrap}}
.tag{{display:inline-grid;place-items:center;width:16px;height:16px;border-radius:50%;color:#fff;font-size:9px;font-weight:800}}.tag.m{{background:var(--blue)}}.tag.t{{background:var(--teal)}}.tag.u{{background:#94a3b8}}
.winner-stats{{display:grid;grid-template-columns:1.15fr .85fr 1fr;gap:8px;margin-top:14px;background:#f8fafc;border-radius:12px;padding:11px 12px}}
.stat label{{display:block;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#94a3b8;font-weight:700}}.stat strong{{display:block;font-size:18px;line-height:1.1;margin-top:2px;letter-spacing:-.02em}}.stat.quota strong{{color:var(--ink)}}.stat strong .unit{{font-size:12px;font-weight:650;color:#94a3b8;margin-left:3px;letter-spacing:0}}.stat.intel strong{{color:var(--accent)}}.stat.budget strong{{color:#475569;font-variant-numeric:tabular-nums}}.no-score{{padding:6px 6px 4px;font-size:11.5px;color:#94a3b8;line-height:1.5}}
.foot{{padding:16px 32px 22px;display:flex;justify-content:space-between;gap:18px;align-items:center;flex-wrap:wrap;color:#94a3b8;font-size:11.5px;line-height:1.6;border-top:1px solid #f1f5f9;margin-top:20px}}.foot a{{color:#64748b;text-decoration:none;border-bottom:1px dashed #cbd5e1}}
.hash{{display:flex;gap:8px;flex-wrap:wrap}}.hash span{{background:#f1f5f9;border:1px solid #e2e8f0;color:#475569;border-radius:999px;padding:4px 10px;font-size:11.5px;font-weight:600}}
@media(max-width:720px){{.card-head{{flex-direction:column}}.winners{{grid-template-columns:1fr}}.chart-box{{margin-left:16px;margin-right:16px}}}}
</style></head><body><div class="shell"><p class="hint">长按 / 右键保存图片分享 · 1080px 卡片 · 数据截至 {date}</p>
<div class="card" id="capture" style="--accent:{metric_def['accent']};--accent-soft:{metric_def['accent_soft']};--accent-line:{metric_def['accent_line']}"><div class="card-top"></div>
<div class="card-head"><div><div class="eyebrow">OpenCode Go · 帕累托最优 · {date}{snapshot_tag}</div><h1><span class="metric">{headline}</span><span class="times">×</span><span class="dim">配额成本</span></h1>
<p class="stat-line">{count} 个有分 · <b>{fcount}</b> 个帕累托最优{stale_badge}{no_score_badge}</p></div>
<div class="badge-metric"><i></i>{metric_def['pill']}</div></div>
<div class="chart-box"><div class="chart-legend">
<span class="legend-front"><i class="dot"></i><i class="line"></i> 帕累托最优</span>
{stale_legend}
<span style="display:inline-flex;gap:6px;align-items:center"><i class="legend-m">M</i> 多模态 <i class="legend-t">T</i> 纯文字 <i class="legend-u">?</i> 未知</span>
<span class="legend-hint">右上更强 · 更划算</span>
</div>
{svg_str}</div><div class="winners">{winners_html}</div>{bench_html}
<div class="foot"><div><a href="https://opencode.ai/console/go">OpenCode Go 快照</a> · <a href="{src_url}">{src_name}</a> · 配额与月额度均取自官网（Est. requests / 5 hr · monthly usage）</div>
<div><a href="https://github.com/Jst-Well-Dan/opencode-go-model-pareto">GitHub: Jst-Well-Dan/opencode-go-model-pareto</a></div>
</div></div></div></body></html>''', frontier


def build_goat_card(date, goat_quota, aa, icons):
    latest = max(goat_quota["snapshots"])
    _tracked = [r["requests_per_5h"] for r in goat_quota["snapshots"][latest]["models"] if r["requests_per_5h"]]
    ref = max(_tracked)
    xMax_global = ref / min(_tracked)
    # intelligence: date snapshot primary
    goat_intel = {}
    for m in goat_quota["snapshots"][date]["models"]:
        if isinstance(m.get("intelligence"), (int, float)):
            goat_intel[norm(m["model"])] = m["intelligence"]
    aa_map = {m["model"]: m["intelligence"] for m in aa_models_for_date(aa, date)}
    aa_by_norm = {}
    for r in aa_models_for_date(aa, date):
        if r.get("stale"):
            continue
        for k in [r["model"], r.get("aa_model_id") or ""]:
            if k:
                aa_by_norm[norm(k)] = r
    snap = goat_quota["snapshots"][date]["models"]
    snap_by = {r["model"]: r for r in snap}
    pts = []
    for model in [r["model"] for r in goat_quota["snapshots"][latest]["models"]]:
        if model not in snap_by:
            continue
        r = snap_by[model]
        intel = goat_intel.get(norm(model))
        if intel is None:
            rr = aa_by_norm.get(norm(model))
            intel = rr.get("intelligence") if rr and isinstance(rr.get("intelligence"), (int, float)) else None
        if not r["requests_per_5h"] or intel is None:
            continue
        meta = _get_model_meta_strict_card(model)
        pts.append({"model": model, "requests": r["requests_per_5h"], "intel": intel, "cost": ref / r["requests_per_5h"], "brand": meta["brand"], "modality": meta["modality"]})
    for p in pts:
        p["pareto"] = is_pareto(p, pts)
    refs = []
    for model in [r["model"] for r in goat_quota["snapshots"][latest]["models"]]:
        r = snap_by.get(model)
        intel = goat_intel.get(norm(model))
        if intel is None:
            rr = aa_by_norm.get(norm(model))
            intel = rr.get("intelligence") if rr and isinstance(rr.get("intelligence"), (int, float)) else None
        if r is None or intel is not None:
            continue
        meta = _get_model_meta_strict_card(model)
        refs.append({"model": model, "cost": (ref / r["requests_per_5h"]) if r["requests_per_5h"] else None, "free": not r["requests_per_5h"], "brand": meta["brand"]})
    frontier = sorted([p for p in pts if p["pareto"]], key=lambda x: x["cost"])
    label = goat_quota["snapshots"][date].get("label", "")
    badge_label = f"{label}快照" if label == "今日" else (label or date)
    count, fcount = len(pts), len(frontier)
    y_vals = [p["intel"] for p in pts] or [0]
    ycfg = metric_y_range(y_vals)
    svg_str = build_pareto_svg(pts, [], frontier, refs, xMax_global, icons, ycfg, "AA Intelligence Index", METRIC_DEFS["aa"]["fmt"], METRIC_DEFS["aa"]["missing"])
    brand_meta = {"muse": "Meta", "zhipu": "智谱", "kimi": "月之暗面", "qwen": "阿里", "deepseek": "深度求索", "grok": "xAI", "openai": "OpenAI", "xiaomimimo": "小米", "minimax": "MiniMax", "hunyuan": "腾讯", "gemini": "Google", "inkling": "Inkling", "nemotron": "NVIDIA", "step": "阶跃"}
    winners_html = ""
    for i, p in enumerate(frontier[:3]):
        bname = brand_meta.get(p["brand"], p["brand"])
        winners_html += f'''
  <div class="winner optimal">
    <div class="rank gold">0{i+1}</div>
    <div class="winner-head">
      <div class="avatar"><img src="{icons.get(p["brand"], icons.get("unknown",""))}" alt="{p["model"]}"></div>
      <div><div class="winner-name">{p["model"]}</div><div class="winner-meta"><span class="tag {"m" if p["modality"]=="多模态" else ("t" if p["modality"]=="纯文字" else "u")}">{"M" if p["modality"]=="多模态" else ("T" if p["modality"]=="纯文字" else "?")}</span> {p["modality"]} · {bname}</div></div>
    </div>
    <div class="winner-stats"><div class="stat cost"><label>相对成本</label><strong>{p["cost"]:.2f}</strong></div><div class="stat intel"><label>AA 智力</label><strong>{p["intel"]:.1f}</strong></div></div>
    <div class="winner-note">配额 <b>{p["requests"]:,} / 5h</b> · 智力 {p["intel"]:.1f}</div>
  </div>'''
    baseline = goat_quota["snapshots"][latest]["models"]
    base_model = max((r for r in baseline if r["requests_per_5h"]), key=lambda r: r["requests_per_5h"])
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Command GOAT 帕累托最优 · {date} · 分享卡片</title>
<meta property="og:title" content="Command GOAT 模型帕累托最优 · {date}">
<meta property="og:description" content="{frontier[0]["model"] if frontier else ""} 以成本 {frontier[0]["cost"]:.2f} 领跑，{fcount} 模型构成帕累托最优">
<style>
:root{{color-scheme:light;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--teal:#0f766e;--orange:#ea580c;--blue:#2563eb}}
*{{box-sizing:border-box}}html,body{{margin:0;background:#eef2f7}}
body{{font:14px/1.6 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink);display:flex;justify-content:center;padding:28px 16px}}
.shell{{width:min(1080px,100%)}}.hint{{text-align:center;color:#94a3b8;font-size:13px;margin:0 0 14px;letter-spacing:.02em}}
.card{{width:1080px;max-width:100%;background:#fff;border-radius:28px;overflow:hidden;box-shadow:0 24px 64px rgba(15,23,42,.14),0 2px 10px rgba(15,23,42,.06);border:1px solid #e6eef6}}
.card-top{{height:6px;background:linear-gradient(90deg,#0f766e 0%,#2563eb 55%,#ea580c 100%)}}
.card-head{{padding:34px 40px 0;display:flex;justify-content:space-between;gap:20px;align-items:flex-start}}
.eyebrow{{font-size:12.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--teal);font-weight:800}}
h1{{margin:6px 0 0;font-size:34px;line-height:1.15;letter-spacing:-.03em;font-weight:850}}
h1 span{{background:linear-gradient(90deg,#0f172a 0%,#334155 100%);-webkit-background-clip:text;background-clip:text;color:transparent}}
.sub{{margin:10px 0 0;color:#475569;font-size:14.5px;line-height:1.6;max-width:620px}}
.badges{{display:flex;flex-direction:column;gap:10px;align-items:flex-end;flex:none}}
.badge-date{{display:inline-flex;align-items:center;gap:8px;background:#0f172a;color:#fff;border-radius:999px;padding:9px 14px;font-weight:700;font-size:13.5px;letter-spacing:.02em}}
.badge-date i{{width:8px;height:8px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 6px rgba(34,197,94,.18);display:inline-block}}
.badge-10{{display:inline-flex;align-items:center;gap:6px;background:#f1f5f9;border:1px solid #e2e8f0;color:#334155;border-radius:999px;padding:7px 12px;font-size:12.5px;font-weight:650}}
.chart-box{{margin:22px 32px 0;background:linear-gradient(180deg,#fbfdff 0%,#f8fafc 100%);border:1px solid #e6eef6;border-radius:20px;padding:14px 14px 6px}}
.chart-legend{{display:flex;gap:16px;flex-wrap:wrap;align-items:center;padding:0 8px 10px;color:#475569;font-size:12.5px}}
.dot{{width:14px;height:14px;border-radius:50%;border:2.5px solid var(--orange);background:#fff;display:inline-block}}.line{{width:18px;height:3px;border-radius:2px;background:var(--orange);display:inline-block}}
.legend-m{{width:16px;height:16px;border-radius:50%;background:var(--blue);color:#fff;display:grid;place-items:center;font-size:10px;font-weight:800}}
.legend-t{{width:16px;height:16px;border-radius:50%;background:var(--teal);color:#fff;display:grid;place-items:center;font-size:10px;font-weight:800}}
.legend-u{{width:16px;height:16px;border-radius:50%;background:#94a3b8;color:#fff;display:grid;place-items:center;font-size:10px;font-weight:800}}
.winners{{padding:18px 32px 0;display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}}
.winner{{position:relative;background:#fff;border:1.5px solid #e2e8f0;border-radius:18px;padding:16px 16px 14px;overflow:hidden}}
.winner.optimal{{border-color:#fed7aa;box-shadow:0 8px 20px rgba(234,88,12,.10)}}.winner.optimal::before{{content:"";position:absolute;left:0;right:0;top:0;height:3px;background:linear-gradient(90deg,#ea580c,#f59e0b)}}
.rank{{position:absolute;top:12px;right:12px;width:28px;height:28px;border-radius:50%;background:#0f172a;color:#fff;display:grid;place-items:center;font-size:12px;font-weight:800}}.rank.gold{{background:linear-gradient(135deg,#ea580c,#f59e0b)}}
.winner-head{{display:flex;gap:12px;align-items:center}}.avatar{{width:44px;height:44px;border-radius:50%;background:#fff;border:1.5px solid #e2e8f0;display:grid;place-items:center;overflow:hidden;flex:none;padding:6px}}.avatar img{{width:100%;height:100%;object-fit:contain}}
.winner-name{{font-weight:800;font-size:15px;line-height:1.25}}.winner-meta{{font-size:12px;color:var(--muted);display:flex;gap:6px;align-items:center;margin-top:2px}}
.tag{{display:inline-grid;place-items:center;width:16px;height:16px;border-radius:50%;color:#fff;font-size:9px;font-weight:800}}.tag.m{{background:var(--blue)}}.tag.t{{background:var(--teal)}}.tag.u{{background:#94a3b8}}
.winner-stats{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:14px;background:#f8fafc;border-radius:12px;padding:11px 12px}}
.stat label{{display:block;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#94a3b8;font-weight:700}}.stat strong{{display:block;font-size:18px;line-height:1.1;margin-top:2px;letter-spacing:-.02em}}.stat.cost strong{{color:var(--orange)}}.stat.intel strong{{color:var(--teal)}}.winner-note{{margin-top:10px;font-size:12px;color:#64748b;line-height:1.5}}
.foot{{padding:16px 32px 22px;display:flex;justify-content:space-between;gap:16px;align-items:flex-end;color:#94a3b8;font-size:11.5px;line-height:1.6;border-top:1px solid #f1f5f9;margin-top:18px}}.foot a{{color:#64748b;text-decoration:none;border-bottom:1px dashed #cbd5e1}}
.hash{{display:flex;gap:8px;flex-wrap:wrap}}.hash span{{background:#f1f5f9;border:1px solid #e2e8f0;color:#475569;border-radius:999px;padding:4px 10px;font-size:11.5px;font-weight:600}}
@media(max-width:720px){{.card-head{{flex-direction:column}}.winners{{grid-template-columns:1fr}}.chart-box{{margin-left:16px;margin-right:16px}}}}
</style></head><body><div class="shell"><p class="hint">长按 / 右键保存图片分享 · 1080px 竖版卡片 · 数据截至 {date}</p>
<div class="card" id="capture"><div class="card-top"></div>
<div class="card-head"><div><div class="eyebrow">Command GOAT · Pareto Optimal</div><h1>Command GOAT · {date} · <span>智力 × 配额成本</span> 帕累托最优</h1>
<p class="sub">纵轴 <b>AA Intelligence Index</b>（越高越好）· 横轴 <b>相对配额成本</b>（越低越好，<b>配额最多者 = 1.0</b>）<br>橙色外环与连线为帕累托最优集合 · 左上为理想方向 · {count} 模型</p></div>
<div class="badges"><div class="badge-date"><i></i> {badge_label} </div><div class="badge-10">{count} 模型 · {fcount} 帕累托最优</div></div></div>
<div class="chart-box"><div class="chart-legend">
<span style="display:inline-flex;gap:6px;align-items:center"><i class="dot"></i> 帕累托最优</span>
<span style="display:inline-flex;gap:6px;align-items:center"><i class="line"></i> 最优前沿</span>
<span style="display:inline-flex;gap:6px;align-items:center"><i class="legend-m">M</i> 多模态</span>
<span style="display:inline-flex;gap:6px;align-items:center"><i class="legend-t">T</i> 纯文字</span>
<span style="display:inline-flex;gap:6px;align-items:center"><i class="legend-u">?</i> 模态未知</span>
<span style="margin-left:auto;color:#94a3b8">对数刻度 · 基准 {base_model["model"]} ({base_model["requests_per_5h"]:,} / 5h)</span></div>
{svg_str}</div><div class="winners">{winners_html}</div>
<div class="foot"><div>数据来源：<a href="https://commandcode.ai/docs/plans/goat">Command GOAT</a> 核心两表 &amp; <a href="https://artificialanalysis.ai/leaderboards/models">AA Index</a> · 相对成本以配额最多者为 1.0<br>
生成时间 {date} · 已嵌入全部数据，无需联网 · <a href="https://github.com/Jst-Well-Dan/opencode-go-model-pareto" style="color:#0f766e;font-weight:650;text-decoration:none;border-bottom:1px dashed #99f6e4">GitHub: Jst-Well-Dan/opencode-go-model-pareto</a></div>
</div></div></div></body></html>''', frontier


def build_comparison_card(oc_quota, goat_quota, aa, icons):
    ocd = max(oc_quota["snapshots"])
    god = max(goat_quota["snapshots"])
    ocr = {norm(r["model"]): r for r in oc_quota["snapshots"][ocd]["models"]}
    gr = {norm(r["model"]): r for r in goat_quota["snapshots"][god]["models"]}
    aa_by = {}
    for rr in aa_models_for_date(aa, god):
        if rr.get("stale"):
            continue
        for k in [rr["model"], rr.get("aa_model_id")]:
            if k and norm(k):
                aa_by[norm(k)] = rr.get("intelligence")
        aa_by[norm(rr["model"].replace("-", " ").replace(".", "").lower())] = rr.get("intelligence")

    def get_iq(n, gk=None):
        g = gr.get(gk or n)
        if g and isinstance(g.get("intelligence"), (int, float)):
            return g["intelligence"]
        if n in aa_by and isinstance(aa_by[n], (int, float)):
            return aa_by[n]
        if gk and gk in aa_by and isinstance(aa_by[gk], (int, float)):
            return aa_by[gk]
        return None

    def infer_brand(m):
        low = m.lower()
        if low.startswith("grok"):
            return "grok"
        if low.startswith("glm"):
            return "zhipu"
        if "muse" in low:
            return "muse"
        if low.startswith("deepseek"):
            return "deepseek"
        if low.startswith("kimi"):
            return "kimi"
        if low.startswith("mimo"):
            return "xiaomimimo"
        if low.startswith("gpt") or "luna" in low:
            return "openai"
        return "unknown"

    rows = []
    for d in CURATED_DEFS:
        o = ocr.get(d["oc_key"])
        g = gr.get(d["goat_key"])
        if not o or not g:
            continue
        rows.append({"model": d["display"], "short": d["short"], "goat_name": g["model"], "iq": get_iq(d["oc_key"], d["goat_key"]), "oc_m": o.get("requests_per_month"), "goat_m": g.get("requests_per_month"), "goat_credit": g.get("monthly_credits"), "brand": infer_brand(d["display"])})
    rows.sort(key=lambda r: (-(r["iq"] or -1), r["model"]))
    svg_str, H = build_cmp_svg(rows, icons)
    # summary badges for winners
    date = god  # latest goat date as version
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenCode Go vs Command GOAT · 代表模型月额对比 · 分享卡片</title>
<meta property="og:title" content="OpenCode Go vs Command GOAT · 代表模型对比 · {date}">
<meta property="og:description" content="精选 {len(rows)} 个代表模型，按 AA 智商降序对比月请求额">
<style>
:root{{color-scheme:light;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--teal:#0f766e;--orange:#ea580c;--blue:#2563eb}}
*{{box-sizing:border-box}}html,body{{margin:0;background:#eef2f7}}
body{{font:14px/1.6 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink);display:flex;justify-content:center;padding:28px 16px}}
.shell{{width:min(1080px,100%)}}.hint{{text-align:center;color:#94a3b8;font-size:13px;margin:0 0 14px;letter-spacing:.02em}}
.card{{width:1080px;max-width:100%;background:#fff;border-radius:28px;overflow:hidden;box-shadow:0 24px 64px rgba(15,23,42,.14),0 2px 10px rgba(15,23,42,.06);border:1px solid #e6eef6}}
.card-top{{height:6px;background:linear-gradient(90deg,#0f766e 0%,#2563eb 55%,#ea580c 100%)}}
.card-head{{padding:34px 40px 0;display:flex;justify-content:space-between;gap:20px;align-items:flex-start}}
.eyebrow{{font-size:12.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--teal);font-weight:800}}
h1{{margin:6px 0 0;font-size:30px;line-height:1.15;letter-spacing:-.03em;font-weight:850}}
h1 span{{background:linear-gradient(90deg,#0f172a 0%,#334155 100%);-webkit-background-clip:text;background-clip:text;color:transparent}}
.sub{{margin:10px 0 0;color:#475569;font-size:13.5px;line-height:1.6;max-width:640px}}
.badges{{display:flex;flex-direction:column;gap:10px;align-items:flex-end;flex:none}}
.badge-date{{display:inline-flex;align-items:center;gap:8px;background:#0f172a;color:#fff;border-radius:999px;padding:9px 14px;font-weight:700;font-size:13.5px;letter-spacing:.02em}}
.badge-date i{{width:8px;height:8px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 6px rgba(34,197,94,.18);display:inline-block}}
.badge-10{{display:inline-flex;align-items:center;gap:6px;background:#f1f5f9;border:1px solid #e2e8f0;color:#334155;border-radius:999px;padding:7px 12px;font-size:12.5px;font-weight:650}}
.chart-box{{margin:22px 32px 0;background:linear-gradient(180deg,#fbfdff 0%,#f8fafc 100%);border:1px solid #e6eef6;border-radius:20px;padding:14px 14px 6px}}
.chart-legend{{display:flex;gap:16px;flex-wrap:wrap;align-items:center;padding:0 8px 10px;color:#475569;font-size:12.5px}}
.dot-oc{{width:10px;height:10px;border-radius:50%;background:#2563eb;display:inline-block;border:1.5px solid #fff;box-shadow:0 0 0 1px #cbd5e1}}
.dot-goat{{width:10px;height:10px;background:#ea580c;display:inline-block;transform:rotate(45deg);border-radius:2px;border:1.5px solid #fff;box-shadow:0 0 0 1px #cbd5e1}}
.foot{{padding:16px 32px 22px;display:flex;justify-content:space-between;gap:16px;align-items:flex-end;color:#94a3b8;font-size:11.5px;line-height:1.6;border-top:1px solid #f1f5f9;margin-top:18px}}.foot a{{color:#64748b;text-decoration:none;border-bottom:1px dashed #cbd5e1}}
.hash{{display:flex;gap:8px;flex-wrap:wrap}}.hash span{{background:#f1f5f9;border:1px solid #e2e8f0;color:#475569;border-radius:999px;padding:4px 10px;font-size:11.5px;font-weight:600}}
@media(max-width:720px){{.card-head{{flex-direction:column}}.chart-box{{margin-left:16px;margin-right:16px}}}}
</style></head><body><div class="shell"><p class="hint">长按 / 右键保存图片分享 · 1080px 竖版卡片 · 数据截至 {date}</p>
<div class="card" id="capture"><div class="card-top"></div>
<div class="card-head"><div><div class="eyebrow">Selected models — ranked by intelligence</div><h1>OpenCode Go vs Command GOAT · <span>代表模型月额对比</span></h1>
<p class="sub">精选 <b>{len(rows)} 个代表模型</b>（帕累托前沿 ∪ DeepSeek 全部 ∪ GPT/MiMo/Kimi），<b>按 AA 智商从高到低</b> · 每行 <span style="color:#2563eb;font-weight:700">● OC</span> vs <span style="color:#ea580c;font-weight:700">◆ GOAT</span> 月请求数（对数刻度），右端为赢家与幅度</p></div>
<div class="badges"><div class="badge-date"><i></i> {date} </div><div class="badge-10">{len(rows)} 模型 · 哑铃对比</div></div></div>
<div class="chart-box"><div class="chart-legend">
<span style="display:inline-flex;gap:6px;align-items:center"><i class="dot-oc"></i> OpenCode Go</span>
<span style="display:inline-flex;gap:6px;align-items:center"><i class="dot-goat"></i> Command GOAT</span>
<span style="margin-left:auto;color:#94a3b8">对数刻度 · 按智商降序</span></div>
{svg_str}</div>
<div class="foot"><div>数据来源：<a href="https://opencode.ai/console/go">OpenCode Go</a> 用量快照 &amp; <a href="https://commandcode.ai/docs/plans/goat">GOAT</a> 核心两表 &amp; <a href="https://artificialanalysis.ai/leaderboards/models">AA Index</a> · 对数刻度；GOAT 月档位 $20~$70，OC 固定 $15/30/60<br>
生成时间 {date} · 已嵌入全部数据，无需联网 · <a href="https://github.com/Jst-Well-Dan/opencode-go-model-pareto" style="color:#0f766e;font-weight:650;text-decoration:none;border-bottom:1px dashed #99f6e4">GitHub: Jst-Well-Dan/opencode-go-model-pareto</a></div>
</div></div></div></body></html>''', rows


def html_to_cropped_png(html_str: str, output_path: Path):
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(html_str)
        tmp = Path(f.name)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1140, "height": 2400})
            page.goto(tmp.absolute().as_uri())
            page.wait_for_timeout(800)
            page.locator("#capture").screenshot(path=str(output_path))
            browser.close()
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Generate share cards as cropped PNGs (latest snapshot only)")
    parser.add_argument("--keep-html", action="store_true", help="保留中间 HTML 文件到输出目录供调试")
    parser.add_argument("--no-image", action="store_true", help="仅生成 HTML，不截图")
    parser.add_argument("--type", choices=["oc", "goat", "cmp", "all"], default="oc", help="生成类型，默认 oc（只出分享用的 OC 卡片；goat/cmp 需显式指定）")
    parser.add_argument("--metric", choices=METRIC_ORDER + ["all"], default="all", help="OC 卡片口径，默认 all（AA + LMArena + AIHOT 三张）")
    parser.add_argument("--outdir", type=Path, default=None, help="输出目录，默认 cards/<最新日期>/")
    args = parser.parse_args()

    quota = json.loads((ROOT / "data" / "snapshots" / "quota-snapshots.json").read_text(encoding="utf-8"))
    goat_quota = json.loads((ROOT / "data" / "snapshots" / "goat-snapshots.json").read_text(encoding="utf-8"))
    aa = json.loads((ROOT / "data" / "snapshots" / "aa-scores.json").read_text(encoding="utf-8"))
    icons = load_icons()

    latest_oc = max(quota["snapshots"])
    latest_goat = max(goat_quota["snapshots"])
    metrics = METRIC_ORDER if args.metric == "all" else [args.metric]

    cards_dir = args.outdir or (ROOT / "cards" / latest_oc)
    cards_dir.mkdir(parents=True, exist_ok=True)

    targets = []
    if args.type in ("oc", "all"):
        targets.append("oc")
    if args.type in ("goat", "all"):
        targets.append("goat")
    if args.type in ("cmp", "all"):
        targets.append("cmp")

    html_map = {}
    if "oc" in targets:
        for metric in metrics:
            mdoc = load_metric_doc(metric)
            if mdoc is None:
                print(f"跳过 OC-{metric}：缺少 {METRIC_DEFS[metric]['path'].name}")
                continue
            html_oc, frontier_oc = build_oc_card(latest_oc, quota, metric, mdoc, icons)
            out_png = cards_dir / f"opencode-card-{latest_oc}-{metric}.png"
            print(f"OC {metric} {latest_oc}: {len(frontier_oc)} 帕累托最优 {[f['model'] for f in frontier_oc]}")
            if args.keep_html or args.no_image:
                (cards_dir / f"opencode-card-{latest_oc}-{metric}.html").write_text(html_oc, encoding="utf-8")
            if not args.no_image:
                html_map[f"oc-{metric}"] = (html_oc, out_png)
    if "goat" in targets:
        html_goat, frontier_goat = build_goat_card(latest_goat, goat_quota, aa, icons)
        print(f"GOAT {latest_goat}: {len(frontier_goat)} 帕累托最优 {[f['model'] for f in frontier_goat]}")
        if args.keep_html or args.no_image:
            (cards_dir / f"goat-card-{latest_goat}.html").write_text(html_goat, encoding="utf-8")
        if not args.no_image:
            html_map["goat"] = (html_goat, cards_dir / f"goat-card-{latest_goat}.png")
    if "cmp" in targets:
        html_cmp, rows_cmp = build_comparison_card(quota, goat_quota, aa, icons)
        print(f"CMP {len(rows_cmp)} models")
        if args.keep_html or args.no_image:
            (cards_dir / f"comparison-card-{latest_goat}.html").write_text(html_cmp, encoding="utf-8")
        if not args.no_image:
            html_map["cmp"] = (html_cmp, cards_dir / f"comparison-card-{latest_goat}.png")

    if args.no_image:
        print(f"Done (no-image). HTMLs in {cards_dir}")
        return

    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        print("Playwright 未安装，跳过截图。请执行: pip install playwright && playwright install chromium")
        print(f"已生成 HTML 到 {cards_dir}，可手动截图；或安装后重跑本脚本直接出图。")
        return

    for key in targets:
        if key not in html_map:
            for k in [k for k in html_map if k.startswith(key + "-")]:
                html_to_cropped_png(*html_map[k])
                print(f"Screenshotted {html_map[k][1].name}")
            continue
        html_to_cropped_png(*html_map[key])
        print(f"Screenshotted {html_map[key][1].name}")

    if not args.keep_html:
        for p in cards_dir.glob("*.html"):
            p.unlink(missing_ok=True)
        print("已清理中间 HTML，仅保留 *.png")

    print(f"Done. Cards in {cards_dir} -> {[p.name for p in sorted(cards_dir.glob('*.png'))]}")


if __name__ == "__main__":
    main()

if __name__ == "__main__":
    main()
