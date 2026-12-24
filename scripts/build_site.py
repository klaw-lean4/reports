#!/usr/bin/env python3
"""Deterministic static site builder for klaw-lean4/reports (Zero CDN, full SSR + SEO)."""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_URL = "https://klaw-lean4.github.io/reports"
REPO_URL = "https://github.com/klaw-lean4/klaw-lean4"
REPORTS_REPO_URL = "https://github.com/klaw-lean4/reports"
KST = timezone(timedelta(hours=9))

COMMENT_START = "<!-- 코멘트 시작: 이 줄과 끝 줄 사이만 사람이 고칩니다 -->"
COMMENT_END = "<!-- 코멘트 끝 -->"

CORPUS_LABELS = {
    "law": "법령·행정규칙",
    "ordin": "자치법규",
    "licbyl": "별표·서식 목록",
    "trty": "조약",
    "detc": "헌재결정례",
    "decc": "행정심판례",
    "expc": "법령해석례",
    "prec": "판례",
}
CORPUS_ORDER = ("law", "ordin", "licbyl", "trty", "detc", "decc", "expc", "prec")
LEVEL_NAMES = {
    "0": "헌법",
    "1": "법률",
    "2": "대통령령",
    "3": "총리령·부령",
    "4": "행정규칙",
    "5": "자치법규 · 조례",
    "6": "규칙",
    "9": "판결·결정·해석(비법령)",
}
EXTRA_CORPUS_LABELS = {
    "admbyl": "행정규칙 별표·서식",
    "eflaw_current": "현행 법령(연혁)",
    "eflaw_upcoming": "시행예정 법령",
    "ordinbyl": "자치법규 별표·서식",
    "public": "공공기관 규정",
    "school": "학칙·학교규정",
    "pi": "지방공기업·기타 규정",
    "acr": "국민권익위 결정례",
    "baiPvcs": "감사원 사전컨설팅",
    "ecc": "고용노동위·기타 결정례",
    "eiac": "고용보험심사위 결정례",
    "fsc": "금융위 결정례",
    "ftc": "공정위 결정례",
    "iaciac": "산재보험재심사위 결정례",
    "kcc": "방통위 결정례",
    "nhrck": "국가인권위 결정례",
    "nlrc": "노동위 결정례",
    "oclt": "중앙토지수용위 재결례",
    "ppc": "개인정보위 결정례",
}


def friendly_corpus_label(raw: str) -> str:
    if raw in CORPUS_LABELS:
        return CORPUS_LABELS[raw]
    if raw in EXTRA_CORPUS_LABELS:
        return EXTRA_CORPUS_LABELS[raw]
    if raw.endswith("CgmExpc") and len(raw) > 7:
        return f"부처 법령해석 ({raw[:-7].upper()})"
    if raw.endswith("SpecialDecc") and len(raw) > 11:
        return f"특별행정심판 ({raw[:-11].upper()})"
    return raw
KIND_LABELS = {
    "danglingArticle": "없는 조 인용",
    "danglingPara": "없는 항 인용",
    "danglingItem": "없는 호 인용",
    "danglingMok": "없는 목 인용",
    "danglingAnnex": "없는 별표·서식 인용",
    "deletedArticle": "삭제된 조 인용",
    "deletedPara": "삭제된 항 인용",
    "duplicateArticle": "같은 조 번호가 둘",
    "addendumDangling": "부칙의 없는 조 인용",
    "delegationUnreceived": "위임 미이행 후보",
    "junyongCycle": "준용 순환",
    "unconstitutionalInForce": "위헌 결정 조문 남음",
    "unconstitutionalAmendedAfter": "위헌 결정 뒤 개정",
}
REASON_LABELS = {
    "unknownPredicate": "모르는 술어",
    "grammar": "문법 읽기 없음",
    "tooLong": "문장이 너무 김",
    "itemGrammar": "각 호의 문법",
}


def esc(s: object) -> str:
    return html.escape(str(s), quote=True)


def pct(a: int | float | None, b: int | float | None) -> float | None:
    if a is None or not b:
        return None
    return 100.0 * a / b


def p2(v: float | None) -> str:
    if v is None:
        return "미집계"
    val = v if v == 100 else min(v, 99.99)
    return f"{val:.2f}%"


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def extract_comment(latest_md: Path) -> str:
    if not latest_md.is_file():
        return ""
    text = latest_md.read_text(encoding="utf-8")
    if COMMENT_START in text and COMMENT_END in text:
        body = text.split(COMMENT_START, 1)[1].split(COMMENT_END, 1)[0].strip()
        return body
    return ""


def parse_github_from_md(latest_md: Path) -> dict:
    """Offline deterministic fallback parsed from reports/latest.md."""
    out = {"milestones": [], "merged_prs": None, "closed_issues": None, "open_bugs": [], "total_bugs": None}
    if not latest_md.is_file():
        return out
    text = latest_md.read_text(encoding="utf-8")

    ms_block = re.search(r"### 마일스톤\s*\n(.*?)(?=\n### |\n## )", text, re.S)
    if ms_block:
        for ln in ms_block.group(1).splitlines():
            m = re.match(r"^\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)%\s*\|$", ln.strip())
            if m and m.group(1) != "마일스톤":
                out["milestones"].append({
                    "title": m.group(1),
                    "closed": int(m.group(2)),
                    "open": int(m.group(3)),
                    "pct": int(m.group(4)),
                })

    pr_m = re.search(r"### 머지된 PR\s*(\d+)건", text)
    if pr_m:
        out["merged_prs"] = int(pr_m.group(1))
    is_m = re.search(r"### 닫힌 이슈\s*(\d+)건", text)
    if is_m:
        out["closed_issues"] = int(is_m.group(1))

    bug_block = re.search(r"### 열린 버그\s*\n(.*?)(?=\n전체 \d+건|\n### |\n## )", text, re.S)
    if bug_block:
        for ln in bug_block.group(1).splitlines():
            m = re.match(r"^\|\s*\[#(\d+)\]\([^)]+\)\s*\|\s*(.+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$", ln.strip())
            if m:
                out["open_bugs"].append({
                    "number": int(m.group(1)),
                    "title": m.group(2),
                    "milestone": m.group(3),
                    "labels": m.group(4),
                })
    tot_m = re.search(r"### 열린 버그.*?전체\s*(\d+)건", text, re.S)
    out["total_bugs"] = int(tot_m.group(1)) if tot_m else (len(out["open_bugs"]) if bug_block else None)
    return out


def fetch_github_live(day_str: str) -> dict | None:
    """Fetch live milestones, 7d PRs/issues, and open bugs from GitHub REST API."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    items: list[dict] = []
    page = 1
    while True:
        url = f"https://api.github.com/repos/klaw-lean4/klaw-lean4/issues?state=all&per_page=100&page={page}"
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "klaw-reports-builder"})
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                chunk = json.loads(resp.read().decode("utf-8"))
        except (OSError, ValueError, urllib.error.URLError):
            return None
        if not isinstance(chunk, list):
            return None
        items.extend(chunk)
        if len(chunk) < 100:
            break
        page += 1

    day_dt = datetime.fromisoformat(f"{day_str}T00:00:00+09:00")
    end_dt = day_dt + timedelta(days=1)
    start_dt = end_dt - timedelta(days=7)

    ms: dict[str, list[int]] = {}
    bugs: list[dict] = []
    merged_prs = 0
    closed_issues = 0

    for x in items:
        is_pr = "pull_request" in x
        labels = sorted(lb["name"] for lb in x.get("labels", []))
        milestone = (x.get("milestone") or {}).get("title")
        if milestone and not is_pr:
            done = 1 if x.get("closed_at") else 0
            ms.setdefault(milestone, [0, 0])[done] += 1
        if not is_pr and not x.get("closed_at") and ({"bug", "false-positive"} & set(labels)):
            bugs.append({
                "number": x["number"],
                "title": x["title"],
                "milestone": milestone or "없음",
                "labels": ", ".join(labels),
                "_sort": ("release-blocker" not in labels, milestone is None, milestone or "", x["number"]),
            })
        if is_pr:
            m_at = (x.get("pull_request") or {}).get("merged_at")
            if m_at and start_dt <= datetime.fromisoformat(m_at) < end_dt:
                merged_prs += 1
        else:
            c_at = x.get("closed_at")
            if c_at and start_dt <= datetime.fromisoformat(c_at) < end_dt:
                closed_issues += 1

    bugs.sort(key=lambda b: b["_sort"])
    for b in bugs:
        b.pop("_sort", None)

    ms_list = [
        {"title": k, "closed": v[1], "open": v[0], "pct": round(100 * v[1] / sum(v))}
        for k, v in sorted(ms.items())
    ]
    return {
        "milestones": ms_list,
        "merged_prs": merged_prs,
        "closed_issues": closed_issues,
        "open_bugs": bugs[:5],
        "total_bugs": len(bugs),
    }


def render_chart_svg(title: str, labels: list[str], min_v: float, max_v: float, fmt_kind: str, series: list[dict]) -> str:
    W, H, L, R, T, B = 860, 224, 78, 126, 36, 36
    plot_w, plot_h = W - L - R, H - T - B
    k = max(1, len(labels) - 1)
    x = lambda i: L + (plot_w * i) / k if len(labels) > 1 else L + plot_w / 2
    y = lambda v: H - B - (plot_h * (v - min_v)) / (max_v - min_v or 1)

    def fmt(v: float) -> str:
        if fmt_kind == "pct":
            return f"{v:.2f}%"
        if fmt_kind == "hrs":
            return f"{v:.1f}h"
        return f"{round(v):,}건"

    parts = [
        f'<svg id="growthSvg" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(title)}" style="width:100%;min-width:560px;height:auto;">',
        f'<title>{esc(title)}</title>',
        f'<desc>{esc(title)} — 빌드별 실제 지표 추이</desc>',
    ]
    for i in range(4):
        val = min_v + (max_v - min_v) * i / 3
        py = y(val)
        dash = "" if i == 0 else ' stroke-dasharray="3 4"'
        parts.append(f'<line x1="{L}" x2="{W - R}" y1="{py:.1f}" y2="{py:.1f}" stroke="var(--sm-chart-grid)"{dash}/>')
        parts.append(f'<text x="{L - 10}" y="{py + 4:.1f}" text-anchor="end" fill="var(--sm-chart-axis)" font-size="11.5" font-family="IBM Plex Mono, monospace">{esc(fmt(val))}</text>')

    for i, lb in enumerate(labels):
        parts.append(f'<text x="{x(i):.1f}" y="{H - 10}" text-anchor="middle" fill="var(--sm-chart-axis)" font-size="11.5" font-family="IBM Plex Mono, monospace">{esc(lb)}</text>')

    lx = L
    for s in series:
        c = s["color"]
        parts.append(f'<rect x="{lx}" y="8" width="10" height="10" rx="2" fill="{c}"/>')
        parts.append(f'<text x="{lx + 16}" y="17" fill="var(--sm-chart-label)" font-size="12" font-weight="500" font-family="SUIT Variable, sans-serif">{esc(s["name"])}</text>')
        lx += 155

        pts = [(i, v, x(i), y(v)) for i, v in enumerate(s["values"]) if v is not None]
        if len(pts) > 1:
            line_d = " ".join(f"{'M' if idx == 0 else 'L'}{px:.1f},{py:.1f}" for idx, (_, _, px, py) in enumerate(pts))
            area_d = f"{line_d} L{pts[-1][2]:.1f},{H - B} L{pts[0][2]:.1f},{H - B} Z"
            parts.append(f'<path d="{area_d}" fill="{c}" fill-opacity="0.08"/>')
            parts.append(f'<path d="{line_d}" fill="none" stroke="{c}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>')
        for i, v in enumerate(s["values"]):
            if v is None:
                tip_txt = f"{s['name']} · {labels[i]} · 미집계(null)"
                parts.append(f'<circle class="chart-point" tabindex="0" data-tip="{esc(tip_txt)}" cx="{x(i):.1f}" cy="{H - B - 14}" r="4.5" fill="none" stroke="var(--sm-chart-axis)" stroke-width="1.5" stroke-dasharray="2 2"/>')
                parts.append(f'<text x="{x(i):.1f}" y="{H - B - 26}" text-anchor="middle" fill="var(--sm-chart-axis)" font-size="11">미집계(null)</text>')
        for idx, (orig_i, val, px, py) in enumerate(pts):
            r = 5.2 if idx == len(pts) - 1 else 4.0
            tip_txt = f"{s['name']} · {labels[orig_i]} · {fmt(val)}"
            parts.append(f'<circle class="chart-point" tabindex="0" data-tip="{esc(tip_txt)}" cx="{px:.1f}" cy="{py:.1f}" r="{r}" fill="{c}" stroke="var(--sm-chart-dot-stroke)" stroke-width="2"/>')
        if pts:
            last = pts[-1]
            parts.append(f'<text x="{last[2] + 12:.1f}" y="{last[3] + 4:.1f}" fill="var(--sm-chart-label)" font-size="12.5" font-weight="700" font-family="IBM Plex Mono, monospace">{esc(fmt(last[1]))}</text>')

    parts.append("</svg>")
    return "".join(parts)


def compute_state(root: Path, gh_live: dict | None) -> dict:
    rows = read_jsonl(root / "data/metrics.jsonl")
    rows.sort(key=lambda r: r["finished"])
    build = load_json(root / "data/build.json")
    findings = [f for f in read_jsonl(root / "data/findings.jsonl") if f.get("verdict") in ("확인", "거짓", "보류")]
    latest_row = rows[-1]
    prev_row = rows[-2] if len(rows) > 1 else None
    first_row = rows[0]

    build_date = latest_row["finished"][:10]
    archive_dates = sorted((p.stem for p in (root / "reports").glob("20??-??-??.md")), reverse=True)
    latest_date = archive_dates[0] if archive_dates else build_date
    snap_date = latest_row["snapshot"].get("date") or build_date
    commit = latest_row["commit"]
    short_sha = commit[:7]

    law = latest_row["corpora"]["law"]
    ordin = latest_row["corpora"]["ordin"]
    core_laws = law["laws"] + ordin["laws"]

    # Totals across all corpora in latest row (pair parsed/units strictly over semantic corpora)
    all_units = sum(m["units"] for m in latest_row["corpora"].values() if m.get("units") is not None)
    ir_units = sum(
        m["units"]
        for m in latest_row["corpora"].values()
        if m.get("parsed") is not None and m.get("units") is not None
    )
    all_parsed = sum(
        m["parsed"]
        for m in latest_row["corpora"].values()
        if m.get("parsed") is not None and m.get("units") is not None
    )
    all_refs = sum(
        m["refs"]
        for m in latest_row["corpora"].values()
        if m.get("refs_ok") is not None and m.get("refs") is not None
    )
    all_refs_ok = sum(
        m["refs_ok"]
        for m in latest_row["corpora"].values()
        if m.get("refs_ok") is not None and m.get("refs") is not None
    )

    # Deltas vs previous and baseline
    law_ir = pct(law["parsed"], law["units"])
    law_refs = pct(law["refs_ok"], law["refs"])
    first_law = first_row["corpora"]["law"]
    law_ir_diff_first = (law_ir - pct(first_law["parsed"], first_law["units"])) if law_ir and first_law else 0.0
    law_refs_diff_first = (law_refs - pct(first_law["refs_ok"], first_law["refs"])) if law_refs and first_law else 0.0
    law_a_diff_first = law["grade_a"] - first_law["grade_a"]

    all_ir = pct(all_parsed, ir_units)
    all_refs_pct = pct(all_refs_ok, all_refs)
    prev_build_date = prev_row["finished"][:10] if prev_row else None
    has_prev_all_ir = False
    if prev_row:
        p_u = sum(
            m["units"]
            for m in prev_row["corpora"].values()
            if m.get("parsed") is not None and m.get("units") is not None
        )
        p_p = sum(
            m["parsed"]
            for m in prev_row["corpora"].values()
            if m.get("parsed") is not None and m.get("units") is not None
        )
        p_r = sum(
            m["refs"]
            for m in prev_row["corpora"].values()
            if m.get("refs_ok") is not None and m.get("refs") is not None
        )
        p_ro = sum(
            m["refs_ok"]
            for m in prev_row["corpora"].values()
            if m.get("refs_ok") is not None and m.get("refs") is not None
        )
        prev_all_ir = pct(p_p, p_u)
        has_prev_all_ir = all_ir is not None and prev_all_ir is not None
        all_ir_diff = (all_ir - prev_all_ir) if has_prev_all_ir else 0.0
        all_refs_diff = (all_refs_pct or 0) - (pct(p_ro, p_r) or 0)
    else:
        all_ir_diff = 0.0
        all_refs_diff = 0.0

    # Baseline Lean audit (never fake null as 0)
    audit_val = None
    audit_date = None
    for r in reversed(rows):
        vals = [m.get("audit_declarations") for m in r["corpora"].values() if m.get("audit_declarations") is not None]
        if vals:
            audit_val = sum(vals)
            audit_date = r["finished"][:10]
            break
    latest_has_audit = any(m.get("audit_declarations") is not None for m in latest_row["corpora"].values())

    # Roundtrip across core corpora
    rt_ok = law["roundtrip_ok"] + ordin["roundtrip_ok"]
    rt_chk = law["roundtrip_checked"] + ordin["roundtrip_checked"]

    # Verified findings (confirmed + in_build)
    confirmed_live = [f for f in findings if f.get("verdict") == "확인" and f.get("in_build") is True]
    confirmed_live.sort(key=lambda f: ("ABCM".index(f["grade"]), f["id"]))
    yes_cnt = sum(1 for f in findings if f.get("verdict") == "확인")
    no_cnt = sum(1 for f in findings if f.get("verdict") == "거짓")
    false_pct = round(100 * no_cnt / (yes_cnt + no_cnt)) if (yes_cnt + no_cnt) else 0
    grade_counts = {g: sum(1 for f in confirmed_live if f["grade"] == g) for g in ("A", "C", "M")}

    # Hierarchy from build.json (with level code tags)
    levels = build.get("levels", {})
    hier_core = []
    for lv_key, tag, label in (
        ("0", "L0", "헌법"),
        ("1", "L1", "법률"),
        ("2", "L2", "대통령령"),
        ("3", "L3", "총리령·부령"),
        ("4", "L4", "행정규칙"),
        ("6", "L6", "법령 내 규칙"),
    ):
        v = levels.get("law", {}).get(lv_key)
        if v:
            tot = v["ok"] + v["fail"]
            hier_core.append({"lv": tag, "name": label, "units": f"{tot:,}", "pct": pct(v["ok"], tot)})
    for lv_key, tag, label in (("5", "L5", "자치법규 · 조례"), ("6", "L6", "자치법규 · 규칙")):
        v = levels.get("ordin", {}).get(lv_key)
        if v:
            tot = v["ok"] + v["fail"]
            hier_core.append({"lv": tag, "name": label, "units": f"{tot:,}", "pct": pct(v["ok"], tot)})

    hier_ext = []
    for c_key, label in (("licbyl", "별표·서식 목록"), ("detc", "헌재결정례"), ("trty", "조약"), ("decc", "행정심판례"), ("expc", "법령해석례"), ("prec", "판례")):
        lv_map = levels.get(c_key, {})
        if lv_map:
            ok = sum(v["ok"] for v in lv_map.values())
            tot = sum(v["ok"] + v["fail"] for v in lv_map.values())
            hier_ext.append({"lv": "EXT", "name": label, "units": f"{tot:,}", "pct": pct(ok, tot)})

    # 27-source catalog summary
    sources = build.get("sources", {})
    cat_sum = sum(v.get("catalog") or 0 for v in sources.values())
    val_sum = sum(v.get("valid") or 0 for v in sources.values())

    # Build time & memory
    b_sec = latest_row.get("build", {}).get("seconds")
    b_peak = latest_row.get("build", {}).get("peak_bytes")
    b_hrs_str = f"{b_sec / 3600:.1f}h" if b_sec else "미집계"
    b_mem_str = f"{b_peak / 2**30:.1f} GiB" if b_peak else "미집계"
    prev_sec = prev_row.get("build", {}).get("seconds") if prev_row else None
    speed_delta = f"{(b_sec - prev_sec) / 3600:+.1f}시간" if (b_sec and prev_sec) else "기준"

    # Charts (Editorial Vermilion + Deep Emerald)
    chart_labels = [f"{r['finished'][5:7]}.{r['finished'][8:10]} ({r['commit'][:7]})" for r in rows[-12:]]
    def series_vals(c_key: str, fn):
        return [fn(r["corpora"][c_key]) if c_key in r["corpora"] else None for r in rows[-12:]]

    ir_law = series_vals("law", lambda m: pct(m["parsed"], m["units"]))
    ir_ord = series_vals("ordin", lambda m: pct(m["parsed"], m["units"]))
    ir_all_pts = [v for v in (ir_law + ir_ord) if v is not None]
    ref_law = series_vals("law", lambda m: pct(m["refs_ok"], m["refs"]))
    ref_ord = series_vals("ordin", lambda m: pct(m["refs_ok"], m["refs"]))
    ref_all_pts = [v for v in (ref_law + ref_ord) if v is not None]
    ga_law = series_vals("law", lambda m: m["grade_a"])
    ga_pts = [v for v in ga_law if v is not None]
    spd_vals = [round(r.get("build", {}).get("seconds") / 3600, 2) if r.get("build", {}).get("seconds") else None for r in rows[-12:]]
    spd_pts = [v for v in spd_vals if v is not None]

    charts_svg = {
        "ir": render_chart_svg(
            "IR 파싱률 추이", chart_labels,
            min(ir_all_pts) - 0.5, min(100.0, max(ir_all_pts) + 0.3), "pct",
            [{"name": "법령·행정규칙", "color": "#d9461f", "values": ir_law},
             {"name": "자치법규", "color": "#0f766e", "values": ir_ord}],
        ),
        "refs": render_chart_svg(
            "유효 인용률 추이", chart_labels,
            min(ref_all_pts) - 0.4, min(100.0, max(ref_all_pts) + 0.3), "pct",
            [{"name": "법령·행정규칙", "color": "#d9461f", "values": ref_law},
             {"name": "자치법규", "color": "#0f766e", "values": ref_ord}],
        ),
        "grade_a": render_chart_svg(
            "법령·행정규칙 구조 신호(A)", chart_labels,
            max(0, min(ga_pts) - 600), max(ga_pts) + 600, "cnt",
            [{"name": "법령·행정규칙 A 신호", "color": "#d9461f", "values": ga_law}],
        ),
        "speed": render_chart_svg(
            "전체 빌드 시간", chart_labels,
            max(0, min(spd_pts or [3.5]) - 0.8), max(spd_pts or [5.5]) + 0.5, "hrs",
            [{"name": "소요시간", "color": "#0f766e", "values": spd_vals}],
        ),
    }

    # Corpora table HTML
    corpora_trs = []
    for k in CORPUS_ORDER:
        m = latest_row["corpora"].get(k)
        if not m:
            continue
        corpora_trs.append(
            f"<tr><td>{esc(CORPUS_LABELS.get(k, k))}</td>"
            f"<td>{m['laws']:,}</td>"
            f"<td>{p2(pct(m['refs_ok'], m['refs']))}</td>"
            f"<td><strong>{p2(pct(m['parsed'], m['units']))}</strong></td>"
            f"<td>{m['grade_a']:,}</td><td>{m['grade_c']:,}</td>"
            f"<td>{m['resolved']:,}</td><td>{m['grade_m']:,}</td></tr>"
        )
    corpora_html = (
        '<div class="table-scroll"><table class="data-table">'
        "<thead><tr><th>코퍼스</th><th>문서</th><th>유효 인용</th><th>IR 파싱</th>"
        "<th>구조(A)</th><th>충돌(C)</th><th>해소 쌍</th><th>신호(M)</th></tr></thead>"
        f"<tbody>{''.join(corpora_trs)}</tbody></table></div>"
    )

    # Signals & Failures drawer HTML
    f_law = build.get("faults", {}).get("law", {})
    f_ord = build.get("faults", {}).get("ordin", {})
    fr_law = build.get("fail_reason", {}).get("law", {})
    fr_ord = build.get("fail_reason", {}).get("ordin", {})
    fr_prec = build.get("fail_reason", {}).get("prec", {})
    law_tot_fail = sum(fr_law.values()) or 1
    ord_tot_fail = sum(fr_ord.values()) or 1
    prec_tot_fail = sum(fr_prec.values()) or 1

    signals_html = (
        '<div class="grid-2">'
        '<div><h4 style="margin:0 0 12px;font-size:14px;">주요 구조 신호(A·M)</h4><ul class="clean-list">'
        f'<li><span>A · 없는 별표·서식 인용</span><span class="font-num">법령 {f_law.get("A/danglingAnnex", 0):,} · 자치 {f_ord.get("A/danglingAnnex", 0):,}</span></li>'
        f'<li><span>A · 없는 조/항/호/목 인용</span><span class="font-num">법령 {sum(f_law.get(x, 0) for x in ("A/danglingArticle","A/danglingPara","A/danglingItem","A/danglingMok")):,} · 자치 {sum(f_ord.get(x, 0) for x in ("A/danglingArticle","A/danglingPara","A/danglingItem","A/danglingMok")):,}</span></li>'
        f'<li><span>M · 위임 미이행 후보</span><span class="font-num">법령 {f_law.get("M/delegationUnreceived", 0):,}</span></li>'
        f'<li><span>M · 위헌 결정 조문 · 뒤 개정</span><span class="font-num">{f_law.get("M/unconstitutionalInForce", 0):,} · {f_law.get("M/unconstitutionalAmendedAfter", 0):,}</span></li>'
        "</ul></div>"
        '<div><h4 style="margin:0 0 12px;font-size:14px;">미파싱 주요 원인</h4><ul class="clean-list">'
        f'<li><span>법령 · 문법 읽기 없음</span><span class="font-num">{fr_law.get("grammar", 0):,} ({p2(pct(fr_law.get("grammar", 0), law_tot_fail))})</span></li>'
        f'<li><span>법령 · 모르는 술어</span><span class="font-num">{fr_law.get("unknownPredicate", 0):,} ({p2(pct(fr_law.get("unknownPredicate", 0), law_tot_fail))})</span></li>'
        f'<li><span>자치법규 · 모르는 술어</span><span class="font-num">{fr_ord.get("unknownPredicate", 0):,} ({p2(pct(fr_ord.get("unknownPredicate", 0), ord_tot_fail))})</span></li>'
        f'<li><span>판례 · 모르는 술어</span><span class="font-num">{fr_prec.get("unknownPredicate", 0):,} ({p2(pct(fr_prec.get("unknownPredicate", 0), prec_tot_fail))})</span></li>'
        "</ul></div></div>"
    )

    kpis = {
        "core": [
            {"label": "IR 파싱률 (법령)", "value": p2(law_ir), "delta": f"{law_ir_diff_first:+.2f}%p", "ok": law_ir_diff_first >= 0,
             "tip": f"법령·행정규칙 {law['units']:,} 문장 단위 중 {law['parsed']:,}건을 규범 IR로 변환했습니다. 자치법규는 {p2(pct(ordin['parsed'], ordin['units']))}입니다."},
            {"label": "유효 인용률 (법령)", "value": p2(law_refs), "delta": f"{law_refs_diff_first:+.2f}%p", "ok": law_refs_diff_first >= 0,
             "tip": f"법령·행정규칙 {law['refs']:,}개 인용 중 {law['refs_ok']:,}개가 실제 조문에 연결되었습니다. 자치법규는 {p2(pct(ordin['refs_ok'], ordin['refs']))}입니다."},
            {"label": "구조 신호(A) (법령)", "value": f"{law['grade_a']:,}건", "delta": f"{law_a_diff_first:+,}", "ok": law_a_diff_first <= 0,
             "tip": f"법령·행정규칙의 구조 신호 수입니다. 링커 개선으로 기준선 대비 {abs(law_a_diff_first):,}건 줄었습니다. 자치법규는 {ordin['grade_a']:,}건입니다."},
            {"label": "Lean 공리 감사", "value": f"{audit_val:,}" if audit_val is not None else "미집계",
             "delta": "직전 기준 · 최신 미집계" if not latest_has_audit else "표준 공리 통과", "ok": latest_has_audit,
             "tip": f"{audit_date} 빌드에서 {audit_val:,}개 선언이 표준 공리 감사를 통과했습니다. 최신 빌드에서는 미측정(null)이므로 0으로 표기하지 않습니다." if audit_val else "아직 집계된 공리 감사 기록이 없습니다."},
        ],
        "all": [
            {"label": "전체 문장 단위", "value": f"{all_units:,}", "delta": f"{len(first_row['corpora'])}종 → {len(latest_row['corpora'])}종 확장", "ok": True,
             "tip": f"{len(latest_row['corpora'])}개 코퍼스 전체 합산 규범 분석 단위입니다."},
            {"label": "통합 IR 파싱률 (전체 코퍼스)", "value": p2(all_ir), "delta": f"{all_ir_diff:+.2f}%p", "ok": all_ir_diff >= 0,
             "tip": f"{all_parsed:,} / {ir_units:,} 문장 단위. 서술형 판례·심판례가 포함되어 법령 단독보다 낮습니다."},
            {"label": "통합 유효 인용률 (전체 코퍼스)", "value": p2(all_refs_pct), "delta": f"{all_refs_diff:+.2f}%p", "ok": all_refs_diff >= 0,
             "tip": f"{all_refs_ok:,} / {all_refs:,} 인용. 헌재결정례·판례의 구법 인용이 포함됩니다."},
            {"label": "원문 대조 확인", "value": f"{len(confirmed_live)}건", "delta": f"A {grade_counts['A']} · C {grade_counts['C']} · M {grade_counts['M']}", "ok": True,
             "tip": f"사람이 원문 XML과 대조해 확인한 발견 수입니다. 표본 확인 {yes_cnt}건 · 거짓 {no_cnt}건({false_pct}%)."},
        ],
    }

    # Build history rows (newest first)
    build_items = []
    for i in range(len(rows) - 1, -1, -1):
        r = rows[i]
        l_m = r["corpora"]["law"]
        o_m = r["corpora"]["ordin"]
        d_str = f"{r['finished'][5:7]}.{r['finished'][8:10]}"
        sha = r["commit"][:7]
        l_ir = p2(pct(l_m["parsed"], l_m["units"]))
        sec = r.get("build", {}).get("seconds")
        mem = r.get("build", {}).get("peak_bytes")
        time_s = f"{sec / 3600:.1f}h" if sec else "시간 미집계"
        mem_s = f"{mem / 2**30:.1f} GiB" if mem else "메모리 미집계"
        if i == len(rows) - 1 and i > 0:
            p_m = rows[i - 1]["corpora"]["law"]
            d_ir = pct(l_m["parsed"], l_m["units"]) - pct(p_m["parsed"], p_m["units"])
            prev_a = next(
                (rows[j]["corpora"]["law"].get("grade_a") for j in range(i - 1, -1, -1)
                 if rows[j]["corpora"]["law"].get("grade_a") is not None),
                None,
            )
            a_pill = (
                f"A 신호 {l_m['grade_a'] - prev_a:+,}"
                if l_m.get("grade_a") is not None and prev_a is not None
                else "A 신호 미집계"
            )
            headline = f"IR {l_ir} · 빌드 {time_s}"
            pills = [f"법령 IR {d_ir:+.2f}%p", a_pill, time_s]
        elif len(r["corpora"]) > len(first_row["corpora"]) and i > 0:
            headline = f"코퍼스 {len(first_row['corpora'])}종 → {len(r['corpora'])}종 확장"
            first_a = first_row["corpora"]["law"].get("grade_a")
            a_pill = (
                f"A 신호 {l_m['grade_a'] - first_a:+,}"
                if l_m.get("grade_a") is not None and first_a is not None
                else "A 신호 미집계"
            )
            pills = [f"+{len(r['corpora']) - len(first_row['corpora'])}개 원문 유형", a_pill]
        else:
            headline = "기준선 · 원문 왕복 100%"
            aud = sum(m["audit_declarations"] for m in r["corpora"].values() if m.get("audit_declarations") is not None)
            pills = [f"Lean 감사 {aud:,}" if aud else "기준선", f"{l_m['laws'] + o_m['laws']:,}건"]
        detail = f"스냅샷 {r['snapshot'].get('date') or '?'} · {len(r['corpora'])}개 코퍼스 · 자치법규 IR {p2(pct(o_m['parsed'], o_m['units']))} · {mem_s}."
        build_items.append({
            "date": d_str, "sha": sha, "badge": "최신" if i == len(rows) - 1 else "",
            "headline": headline, "pills": pills, "detail": detail,
        })

    gh = gh_live or parse_github_from_md(root / "reports/latest.md")
    comment = extract_comment(root / "reports/latest.md")

    return {
        "latest_date": latest_date,
        "build_date": build_date,
        "snap_date": snap_date,
        "commit": commit,
        "short_sha": short_sha,
        "b_hrs_str": b_hrs_str,
        "b_mem_str": b_mem_str,
        "speed_delta": speed_delta,
        "core_laws": core_laws,
        "all_units": all_units,
        "rt_pct": p2(pct(rt_ok, rt_chk)),
        "rt_ok": rt_ok,
        "law_ir": p2(law_ir),
        "law_ir_diff_first": f"{law_ir_diff_first:+.2f}%p",
        "law_refs": p2(law_refs),
        "law_refs_diff_first": f"{law_refs_diff_first:+.2f}%p",
        "all_ir_str": p2(all_ir),
        "all_ir_diff_detail": (
            f"{all_ir_diff:+.2f}%p · 앞 빌드({prev_build_date})"
            if has_prev_all_ir and prev_build_date
            else (f"비교할 값 없음 · 앞 빌드({prev_build_date})" if prev_build_date else "기준")
        ),
        "law_a_diff_first": f"{law_a_diff_first:+,}건",
        "first_law_ir": p2(pct(first_law["parsed"], first_law["units"])),
        "prev_hrs": f"{prev_sec / 3600:.1f}h" if prev_sec else "—",
        "corpora_count_first": len(first_row["corpora"]),
        "corpora_count_latest": len(latest_row["corpora"]),
        "hier_core": hier_core,
        "hier_ext": hier_ext,
        "cat_sum": cat_sum,
        "val_sum": val_sum,
        "audit_val": audit_val,
        "kpis": kpis,
        "charts_svg": charts_svg,
        "corpora_html": corpora_html,
        "signals_html": signals_html,
        "confirmed_live": confirmed_live,
        "yes_cnt": yes_cnt,
        "no_cnt": no_cnt,
        "false_pct": false_pct,
        "grade_counts": grade_counts,
        "build_items": build_items,
        "gh": gh,
        "comment": comment,
        "archive_dates": archive_dates,
    }


def asset_ver(root: Path, rel: str) -> str:
    p = root / rel
    if not p.is_file():
        return "1"
    return hashlib.sha256(p.read_bytes()).hexdigest()[:8]


def head_block(title: str, desc: str, canonical: str, og_type: str, root_rel: str, noindex: bool = False, json_ld: dict | None = None, css_v: str = "1") -> str:
    robots = '<meta name="robots" content="noindex, follow">' if noindex else '<meta name="robots" content="index, follow">'
    ld_tag = f'<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>' if json_ld else ""
    og_img = f"{BASE_URL}/assets/img/og.png"
    return f"""<!DOCTYPE html>
<html lang="ko" data-theme="mist">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(desc)}">
  {robots}
  <link rel="canonical" href="{esc(canonical)}">
  <meta name="theme-color" id="themeColorMeta" content="#f8f7f4">
  <meta property="og:type" content="{esc(og_type)}">
  <meta property="og:locale" content="ko_KR">
  <meta property="og:site_name" content="klaw-lean4 검증 보고서">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(desc)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{esc(og_img)}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(desc)}">
  <meta name="twitter:image" content="{esc(og_img)}">
  <link rel="icon" href="{root_rel}assets/img/logo.svg" type="image/svg+xml">
  <link rel="alternate" type="application/atom+xml" title="klaw-lean4 검증 보고서" href="{BASE_URL}/feed.xml">
  <link rel="sitemap" type="application/xml" href="{BASE_URL}/sitemap.xml">
  <script>(function(){{try{{var s=localStorage.getItem("klaw-report-theme");var t=(s==="obsidian"||s==="mist")?s:(window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches?"obsidian":"mist");document.documentElement.setAttribute("data-theme",t);var m=document.getElementById("themeColorMeta");if(m)m.setAttribute("content",t==="obsidian"?"#0a0b0e":"#f8f7f4");}}catch(_){{}}}})();</script>
  <link rel="stylesheet" href="{root_rel}assets/css/site.css?v={esc(css_v)}">
  {ld_tag}
</head>"""


def header_html(root_rel: str, home_nav: bool, latest_date: str = "") -> str:
    prefix = "" if home_nav else f"{root_rel}"
    report_href = f"{root_rel}reports/{latest_date}/" if latest_date else f"{root_rel}reports/latest/"
    report_btn = (
        f'<a href="{esc(report_href)}" class="header-report-link font-code">정식 보고서 ↗</a>'
        if home_nav
        else f'<a href="{root_rel or "./"}" class="header-report-link font-code">← 대시보드</a>'
    )
    return f"""<a class="skip-link" href="#main">본문으로 건너뛰기</a>
  <div id="app">
    <div class="ambient-aura" aria-hidden="true"></div>
    <div class="site-header-wrap">
      <header class="container top-header">
        <a href="{root_rel or './'}" class="brand-link">
          <img src="{root_rel}assets/img/logo.svg" alt="" width="24" height="24">
          <span>klaw-lean4</span>
          <span class="brand-tag">REPORTS</span>
        </a>
        <nav aria-label="스토리 섹션" class="top-nav">
          <a href="{prefix}#what">범위</a>
          <a href="{prefix}#how">아키텍처</a>
          <a href="{prefix}#results">결과·증거</a>
          <a href="{prefix}#growth">추이</a>
          <a href="{prefix}#archive">아카이브</a>
        </nav>
        <div class="header-actions">
          {report_btn}
          <button id="themeToggle" type="button" aria-label="다크 모드로 전환" aria-pressed="false" class="theme-btn">
            <svg class="theme-show-mist" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>
            </svg>
            <svg class="theme-show-obsidian" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="4"/>
              <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>
            </svg>
            <span class="theme-show-mist">다크</span>
            <span class="theme-show-obsidian">라이트</span>
          </button>
        </div>
      </header>
      <div id="readProgress" class="read-progress" aria-hidden="true"></div>
    </div>"""


def footer_html(st: dict) -> str:
    return f"""    <footer class="container site-footer">
      <div class="footer-row">
        <span class="font-code">klaw-lean4 · {esc(st['short_sha'])} · 스냅샷 {esc(st['snap_date'])} · 결정적 검증 (LLM 0) · Apache 2.0</span>
        <div class="footer-links">
          <a href="{REPO_URL}" target="_blank" rel="noopener">klaw-lean4</a>
          <a href="{REPORTS_REPO_URL}" target="_blank" rel="noopener">reports</a>
          <a href="{BASE_URL}/data/metrics.jsonl">metrics.jsonl</a>
          <a href="{BASE_URL}/feed.xml">RSS</a>
        </div>
      </div>
    </footer>
    <div id="globalTooltip" role="tooltip" data-open="false" aria-hidden="true"></div>
  </div>"""


def render_index(st: dict) -> str:
    title = f"klaw-lean4 검증 보고서 — 대한민국 법령 {st['core_laws']:,}건 Lean 4 형식 검증"
    desc = (
        f"법제처(law.go.kr) 법령·자치법규 {st['core_laws']:,}건 및 8개 코퍼스 {st['all_units']:,} 문장 단위를 "
        f"결정적 컴파일러와 Lean 4 커널로 검증한 정기 보고서. IR 파싱률 {st['law_ir']}, 유효 인용률 {st['law_refs']}, 실행 중 LLM 0회."
    )
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebSite", "name": "klaw-lean4 검증 보고서", "url": f"{BASE_URL}/", "inLanguage": "ko-KR"},
            {"@type": "Organization", "name": "klaw-lean4", "url": REPO_URL},
            {"@type": "SoftwareSourceCode", "name": "klaw-lean4", "codeRepository": REPO_URL, "programmingLanguage": ["Rust", "Python", "Lean 4"], "license": "https://opensource.org/license/apache-2-0"},
            {
                "@type": "Dataset",
                "name": "klaw-lean4 코퍼스 검증 지표 시계열",
                "description": desc,
                "url": f"{BASE_URL}/",
                "license": "https://opensource.org/license/apache-2-0",
                "dateModified": st["latest_date"],
                "distribution": [{"@type": "DataDownload", "encodingFormat": "application/x-ndjson", "contentUrl": f"{BASE_URL}/data/metrics.jsonl"}],
            },
        ],
    }

    # Act 1 hierarchy bars
    def hier_bars_html(items: list[dict], core_style: bool) -> str:
        out = []
        for h in items:
            color = "var(--sm-ok)" if h["pct"] >= 97 else "var(--sm-ink)"
            fill_cls = "bar-fill-core" if core_style else "bar-fill-ext"
            out.append(
                f'<div><div class="hier-row"><span class="hier-name-wrap"><span class="lv-tag">{esc(h["lv"])}</span>'
                f'<span class="truncate" style="font-weight:500;">{esc(h["name"])}</span></span>'
                f'<span class="font-num" style="flex-shrink:0;"><span class="muted" style="margin-right:8px;font-size:12px;">{h["units"]}</span>'
                f'<strong style="color:{color};">{h["pct"]:.2f}%</strong></span></div>'
                f'<div class="bar-track"><div class="bar-fill {fill_cls}" style="width:{h["pct"]:.2f}%;"></div></div></div>'
            )
        return "".join(out)

    # Act 2 pipeline steps
    audit_txt = f"{st['audit_val']:,}" if st["audit_val"] is not None else "표준 공리"
    pipe_steps = [
        {"inLabel": "INPUT · 과학기술기본법 시행규칙 XML", "inCode": "제9조 ① 영 제49조제3호 라목의 규정에 따라 육성대상으로 지정하는 법인 또는 단체는…",
         "outLabel": "OUTPUT · 조문 트리 & 왕복 검증", "outCode": f"ArticleTree {{ 조: 9, 항: 1, 인용: [영 제49조 제3호 라목] }}  →  원문 왕복 {st['rt_pct']} 일치"},
        {"inLabel": "INPUT · 링커 인용 해석", "inCode": '과학기술기본법 시행규칙 제9조  →  "영 제49조제3호 라목"',
         "outLabel": "OUTPUT · 대상 대조 & 구조 신호", "outCode": "대상: 과학기술기본법 시행령 제49조 제3호 → 하위 목(目) 없음 → 구조 신호 A (danglingMok)"},
        {"inLabel": "INPUT · Earley + SPPF 문장 파서", "inCode": '문화유산·미술품 물납 심의 규정 제5조 제1항("요청해야 한다") ↔ 제2항("요청할 수 없다")',
         "outLabel": "OUTPUT · 규범 IR (모든 읽기 보존)", "outCode": "제1항 의무 ↔ 제2항 권한없음 → 증인 상황 충돌 후보 C (임의 해석 선택 없음)"},
        {"inLabel": "INPUT · 약사법 제21조의2 제2항 (Yaksa.lean)", "inCode": "theorem no_conflict_all_readings : ∀ bs ∈ readings, ∀ v, sat (bs.map (fitClause 1)) v = true → clash A b v = false",
         "outLabel": "OUTPUT · Lean 4 커널 & 공리 감사", "outCode": f"fit_resolves_all 적용 증명 완료 · #audit_axioms ok: {audit_txt} (표준 공리 3종만 사용, LLM 0)"},
    ]

    # Act 3 KPIs SSR
    kpi_cards = []
    for item in st["kpis"]["core"]:
        c = "var(--sm-ok)" if item["ok"] else "var(--sm-ink-muted)"
        kpi_cards.append(
            f'<div class="surface-card" style="padding:20px;display:flex;flex-direction:column;justify-content:space-between;gap:12px;">'
            f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">'
            f'<span class="muted" style="font-size:12px;font-weight:600;">{esc(item["label"])}</span>'
            f'<span class="q-tip" role="button" tabindex="0" aria-label="{esc(item["label"])} 설명" data-tip="{esc(item["tip"])}">?</span></div>'
            f'<div><div class="font-kpi">{esc(item["value"])}</div>'
            f'<div class="font-num" style="font-size:12px;margin-top:6px;color:{c};">{esc(item["delta"])}</div></div></div>'
        )

    # Act 3 Findings SSR (Evidence Dossier)
    finding_rows = []
    for idx, f in enumerate(st["confirmed_live"]):
        g = f["grade"]
        kind_disp = KIND_LABELS.get(f["kind"], f["kind"])
        p1, p2_place = f["places"][0], (f["places"][1] if len(f["places"]) > 1 else f["places"][0])
        title_s = p1["law"]
        summary_s = f"{p1['art']} · {p2_place['art']}" if p1["law"] == p2_place["law"] else f"{p1['art']} · {p2_place['law']} {p2_place['art']}"
        if f.get("term"):
            summary_s += f" ({f['term']})"
        hidden_cls = "" if idx == 0 else " hidden"
        exp_lbl = "접기" if idx == 0 else "원문 비교"
        finding_rows.append(
            f'<article class="list-item" data-grade="{esc(g)}">'
            f'<button type="button" class="accordion-btn" aria-expanded="{"true" if idx == 0 else "false"}">'
            f'<div class="accordion-head">'
            f'<span class="grade-badge grade-{esc(g)}">{esc(g)} · {esc(kind_disp)}</span>'
            f'<span style="font-size:14.5px;font-weight:700;letter-spacing:-0.015em;">{esc(title_s)}</span>'
            f'<span class="muted truncate font-code" style="font-size:12px;">{esc(summary_s)}</span></div>'
            f'<span class="toggle-label">{exp_lbl}</span></button>'
            f'<div class="finding-body{hidden_cls}" style="margin-top:16px;">'
            f'<p class="finding-fact">{esc(f["fact"])}</p>'
            f'<div class="grid-2">'
            f'<blockquote class="quote-box"><div class="quote-cite font-code"><span>{esc(p1["law"])}</span><span>{esc(p1["art"])}</span></div><p class="quote-text">“{esc(p1["quote"])}”</p></blockquote>'
            f'<blockquote class="quote-box"><div class="quote-cite font-code"><span>{esc(p2_place["law"])}</span><span>{esc(p2_place["art"])}</span></div><p class="quote-text">“{esc(p2_place["quote"])}”</p></blockquote>'
            f'</div></div></article>'
        )

    # Act 4 Build history SSR
    build_rows = []
    for idx, b in enumerate(st["build_items"]):
        hidden_cls = "" if idx == 0 else " hidden"
        exp_lbl = "접기" if idx == 0 else "세부 정보"
        badge_html = f'<span style="padding:2px 7px;border-radius:5px;background:var(--sm-ok-bg);color:var(--sm-ok);font-weight:600;font-size:11px;">{esc(b["badge"])}</span>' if b["badge"] else ""
        pills_html = "".join(f'<span class="pill-chip font-num">{esc(p)}</span>' for p in b["pills"])
        build_rows.append(
            f'<div class="list-item">'
            f'<button type="button" class="accordion-btn" aria-expanded="{"true" if idx == 0 else "false"}">'
            f'<div style="min-width:0;">'
            f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;">'
            f'<span class="font-code" style="font-weight:600;">{esc(b["date"])}</span>'
            f'<span class="font-code muted">{esc(b["sha"])}</span>{badge_html}</div>'
            f'<div style="font-size:14.5px;font-weight:700;margin-top:6px;letter-spacing:-0.015em;">{esc(b["headline"])}</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">{pills_html}</div></div>'
            f'<span class="toggle-label">{exp_lbl}</span></button>'
            f'<p class="build-detail{hidden_cls} muted" style="margin:12px 0 0;font-size:12.5px;">{esc(b["detail"])}</p></div>'
        )

    # Milestones & Bugs
    ms_html = []
    for m in st["gh"]["milestones"]:
        bar_c = "var(--sm-ok)" if m["pct"] == 100 else "var(--sm-signal)"
        txt_c = "var(--sm-ok)" if m["pct"] == 100 else "var(--sm-ink)"
        ms_html.append(
            f'<div><div class="hier-row"><span style="font-weight:500;">{esc(m["title"])}</span>'
            f'<span class="font-num" style="font-weight:600;color:{txt_c};">{m["pct"]}%</span></div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{m["pct"]}%;background:{bar_c};"></div></div></div>'
        )

    bug_lis = []
    for bg in st["gh"]["open_bugs"]:
        bug_lis.append(
            f'<li><div style="display:flex;align-items:baseline;gap:10px;min-width:0;">'
            f'<a href="{REPO_URL}/issues/{bg["number"]}" target="_blank" rel="noopener" class="font-code signal-text" style="font-size:12px;font-weight:600;text-decoration:none;flex-shrink:0;">#{bg["number"]}</a>'
            f'<span class="truncate">{esc(bg["title"])}</span></div></li>'
        )
    if not bug_lis:
        if st["gh"]["total_bugs"] is None:
            bug_lis.append('<li class="muted">열린 버그 집계 실패 — GitHub 기록을 확인하지 못했습니다.</li>')
        else:
            bug_lis.append('<li class="muted">열린 버그 이슈가 없습니다.</li>')

    arch_lis = []
    for i, d_str in enumerate(st["archive_dates"]):
        badge = '<span style="padding:2px 7px;border-radius:5px;background:var(--sm-ok-bg);color:var(--sm-ok);font-size:11px;font-weight:600;margin-left:8px;">최신</span>' if i == 0 else ""
        arch_lis.append(
            f'<li><div><a href="reports/{d_str}/" class="font-code" style="font-weight:600;text-decoration:none;">{d_str}</a>{badge}</div>'
            f'<div style="display:flex;gap:12px;font-size:12px;"><a href="reports/{d_str}/" style="text-decoration:none;font-weight:500;">웹 보고서</a>'
            f'<a href="{REPORTS_REPO_URL}/blob/main/reports/{d_str}.md" target="_blank" rel="noopener" class="muted" style="text-decoration:none;">Markdown</a></div></li>'
        )

    comment_text = esc(st["comment"]) if st["comment"] else (
        '이번 기간에 작성된 운영자 코멘트가 없습니다. <code class="font-code">reports/latest.md</code>에 코멘트를 남기면 다음 배포 때 반영됩니다.'
    )

    client_data = {
        "hierExtCount": len(st["hier_ext"]),
        "pipeSteps": pipe_steps,
        "kpis": st["kpis"],
        "drawers": {"corpora": st["corpora_html"], "signals": st["signals_html"]},
        "charts": st["charts_svg"],
    }
    json_payload = json.dumps(client_data, ensure_ascii=False).replace("</", "<\\/")

    return f"""{head_block(title, desc, f"{BASE_URL}/", "website", "", False, ld, css_v=st["css_v"])}
<body>
  {header_html("", True, st["latest_date"])}
  <main id="main" class="container main-stack">

    <!-- MASTHEAD & HERO -->
    <section aria-labelledby="hero-title" class="section-stack" style="gap:28px;">
      <div class="masthead-bar">
        <div class="masthead-meta">
          <span style="display:inline-flex;align-items:center;gap:7px;color:var(--sm-ink);font-weight:600;">
            <span class="live-dot"></span>
            EDITION {esc(st['latest_date'])}
          </span>
          <span class="masthead-sep">/</span>
          <span>SNAPSHOT {esc(st['snap_date'])}</span>
          <span class="masthead-sep">/</span>
          <span>BUILD {esc(st['build_date'])}</span>
          <span class="masthead-sep">/</span>
          <a href="{REPO_URL}/commit/{esc(st['commit'])}" target="_blank" rel="noopener" style="text-decoration:none;">COMMIT {esc(st['short_sha'])}</a>
        </div>
        <div style="display:inline-flex;align-items:center;gap:8px;">
          <span style="color:var(--sm-ok);font-weight:600;">DETERMINISTIC · LLM 0</span>
          <span class="q-tip" role="button" tabindex="0" aria-label="결정적 검증 설명" data-tip="법제처 XML 원문을 결정적 컴파일러와 Lean 4 커널로만 검사합니다. 실행 중 언어 모델 호출은 0회이며, 동일 입력에서 항상 같은 결과가 나옵니다.">?</span>
        </div>
      </div>

      <div class="hero-row">
        <div style="display:flex;flex-direction:column;gap:14px;">
          <h1 id="hero-title" class="font-hero">대한민국 법령 {st['core_laws']:,}건,<br>컴파일하고 증명했습니다.</h1>
          <p class="hero-lead">법제처 원문 XML을 결정적 파서로 읽어 규범 IR로 옮기고, 조문 인용·수치·규범 충돌을 Lean 4 커널과 공리 감사로 검증한 정기 현황 보고서입니다.</p>
        </div>
        <div class="hero-actions">
          <a href="#results" class="btn-toss-signal">결과 및 증거 보기</a>
          <a href="reports/{esc(st['latest_date'])}/" class="btn-toss-ghost">정식 보고서 읽기</a>
          <a href="{REPO_URL}" target="_blank" rel="noopener" class="btn-toss-ghost">GitHub ↗</a>
        </div>
      </div>

      <!-- 4-COLUMN EXECUTIVE METRIC STRIP -->
      <div class="exec-strip" aria-label="핵심 요약 지표">
        <a href="#what" class="exec-cell">
          <div class="exec-cell-top">
            <span class="exec-label">전수 검증 법령·자치법규</span>
            <span class="font-code muted" style="font-size:11px;">01</span>
          </div>
          <div class="exec-val">{st['core_laws']:,}<span style="font-size:16px;font-weight:600;margin-left:3px;">건</span></div>
          <div class="exec-sub font-num">{st['corpora_count_latest']}종 코퍼스 · {st['all_units'] // 10000:,}만 문장 단위</div>
        </a>
        <a href="#results" class="exec-cell">
          <div class="exec-cell-top">
            <span class="exec-label">규범 IR 파싱률</span>
            <span class="font-code ok-text" style="font-size:11px;font-weight:600;">{esc(st['law_ir_diff_first'])}</span>
          </div>
          <div class="exec-val">{esc(st['law_ir'])}</div>
          <div class="exec-sub font-num">법령·행정규칙 기준 · 기준선 대비</div>
        </a>
        <a href="#results" class="exec-cell">
          <div class="exec-cell-top">
            <span class="exec-label">유효 인용률</span>
            <span class="font-code ok-text" style="font-size:11px;font-weight:600;">{esc(st['law_refs_diff_first'])}</span>
          </div>
          <div class="exec-val">{esc(st['law_refs'])}</div>
          <div class="exec-sub font-num">법령·행정규칙 기준 · 왕복 일치 {esc(st['rt_pct'])}</div>
        </a>
        <a href="#findingsList" class="exec-cell">
          <div class="exec-cell-top">
            <span class="exec-label">원문 대조 확인 사례</span>
            <span class="font-code signal-text" style="font-size:11px;font-weight:600;">VERIFIED</span>
          </div>
          <div class="exec-val">{len(st['confirmed_live'])}<span style="font-size:16px;font-weight:600;margin-left:3px;">건</span></div>
          <div class="exec-sub font-num">구조 A {st['grade_counts']['A']} · 충돌 C {st['grade_counts']['C']} · 정의 M {st['grade_counts']['M']}</div>
        </a>
      </div>
    </section>

    <!-- ACT 1: WHAT -->
    <section id="what" aria-labelledby="what-title" class="section-stack section-divider">
      <div>
        <div class="section-kicker"><span class="section-kicker-num">01</span><span>/ SCOPE &amp; HIERARCHY</span></div>
        <div class="section-title-row">
          <h2 id="what-title" class="font-section">무엇을 검증하나</h2>
          <span class="q-tip" role="button" tabindex="0" aria-label="검증 대상 설명" data-tip="헌법·법률·시행령·시행규칙·행정규칙·자치법규(핵심 {st['core_laws']:,}건)와 판례·헌재결정례·행정심판례·법령해석례·조약·별표목록까지 법제처 {st['corpora_count_latest']}개 코퍼스를 전수 검증합니다.">?</span>
        </div>
        <p class="section-lead">헌법부터 자치법규 규칙까지 대한민국 법령의 모든 위계와 판례·결정례를 동일한 결정적 파이프라인에 통과시킵니다.</p>
      </div>

      <div class="grid-12">
        <div class="span-4 surface-card card-pad scale-stack">
          <div class="scale-item">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="muted" style="font-size:12px;font-weight:600;">핵심 법령·자치법규</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="핵심 법령 설명" data-tip="법령·행정규칙과 자치법규 합계 {st['core_laws']:,}건입니다.">?</span>
            </div>
            <div class="font-kpi">{st['core_laws']:,}건</div>
          </div>
          <div class="scale-item">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="muted" style="font-size:12px;font-weight:600;">전체 문장 단위 ({st['corpora_count_latest']}종)</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="문장 단위 설명" data-tip="법령·자치법규에 판례·헌재결정례·행정심판례·법령해석례·조약·별표목록을 합산한 규범 분석 단위입니다.">?</span>
            </div>
            <div class="font-kpi">{st['all_units']:,}</div>
          </div>
          <div class="scale-item">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="muted" style="font-size:12px;font-weight:600;">원문 왕복 일치</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="원문 왕복 설명" data-tip="파싱한 조문 트리를 다시 글자로 되돌렸을 때 {st['rt_ok']:,}조문이 원문과 {st['rt_pct']} 일치합니다.">?</span>
            </div>
            <div class="font-kpi ok-text">{esc(st['rt_pct'])}</div>
          </div>
        </div>

        <div class="span-8 surface-card card-pad" style="display:flex;flex-direction:column;justify-content:space-between;gap:20px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15.5px;font-weight:700;letter-spacing:-0.015em;">법령 위계별 IR 파싱률</h3>
              <span class="q-tip" role="button" tabindex="0" aria-label="IR 파싱률 설명" data-tip="문법 파서가 규범 IR로 읽어 낸 문장 비율입니다. 읽지 못한 문장은 억지로 추측하지 않고 형식화 실패로 따로 셉니다.">?</span>
            </div>
            <span class="font-code muted" style="font-size:11px;">L0 CONSTITUTION → L6 RULES</span>
          </div>

          <div class="hier-grid">{hier_bars_html(st['hier_core'], True)}</div>
          <div id="hierExtGrid" class="hier-grid hidden" style="padding-top:16px;border-top:1px solid var(--sm-border);">{hier_bars_html(st['hier_ext'], False)}</div>

          <div class="card-foot">
            <span class="font-num">{f"법제처 원문 카탈로그 {st['cat_sum']:,}건 중 {st['val_sum']:,}건 본문 XML 확보" if st['cat_sum'] else "법제처 원문 카탈로그 집계 미수신"}</span>
            <button id="extHierBtn" type="button" class="text-btn">확장 {len(st['hier_ext'])}종 더 보기</button>
          </div>
        </div>
      </div>
    </section>

    <!-- ACT 2: HOW -->
    <section id="how" aria-labelledby="how-title" class="section-stack section-divider">
      <div>
        <div class="section-kicker"><span class="section-kicker-num">02</span><span>/ ARCHITECTURE</span></div>
        <div class="section-title-row">
          <h2 id="how-title" class="font-section">어떻게 검증하나</h2>
          <span class="q-tip" role="button" tabindex="0" aria-label="파이프라인 설명" data-tip="각 단계를 누르면 실제 대한민국 법령 조문이 파싱·연결·규범 IR·Lean 4 정리를 거쳐 어떻게 검증되는지 바로 확인할 수 있습니다.">?</span>
        </div>
        <p class="section-lead">확률적 추론을 배제하고 컴파일러 이론과 형식 증명 커널만으로 재현 가능한 결론을 도출합니다.</p>
      </div>

      <div class="principle-grid">
        <div class="principle-card">
          <span class="principle-num">PRINCIPLE 01</span>
          <div class="principle-title">실행 중 LLM 0회</div>
          <p class="principle-desc">원문 파싱, 인용 해석, 규범 IR 생성, 충돌 검사 전 과정이 결정적 코드로 실행됩니다.</p>
        </div>
        <div class="principle-card">
          <span class="principle-num">PRINCIPLE 02</span>
          <div class="principle-title">해석 갈림 보존</div>
          <p class="principle-desc">문법상 중의적인 조문은 임의로 고르지 않고 모든 읽기를 매개변수로 남겨 검증합니다.</p>
        </div>
        <div class="principle-card">
          <span class="principle-num">PRINCIPLE 03</span>
          <div class="principle-title">Lean 4 커널 공리 감사</div>
          <p class="principle-desc">sorry·admit·새 공리를 금지하며 표준 공리 3종만 통과한 정리만 증명 결과로 인정합니다.</p>
        </div>
      </div>

      <div class="oled-stage">
        <div class="stage-chrome">
          <div style="display:inline-flex;align-items:center;gap:10px;">
            <span class="stage-dots" aria-hidden="true"><span class="stage-dot"></span><span class="stage-dot"></span><span class="stage-dot"></span></span>
            <span>klaw-pipeline · interactive trace inspector</span>
          </div>
          <span>DETERMINISTIC KERNEL</span>
        </div>
        <div class="stage-body">
          <div class="grid-pipe" role="tablist" aria-label="검증 파이프라인 4단계">
            <button type="button" role="tab" aria-selected="true" data-step="0" class="pipe-tab is-active">
              <div class="pipe-tab-num font-code">01 PARSE</div>
              <div class="pipe-tab-name">조문 트리</div>
              <div class="pipe-tab-meta font-num">왕복 {esc(st['rt_pct'])}</div>
            </button>
            <button type="button" role="tab" aria-selected="false" data-step="1" class="pipe-tab">
              <div class="pipe-tab-num font-code">02 RESOLVE</div>
              <div class="pipe-tab-name">링커·구조</div>
              <div class="pipe-tab-meta font-num">유효 {esc(st['law_refs'])}</div>
            </button>
            <button type="button" role="tab" aria-selected="false" data-step="2" class="pipe-tab">
              <div class="pipe-tab-num font-code">03 SEMANTIC IR</div>
              <div class="pipe-tab-name">읽기 보존</div>
              <div class="pipe-tab-meta font-num">파싱 {esc(st['law_ir'])}</div>
            </button>
            <button type="button" role="tab" aria-selected="false" data-step="3" class="pipe-tab">
              <div class="pipe-tab-num font-code">04 KERNEL</div>
              <div class="pipe-tab-name">Lean 4 감사</div>
              <div class="pipe-tab-meta font-num">sorry 0</div>
            </button>
          </div>

          <div id="pipeTrace" class="grid-2">
            <div class="oled-tile">
              <div class="font-code" style="font-size:11px;margin-bottom:8px;color:#8c95a6;">{esc(pipe_steps[0]['inLabel'])}</div>
              <div class="font-code" style="font-size:12.5px;line-height:1.65;color:#f3f4f6;">{esc(pipe_steps[0]['inCode'])}</div>
            </div>
            <div class="oled-tile" style="border-color:rgba(240,100,56,0.42);">
              <div class="font-code" style="font-size:11px;margin-bottom:8px;color:#ff855e;">{esc(pipe_steps[0]['outLabel'])}</div>
              <div class="font-code" style="font-size:12.5px;line-height:1.65;color:#f3f4f6;">{esc(pipe_steps[0]['outCode'])}</div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- ACT 3: RESULTS & EVIDENCE DOSSIER -->
    <section id="results" aria-labelledby="results-title" class="section-stack section-divider" style="gap:36px;">
      <div class="section-head">
        <div>
          <div class="section-kicker"><span class="section-kicker-num">03</span><span>/ FINDINGS &amp; METRICS</span></div>
          <div class="section-title-row">
            <h2 id="results-title" class="font-section">검증 결과와 원문 증거</h2>
            <span class="q-tip" role="button" tabindex="0" aria-label="결과 지표 설명" data-tip="핵심 법령 2종(법령·자치법규)과 확장 전체 {st['corpora_count_latest']}종 결과를 나눠 비교합니다. 세부 표는 오른쪽 버튼으로 펼쳐 봅니다.">?</span>
          </div>
        </div>
        <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;">
          <div class="seg-group" role="tablist" aria-label="결과 범위 선택">
            <button type="button" role="tab" aria-selected="true" data-scope="core" class="scope-tab seg-btn is-active">핵심 법령</button>
            <button type="button" role="tab" aria-selected="false" data-scope="all" class="scope-tab seg-btn">전체 {st['corpora_count_latest']}종</button>
          </div>
          <button type="button" data-drawer="corpora" class="drawer-btn seg-btn is-outline">코퍼스 {st['corpora_count_latest']}종 표</button>
          <button type="button" data-drawer="signals" class="drawer-btn seg-btn is-outline">신호·미파싱</button>
        </div>
      </div>

      <div style="display:flex;flex-direction:column;gap:16px;">
        <div id="kpiGrid" class="grid-4">{''.join(kpi_cards)}</div>
        <div id="detailDrawer" class="surface-card card-pad hidden"></div>
      </div>

      <div style="display:flex;flex-direction:column;gap:16px;">
        <div class="dossier-toolbar">
          <div class="section-title-row">
            <h3 style="margin:0;font-size:19px;font-weight:700;letter-spacing:-0.02em;">원문 대조 확인 사례 (Evidence Dossier)</h3>
            <span class="q-tip" role="button" tabindex="0" aria-label="원문 대조 사례 설명" data-tip="자동 산출 후보 중 사람이 원문 XML과 직접 대조해 조문 문구 일치를 확인한 {len(st['confirmed_live'])}건입니다. 법적 결론이 아닌 사실 기록입니다. 표본 집계: 확인 {st['yes_cnt']}건 · 거짓(오탐) {st['no_cnt']}건({st['false_pct']}%). 무작위 표본이 아니므로 전체 오탐률로 해석하지 않습니다.">?</span>
          </div>
          <div class="dossier-controls">
            <input id="findingSearch" type="search" class="search-input" placeholder="법령명·조문 검색..." aria-label="원문 대조 사례 검색">
            <div style="display:flex;flex-wrap:wrap;gap:5px;" role="tablist" aria-label="등급 필터">
              <button type="button" data-grade="ALL" class="grade-filter seg-btn is-outline is-active">전체 {len(st['confirmed_live'])}</button>
              <button type="button" data-grade="A" class="grade-filter seg-btn is-outline">구조 A {st['grade_counts']['A']}</button>
              <button type="button" data-grade="C" class="grade-filter seg-btn is-outline">충돌 C {st['grade_counts']['C']}</button>
              <button type="button" data-grade="M" class="grade-filter seg-btn is-outline">정의 M {st['grade_counts']['M']}</button>
            </div>
            <button id="toggleAllFindings" type="button" class="text-btn" style="margin-left:4px;">모두 펼치기</button>
          </div>
        </div>
        <div id="findingsList" class="surface-card list-card">{''.join(finding_rows)}</div>
      </div>
    </section>

    <!-- ACT 4: GROWTH -->
    <section id="growth" aria-labelledby="growth-title" class="section-stack section-divider">
      <div>
        <div class="section-kicker"><span class="section-kicker-num">04</span><span>/ TRAJECTORY</span></div>
        <div class="section-title-row">
          <h2 id="growth-title" class="font-section">빌드 추이와 성장</h2>
          <span class="q-tip" role="button" tabindex="0" aria-label="성장 과정 설명" data-tip="어떤 개선이 어떤 수치 변화로 이어졌는지 빌드별 인과 이력과 마일스톤 진척을 보여줍니다.">?</span>
        </div>
      </div>

      <div class="grid-3">
        <div class="surface-card" style="padding:20px;">
          <div class="muted" style="font-size:12px;font-weight:600;">코퍼스 확장</div>
          <div class="font-kpi" style="font-size:24px;margin:8px 0 4px;">{st['corpora_count_first']}종 → {st['corpora_count_latest']}종</div>
          <div class="ok-text font-num" style="font-size:12px;">{st['all_units'] // 10000:,}만 문장 분석</div>
        </div>
        <div class="surface-card" style="padding:20px;">
          <div class="muted" style="font-size:12px;font-weight:600;">링커·문법 개선</div>
          <div class="font-kpi" style="font-size:24px;margin:8px 0 4px;">{esc(st['first_law_ir'])} → {esc(st['law_ir'])}</div>
          <div class="ok-text font-num" style="font-size:12px;">A 오탐 {esc(st['law_a_diff_first'])}</div>
        </div>
        <div class="surface-card" style="padding:20px;">
          <div class="muted" style="font-size:12px;font-weight:600;">Rust 파이프라인</div>
          <div class="font-kpi" style="font-size:24px;margin:8px 0 4px;">{esc(st['prev_hrs'])} → {esc(st['b_hrs_str'])}</div>
          <div class="ok-text font-num" style="font-size:12px;">{esc(st['speed_delta'])} · 메모리 {esc(st['b_mem_str'])}</div>
        </div>
      </div>

      <div class="chart-panel">
        <div class="section-head" style="align-items:center;">
          <div class="section-title-row">
            <span style="font-size:15px;font-weight:700;">시계열 지표 추이</span>
            <span class="q-tip" role="button" tabindex="0" aria-label="빌드 추이 설명" data-tip="data/metrics.jsonl의 실제 빌드 기록을 그립니다. 각 데이터 포인트에 마우스를 올리면 정확한 수치와 커밋을 볼 수 있으며, 미측정(null) 지점은 빈 원으로 표시합니다.">?</span>
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;" role="tablist" aria-label="차트 지표">
            <button type="button" data-metric="ir" class="chart-tab is-active">IR 파싱</button>
            <button type="button" data-metric="refs" class="chart-tab">유효 인용</button>
            <button type="button" data-metric="grade_a" class="chart-tab">신호(A)</button>
            <button type="button" data-metric="speed" class="chart-tab">빌드 시간</button>
          </div>
        </div>
        <div id="chartWrap" class="table-scroll">{st['charts_svg']['ir']}</div>
      </div>

      <div class="grid-12">
        <div id="buildList" class="span-7 surface-card list-card">{''.join(build_rows)}</div>
        <div class="span-5 surface-card card-pad" style="display:flex;flex-direction:column;justify-content:space-between;gap:24px;">
          <div style="display:flex;flex-direction:column;gap:16px;">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <div class="section-title-row">
                <h3 style="margin:0;font-size:15.5px;font-weight:700;">마일스톤</h3>
                <span class="q-tip" role="button" tabindex="0" aria-label="마일스톤 설명" data-tip="klaw-lean4 GitHub 저장소의 마일스톤별 닫힌 이슈 비율입니다.">?</span>
              </div>
              <span class="font-code muted" style="font-size:11px;">LAST 7 DAYS</span>
            </div>
            <div style="display:flex;flex-direction:column;gap:12px;">{''.join(ms_html)}</div>
          </div>

          <div class="grid-3" style="padding-top:16px;border-top:1px solid var(--sm-border);">
            <div class="surface-secondary" style="padding:12px;border-radius:10px;">
              <div class="font-kpi" style="font-size:22px;">{st['gh']['merged_prs'] if st['gh']['merged_prs'] is not None else '—'}</div>
              <div class="muted" style="font-size:12px;margin-top:2px;">병합 PR</div>
            </div>
            <div class="surface-secondary" style="padding:12px;border-radius:10px;">
              <div class="font-kpi" style="font-size:22px;">{st['gh']['closed_issues'] if st['gh']['closed_issues'] is not None else '—'}</div>
              <div class="muted" style="font-size:12px;margin-top:2px;">닫힌 이슈</div>
            </div>
            <div class="surface-secondary" style="padding:12px;border-radius:10px;">
              <div class="font-kpi signal-text" style="font-size:22px;">{st['gh']['total_bugs'] if st['gh']['total_bugs'] is not None else '—'}</div>
              <div class="muted" style="font-size:12px;margin-top:2px;">열린 버그</div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- CLOSING: BUGS & ARCHIVE -->
    <section id="archive" aria-label="열린 버그 및 아카이브" class="section-stack section-divider">
      <div>
        <div class="section-kicker"><span class="section-kicker-num">05</span><span>/ LIMITATIONS &amp; ARCHIVE</span></div>
        <h2 class="font-section">열린 버그 및 정식 보고서 아카이브</h2>
      </div>
      <div class="grid-2">
        <div class="surface-card card-pad">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
            <div class="section-title-row">
              <h3 style="margin:0;font-size:14.5px;font-weight:700;">열린 버그</h3>
              <span class="q-tip" role="button" tabindex="0" aria-label="알려진 한계 설명" data-tip="앞단(파서·링커)의 충실도는 증명하지 않고 회귀 테스트·N-버전 교차검증으로 측정합니다. 구조 신호(A)에는 링커 오탐이 섞여 있으며 M은 기계적 후보입니다.">?</span>
            </div>
            <span class="font-num" style="font-size:12px;padding:2px 8px;border-radius:5px;background:var(--sm-danger-bg);color:var(--sm-danger);font-weight:600;">{f"{st['gh']['total_bugs']}건" if st['gh']['total_bugs'] is not None else '집계 실패'}</span>
          </div>
          <ul class="clean-list">{''.join(bug_lis)}</ul>
        </div>

        <div class="surface-card card-pad">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
            <div class="section-title-row">
              <h3 style="margin:0;font-size:14.5px;font-weight:700;">날짜별 정식 보고서</h3>
              <span class="q-tip" role="button" tabindex="0" aria-label="자동 배포 설명" data-tip="corpus-build 완료 후 klaw-ir-report가 지표를 커밋하면 GitHub Actions가 이 사이트와 OG 카드·Sitemap을 자동 검증·배포합니다.">?</span>
            </div>
            <button id="commentToggle" type="button" class="text-btn">운영자 코멘트</button>
          </div>
          <ul class="clean-list">{''.join(arch_lis)}</ul>
          <div id="commentBox" class="hidden muted" style="margin-top:12px;padding-top:12px;border-top:1px solid var(--sm-border);font-size:12.5px;line-height:1.6;">{comment_text}</div>
        </div>
      </div>
    </section>
  </main>

  {footer_html(st)}
  <script id="site-data" type="application/json">{json_payload}</script>
  <script src="assets/js/site.js?v={esc(st['js_v'])}" defer></script>
</body>
</html>
"""


def md_inline(text: str) -> str:
    """Escape HTML then format minimal inline Markdown (`code`, **bold**, [link](url))."""
    s = esc(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', s)
    return s


def md_to_html_with_toc(md: str, st: dict | None = None) -> tuple[str, list[tuple[str, str]]]:
    """Minimal, deterministic GFM subset renderer with automatic h2 TOC anchors."""
    lines = md.splitlines()
    out: list[str] = []
    toc: list[tuple[str, str]] = []
    i = 0
    sec_idx = 0
    footnotes: list[tuple[str, str]] = []

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s in (COMMENT_START, COMMENT_END) or not s:
            i += 1
            continue
        fn_m = re.match(r"^\[\^([^\]]+)\]:\s*(.+)$", s)
        if fn_m:
            footnotes.append((fn_m.group(1), fn_m.group(2)))
            i += 1
            continue
        if s.startswith("#"):
            lvl = min(6, len(s) - len(s.lstrip("#")))
            heading_txt = s[lvl:].strip()
            if lvl == 2:
                sec_idx += 1
                sec_id = f"sec-{sec_idx}"
                toc.append((sec_id, heading_txt))
                out.append(f'<h2 id="{sec_id}">{md_inline(heading_txt)}</h2>')
            else:
                out.append(f"<h{lvl}>{md_inline(heading_txt)}</h{lvl}>")
            i += 1
            continue
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s)
        if img_m:
            src = img_m.group(2)
            if src.startswith("charts/"):
                src = "../" + src
            out.append(f'<img src="{esc(src)}" alt="{esc(img_m.group(1))}" loading="lazy">')
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            hdr = [c.strip() for c in s.strip("|").split("|")]
            is_hierarchy_tbl = len(hdr) >= 2 and hdr[0] == "코퍼스" and hdr[1] == "위계"
            is_summary_tbl = len(hdr) >= 3 and hdr[0] == "지표" and hdr[1] == "값"
            i += 2
            rows_html = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if is_hierarchy_tbl and len(cells) >= 2:
                    cells[0] = friendly_corpus_label(cells[0])
                    cells[1] = LEVEL_NAMES.get(cells[1], cells[1])
                elif is_summary_tbl and len(cells) >= 3:
                    if cells[0] == "유효 인용률":
                        cells[0] = "유효 인용률 (전체 코퍼스)"
                    elif cells[0] in ("IR 파싱률", "IR 파싱률 (전체 코퍼스)"):
                        cells[0] = "IR 파싱률 (전체 코퍼스)"
                        if cells[1] == "모름" and st and st.get("all_ir_str") not in (None, "미집계"):
                            cells[1] = st["all_ir_str"]
                            if cells[2].startswith("비교할 값 없음") and st.get("all_ir_diff_detail"):
                                cells[2] = st["all_ir_diff_detail"]
                rows_html.append("<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in cells) + "</tr>")
                i += 1
            out.append('<div class="table-scroll"><table class="data-table"><thead><tr>' + "".join(f"<th>{md_inline(h)}</th>" for h in hdr) + f'</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>')
            continue
        if s.startswith(">"):
            qs = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                qs.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append(f'<blockquote><p>{"<br>".join(md_inline(q) for q in qs if q)}</p></blockquote>')
            continue
        if s.startswith("- "):
            lis = []
            while i < len(lines) and lines[i].strip().startswith("- "):
                lis.append(f"<li>{md_inline(lines[i].strip()[2:])}</li>")
                i += 1
            out.append(f"<ul>{''.join(lis)}</ul>")
            continue
        out.append(f"<p>{md_inline(s)}</p>")
        i += 1

    if footnotes:
        fn_items = "".join(f'<li id="fn-{esc(k)}"><strong>[{esc(k)}]</strong> {md_inline(v)}</li>' for k, v in footnotes)
        sec_idx += 1
        fn_sec_id = f"sec-{sec_idx}"
        toc.append((fn_sec_id, "출처"))
        out.append(f'<section class="footnotes"><h2 id="{fn_sec_id}">출처</h2><ul>{fn_items}</ul></section>')

    body = "\n".join(out)
    body = re.sub(r"\[\^([^\]]+)\]", lambda m: f'<sup><a href="#fn-{esc(m.group(1))}">[{esc(m.group(1))}]</a></sup>', body)
    return body, toc


def render_archive_page(md_path: Path, slug: str, st: dict, is_latest: bool) -> str:
    canon_slug = st["latest_date"] if is_latest else slug
    canon = f"{BASE_URL}/reports/{canon_slug}/"
    title = f"klaw-lean4 보고서 {canon_slug} | klaw-lean4"
    desc = f"klaw-lean4 정기 검증 현황 보고서 ({canon_slug}). 법령·자치법규·판례 코퍼스 빌드 지표 및 원문 대조 발견."
    ld = {
        "@context": "https://schema.org",
        "@type": "Report",
        "name": title,
        "datePublished": canon_slug,
        "url": canon,
        "inLanguage": "ko-KR",
        "isPartOf": {"@type": "WebSite", "url": f"{BASE_URL}/"},
    }
    summary_st = st if canon_slug == st["latest_date"] else None
    body_html, toc_items = md_to_html_with_toc(md_path.read_text(encoding="utf-8"), st=summary_st)
    toc_lis = "".join(f'<li><a href="#{esc(sid)}">{esc(lbl)}</a></li>' for sid, lbl in toc_items)

    dates = st["archive_dates"]
    prev_link = ""
    next_link = ""
    if canon_slug in dates:
        pos = dates.index(canon_slug)
        if pos + 1 < len(dates):
            older = dates[pos + 1]
            prev_link = f'<a href="../{esc(older)}/" class="btn-toss-ghost font-code" style="font-size:12px;">← 이전 보고서 ({esc(older)})</a>'
        if pos > 0:
            newer = dates[pos - 1]
            next_link = f'<a href="../{esc(newer)}/" class="btn-toss-ghost font-code" style="font-size:12px;">다음 보고서 ({esc(newer)}) →</a>'

    return f"""{head_block(title, desc, canon, "article", "../../", noindex=is_latest, json_ld=ld, css_v=st["css_v"])}
<body>
  {header_html("../../", False, st["latest_date"])}
  <main id="main" class="container report-shell">
    <div class="report-topbar">
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
        <a href="../../" style="text-decoration:none;font-weight:600;">← 대시보드</a>
        <span class="masthead-sep">/</span>
        <span class="font-code muted">REPORT {esc(canon_slug)}</span>
      </div>
      <div class="report-topbar-actions">
        <button id="printReportBtn" type="button" class="seg-btn is-outline">인쇄 / PDF 저장</button>
        <a href="{REPORTS_REPO_URL}/blob/main/reports/{esc(canon_slug)}.md" target="_blank" rel="noopener" class="seg-btn is-outline" style="text-decoration:none;">원본 Markdown ↗</a>
      </div>
    </div>

    <div class="report-layout">
      <aside class="report-toc" aria-label="보고서 목차">
        <div class="toc-title">CONTENTS</div>
        <ul class="toc-list">{toc_lis}</ul>
      </aside>

      <article class="surface-card report-prose">
        {body_html}
        <nav class="report-nav-footer" aria-label="이전·다음 보고서">
          <div>{prev_link}</div>
          <div>{next_link}</div>
        </nav>
      </article>
    </div>
  </main>
  {footer_html(st)}
  <script src="../../assets/js/site.js?v={esc(st['js_v'])}" defer></script>
</body>
</html>
"""


def generate_og_assets(out_dir: Path, root: Path, st: dict) -> None:
    """Generate deterministic 1200x630 og.svg and og.png in Editorial Precision style."""
    img_dir = out_dir / "assets/img"
    img_dir.mkdir(parents=True, exist_ok=True)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" width="1200" height="630">
  <rect width="1200" height="630" fill="#0a0b0e"/>
  <rect x="44" y="44" width="1112" height="542" rx="18" fill="#111318" stroke="rgba(255,255,255,0.12)"/>
  <line x1="88" y1="132" x2="1112" y2="132" stroke="rgba(255,255,255,0.09)"/>
  <line x1="88" y1="364" x2="1112" y2="364" stroke="rgba(255,255,255,0.09)"/>
  <circle cx="98" cy="92" r="7" fill="#2dd4bf"/>
  <text x="118" y="99" fill="#939ba8" font-size="20" font-family="monospace">klaw-lean4  ·  EDITION {esc(st['latest_date'])}  ·  DETERMINISTIC (LLM 0)</text>
  <text x="88" y="222" fill="#f3f4f6" font-size="54" font-weight="800" font-family="sans-serif">대한민국 법령 {st['core_laws']:,}건,</text>
  <text x="88" y="294" fill="#f3f4f6" font-size="54" font-weight="800" font-family="sans-serif">컴파일하고 증명했습니다.</text>
  <text x="88" y="416" fill="#939ba8" font-size="18" font-family="monospace">IR PARSING</text>
  <text x="88" y="468" fill="#f06438" font-size="44" font-weight="700" font-family="sans-serif">{esc(st['law_ir'])}</text>
  <text x="410" y="416" fill="#939ba8" font-size="18" font-family="monospace">VALID CITATIONS</text>
  <text x="410" y="468" fill="#2dd4bf" font-size="44" font-weight="700" font-family="sans-serif">{esc(st['law_refs'])}</text>
  <text x="760" y="416" fill="#939ba8" font-size="18" font-family="monospace">VERIFIED FINDINGS</text>
  <text x="760" y="468" fill="#f3f4f6" font-size="44" font-weight="700" font-family="sans-serif">{len(st['confirmed_live'])}건</text>
  <text x="88" y="544" fill="#676f7d" font-size="18" font-family="monospace">snapshot {esc(st['snap_date'])}  ·  commit {esc(st['short_sha'])}  ·  {st['all_units']:,} units  ·  Apache-2.0</text>
</svg>
"""
    (img_dir / "og.svg").write_text(svg, encoding="utf-8")

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return

    img = Image.new("RGB", (1200, 630), (10, 11, 14))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([44, 44, 1156, 586], radius=18, fill=(17, 19, 24), outline=(42, 46, 56), width=2)
    draw.line([(88, 132), (1112, 132)], fill=(36, 40, 49), width=1)
    draw.line([(88, 364), (1112, 364)], fill=(36, 40, 49), width=1)
    draw.ellipse([90, 84, 104, 98], fill=(45, 212, 191))

    font_path = root / "assets/fonts/SUIT-Variable.woff2"
    ttf_buf = None
    if font_path.is_file():
        try:
            from fontTools.ttLib import TTFont
            tt = TTFont(str(font_path))
            tt.flavor = None
            buf = io.BytesIO()
            tt.save(buf)
            ttf_buf = buf.getvalue()
        except Exception:
            ttf_buf = None

    def get_font(size: int):
        if ttf_buf is not None:
            return ImageFont.truetype(io.BytesIO(ttf_buf), size=size)
        for cand in (Path("C:/Windows/Fonts/NotoSansKR-VF.ttf"), Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc")):
            if cand.is_file():
                return ImageFont.truetype(str(cand), size=size)
        return ImageFont.load_default()

    f_xs = get_font(18)
    f_sm = get_font(20)
    f_lg = get_font(52)
    f_kpi = get_font(42)

    draw.text((118, 79), f"klaw-lean4  ·  EDITION {st['latest_date']}  ·  DETERMINISTIC (LLM 0)", fill=(147, 155, 168), font=f_sm)
    draw.text((88, 168), f"대한민국 법령 {st['core_laws']:,}건,", fill=(243, 244, 246), font=f_lg)
    draw.text((88, 242), "컴파일하고 증명했습니다.", fill=(243, 244, 246), font=f_lg)

    draw.text((88, 392), "IR PARSING", fill=(147, 155, 168), font=f_xs)
    draw.text((88, 424), f"{st['law_ir']}", fill=(240, 100, 56), font=f_kpi)

    draw.text((410, 392), "VALID CITATIONS", fill=(147, 155, 168), font=f_xs)
    draw.text((410, 424), f"{st['law_refs']}", fill=(45, 212, 191), font=f_kpi)

    draw.text((760, 392), "VERIFIED FINDINGS", fill=(147, 155, 168), font=f_xs)
    draw.text((760, 424), f"{len(st['confirmed_live'])}건", fill=(243, 244, 246), font=f_kpi)

    draw.text((88, 526), f"snapshot {st['snap_date']}  ·  commit {st['short_sha']}  ·  {st['all_units']:,} sentence units  ·  Apache-2.0", fill=(103, 111, 125), font=f_xs)
    img.save(img_dir / "og.png", format="PNG", optimize=True)


def build(root: Path, out_dir: Path, use_github_api: bool = False) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    archive_dates = sorted((p.stem for p in (root / "reports").glob("20??-??-??.md")), reverse=True)
    latest_date = archive_dates[0] if archive_dates else sorted(
        read_jsonl(root / "data/metrics.jsonl"), key=lambda r: r["finished"])[-1]["finished"][:10]
    gh_live = fetch_github_live(latest_date) if use_github_api else None
    st = compute_state(root, gh_live)
    st["css_v"] = asset_ver(root, "assets/css/site.css")
    st["js_v"] = asset_ver(root, "assets/js/site.js")

    # Copy static assets & data
    for sub in ("assets", "data"):
        src = root / sub
        if src.is_dir():
            shutil.copytree(src, out_dir / sub, dirs_exist_ok=True)
    charts_src = root / "reports/charts"
    if charts_src.is_dir():
        shutil.copytree(charts_src, out_dir / "reports/charts", dirs_exist_ok=True)

    # Landing page
    (out_dir / "index.html").write_text(render_index(st), encoding="utf-8")

    # Archival reports
    for d_str in st["archive_dates"]:
        md_p = root / "reports" / f"{d_str}.md"
        html_str = render_archive_page(md_p, d_str, st, is_latest=False)
        (out_dir / "reports" / d_str).mkdir(parents=True, exist_ok=True)
        (out_dir / "reports" / d_str / "index.html").write_text(html_str, encoding="utf-8")
        (out_dir / "reports" / f"{d_str}.html").write_text(html_str, encoding="utf-8")

    latest_md = root / "reports/latest.md"
    if latest_md.is_file():
        latest_html = render_archive_page(latest_md, "latest", st, is_latest=True)
        (out_dir / "reports/latest").mkdir(parents=True, exist_ok=True)
        (out_dir / "reports/latest/index.html").write_text(latest_html, encoding="utf-8")
        (out_dir / "reports/latest.html").write_text(latest_html, encoding="utf-8")

    # 404
    page_404 = (
        f'{head_block("페이지를 찾을 수 없음 | klaw-lean4", "요청한 보고서 페이지를 찾을 수 없습니다.", f"{BASE_URL}/404.html", "website", "/reports/", True, css_v=st["css_v"])}'
        f'<body>{header_html("/reports/", False, st["latest_date"])}'
        '<main id="main" class="container" style="padding:88px 20px;">'
        '<div class="surface-card card-pad" style="max-width:520px;margin:0 auto;text-align:center;">'
        '<div class="section-kicker" style="justify-content:center;">404 / NOT FOUND</div>'
        '<h1 class="font-section" style="margin-bottom:12px;">페이지를 찾을 수 없습니다</h1>'
        '<p class="muted" style="font-size:14px;margin-bottom:22px;">주소가 바뀌었거나 존재하지 않는 보고서입니다.</p>'
        '<a href="/reports/" class="btn-toss-signal">보고서 홈으로</a></div></main>'
        f'{footer_html(st)}<script src="/reports/assets/js/site.js?v={esc(st["js_v"])}" defer></script></body></html>'
    )
    (out_dir / "404.html").write_text(page_404, encoding="utf-8")

    # OG image
    generate_og_assets(out_dir, root, st)

    # robots.txt
    (out_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {BASE_URL}/sitemap.xml\n", encoding="utf-8")

    # sitemap.xml
    urls = [f"  <url><loc>{BASE_URL}/</loc><lastmod>{st['latest_date']}</lastmod><priority>1.0</priority></url>"]
    for d_str in st["archive_dates"]:
        urls.append(f"  <url><loc>{BASE_URL}/reports/{d_str}/</loc><lastmod>{d_str}</lastmod><priority>0.8</priority></url>")
    (out_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n",
        encoding="utf-8",
    )

    # Atom feed.xml
    entries = []
    for d_str in st["archive_dates"][:20]:
        entries.append(
            f"  <entry>\n"
            f"    <title>klaw-lean4 검증 보고서 {esc(d_str)}</title>\n"
            f"    <link href=\"{BASE_URL}/reports/{esc(d_str)}/\"/>\n"
            f"    <id>{BASE_URL}/reports/{esc(d_str)}/</id>\n"
            f"    <updated>{esc(d_str)}T07:00:00+09:00</updated>\n"
            f"    <summary>대한민국 법령 코퍼스 정기 검증 보고서 ({esc(d_str)})</summary>\n"
            f"  </entry>"
        )
    (out_dir / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f"  <title>klaw-lean4 검증 보고서</title>\n"
        f"  <link href=\"{BASE_URL}/feed.xml\" rel=\"self\"/>\n"
        f"  <link href=\"{BASE_URL}/\"/>\n"
        f"  <id>{BASE_URL}/</id>\n"
        f"  <updated>{st['latest_date']}T10:00:00+09:00</updated>\n"
        + "\n".join(entries)
        + "\n</feed>\n",
        encoding="utf-8",
    )

    # llms.txt
    (out_dir / "llms.txt").write_text(
        "# klaw-lean4 검증 보고서\n\n"
        f"> 대한민국 법령·자치법규({st['core_laws']:,}건) 및 {st['corpora_count_latest']}종 코퍼스({st['all_units']:,} 문장 단위)를 결정적 컴파일러와 Lean 4 커널로 검증한 정기 보고서 (LLM 0회).\n\n"
        f"- [보고서 홈]({BASE_URL}/)\n"
        f"- [시계열 지표 JSONL]({BASE_URL}/data/metrics.jsonl)\n"
        f"- [원문 대조 발견 목록]({BASE_URL}/data/findings.jsonl)\n"
        f"- [최신 빌드 세부 통계]({BASE_URL}/data/build.json)\n",
        encoding="utf-8",
    )

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    print(f"build_site: built {out_dir} (latest={st['latest_date']}, laws={st['core_laws']:,}, ir={st['law_ir']})")


# --- Gate-script baseline integrity (INV-10) -------------------------------
# CI runs this builder as stage 2 between the supply-chain gate
# (scripts/check_supply_chain.py) and the site verification gate
# (scripts/test_build_site.py).  Both gate scripts are pinned here by sha256:
# replacing BOTH gate scripts with silent `raise SystemExit(0)` stubs while
# leaving this builder genuine makes this build step exit non-zero instead of
# letting all three CI stages pass with zero output (the `M5` mutation), and a
# forged checker + re-pinned site test pair is rejected here too.
#   - `scripts/check_supply_chain.py` is hashed after normalizing its
#     BASELINE_SHA256 pin entries (`"scripts/<name>.py": "<64 hex>"`) to 64
#     zeros (`GATE_PIN_PLACEHOLDER`), the same convention used by
#     scripts/test_build_site.py's EXPECTED_CHECKER_SHA256.
#   - `scripts/test_build_site.py` is hashed as raw bytes.
# Filling the pin values below does not change this file's own normalized
# digest, so the three scripts form a consistent pin cycle: checker pins
# {site test, builder}; site test pins {checker}; builder pins {checker, site
# test}.  Any single-file or two-file replacement/stub is caught by the
# remaining genuine script.  Residual trust boundary (honest): coordinated
# replacement of ALL THREE scripts with every pin refreshed is NOT detectable
# in-tree — the external anchor is the `.github/workflows/ci.yml` marker
# assertions (prepared as reports-6-ci-marker.patch because the GitHub App
# lacks `workflows` permission) plus branch protection on `main`.
GATE_PIN_PLACEHOLDER = "0" * 64
GATE_PIN_ENTRY_RE = re.compile(
    r'(?m)^(\s*"scripts/[A-Za-z0-9_.-]+":\s*")[0-9a-f]{64}(")'
)
GATE_CHECKER_PIN_COUNT = 2
EXPECTED_GATE_SHA256 = {
    "scripts/check_supply_chain.py": "f53eceeef4bea6097e5cd5b17b8c5a7c6a48c65aeeb3efb182dd4e775a935844",
    "scripts/test_build_site.py": "7b1e10f1c6a77b57b1e87e712ba7e2b356cedfbc525b9762b03573ce56ab898f",
}


def verify_gate_scripts(repo_root: Path) -> list[str]:
    errs: list[str] = []
    for rel, expected in sorted(EXPECTED_GATE_SHA256.items()):
        path = repo_root / rel
        if path.is_symlink():
            errs.append(f"gate script `{rel}` must not be a symlink")
            continue
        if not path.is_file():
            errs.append(f"gate script `{rel}` is missing")
            continue
        raw = path.read_bytes()
        if rel == "scripts/check_supply_chain.py":
            source = raw.decode("utf-8", errors="replace")
            normalized, n_pins = GATE_PIN_ENTRY_RE.subn(
                lambda m: m.group(1) + GATE_PIN_PLACEHOLDER + m.group(2), source
            )
            if n_pins != GATE_CHECKER_PIN_COUNT:
                errs.append(
                    f"gate script `{rel}` pin entries not found exactly "
                    f"{GATE_CHECKER_PIN_COUNT} times (found {n_pins}): checker source was replaced"
                )
                continue
            digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        else:
            digest = hashlib.sha256(raw).hexdigest()
        if digest != expected:
            errs.append(
                f"gate script `{rel}` sha256 mismatch: expected {expected}, got {digest}"
            )
    return errs


def main() -> int:
    gate_errs = verify_gate_scripts(Path(__file__).resolve().parent.parent)
    if gate_errs:
        for err in gate_errs:
            print(f"BUILD_SITE GATE INTEGRITY FAIL: {err}", file=sys.stderr)
        return 1
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--out", type=Path, default=Path("_site"))
    ap.add_argument("--github-api", action="store_true")
    a = ap.parse_args()
    build(a.root, a.out if a.out.is_absolute() else a.root / a.out, a.github_api)
    return 0


if __name__ == "__main__":
    sys.exit(main())
