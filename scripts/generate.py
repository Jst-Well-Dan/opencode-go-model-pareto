#!/usr/bin/env python3
"""生成器：生成 index.html（OpenCode Go 帕累托单页）

Usage:
    python scripts/generate.py              # 生成 index.html
    python scripts/generate.py --all        # 同上（兼容旧 --all 调用）
    python scripts/generate.py --output index.html --template template/xxx.html

仅保留单一输出（index.html，无别名文件）。Command GOAT / 对比页已冻结为
独立存档页 goat-compare-archive.html，不再由此生成；
相关旧代码备份在 archive/ 目录。
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "template" / "opencode-go-model-pareto.template.html"
OC_QUOTA = ROOT / "data" / "snapshots" / "quota-snapshots.json"
AA_PATH = ROOT / "data" / "snapshots" / "aa-scores.json"
LMARENA_PATH = ROOT / "data" / "snapshots" / "lmarena-scores.json"
AIHOT_PATH = ROOT / "data" / "snapshots" / "aihot-scores.json"
OUTPUT = ROOT / "index.html"

def _load_json_strict(path: Path, name: str):
    if not path.exists():
        raise RuntimeError(f"missing required data file {path} ({name}) — 需在 data/ 下提供该 json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise RuntimeError(f"failed to load {path}: {e}")

# 注册表（data/model-meta.json）
MODEL_META = _load_json_strict(ROOT / "data" / "registry" / "model-meta.json", "model-meta")
ICONS_DATA = _load_json_strict(ROOT / "data" / "registry" / "icons.json", "icons")

def _get_model_meta_strict(m: str) -> dict[str, str]:
    if m not in MODEL_META:
        raise RuntimeError(f"model {m!r} not found in data/model-meta.json — 请在该文件中追加 {{\"brand\": ..., \"modality\": \"多模态/纯文字/未知\"}}")
    v = MODEL_META[m]
    if not isinstance(v, dict) or "brand" not in v or "modality" not in v:
        raise RuntimeError(f"data/model-meta.json entry for {m!r} malformed: {v}")
    if v["modality"] not in ("多模态", "纯文字", "未知"):
        raise RuntimeError(f"data/model-meta.json modality for {m!r} must be 多模态/纯文字/未知, got {v['modality']}")
    return v

def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _clean_tick(v: float) -> float:
    return float(f"{v:.9g}")


def _log_ticks(lo: float, hi: float) -> list:
    """定义域内的 1-2-5 对数刻度。"""
    out = []
    for exp in range(math.floor(math.log10(lo)) - 1, math.ceil(math.log10(hi)) + 2):
        for m in (1, 2, 5):
            v = _clean_tick(m * 10 ** exp)
            if lo * (1 - 1e-9) <= v <= hi * (1 + 1e-9):
                out.append(v)
    return sorted(set(out))


def generate(template_path: Path, oc_quota_path: Path, aa_path: Path, output_path: Path, lmarena_path: Path = LMARENA_PATH, aihot_path: Path = AIHOT_PATH) -> None:
    tpl = template_path.read_text(encoding="utf-8")
    oc_doc = load(oc_quota_path)
    aa_doc = load(aa_path)
    try:
        lm_doc = load(lmarena_path)
        lm_snapshots_raw = lm_doc.get("snapshots") if isinstance(lm_doc, dict) else None
    except Exception:
        lm_snapshots_raw = None
    try:
        aihot_doc = load(aihot_path)
        aihot_snapshots_raw = aihot_doc.get("snapshots") if isinstance(aihot_doc, dict) else None
    except Exception:
        aihot_snapshots_raw = None
    aa_snapshots = aa_doc.get("snapshots")
    if not isinstance(aa_snapshots, dict):
        legacy_date = str(aa_doc.get("last_fetched_at", ""))[:10]
        aa_snapshots = {legacy_date: {"models": aa_doc.get("models", [])}}
    aa_dates = sorted(aa_snapshots)

    def aa_rows_for_date(day):
        candidates = [d for d in aa_dates if d <= day]
        chosen = max(candidates) if candidates else aa_dates[0]
        return aa_snapshots[chosen].get("models", [])

    lm_dates = sorted(lm_snapshots_raw) if isinstance(lm_snapshots_raw, dict) and lm_snapshots_raw else []

    def lm_rows_for_date(day):
        if not lm_dates:
            return []
        candidates = [d for d in lm_dates if d <= day]
        if not candidates:
            return []  # LMArena 快照起始日之前的日期不回填当日分，避免误导
        return lm_snapshots_raw[max(candidates)].get("models", [])

    aihot_dates = sorted(aihot_snapshots_raw) if isinstance(aihot_snapshots_raw, dict) and aihot_snapshots_raw else []

    def aihot_rows_for_date(day):
        if not aihot_dates:
            return []
        candidates = [d for d in aihot_dates if d <= day]
        if not candidates:
            return []  # AIHOT 快照起始日之前的日期不回填，避免误导
        return aihot_snapshots_raw[max(candidates)].get("models", [])

    style_m = re.search(r"<style>(.*?)</style>", tpl, re.S)
    STYLE = style_m.group(1) if style_m else ""
    # 图标来自 data/icons.json（严格模式，缺失已在顶部报错）
    ICONS_OBJ = json.dumps(ICONS_DATA, ensure_ascii=False)

    import math

    def build_oc_payload():
        snapshots = oc_doc["snapshots"]
        dates = sorted(snapshots, reverse=True)
        first_rows = snapshots[dates[0]]["models"]
        model_order = [r["model"] for r in first_rows]
        allm = set(model_order)
        for d in dates[1:]:
            for r in snapshots[d].get("models", []):
                m = r.get("model")
                if m and m not in allm:
                    model_order.append(m)
                    allm.add(m)
        valid = [r.get("requests_per_5h") for r in first_rows if isinstance(r.get("requests_per_5h"), int)]
        live_ref = max(valid)
        def score_rows(day):
            return {r["model"]: r for r in aa_rows_for_date(day)}

        def axis_range(values):
            ints = [v for v in values if isinstance(v, (int, float))]
            y_min = max(0, math.floor(min(ints) - 2))
            y_max = math.ceil(max(ints) + 2)
            if y_max - y_min < 12:
                y_min = max(0, y_min - 4)
                y_max += 4
            return y_min, y_max

        def lm_axis_range(values):
            """LMArena Agent win-share 专用：允许负值，0.05 网格向外取整。"""
            vals = [v for v in values if isinstance(v, (int, float))]
            lo = math.floor((min(vals) - 0.02) * 20) / 20
            hi = math.ceil((max(vals) + 0.02) * 20) / 20
            if hi - lo < 0.1:
                mid = (lo + hi) / 2
                lo, hi = mid - 0.05, mid + 0.05
            return round(lo, 4), round(hi, 4)

        def lm_ticks(lo, hi):
            out = []
            v = math.ceil(lo * 20 - 1e-9) / 20
            while v <= hi + 1e-9:
                out.append(round(v, 2))
                v = round(v + 0.05, 10)
            return out

        score_snapshots = {}
        y_ranges = {}
        y_ticks_snapshots = {}
        lm_score_snapshots = {}
        lm_meta_snapshots = {}
        aa_meta_snapshots = {}
        lm_y_ranges = {}
        lm_y_ticks_snapshots = {}
        aihot_score_snapshots = {}
        aihot_meta_snapshots = {}
        aihot_y_ranges = {}
        aihot_y_ticks_snapshots = {}
        # 「仅新鲜分」纵轴范围：主图默认隐藏旧口径点时使用（与全量范围并存，开关切换）
        aa_fresh_y_ranges = {}
        aa_fresh_y_ticks_snapshots = {}
        lm_fresh_y_ranges = {}
        lm_fresh_y_ticks_snapshots = {}
        aihot_fresh_y_ranges = {}
        aihot_fresh_y_ticks_snapshots = {}
        for d in dates:
            by = score_rows(d)
            values = [by.get(m, {}).get("intelligence") for m in model_order]
            score_snapshots[d] = values
            lo, hi = axis_range(values)
            y_ranges[d] = [lo, hi]
            y_ticks_snapshots[d] = list(range(lo, hi + 1, 4))
            aa_fresh_ints = [by.get(m, {}).get("intelligence") for m in model_order if not by.get(m, {}).get("stale")]
            aa_fresh_ints = [v for v in aa_fresh_ints if isinstance(v, (int, float))]
            flo, fhi = axis_range(aa_fresh_ints) if aa_fresh_ints else (lo, hi)
            aa_fresh_y_ranges[d] = [flo, fhi]
            aa_fresh_y_ticks_snapshots[d] = list(range(flo, fhi + 1, 4))
            lm_by = {r["model"]: r for r in lm_rows_for_date(d)}
            lm_values = [lm_by.get(m, {}).get("rating") for m in model_order]
            lm_score_snapshots[d] = lm_values
            lm_meta_snapshots[d] = [{"stale": bool(lm_by.get(m, {}).get("stale")), "asof": lm_by.get(m, {}).get("asof")} for m in model_order]
            aa_meta_snapshots[d] = [{"stale": bool(by.get(m, {}).get("stale")), "asof": by.get(m, {}).get("asof")} for m in model_order]
            lm_ints = [v for v in lm_values if isinstance(v, (int, float))]
            if lm_ints:
                lm_lo, lm_hi = lm_axis_range(lm_ints)
            else:
                lm_lo, lm_hi = -0.2, 0.15
            lm_y_ranges[d] = [lm_lo, lm_hi]
            lm_y_ticks_snapshots[d] = lm_ticks(lm_lo, lm_hi)
            lm_fresh_ints = [lm_by.get(m, {}).get("rating") for m in model_order if not lm_by.get(m, {}).get("stale")]
            lm_fresh_ints = [v for v in lm_fresh_ints if isinstance(v, (int, float))]
            flm_lo, flm_hi = lm_axis_range(lm_fresh_ints) if lm_fresh_ints else (lm_lo, lm_hi)
            lm_fresh_y_ranges[d] = [flm_lo, flm_hi]
            lm_fresh_y_ticks_snapshots[d] = lm_ticks(flm_lo, flm_hi)
            aihot_by = {r["model"]: r for r in aihot_rows_for_date(d)}
            aihot_values = [aihot_by.get(m, {}).get("score") for m in model_order]
            aihot_score_snapshots[d] = aihot_values
            aihot_meta_snapshots[d] = [
                {"stale": bool(aihot_by.get(m, {}).get("stale")), "asof": aihot_by.get(m, {}).get("asof"),
                 "coverage": aihot_by.get(m, {}).get("coverage"), "rank": aihot_by.get(m, {}).get("rank")}
                for m in model_order
            ]
            aihot_ints = [v for v in aihot_values if isinstance(v, (int, float))]
            a_lo, a_hi = axis_range(aihot_ints) if aihot_ints else (50, 80)
            aihot_y_ranges[d] = [a_lo, a_hi]
            aihot_y_ticks_snapshots[d] = list(range(a_lo, a_hi + 1, 4))
            aihot_fresh_ints = [aihot_by.get(m, {}).get("score") for m in model_order if not aihot_by.get(m, {}).get("stale")]
            aihot_fresh_ints = [v for v in aihot_fresh_ints if isinstance(v, (int, float))]
            fa_lo, fa_hi = axis_range(aihot_fresh_ints) if aihot_fresh_ints else (a_lo, a_hi)
            aihot_fresh_y_ranges[d] = [fa_lo, fa_hi]
            aihot_fresh_y_ticks_snapshots[d] = list(range(fa_lo, fa_hi + 1, 4))
        y_min, y_max = y_ranges[dates[0]]
        lm_y_min, lm_y_max = lm_y_ranges[dates[0]]
        lm_y_ticks = lm_y_ticks_snapshots[dates[0]]
        aihot_y_min, aihot_y_max = aihot_y_ranges[dates[0]]
        aihot_y_ticks = aihot_y_ticks_snapshots[dates[0]]
        latest_scores = score_rows(dates[0])
        n_stale = sum(1 for r in latest_scores.values() if r.get("stale") and isinstance(r.get("intelligence"), (int, float)))
        n_fresh = sum(1 for r in latest_scores.values() if isinstance(r.get("intelligence"), (int, float)) and not r.get("stale"))
        aa_cut = max((r.get("asof") for r in latest_scores.values() if r.get("stale") and r.get("asof")), default=None)
        aa_note = (
            f"AA 免费档现仅覆盖 {n_fresh} 个模型的智力指数；{n_stale} 个模型未返回当前口径分值（默认不显示，勾选「显示旧口径」可查看灰虚线圈；旧口径最后已知分值截至 {aa_cut}，不参与帕累托计算）。"
            f"AA 于 {aa_cut} 后重算过指数口径，跨日期对比请以最新日期为准。"
            if n_stale and aa_cut
            else ""
        )
        base_data = [{"model": m, "intelligence": latest_scores.get(m, {}).get("intelligence"), **_get_model_meta_strict(m)} for m in model_order]
        quota_snapshots = {}
        for d in dates:
            rows_by = {r["model"]: r for r in snapshots[d].get("models", [])}
            normed = []
            for m in model_order:
                r = rows_by.get(m)
                if not r:
                    normed.append({"requests": None, "weekly": None, "monthly": None, "absent": True, "note": None})
                else:
                    normed.append({"requests": r.get("requests_per_5h"), "weekly": r.get("requests_per_week"), "monthly": r.get("requests_per_month"), "note": r.get("note")})
            quota_snapshots[d] = normed
        # 横轴 = 每 5 小时请求数（官网原始量纲，对数刻度，越多越好）：
        # 定义域取全部日期所有快照的并集并留一点余量，切日期时点的位移只反映真实配额变化，
        # 不再掺「归一化基准」这层中间量（旧的 legacy/pinned/adaptive 三套归一化随之退休）。
        all_requests = [q["requests"] for d in dates for q in quota_snapshots[d] if isinstance(q.get("requests"), int)]
        if not all_requests:
            raise ValueError("quota snapshots 里没有可用的 requests_per_5h，无法确定横轴定义域")
        x_lo, x_hi = min(all_requests) / 1.3, max(all_requests) * 1.35
        x_config = {"lo": round(x_lo, 2), "hi": round(x_hi, 2), "ticks": _log_ticks(x_lo, x_hi)}
        y_ticks = y_ticks_snapshots[dates[0]]

        def make_opts():
            opts = []
            for i, d in enumerate(dates):
                raw = snapshots[d].get("label", "")
                label = "今日" if i == 0 and raw in ("", "今日", "历史") else ("" if raw in ("今日", "历史") else raw)
                suffix = f" · {label}" if label else ""
                sel = " selected" if i == 0 else ""
                opts.append(f'<option value="{html.escape(d, quote=True)}"{sel}>{html.escape(d + suffix)}</option>')
            return "".join(opts)

        return dict(y_min=y_min, y_max=y_max, base_data=base_data, quota_snapshots=quota_snapshots, score_snapshots=score_snapshots, y_ranges=y_ranges, y_ticks_snapshots=y_ticks_snapshots, dates=dates, y_ticks=y_ticks, date_opts=make_opts(), x_config=x_config, lm_score_snapshots=lm_score_snapshots, lm_y_ranges=lm_y_ranges, lm_y_ticks_snapshots=lm_y_ticks_snapshots, lm_y_min=lm_y_min, lm_y_max=lm_y_max, lm_y_ticks=lm_y_ticks, lm_available=bool(lm_dates), lm_meta_snapshots=lm_meta_snapshots, aa_meta_snapshots=aa_meta_snapshots, aa_note=aa_note,
                     aihot_score_snapshots=aihot_score_snapshots, aihot_meta_snapshots=aihot_meta_snapshots, aihot_y_ranges=aihot_y_ranges,
                     aihot_y_ticks_snapshots=aihot_y_ticks_snapshots, aihot_y_min=aihot_y_min, aihot_y_max=aihot_y_max,
                     aihot_y_ticks=aihot_y_ticks, aihot_available=bool(aihot_dates),
                     aa_fresh_y_ranges=aa_fresh_y_ranges, aa_fresh_y_ticks_snapshots=aa_fresh_y_ticks_snapshots,
                     lm_fresh_y_ranges=lm_fresh_y_ranges, lm_fresh_y_ticks_snapshots=lm_fresh_y_ticks_snapshots,
                     aihot_fresh_y_ranges=aihot_fresh_y_ranges, aihot_fresh_y_ticks_snapshots=aihot_fresh_y_ticks_snapshots)

    oc_payload = build_oc_payload()



    EXTRA_CSS = """
.site-header--centered{position:relative;display:flex;flex-direction:column;align-items:center;text-align:center;padding:28px 20px 18px;gap:0}
.site-header--centered h1{max-width:860px;margin:0 auto;text-align:center;text-wrap:balance;word-break:keep-all;overflow-wrap:normal}
.site-header--centered .lead{max-width:780px;margin:12px auto 0;text-align:center}
.nowrap{white-space:nowrap}
.site-header--centered .header-actions{position:static;margin:16px auto 0;display:flex;justify-content:center;align-items:center;gap:4px;flex-wrap:wrap;background:#fff;border:1px solid #e3e9f0;border-radius:999px;padding:6px 10px;box-shadow:0 4px 14px rgba(30,41,59,.06);max-width:100%}
.links-label{font-size:.78rem;color:var(--muted);font-weight:650;padding:0 6px 0 8px;white-space:nowrap}
.links-divider{width:1px;height:20px;background:#e2e8f0;margin:0 4px;flex:none}
.site-header--centered .header-actions .github-link{border-color:transparent}
.site-header--centered .header-actions .github-link.src{border-color:transparent}
@media(max-width:900px){.site-header--centered .header-actions{border-radius:18px;padding:8px}.links-label{width:100%;text-align:center;padding:2px 0 4px}.links-divider{display:none}}
.github-link.src{color:#0f766e;border-color:#a7f3d0}.github-link.src:hover{background:#f0fdfa;border-color:#5eead4;color:#0b5f59}
.foot a.src-link{color:#0f766e;font-weight:650;text-decoration:none;border-bottom:1px dashed #5eead4}.foot a.src-link:hover{background:#f0fdfa;border-bottom-style:solid}
.filter-panel{border:1.5px solid #0f766e;border-radius:12px;background:#fff;margin:12px 22px 0;box-shadow:0 4px 14px rgba(15,118,110,.12)}
.filter-summary{cursor:pointer;list-style:none;display:flex;gap:12px;align-items:center;padding:12px 16px 12px 0;font-size:.95rem}
.filter-summary::-webkit-details-marker{display:none}
.filter-summary .bar-accent{width:5px;align-self:stretch;border-radius:0 4px 4px 0;background:var(--teal);flex:none}
.filter-summary .bar-icon{width:30px;height:30px;border-radius:9px;background:#f0fdfa;border:1px solid #a7f3d0;display:grid;place-items:center;flex:none}
.filter-summary .bar-icon svg{width:16px;height:16px;stroke:#0f766e}
.filter-summary .bar-sub{color:var(--muted);font-size:.82rem}
.filter-summary .pill{font-size:.78rem;font-weight:700;border-radius:999px;padding:2px 11px;background:#f1f5f9;color:#475569;font-variant-numeric:tabular-nums}
.filter-summary .pill.alert{background:#fff7ed;color:#c2410c;border:1px solid #fed7aa}
.filter-summary .sum-chev{margin-left:auto;color:var(--teal);font-weight:800;font-size:1.05rem;transition:transform .15s}
.filter-panel[open] .sum-chev{transform:rotate(180deg)}
.filter-inner{padding:12px 16px 14px;border-top:1px solid #eef2f7}
.filter-inner .toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.filter-inner .toolbar .count{font-size:.82rem;color:var(--muted);margin-left:auto;font-variant-numeric:tabular-nums}
.filter-inner .search{font:inherit;padding:6px 12px;border:1px solid #cbd5e1;border-radius:8px;background:#fff}
.filter-inner .groups{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px}
.filter-inner .groups details{border:1px solid #e2e8f0;border-radius:10px;background:#fff;padding:8px 10px}
.filter-inner .groups summary{cursor:pointer;font-weight:700;font-size:.86rem}
.filter-inner .groups label{display:flex;gap:8px;align-items:center;padding:4px 2px;font-size:.85rem;cursor:pointer;border-radius:6px}
.filter-inner .groups label:hover{background:#f1f5f9}
.filter-inner input[type=checkbox]{accent-color:var(--teal);width:16px;height:16px}
.filter-inner .brand-bulk{display:flex;gap:6px;margin:6px 0 4px}
.filter-inner .brand-bulk button{font-size:.75rem;padding:2px 8px}
.filter-summary:focus-visible,.filter-inner .groups summary:focus-visible{outline:3px solid #f59e0b;outline-offset:2px}
.point.stale .avatar-bg{stroke:#94a3b8;stroke-width:2.5;stroke-dasharray:5 3}
.point.stale{opacity:.92}
.filter-panel{position:relative;z-index:1}
.chart-wrap{position:relative;z-index:2}
.tooltip.tip-below{transform:translate(-50%,16px)}
.axis-ref{cursor:pointer}
.axis-ref:focus{outline:none}
.axis-ref:focus .ref-avatar-bg{stroke:#0f766e;stroke-width:2}
"""




    oc_opts = oc_payload["date_opts"]
    html_out = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenCode Go · 模型额度全景</title>
<style>
{STYLE}
{EXTRA_CSS}
</style>
</head>
<body>
<main>
<header class="site-header--centered">
  <div>
    <h1>OpenCode Go · <span class="nowrap">模型额度全景</span></h1>
    <p class="lead">智力 × 每 5 小时请求数。右上更强、更划算，点色点看详情。</p>
  </div>
  <div class="header-actions"><span class="links-label">源码与榜单</span><a class="github-link" href="https://github.com/Jst-Well-Dan/opencode-go-model-pareto" target="_blank" rel="noopener" aria-label="GitHub repository"><svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg><span>GitHub</span></a><span class="links-divider" aria-hidden="true"></span><a class="github-link src" href="https://artificialanalysis.ai/leaderboards/models" target="_blank" rel="noopener" title="Artificial Analysis · Intelligence Index 榜单"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M6.5 3.5h-3v9h9v-3"/><path d="M9.75 2.5h3.75v3.75"/><path d="M13.5 2.5 8.25 7.75"/></svg><span>AA 榜单</span></a><a class="github-link src" href="https://arena.ai/leaderboard/agent" target="_blank" rel="noopener" title="LMArena Agent 排行榜（arena.ai）"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M6.5 3.5h-3v9h9v-3"/><path d="M9.75 2.5h3.75v3.75"/><path d="M13.5 2.5 8.25 7.75"/></svg><span>LMArena</span></a><a class="github-link src" href="https://aihot.news/leaderboard" target="_blank" rel="noopener" title="AIHOT 模型榜（第三方评测综合分，仅前 30 名）"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M6.5 3.5h-3v9h9v-3"/><path d="M9.75 2.5h3.75v3.75"/><path d="M13.5 2.5 8.25 7.75"/></svg><span>AIHOT 榜</span></a><a class="github-link src" href="https://opencode.ai/console/go" target="_blank" rel="noopener" title="OpenCode Go 官方额度（Est. requests / 5 hr 与月度额度）"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M6.5 3.5h-3v9h9v-3"/><path d="M9.75 2.5h3.75v3.75"/><path d="M13.5 2.5 8.25 7.75"/></svg><span>Go 额度</span></a></div>
</header>

<!-- OC Pareto -->
<section id="tab-oc">
<section class="panel" aria-labelledby="chart-title-oc">
<div class="chart-head"><div><div class="chart-title" id="chart-title-oc">模型效能分布 <span style="font-weight:600;color:#64748b">· 右上更强更划算</span></div></div><div class="controls"><div class="control-group"><label for="dateSelect-oc">数据日期</label><select id="dateSelect-oc">{oc_opts}</select></div><div class="control-group"><span>智力指标</span><button id="metricAA-oc" class="active" type="button" aria-pressed="true">AA智力</button><button id="metricLM-oc" type="button" aria-pressed="false">LMArena</button><button id="metricAIHOT-oc" type="button" aria-pressed="false">AIHOT</button></div><div class="control-group"><label for="showStale-oc"><input type="checkbox" id="showStale-oc" style="vertical-align:-2px"> 显示旧口径</label></div></div></div>
<div class="timeline" id="timeline-oc"><button id="prevBtn-oc" class="pill" type="button">◀</button><input type="range" id="dateRange-oc"><button id="nextBtn-oc" class="pill" type="button">▶</button><span class="date-chip" id="dateChip-oc"></span></div>
<div class="legend"><span class="legend-key"><i class="ring-key"></i><i class="line-key"></i>橙色：帕累托最优</span><span class="legend-key"><i class="badge-key multi">M</i>多模态</span><span class="legend-key"><i class="badge-key text">T</i>纯文字</span><span class="legend-key"><i class="badge-key unknown">?</i>模态未知（AA 未收录）</span><span class="legend-key"><i class="ref-key"></i>虚线头像：无当前指标分</span><span class="legend-key"><i class="ref-key"></i>灰虚线圈：旧口径 / 未返回（默认不显示，勾选「显示旧口径」查看；不参与帕累托计算）</span></div>
<details class="filter-panel" id="filterPanel-oc"><summary class="filter-summary" id="filterSummary-oc"><span class="bar-accent"></span><span class="bar-icon"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M2 3h12l-4.5 5.2V12l-3 1.5V8.2L2 3z"/></svg></span><b>模型筛选</b><span class="bar-sub">按公司分组</span><span class="pill" id="filterCount-oc"></span><span class="sum-chev">▾</span></summary><div class="filter-inner"><div class="toolbar"><button id="filterAll-oc" type="button">全选</button><button id="filterReset-oc" type="button">重置</button><input class="search" id="filterSearch-oc" placeholder="搜索模型，如 muse…"><span class="count" id="filterCountInner-oc"></span></div><div class="groups" id="filterGroups-oc"></div></div></details>
<div class="chart-wrap" id="chartWrap-oc"><svg class="chart" id="chart-oc" viewBox="0 0 1080 560" role="img"><title>智力指数与每 5 小时请求数散点图</title></svg><div class="tooltip" id="tooltip-oc" role="status" aria-live="polite"></div></div>
</section>
<div class="below">
<section class="panel summary"><h2>帕累托最优解（按每 5 小时配额由多到少）</h2><div class="cards" id="cards-oc"></div></section>
<aside class="panel missing" id="missingPanel-oc"><h2>缺失数据</h2><div class="missing-row" id="missingRow-oc"></div><p id="missingNote-oc">AA Index 截至 <strong id="missingDate-oc"></strong> 无匹配，智力指数为空（横轴虚线头像为其配额位置）；指标补齐后方可判断是否最优。</p></aside>
</div>
<p class="foot">数据：<a class="src-link" href="https://opencode.ai/console/go" target="_blank" rel="noopener">Go 用量快照</a> · <a class="src-link" href="https://artificialanalysis.ai/leaderboards/models" target="_blank" rel="noopener">AA Index</a> · <a class="src-link" href="https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset" target="_blank" rel="noopener">LMArena</a> · <a class="src-link" href="https://aihot.news/leaderboard" target="_blank" rel="noopener" title="AIHOT 模型榜（第三方评测综合分，仅前 30 名）">AIHOT</a>。横轴为官方估算的每 5 小时可发请求数（对数刻度，越多越划算）。{oc_payload['aa_note']}图标已嵌入，离线可用。</p>
</section>


</main>
</body>
</html>
"""

    PARETO_FACTORY = """
function createParetoChart(prefix, baseData, quotaSnapshots, scoreSnapshots, yRanges, yTicksSnapshots, yMin, yMax, yTicks, xConfig, lmScoreSnapshots, lmYRanges, lmYTicksSnapshots, lmYMin, lmYMax, lmYTicks, lmAvailable, lmMetaSnapshots, aaMetaSnapshots, aihotScoreSnapshots, aihotYRanges, aihotYTicksSnapshots, aihotYMin, aihotYMax, aihotYTicks, aihotAvailable, aihotMetaSnapshots, aaFreshYRanges, aaFreshYTicksSnapshots, lmFreshYRanges, lmFreshYTicksSnapshots, aihotFreshYRanges, aihotFreshYTicksSnapshots){
  const svg=document.getElementById("chart-"+prefix), tip=document.getElementById("tooltip-"+prefix);
  const wrap=document.getElementById("chartWrap-"+prefix);
  const dsSelect=document.getElementById("dateSelect-"+prefix), dsRange=document.getElementById("dateRange-"+prefix);
  const prevBtn=document.getElementById("prevBtn-"+prefix), nextBtn=document.getElementById("nextBtn-"+prefix), chip=document.getElementById("dateChip-"+prefix);
  const cardsEl=document.getElementById("cards-"+prefix), missingPanel=document.getElementById("missingPanel-"+prefix), missingRow=document.getElementById("missingRow-"+prefix), missingDateEl=document.getElementById("missingDate-"+prefix);
  const metricAA=document.getElementById("metricAA-"+prefix), metricLM=document.getElementById("metricLM-"+prefix), metricAIHOT=document.getElementById("metricAIHOT-"+prefix);
  const missingNote=document.getElementById("missingNote-"+prefix);
  let metric="aa";
  const METRIC_CFG={
    aa:{label:"AA Intelligence Index",short:"智力指数",fmt:v=>v.toFixed(1)},
    lm:{label:"LMArena agent score",short:"Agent分",fmt:v=>(v>0?"+":"")+v.toFixed(4)},
    aihot:{label:"AIHOT 评分（综合榜）",short:"AIHOT 分",fmt:v=>v.toFixed(1)}
  };
  const metricCfg=()=>METRIC_CFG[metric]||METRIC_CFG.aa;
  const metricLabel=()=>metricCfg().label;
  const metricShort=()=>metricCfg().short;
  const fmtV=v=>metricCfg().fmt(v);
  let activeYMin=yMin, activeYMax=yMax, activeYTicks=yTicks, activeXMin=1, activeXMax=2, activeXTicks=[];
  const modalityMeta={"多模态":{mark:"M",cls:"multi"},"纯文字":{mark:"T",cls:"text"},"未知":{mark:"?",cls:"unknown"}};
  const icons=""" + ICONS_OBJ + """;
  const NS="http://www.w3.org/2000/svg", W=1080, H=560, M={l:75,r:35,t:42,b:72};
  function x(v){const t=(Math.log10(v)-Math.log10(activeXMin))/(Math.log10(activeXMax)-Math.log10(activeXMin));return M.l+t*(W-M.l-M.r);}
  function fmtReq(v){return v>=1000?(v%1000===0?(v/1000)+"k":(v/1000).toFixed(1)+"k"):String(v);}
  function y(v){return H-M.b-(v-activeYMin)/(activeYMax-activeYMin)*(H-M.t-M.b);}
  function node(tag,attrs={},text=""){const el=document.createElementNS(NS,tag);Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,v));if(text)el.textContent=text;return el;}
  function buildDataset(scoreSnap){return Object.fromEntries(Object.keys(quotaSnapshots).map(d=>[d,quotaSnapshots[d].map((q,i)=>({...baseData[i],intelligence:scoreSnap[d][i],requests:q.requests,weekly:q.weekly,monthly:q.monthly,note:q.note||null,pareto:null,absent:!!q.absent}))]));}
  const datasetsAA=buildDataset(scoreSnapshots), datasetsLM=buildDataset(lmScoreSnapshots||{}), datasetsAIHOT=buildDataset(aihotScoreSnapshots||{});
  Object.keys(datasetsLM).forEach(d=>{datasetsLM[d].forEach((pt,i)=>{const m=(lmMetaSnapshots&&lmMetaSnapshots[d]&&lmMetaSnapshots[d][i])||{};pt.stale=!!m.stale;pt.asof=m.asof||null;pt.staleSrc='lm';});});
  Object.keys(datasetsAA).forEach(d=>{datasetsAA[d].forEach((pt,i)=>{const m=(aaMetaSnapshots&&aaMetaSnapshots[d]&&aaMetaSnapshots[d][i])||{};pt.stale=!!m.stale;pt.asof=m.asof||null;pt.staleSrc='aa';});});
  Object.keys(datasetsAIHOT).forEach(d=>{datasetsAIHOT[d].forEach((pt,i)=>{const m=(aihotMetaSnapshots&&aihotMetaSnapshots[d]&&aihotMetaSnapshots[d][i])||{};pt.stale=!!m.stale;pt.asof=m.asof||null;pt.staleSrc='aihot';pt.coverage=m.coverage==null?null:m.coverage;pt.rank=m.rank==null?null:m.rank;});});
  const activeDatasets=()=>metric==="aa"?datasetsAA:metric==="lm"?datasetsLM:datasetsAIHOT;
  const activeYRanges=()=>metric==="aa"?yRanges:metric==="lm"?(lmYRanges||yRanges):(aihotYRanges||yRanges);
  const activeYTicksSnap=()=>metric==="aa"?yTicksSnapshots:metric==="lm"?(lmYTicksSnapshots||yTicksSnapshots):(aihotYTicksSnapshots||yTicksSnapshots);
  const activeFreshYRanges=()=>metric==="aa"?aaFreshYRanges:metric==="lm"?(lmFreshYRanges||aaFreshYRanges):(aihotFreshYRanges||aaFreshYRanges);
  const activeFreshYTicksSnap=()=>metric==="aa"?aaFreshYTicksSnapshots:metric==="lm"?(lmFreshYTicksSnapshots||aaFreshYTicksSnapshots):(aihotFreshYTicksSnapshots||aaFreshYTicksSnapshots);
  let showStale=false; const staleToggle=document.getElementById("showStale-"+prefix);
  const allDates=Object.keys(quotaSnapshots).sort(); let data=[],plotted=[],frontier=[],activeDate=allDates[allDates.length-1];
  function setParetoFlags(){plotted=data.filter(d=>d.intelligence!==null&&d.requests!=null&&!excluded.has(d.model)&&!d.stale);plotted.forEach(d=>{d.pareto=!plotted.some(o=>o!==d&&o.intelligence>=d.intelligence&&o.requests>=d.requests&&(o.intelligence>d.intelligence||o.requests>d.requests))});frontier=plotted.filter(d=>d.pareto).sort((a,b)=>b.requests-a.requests);}
  function syncTimeline(date){const idx=allDates.indexOf(date);if(dsRange){dsRange.min=0;dsRange.max=Math.max(0,allDates.length-1);dsRange.value=idx}if(chip)chip.textContent=date+(date===allDates[allDates.length-1]?" · 今日":"");if(dsSelect)dsSelect.value=date;if(prevBtn)prevBtn.disabled=idx<=0;if(nextBtn)nextBtn.disabled=idx>=allDates.length-1;}
  function showTip(d){const s=svg.getBoundingClientRect().width/W;tip.innerHTML=`<strong>${d.model}</strong><span style="display:block;color:#cbd5e1;font-size:.72rem">${activeDate} · ${metricLabel()}</span>${d.pareto?'<span style="color:#fdba74;font-weight:700">帕累托最优</span><br>':''}${d.stale?`<span style="color:#fbbf24;font-weight:700">${d.staleSrc==='aa'?'AA 免费档 · ':d.staleSrc==='aihot'?'AIHOT 榜未收录（仅前 30 名）· ':'榜单缺项 · '}旧口径 / 未返回（最后已知分值截至 ${d.asof}，不参与帕累托计算）</span><br>`:''}模态：${d.modality}${d.note?`<br>备注：${d.note}`:""}<br>${metricShort()}：${fmtV(d.intelligence)}${metric==='aihot'&&d.coverage!=null?`（评测覆盖 ${d.coverage}%${d.rank?` · 榜第 ${d.rank}`:''}）`:''}<br>配额：${d.requests.toLocaleString()} / 5 小时<br>每周：${d.weekly.toLocaleString()}<br>每月：${d.monthly.toLocaleString()}`;tip.style.left=`${Math.min(Math.max(x(d.requests)*s,125),wrap.clientWidth-125)}px`;tip.style.top=`${y(d.intelligence)*s}px`;tip.classList.toggle("tip-below",y(d.intelligence)*s<240);tip.classList.add("on");}
  const METRIC_BTNS=[[metricAA,"aa"],[metricLM,"lm"],[metricAIHOT,"aihot"]];
  const metricNote=()=>metric==="aa"
    ?`AA Index 截至 <strong>${activeDate}</strong> 无匹配，智力指数为空（横轴虚线头像为其配额位置）；指标补齐后方可判断是否最优。`
    :metric==="lm"
    ?`LMArena Agent 榜单截至 <strong>${activeDate}</strong> 无匹配，评分为空（横轴虚线头像为其配额位置）；指标补齐后方可判断是否最优。`
    :`AIHOT 综合榜只收录前 30 名，截至 <strong>${activeDate}</strong> 未收录的模型评分为空（横轴虚线头像为其配额位置）；指标补齐后方可判断是否最优。`;
  function setMetric(m){if(m==="lm"&&!lmAvailable)return;if(m==="aihot"&&!aihotAvailable)return;metric=m;METRIC_BTNS.forEach(([b,key])=>{if(!b)return;const on=key===m;b.classList.toggle("active",on);b.setAttribute("aria-pressed",String(on))});if(missingNote)missingNote.innerHTML=metricNote();setDataset(activeDate);}
  if(metricAA)metricAA.addEventListener("click",()=>setMetric("aa"));if(metricLM){if(!lmAvailable){metricLM.disabled=true;metricLM.title="暂无 LMArena 快照";}metricLM.addEventListener("click",()=>setMetric("lm"));}if(metricAIHOT){if(!aihotAvailable){metricAIHOT.disabled=true;metricAIHOT.title="暂无 AIHOT 榜单快照";}metricAIHOT.addEventListener("click",()=>setMetric("aihot"));}if(staleToggle)staleToggle.addEventListener("change",e=>{showStale=e.target.checked;hideTip();setDataset(activeDate);});
  function showAxisTip(d,cx,cy){const s=svg.getBoundingClientRect().width/W;const num=v=>v==null?"—":v.toLocaleString();tip.innerHTML=`<strong>${d.model}</strong><span style="display:block;color:#cbd5e1;font-size:.72rem">${activeDate} · ${metricLabel()}</span><span style="color:#fbbf24;font-weight:700">无当前指标分（横轴为其配额位置）</span><br>模态：${d.modality}${d.note?`<br>备注：${d.note}`:""}<br>配额：${d.requests==null?"免费 · 不限":d.requests.toLocaleString()+" / 5 小时"}<br>每周：${num(d.weekly)}<br>每月：${num(d.monthly)}`;tip.style.left=`${Math.min(Math.max(cx*s,125),wrap.clientWidth-125)}px`;tip.style.top=`${cy*s}px`;tip.classList.toggle("tip-below",cy*s<240);tip.classList.add("on");}
  function hideTip(){tip.classList.remove("on");}
  function render(){svg.replaceChildren();svg.append(node("title",{}, metricLabel()+"与每 5 小时请求数"), node("desc",{}, `${plotted.length} 模型，${frontier.length} 帕累托最优`));const defs=node("defs"),mk=node("marker",{id:"arrow-"+prefix,viewBox:"0 0 10 10",refX:8,refY:5,markerWidth:6,markerHeight:6,orient:"auto-start-reverse"});mk.append(node("path",{d:"M 0 0 L 10 5 L 0 10 z",fill:"#0f766e"}));defs.append(mk);svg.append(defs);activeYTicks.forEach(v=>svg.append(node("line",{x1:M.l,y1:y(v),x2:W-M.r,y2:y(v),class:"grid"}),node("text",{x:M.l-12,y:y(v)+4,"text-anchor":"end",class:"tick"},String(v))));const ticks=activeXTicks;ticks.forEach(v=>svg.append(node("line",{x1:x(v),y1:M.t,x2:x(v),y2:H-M.b,class:"grid"}),node("text",{x:x(v),y:H-M.b+24,"text-anchor":"middle",class:"tick"},fmtReq(v))));svg.append(node("line",{x1:M.l,y1:H-M.b,x2:W-M.r,y2:H-M.b,class:"axis"}),node("line",{x1:M.l,y1:M.t,x2:M.l,y2:H-M.b,class:"axis"}),node("text",{x:(M.l+W-M.r)/2,y:H-22,"text-anchor":"middle",class:"axis-label"},"每 5 小时请求数（越多越好 · 对数刻度）"),node("text",{x:20,y:(M.t+H-M.b)/2,transform:`rotate(-90 20 ${(M.t+H-M.b)/2})`,"text-anchor":"middle",class:"axis-label"},metricLabel()),node("polyline",{points:frontier.map(d=>`${x(d.requests)},${y(d.intelligence)}`).join(" "),class:"optimal-line"}));plotted.filter(d=>!d.pareto).concat(frontier).forEach(d=>{const meta=modalityMeta[d.modality],g=node("g",{class:`point${d.pareto?" optimal":""}`,transform:`translate(${x(d.requests)} ${y(d.intelligence)})`,tabindex:"0"});g.append(node("circle",{r:18,class:"avatar-bg"}),node("image",{href:icons[d.brand],x:-12,y:-12,width:24,height:24,preserveAspectRatio:"xMidYMid meet"}),node("circle",{cx:13,cy:13,r:8,class:`point-badge ${meta.cls}`}),node("text",{x:13,y:13,class:"point-badge-text"},meta.mark));g.addEventListener("pointerenter",()=>showTip(d));g.addEventListener("pointerleave",hideTip);svg.append(g);});data.filter(d=>showStale&&d.stale&&d.intelligence!==null&&d.requests!=null&&!excluded.has(d.model)).forEach(d=>{const meta=modalityMeta[d.modality],g=node("g",{class:"point stale",transform:`translate(${x(d.requests)} ${y(d.intelligence)})`,tabindex:"0"});g.append(node("circle",{r:18,class:"avatar-bg"}),node("image",{href:icons[d.brand],x:-12,y:-12,width:24,height:24,opacity:.8,preserveAspectRatio:"xMidYMid meet"}),node("circle",{cx:13,cy:13,r:8,class:`point-badge ${meta.cls}`}),node("text",{x:13,y:13,class:"point-badge-text"},meta.mark));g.addEventListener("pointerenter",()=>showTip(d));g.addEventListener("pointerleave",hideTip);svg.append(g);});data.filter(d=>excluded.has(d.model)&&d.intelligence!==null&&d.requests!=null).forEach(d=>{svg.append(node("circle",{cx:x(d.requests),cy:y(d.intelligence),r:5,fill:"none",stroke:"#cbd5e1","stroke-width":1.5,"stroke-dasharray":"3 2"}));});const axisRefs=data.filter(d=>d.intelligence===null&&!d.absent&&!excluded.has(d.model)).map(d=>({d,px:d.requests==null?M.l:x(d.requests)})).sort((a,b)=>a.px-b.px);let stackLv=0,prevAxisPx=-1e9;axisRefs.forEach(({d,px})=>{if(px-prevAxisPx<36){stackLv++;}else{stackLv=0;}prevAxisPx=px;const py=(H-M.b)-stackLv*30,g=node("g",{class:"axis-ref",transform:`translate(${px} ${py})`,tabindex:"0"});g.append(node("circle",{r:13,class:"ref-avatar-bg"}),node("image",{href:icons[d.brand],x:-8.5,y:-8.5,width:17,height:17,opacity:.75,preserveAspectRatio:"xMidYMid meet"}));const showAxis=()=>showAxisTip(d,px,py);g.addEventListener("pointerenter",showAxis);g.addEventListener("pointerleave",hideTip);g.addEventListener("focus",showAxis);g.addEventListener("blur",hideTip);svg.append(g);});}
  function avatarMarkup(d,cls="card-avatar"){const m=modalityMeta[d.modality];return `<span class="avatar-wrap"><img class="${cls}" src="${icons[d.brand]}" alt=""><i class="modality-badge ${m.cls}">${m.mark}</i></span>`;}
  function renderSummary(){if(!cardsEl)return;updateFilterSummary();cardsEl.innerHTML=frontier.map((d,i)=>`<div class="card"><div>${avatarMarkup(d)}</div><div><strong>${i+1}. ${d.model}</strong><span>${d.modality} · ${d.requests.toLocaleString()} 次 / 5 小时 · ${metricShort()} ${fmtV(d.intelligence)}</span></div></div>`).join("");const miss=data.filter(d=>d.intelligence===null&&!d.absent&&!excluded.has(d.model));if(miss.length){missingPanel.style.display="";missingRow.innerHTML=miss.map(d=>`<div class="missing-item">${avatarMarkup(d,"missing-avatar")}<span><span class="model">${d.model}</span><br>${d.modality} · ${d.requests?d.requests.toLocaleString()+" / 5 小时":"免费 · 不限"}</span></div>`).join("");if(missingDateEl)missingDateEl.textContent=activeDate;}else missingPanel.style.display="none";}
  function setDataset(date){activeDate=date;if(missingNote)missingNote.innerHTML=metricNote();const freshRanges=!showStale?activeFreshYRanges():null;const yr=(freshRanges&&freshRanges[date])||activeYRanges()[date]||[yMin,yMax];activeYMin=yr[0];activeYMax=yr[1];const freshTicks=!showStale?activeFreshYTicksSnap():null;activeYTicks=(freshTicks&&freshTicks[date])||activeYTicksSnap()[date]||yTicks;activeXMin=xConfig.lo;activeXMax=xConfig.hi;activeXTicks=xConfig.ticks;data=(activeDatasets()[date]||[]).map(d=>({...d}));setParetoFlags();syncTimeline(date);renderSummary();hideTip();render();}
  if(dsSelect)dsSelect.addEventListener("change",e=>setDataset(e.target.value));
  if(dsRange)dsRange.addEventListener("input",e=>setDataset(allDates[Number(e.target.value)]));
  if(prevBtn)prevBtn.addEventListener("click",()=>{const i=allDates.indexOf(activeDate);if(i>0)setDataset(allDates[i-1])});
  if(nextBtn)nextBtn.addEventListener("click",()=>{const i=allDates.indexOf(activeDate);if(i<allDates.length-1)setDataset(allDates[i+1])});
  const BRAND_LABELS={"openai":"OpenAI","zhipu":"智谱","kimi":"Kimi","xiaomimimo":"小米 MiMo","minimax":"MiniMax","muse":"Muse","qwen":"Qwen","deepseek":"DeepSeek","hunyuan":"混元","longcat":"LongCat","grok":"Grok","gemini":"Gemini","inkling":"Inkling","nemotron":"Nemotron","step":"Step","ox":"Ox","claude":"Claude","unknown":"未知"};
  const excluded=new Set();let filterKeyword="";const filterBoxes=[],filterGroupSums=[];let filterGroupsEl=null;
  function brandLabel(b){return BRAND_LABELS[b]||b;}
  function updateFilterSummary(){const n=baseData.length-excluded.size;const c=document.getElementById("filterCount-"+prefix),c2=document.getElementById("filterCountInner-"+prefix);if(c){c.textContent=excluded.size?'已剔除 '+excluded.size+' 个 · '+n+'/'+baseData.length:'已选 '+n+'/'+baseData.length;c.classList.toggle("alert",excluded.size>0);}if(c2)c2.textContent='已选 '+n+'/'+baseData.length+' · 前沿 '+frontier.length+' 个';}
  function applyFilter(){filterBoxes.forEach(o=>{o.cb.checked=!excluded.has(o.m);});filterGroupSums.forEach(g=>{g.el.textContent=brandLabel(g.brand)+'（'+g.items.filter(m=>!excluded.has(m)).length+'/'+g.items.length+'）';});setParetoFlags();renderSummary();hideTip();render();}
  function buildFilterPanel(){
    filterGroupsEl=document.getElementById("filterGroups-"+prefix);
    if(!filterGroupsEl)return;
    const byBrand={};
    baseData.forEach(d=>{(byBrand[d.brand]=byBrand[d.brand]||[]).push(d.model);});
    Object.keys(byBrand).sort((a,b)=>brandLabel(a).localeCompare(brandLabel(b),"zh")).forEach(b=>{
      const items=byBrand[b];
      const det=document.createElement("details");det.dataset.brand=b;
      const s=document.createElement("summary");det.append(s);
      filterGroupSums.push({el:s,brand:b,items});
      const row=document.createElement("div");row.className="brand-bulk";
      const on=document.createElement("button");on.type="button";on.textContent="全选"+brandLabel(b);
      const off=document.createElement("button");off.type="button";off.textContent="清空"+brandLabel(b);
      on.addEventListener("click",()=>{items.forEach(m=>excluded.delete(m));applyFilter();});
      off.addEventListener("click",()=>{items.forEach(m=>excluded.add(m));applyFilter();});
      row.append(on,off);det.append(row);
      items.forEach(m=>{
        const lab=document.createElement("label");lab.dataset.model=m.toLowerCase();
        const cb=document.createElement("input");cb.type="checkbox";cb.checked=true;cb.setAttribute("aria-label",m);
        cb.addEventListener("change",()=>{cb.checked?excluded.delete(m):excluded.add(m);applyFilter();});
        lab.append(cb,document.createTextNode(m));det.append(lab);
        filterBoxes.push({cb,m});
      });
      filterGroupsEl.append(det);
    });
    const all=document.getElementById("filterAll-"+prefix),rs=document.getElementById("filterReset-"+prefix),si=document.getElementById("filterSearch-"+prefix);
    if(all)all.addEventListener("click",()=>{excluded.clear();applyFilter();});
    if(rs)rs.addEventListener("click",()=>{excluded.clear();applyFilter();});
    if(si)si.addEventListener("input",()=>{
      filterKeyword=si.value.trim().toLowerCase();
      filterGroupsEl.querySelectorAll("details").forEach(det=>{
        let vis=0;
        det.querySelectorAll("label").forEach(lab=>{const show=!filterKeyword||lab.dataset.model.includes(filterKeyword);lab.style.display=show?"":"none";if(show)vis++;});
        det.style.display=vis?"":"none";
      });
    });
    filterGroupSums.forEach(g=>{g.el.textContent=brandLabel(g.brand)+'（'+g.items.length+'/'+g.items.length+'）';});
    updateFilterSummary();
  }
  buildFilterPanel();
  setDataset(activeDate);
}
"""

    full_html = html_out.replace(
        "</body>",
        f"""<script>
{PARETO_FACTORY}
createParetoChart("oc", {json.dumps(oc_payload['base_data'], ensure_ascii=False)}, {json.dumps(oc_payload['quota_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['score_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['y_ranges'], ensure_ascii=False)}, {json.dumps(oc_payload['y_ticks_snapshots'], ensure_ascii=False)}, {oc_payload['y_min']}, {oc_payload['y_max']}, {json.dumps(oc_payload['y_ticks'])}, {json.dumps(oc_payload['x_config'], ensure_ascii=False)}, {json.dumps(oc_payload['lm_score_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['lm_y_ranges'], ensure_ascii=False)}, {json.dumps(oc_payload['lm_y_ticks_snapshots'], ensure_ascii=False)}, {oc_payload['lm_y_min']}, {oc_payload['lm_y_max']}, {json.dumps(oc_payload['lm_y_ticks'])}, {str(oc_payload['lm_available']).lower()}, {json.dumps(oc_payload['lm_meta_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['aa_meta_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['aihot_score_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['aihot_y_ranges'], ensure_ascii=False)}, {json.dumps(oc_payload['aihot_y_ticks_snapshots'], ensure_ascii=False)}, {oc_payload['aihot_y_min']}, {oc_payload['aihot_y_max']}, {json.dumps(oc_payload['aihot_y_ticks'])}, {str(oc_payload['aihot_available']).lower()}, {json.dumps(oc_payload['aihot_meta_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['aa_fresh_y_ranges'], ensure_ascii=False)}, {json.dumps(oc_payload['aa_fresh_y_ticks_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['lm_fresh_y_ranges'], ensure_ascii=False)}, {json.dumps(oc_payload['lm_fresh_y_ticks_snapshots'], ensure_ascii=False)}, {json.dumps(oc_payload['aihot_fresh_y_ranges'], ensure_ascii=False)}, {json.dumps(oc_payload['aihot_fresh_y_ticks_snapshots'], ensure_ascii=False)});
</script>
</body>""",
        1,
    )

    output_path.write_text(full_html, encoding="utf-8")
    print(f"Generated {output_path} with OC {len(oc_payload['base_data'])} models")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate index.html (OpenCode Go only)")
    parser.add_argument("--template", type=Path, default=TEMPLATE, help="template HTML path")
    parser.add_argument("--quota", type=Path, default=OC_QUOTA, help="OpenCode Go quota snapshots JSON")
    parser.add_argument("--aa", type=Path, default=AA_PATH, help="AA scores JSON")
    parser.add_argument("--lmarena", type=Path, default=LMARENA_PATH, help="LMArena scores JSON")
    parser.add_argument("--aihot", type=Path, default=AIHOT_PATH, help="AIHOT leaderboard scores JSON")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="output HTML path")
    parser.add_argument("--all", action="store_true", help="alias for default behavior (generate index.html)")
    args = parser.parse_args()
    generate(args.template, args.quota, args.aa, args.output, args.lmarena, args.aihot)


if __name__ == "__main__":
    main()
