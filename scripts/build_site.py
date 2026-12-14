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
LEVEL_NAMES = {"0": "헌법", "1": "법률", "2": "대통령령", "3": "총리령·부령", "4": "행정규칙", "5": "자치법규 · 조례", "6": "규칙"}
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
    out = {"milestones": [], "merged_prs": None, "closed_issues": None, "open_bugs": [], "total_bugs": 0}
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
    out["total_bugs"] = int(tot_m.group(1)) if tot_m else len(out["open_bugs"])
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
    W, H, L, R, T, B = 840, 210, 76, 120, 32, 34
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
        parts.append(f'<line x1="{L}" x2="{W - R}" y1="{py:.1f}" y2="{py:.1f}" stroke="rgba(255,255,255,0.08)"{dash}/>')
        parts.append(f'<text x="{L - 10}" y="{py + 4:.1f}" text-anchor="end" fill="#828d91" font-size="12" font-family="IBM Plex Mono, monospace">{esc(fmt(val))}</text>')

    for i, lb in enumerate(labels):
        parts.append(f'<text x="{x(i):.1f}" y="{H - 10}" text-anchor="middle" fill="#828d91" font-size="12" font-family="IBM Plex Mono, monospace">{esc(lb)}</text>')

    lx = L
    for s in series:
        c = s["color"]
        parts.append(f'<rect x="{lx}" y="6" width="10" height="10" rx="2" fill="{c}"/>')
        parts.append(f'<text x="{lx + 16}" y="15" fill="#d5dcd9" font-size="12" font-family="SUIT Variable, sans-serif">{esc(s["name"])}</text>')
        lx += 145

        pts = [(i, v, x(i), y(v)) for i, v in enumerate(s["values"]) if v is not None]
        if len(pts) > 1:
            line_d = " ".join(f"{'M' if idx == 0 else 'L'}{px:.1f},{py:.1f}" for idx, (_, _, px, py) in enumerate(pts))
            area_d = f"{line_d} L{pts[-1][2]:.1f},{H - B} L{pts[0][2]:.1f},{H - B} Z"
            parts.append(f'<path d="{area_d}" fill="{c}" fill-opacity="0.09"/>')
            parts.append(f'<path d="{line_d}" fill="none" stroke="{c}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>')
        for i, v in enumerate(s["values"]):
            if v is None:
                parts.append(f'<circle cx="{x(i):.1f}" cy="{H - B - 14}" r="4.5" fill="none" stroke="#828d91" stroke-width="1.5" stroke-dasharray="2 2"/>')
                parts.append(f'<text x="{x(i):.1f}" y="{H - B - 26}" text-anchor="middle" fill="#828d91" font-size="12">미집계(null)</text>')
        for idx, (_, _, px, py) in enumerate(pts):
            r = 5 if idx == len(pts) - 1 else 3.8
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r}" fill="{c}" stroke="var(--sm-oled)" stroke-width="2"/>')
        if pts:
            last = pts[-1]
            parts.append(f'<text x="{last[2] + 12:.1f}" y="{last[3] + 4:.1f}" fill="#f5f7f6" font-size="13" font-weight="700" font-family="SUIT Variable, sans-serif">{esc(fmt(last[1]))}</text>')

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

    latest_date = latest_row["finished"][:10]
    snap_date = latest_row["snapshot"].get("date") or latest_date
    commit = latest_row["commit"]
    short_sha = commit[:7]

    law = latest_row["corpora"]["law"]
    ordin = latest_row["corpora"]["ordin"]
    core_laws = law["laws"] + ordin["laws"]

    # Totals across all corpora in latest row
    all_units = sum(m["units"] for m in latest_row["corpora"].values() if m.get("units") is not None)
    all_parsed = sum(m["parsed"] for m in latest_row["corpora"].values() if m.get("parsed") is not None)
    all_refs = sum(m["refs"] for m in latest_row["corpora"].values() if m.get("refs") is not None)
    all_refs_ok = sum(m["refs_ok"] for m in latest_row["corpora"].values() if m.get("refs_ok") is not None)

    # Deltas vs previous and baseline
    law_ir = pct(law["parsed"], law["units"])
    law_refs = pct(law["refs_ok"], law["refs"])
    prev_law = prev_row["corpora"]["law"] if prev_row else None
    first_law = first_row["corpora"]["law"]
    law_ir_diff_first = (law_ir - pct(first_law["parsed"], first_law["units"])) if law_ir and first_law else 0.0
    law_refs_diff_first = (law_refs - pct(first_law["refs_ok"], first_law["refs"])) if law_refs and first_law else 0.0
    law_a_diff_first = law["grade_a"] - first_law["grade_a"]

    all_ir = pct(all_parsed, all_units)
    all_refs_pct = pct(all_refs_ok, all_refs)
    if prev_row:
        p_u = sum(m["units"] for m in prev_row["corpora"].values() if m.get("units") is not None)
        p_p = sum(m["parsed"] for m in prev_row["corpora"].values() if m.get("parsed") is not None)
        p_r = sum(m["refs"] for m in prev_row["corpora"].values() if m.get("refs") is not None)
        p_ro = sum(m["refs_ok"] for m in prev_row["corpora"].values() if m.get("refs_ok") is not None)
        all_ir_diff = (all_ir or 0) - (pct(p_p, p_u) or 0)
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

    # Hierarchy from build.json
    levels = build.get("levels", {})
    hier_core = []
    for lv_key, label in (("0", "헌법"), ("1", "법률"), ("2", "대통령령"), ("3", "총리령·부령"), ("4", "행정규칙"), ("6", "법령 내 규칙")):
        v = levels.get("law", {}).get(lv_key)
        if v:
            tot = v["ok"] + v["fail"]
            hier_core.append({"name": label, "units": f"{tot:,}", "pct": pct(v["ok"], tot)})
    for lv_key, label in (("5", "자치법규 · 조례"), ("6", "자치법규 · 규칙")):
        v = levels.get("ordin", {}).get(lv_key)
        if v:
            tot = v["ok"] + v["fail"]
            hier_core.append({"name": label, "units": f"{tot:,}", "pct": pct(v["ok"], tot)})

    hier_ext = []
    for c_key, label in (("licbyl", "별표·서식 목록"), ("detc", "헌재결정례"), ("trty", "조약"), ("decc", "행정심판례"), ("expc", "법령해석례"), ("prec", "판례")):
        lv_map = levels.get(c_key, {})
        if lv_map:
            ok = sum(v["ok"] for v in lv_map.values())
            tot = sum(v["ok"] + v["fail"] for v in lv_map.values())
            hier_ext.append({"name": label, "units": f"{tot:,}", "pct": pct(ok, tot)})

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

    # Charts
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
            [{"name": "법령·행정규칙", "color": "#ff6b24", "values": ir_law},
             {"name": "자치법규", "color": "#34d399", "values": ir_ord}],
        ),
        "refs": render_chart_svg(
            "유효 인용률 추이", chart_labels,
            min(ref_all_pts) - 0.4, min(100.0, max(ref_all_pts) + 0.3), "pct",
            [{"name": "법령·행정규칙", "color": "#ff6b24", "values": ref_law},
             {"name": "자치법규", "color": "#34d399", "values": ref_ord}],
        ),
        "grade_a": render_chart_svg(
            "법령·행정규칙 구조 신호(A)", chart_labels,
            max(0, min(ga_pts) - 600), max(ga_pts) + 600, "cnt",
            [{"name": "법령·행정규칙 A 신호", "color": "#ff6b24", "values": ga_law}],
        ),
        "speed": render_chart_svg(
            "전체 빌드 시간", chart_labels,
            max(0, min(spd_pts or [3.5]) - 0.8), max(spd_pts or [5.5]) + 0.5, "hrs",
            [{"name": "소요시간", "color": "#34d399", "values": spd_vals}],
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
            {"label": "IR 파싱률", "value": p2(law_ir), "delta": f"{law_ir_diff_first:+.2f}%p", "ok": law_ir_diff_first >= 0,
             "tip": f"법령·행정규칙 {law['units']:,} 문장 단위 중 {law['parsed']:,}건을 규범 IR로 변환했습니다. 자치법규는 {p2(pct(ordin['parsed'], ordin['units']))}입니다."},
            {"label": "유효 인용률", "value": p2(law_refs), "delta": f"{law_refs_diff_first:+.2f}%p", "ok": law_refs_diff_first >= 0,
             "tip": f"법령·행정규칙 {law['refs']:,}개 인용 중 {law['refs_ok']:,}개가 실제 조문에 연결되었습니다. 자치법규는 {p2(pct(ordin['refs_ok'], ordin['refs']))}입니다."},
            {"label": "구조 신호(A)", "value": f"{law['grade_a']:,}건", "delta": f"{law_a_diff_first:+,}", "ok": law_a_diff_first <= 0,
             "tip": f"법령·행정규칙의 구조 신호 수입니다. 링커 개선으로 기준선 대비 {abs(law_a_diff_first):,}건 줄었습니다. 자치법규는 {ordin['grade_a']:,}건입니다."},
            {"label": "Lean 공리 감사", "value": f"{audit_val:,}" if audit_val is not None else "미집계",
             "delta": "직전 기준 · 최신 미집계" if not latest_has_audit else "표준 공리 통과", "ok": latest_has_audit,
             "tip": f"{audit_date} 빌드에서 {audit_val:,}개 선언이 표준 공리 감사를 통과했습니다. 최신 빌드에서는 미측정(null)이므로 0으로 표기하지 않습니다." if audit_val else "아직 집계된 공리 감사 기록이 없습니다."},
        ],
        "all": [
            {"label": "전체 문장 단위", "value": f"{all_units:,}", "delta": f"{len(first_row['corpora'])}종 → {len(latest_row['corpora'])}종 확장", "ok": True,
             "tip": f"{len(latest_row['corpora'])}개 코퍼스 전체 합산 규범 분석 단위입니다."},
            {"label": "통합 IR 파싱률", "value": p2(all_ir), "delta": f"{all_ir_diff:+.2f}%p", "ok": all_ir_diff >= 0,
             "tip": f"{all_parsed:,} / {all_units:,} 문장 단위. 서술형 판례·심판례가 포함되어 법령 단독보다 낮습니다."},
            {"label": "통합 유효 인용률", "value": p2(all_refs_pct), "delta": f"{all_refs_diff:+.2f}%p", "ok": all_refs_diff >= 0,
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
            d_a = l_m["grade_a"] - p_m["grade_a"]
            headline = f"IR {l_ir} · 빌드 {time_s}"
            pills = [f"법령 IR {d_ir:+.2f}%p", f"A 신호 {d_a:+,}", time_s]
        elif len(r["corpora"]) > len(first_row["corpora"]) and i > 0:
            headline = f"코퍼스 {len(first_row['corpora'])}종 → {len(r['corpora'])}종 확장"
            pills = [f"+{len(r['corpora']) - len(first_row['corpora'])}개 원문 유형", f"A 신호 {l_m['grade_a'] - first_row['corpora']['law']['grade_a']:+,}"]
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
    archive_dates = sorted((p.stem for p in (root / "reports").glob("20??-??-??.md")), reverse=True)

    return {
        "latest_date": latest_date,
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
  <meta name="theme-color" id="themeColorMeta" content="#d5dcd9">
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
  <script>(function(){{try{{var s=localStorage.getItem("klaw-report-theme");var t=(s==="obsidian"||s==="mist")?s:(window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches?"obsidian":"mist");document.documentElement.setAttribute("data-theme",t);var m=document.getElementById("themeColorMeta");if(m)m.setAttribute("content",t==="obsidian"?"#0a0f12":"#d5dcd9");}}catch(_){{}}}})();</script>
  <link rel="stylesheet" href="{root_rel}assets/css/site.css?v={esc(css_v)}">
  {ld_tag}
</head>"""


def header_html(root_rel: str, home_nav: bool) -> str:
    prefix = "" if home_nav else f"{root_rel}"
    return f"""<a class="skip-link" href="#main">본문으로 건너뛰기</a>
  <div id="app">
    <div class="ambient-aura" aria-hidden="true"></div>
    <header class="container top-header">
      <a href="{root_rel or './'}" class="brand-link">
        <img src="{root_rel}assets/img/logo.svg" alt="" width="26" height="26">
        <span>klaw-lean4</span>
      </a>
      <nav aria-label="스토리 섹션" class="top-nav">
        <a href="{prefix}#what">무엇을</a>
        <a href="{prefix}#how">어떻게</a>
        <a href="{prefix}#results">결과</a>
        <a href="{prefix}#growth">성장</a>
      </nav>
      <button id="themeToggle" type="button" aria-label="다크 모드로 전환" aria-pressed="false" class="theme-btn">
        <svg class="theme-show-mist" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>
        </svg>
        <svg class="theme-show-obsidian" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="4"/>
          <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>
        </svg>
        <span class="theme-show-mist">다크</span>
        <span class="theme-show-obsidian">라이트</span>
      </button>
    </header>"""


def footer_html(st: dict) -> str:
    return f"""    <footer class="container site-footer">
      <div class="footer-row">
        <span class="font-code">klaw-lean4 · {esc(st['short_sha'])} · 스냅샷 {esc(st['snap_date'])} · Apache 2.0</span>
        <div class="footer-links">
          <a href="{REPO_URL}" target="_blank" rel="noopener">klaw-lean4</a>
          <a href="{REPORTS_REPO_URL}" target="_blank" rel="noopener">reports</a>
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
                f'<div><div class="hier-row"><span class="truncate" style="font-weight:500;">{esc(h["name"])}</span>'
                f'<span class="font-num" style="flex-shrink:0;"><span class="muted" style="margin-right:8px;">{h["units"]}</span>'
                f'<strong style="color:{color};">{h["pct"]:.2f}%</strong></span></div>'
                f'<div class="bar-track"><div class="bar-fill {fill_cls}" style="width:{h["pct"]:.2f}%;"></div></div></div>'
            )
        return "".join(out)

    # Act 2 pipeline steps
    audit_txt = f"{st['audit_val']:,}" if st["audit_val"] is not None else "표준 공리"
    pipe_steps = [
        {"inLabel": "입력 · 과학기술기본법 시행규칙 XML", "inCode": "제9조 ① 영 제49조제3호 라목의 규정에 따라 육성대상으로 지정하는 법인 또는 단체는…",
         "outLabel": "출력 · 조문 트리 & 왕복 검증", "outCode": f"ArticleTree {{ 조: 9, 항: 1, 인용: [영 제49조 제3호 라목] }}  →  원문 왕복 {st['rt_pct']} 일치"},
        {"inLabel": "입력 · 링커 인용 해석", "inCode": '과학기술기본법 시행규칙 제9조  →  "영 제49조제3호 라목"',
         "outLabel": "출력 · 대상 대조 & 구조 신호", "outCode": "대상: 과학기술기본법 시행령 제49조 제3호 → 하위 목(目) 없음 → 구조 신호 A (danglingMok)"},
        {"inLabel": "입력 · Earley + SPPF 문장 파서", "inCode": '문화유산·미술품 물납 심의 규정 제5조 제1항("요청해야 한다") ↔ 제2항("요청할 수 없다")',
         "outLabel": "출력 · 규범 IR (모든 읽기 보존)", "outCode": "제1항 의무 ↔ 제2항 권한없음 → 증인 상황 충돌 후보 C (임의 해석 선택 없음)"},
        {"inLabel": "입력 · 약사법 제21조의2 제2항 (Yaksa.lean)", "inCode": "theorem no_conflict_all_readings : ∀ bs ∈ readings, ∀ v, sat (bs.map (fitClause 1)) v = true → clash A b v = false",
         "outLabel": "출력 · Lean 4 커널 & 공리 감사", "outCode": f"fit_resolves_all 적용 증명 완료 · #audit_axioms ok: {audit_txt} (표준 공리 3종만 사용, LLM 0)"},
    ]

    # Act 3 KPIs SSR
    kpi_cards = []
    for item in st["kpis"]["core"]:
        c = "var(--sm-ok)" if item["ok"] else "var(--sm-ink-muted)"
        kpi_cards.append(
            f'<div class="surface-card" style="padding:20px;display:flex;flex-direction:column;justify-content:space-between;gap:12px;">'
            f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">'
            f'<span class="muted" style="font-size:12px;font-weight:500;">{esc(item["label"])}</span>'
            f'<span class="q-tip" role="button" tabindex="0" aria-label="{esc(item["label"])} 설명" data-tip="{esc(item["tip"])}">?</span></div>'
            f'<div><div class="font-kpi">{esc(item["value"])}</div>'
            f'<div class="font-num" style="font-size:12px;margin-top:6px;color:{c};">{esc(item["delta"])}</div></div></div>'
        )

    # Act 3 Findings SSR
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
        exp_lbl = "접기" if idx == 0 else "원문 보기"
        finding_rows.append(
            f'<article class="list-item" data-grade="{esc(g)}">'
            f'<button type="button" class="accordion-btn" aria-expanded="{"true" if idx == 0 else "false"}">'
            f'<div class="accordion-head">'
            f'<span class="grade-badge grade-{esc(g)} font-num">{esc(g)} · {esc(kind_disp)}</span>'
            f'<span style="font-size:14px;font-weight:600;">{esc(title_s)}</span>'
            f'<span class="muted truncate" style="font-size:12px;">{esc(summary_s)}</span></div>'
            f'<span class="toggle-label">{exp_lbl}</span></button>'
            f'<div class="finding-body{hidden_cls}" style="margin-top:16px;">'
            f'<p style="margin:0 0 12px;font-size:14px;">{esc(f["fact"])}</p>'
            f'<div class="grid-2">'
            f'<blockquote class="quote-box"><div class="quote-cite font-code">{esc(p1["law"])} {esc(p1["art"])}</div><p class="quote-text">“{esc(p1["quote"])}”</p></blockquote>'
            f'<blockquote class="quote-box"><div class="quote-cite font-code">{esc(p2_place["law"])} {esc(p2_place["art"])}</div><p class="quote-text">“{esc(p2_place["quote"])}”</p></blockquote>'
            f'</div></div></article>'
        )

    # Act 4 Build history SSR
    build_rows = []
    for idx, b in enumerate(st["build_items"]):
        hidden_cls = "" if idx == 0 else " hidden"
        exp_lbl = "접기" if idx == 0 else "자세히"
        badge_html = f'<span style="padding:2px 8px;border-radius:6px;background:var(--sm-ok-bg);color:var(--sm-ok);font-weight:500;">{esc(b["badge"])}</span>' if b["badge"] else ""
        pills_html = "".join(f'<span class="pill-chip font-num">{esc(p)}</span>' for p in b["pills"])
        build_rows.append(
            f'<div class="list-item">'
            f'<button type="button" class="accordion-btn" aria-expanded="{"true" if idx == 0 else "false"}">'
            f'<div style="min-width:0;">'
            f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;">'
            f'<span class="font-code" style="font-weight:600;">{esc(b["date"])}</span>'
            f'<span class="font-code muted">{esc(b["sha"])}</span>{badge_html}</div>'
            f'<div style="font-size:14px;font-weight:600;margin-top:6px;">{esc(b["headline"])}</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">{pills_html}</div></div>'
            f'<span class="toggle-label">{exp_lbl}</span></button>'
            f'<p class="build-detail{hidden_cls} muted" style="margin:12px 0 0;font-size:12px;">{esc(b["detail"])}</p></div>'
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
        bug_lis.append('<li class="muted">열린 버그 이슈가 없습니다.</li>')

    arch_lis = []
    for i, d_str in enumerate(st["archive_dates"]):
        badge = '<span style="padding:2px 8px;border-radius:6px;background:var(--sm-ok-bg);color:var(--sm-ok);font-size:12px;margin-left:8px;">최신</span>' if i == 0 else ""
        arch_lis.append(
            f'<li><div><a href="reports/{d_str}/" class="font-code" style="font-weight:600;text-decoration:none;">{d_str}</a>{badge}</div>'
            f'<a href="{REPORTS_REPO_URL}/blob/main/reports/{d_str}.md" target="_blank" rel="noopener" class="muted" style="font-size:12px;">Markdown</a></li>'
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
  {header_html("", True)}
  <main id="main" class="container main-stack">

    <!-- HERO -->
    <section aria-labelledby="hero-title" class="section-stack" style="gap:32px;">
      <div class="hero-row">
        <div style="display:flex;flex-direction:column;gap:16px;">
          <div>
            <span class="status-pill">
              <span class="live-dot"></span>
              <span class="font-num">{esc(st['snap_date'].replace('-', '.'))} 스냅샷 · LLM 0</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="결정적 검증 설명" data-tip="법제처 XML 원문을 결정적 코드와 Lean 4 커널로만 검사합니다. 실행 중 언어 모델 호출은 0회이며, 모든 수치는 매 빌드 자동 기록됩니다.">?</span>
            </span>
          </div>
          <h1 id="hero-title" class="font-hero">대한민국 법령 {st['core_laws']:,}건,<br>컴파일하고 증명했습니다.</h1>
        </div>
        <div class="hero-actions">
          <a href="#results" class="btn-toss-signal">결과 보기</a>
          <a href="{REPO_URL}" target="_blank" rel="noopener" class="btn-toss-ghost">GitHub</a>
        </div>
      </div>

      <div class="story-ribbon">
        <a href="#what" class="story-step-card">
          <div style="min-width:0;"><div class="story-step-kicker">무엇을</div><div class="story-step-title truncate">법령·판례 {st['corpora_count_latest']}종 전체</div></div>
          <span class="story-step-meta font-num">{st['all_units'] // 10000:,}만 문장</span>
        </a>
        <a href="#how" class="story-step-card">
          <div style="min-width:0;"><div class="story-step-kicker">어떻게</div><div class="story-step-title truncate">결정적 파서 · Lean 4</div></div>
          <span class="story-step-meta font-num">LLM 0 · sorry 0</span>
        </a>
        <a href="#results" class="story-step-card">
          <div style="min-width:0;"><div class="story-step-kicker">결과</div><div class="story-step-title truncate">파싱 {esc(st['law_ir'])} · 사례 {len(st['confirmed_live'])}건</div></div>
          <span class="story-step-meta font-num ok-text">오탐 {esc(st['law_a_diff_first'])}</span>
        </a>
      </div>
    </section>

    <!-- ACT 1: WHAT -->
    <section id="what" aria-labelledby="what-title" class="section-stack">
      <div class="section-title-row">
        <h2 id="what-title" class="font-section">무엇을 검증하나</h2>
        <span class="q-tip" role="button" tabindex="0" aria-label="검증 대상 설명" data-tip="헌법·법률·시행령·시행규칙·행정규칙·자치법규(핵심 {st['core_laws']:,}건)와 판례·헌재결정례·행정심판례·법령해석례·조약·별표목록까지 법제처 {st['corpora_count_latest']}개 코퍼스를 전수 검증합니다.">?</span>
      </div>

      <div class="grid-12">
        <div class="span-4 surface-card card-pad scale-stack">
          <div class="scale-item">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="muted" style="font-size:12px;font-weight:500;">핵심 법령·자치법규</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="핵심 법령 설명" data-tip="법령·행정규칙과 자치법규 합계 {st['core_laws']:,}건입니다.">?</span>
            </div>
            <div class="font-kpi">{st['core_laws']:,}건</div>
          </div>
          <div class="scale-item">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="muted" style="font-size:12px;font-weight:500;">전체 문장 단위 ({st['corpora_count_latest']}종)</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="문장 단위 설명" data-tip="법령·자치법규에 판례·헌재결정례·행정심판례·법령해석례·조약·별표목록을 합산한 규범 분석 단위입니다.">?</span>
            </div>
            <div class="font-kpi">{st['all_units']:,}</div>
          </div>
          <div class="scale-item">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span class="muted" style="font-size:12px;font-weight:500;">원문 왕복 일치</span>
              <span class="q-tip" role="button" tabindex="0" aria-label="원문 왕복 설명" data-tip="파싱한 조문 트리를 다시 글자로 되돌렸을 때 {st['rt_ok']:,}조문이 원문과 {st['rt_pct']} 일치합니다.">?</span>
            </div>
            <div class="font-kpi ok-text">{esc(st['rt_pct'])}</div>
          </div>
        </div>

        <div class="span-8 surface-card card-pad" style="display:flex;flex-direction:column;justify-content:space-between;gap:20px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:16px;font-weight:600;">법령 위계별 IR 파싱</h3>
              <span class="q-tip" role="button" tabindex="0" aria-label="원문 유형 설명" data-tip="법제처 카탈로그 {st['cat_sum']:,}개 항목 중 본문 XML {st['val_sum']:,}건을 확보해 위계별로 분석합니다.">?</span>
            </div>
            <span class="muted font-num" style="font-size:12px;">{len(st['hier_core'])}개 핵심 위계</span>
          </div>
          <div class="hier-grid">{hier_bars_html(st['hier_core'], True)}</div>
          <div id="hierExtGrid" class="hier-grid hidden">{hier_bars_html(st['hier_ext'], False)}</div>
          <div class="card-foot">
            <span>헌법 → 법률 → 시행령 → 규칙 → 조례</span>
            <button id="extHierBtn" type="button" class="text-btn" style="color:var(--sm-ink);">확장 {len(st['hier_ext'])}종 더 보기</button>
          </div>
        </div>
      </div>
    </section>

    <!-- ACT 2: HOW -->
    <section id="how" aria-labelledby="how-title" class="section-stack">
      <div class="section-title-row">
        <h2 id="how-title" class="font-section">어떻게 검증하나</h2>
        <span class="q-tip" role="button" tabindex="0" aria-label="파이프라인 설명" data-tip="각 단계를 누르면 실제 대한민국 법령 조문이 파싱·연결·규범 IR·Lean 4 정리를 거쳐 어떻게 검증되는지 바로 확인할 수 있습니다.">?</span>
      </div>

      <div class="oled-stage" style="display:flex;flex-direction:column;gap:22px;">
        <div class="grid-pipe" role="tablist" aria-label="검증 파이프라인 4단계">
          <button type="button" role="tab" aria-selected="true" data-step="0" class="pipe-tab is-active">
            <div class="pipe-tab-num font-code">01 파싱</div>
            <div class="pipe-tab-name">조문 트리</div>
            <div class="pipe-tab-meta font-num">왕복 {esc(st['rt_pct'])}</div>
          </button>
          <button type="button" role="tab" aria-selected="false" data-step="1" class="pipe-tab">
            <div class="pipe-tab-num font-code">02 인용 연결</div>
            <div class="pipe-tab-name">링커·구조</div>
            <div class="pipe-tab-meta font-num">유효 {esc(st['law_refs'])}</div>
          </button>
          <button type="button" role="tab" aria-selected="false" data-step="2" class="pipe-tab">
            <div class="pipe-tab-num font-code">03 규범 IR</div>
            <div class="pipe-tab-name">읽기 보존</div>
            <div class="pipe-tab-meta font-num">파싱 {esc(st['law_ir'])}</div>
          </button>
          <button type="button" role="tab" aria-selected="false" data-step="3" class="pipe-tab">
            <div class="pipe-tab-num font-code">04 커널 증명</div>
            <div class="pipe-tab-name">Lean 4 감사</div>
            <div class="pipe-tab-meta font-num">sorry 0</div>
          </button>
        </div>

        <div id="pipeTrace" class="grid-2">
          <div class="oled-tile">
            <div class="font-code" style="font-size:12px;margin-bottom:6px;color:#828d91;">{esc(pipe_steps[0]['inLabel'])}</div>
            <div class="font-code" style="font-size:12px;line-height:1.6;color:#f5f7f6;">{esc(pipe_steps[0]['inCode'])}</div>
          </div>
          <div class="oled-tile" style="border-color:rgba(255,107,36,0.38);">
            <div class="font-code" style="font-size:12px;margin-bottom:6px;color:#ff8c42;">{esc(pipe_steps[0]['outLabel'])}</div>
            <div class="font-code" style="font-size:12px;line-height:1.6;color:#f5f7f6;">{esc(pipe_steps[0]['outCode'])}</div>
          </div>
        </div>
      </div>
    </section>

    <!-- ACT 3: RESULTS -->
    <section id="results" aria-labelledby="results-title" class="section-stack" style="gap:32px;">
      <div class="section-head">
        <div class="section-title-row">
          <h2 id="results-title" class="font-section">어떤 결과로 이어졌나</h2>
          <span class="q-tip" role="button" tabindex="0" aria-label="결과 지표 설명" data-tip="핵심 법령 2종(법령·자치법규)과 확장 전체 {st['corpora_count_latest']}종 결과를 나눠 비교합니다. 세부 표는 오른쪽 버튼으로 펼쳐 봅니다.">?</span>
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
        <div class="section-head">
          <div class="section-title-row">
            <h3 style="margin:0;font-size:18px;font-weight:700;letter-spacing:-0.02em;">원문 대조 사례</h3>
            <span class="q-tip" role="button" tabindex="0" aria-label="원문 대조 사례 설명" data-tip="자동 산출 후보 중 사람이 원문 XML과 직접 대조해 조문 문구 일치를 확인한 {len(st['confirmed_live'])}건입니다. 법적 결론이 아닌 사실 기록입니다. 표본 집계: 확인 {st['yes_cnt']}건 · 거짓(오탐) {st['no_cnt']}건({st['false_pct']}%). 무작위 표본이 아니므로 전체 오탐률로 해석하지 않습니다.">?</span>
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;" role="tablist" aria-label="등급 필터">
            <button type="button" data-grade="ALL" class="grade-filter seg-btn is-outline is-active">전체 {len(st['confirmed_live'])}</button>
            <button type="button" data-grade="A" class="grade-filter seg-btn is-outline">구조 {st['grade_counts']['A']}</button>
            <button type="button" data-grade="C" class="grade-filter seg-btn is-outline">충돌 {st['grade_counts']['C']}</button>
            <button type="button" data-grade="M" class="grade-filter seg-btn is-outline">정의 {st['grade_counts']['M']}</button>
          </div>
        </div>
        <div id="findingsList" class="surface-card list-card">{''.join(finding_rows)}</div>
      </div>
    </section>

    <!-- ACT 4: GROWTH -->
    <section id="growth" aria-labelledby="growth-title" class="section-stack">
      <div class="section-title-row">
        <h2 id="growth-title" class="font-section">어떻게 성장하고 있나</h2>
        <span class="q-tip" role="button" tabindex="0" aria-label="성장 과정 설명" data-tip="어떤 개선이 어떤 수치 변화로 이어졌는지 빌드별 인과 이력과 마일스톤 진척을 보여줍니다.">?</span>
      </div>

      <div class="grid-3">
        <div class="surface-card" style="padding:20px;">
          <div class="muted" style="font-size:12px;font-weight:500;">코퍼스 확장</div>
          <div class="font-kpi" style="font-size:24px;margin:6px 0;">{st['corpora_count_first']}종 → {st['corpora_count_latest']}종</div>
          <div class="ok-text font-num" style="font-size:12px;">{st['all_units'] // 10000:,}만 문장 분석</div>
        </div>
        <div class="surface-card" style="padding:20px;">
          <div class="muted" style="font-size:12px;font-weight:500;">링커·문법 개선</div>
          <div class="font-kpi" style="font-size:24px;margin:6px 0;">{esc(st['first_law_ir'])} → {esc(st['law_ir'])}</div>
          <div class="ok-text font-num" style="font-size:12px;">A 오탐 {esc(st['law_a_diff_first'])}</div>
        </div>
        <div class="surface-card" style="padding:20px;">
          <div class="muted" style="font-size:12px;font-weight:500;">Rust 파이프라인</div>
          <div class="font-kpi" style="font-size:24px;margin:6px 0;">{esc(st['prev_hrs'])} → {esc(st['b_hrs_str'])}</div>
          <div class="ok-text font-num" style="font-size:12px;">{esc(st['speed_delta'])} · 메모리 {esc(st['b_mem_str'])}</div>
        </div>
      </div>

      <div class="oled-stage" style="display:flex;flex-direction:column;gap:16px;">
        <div class="section-head">
          <div class="section-title-row">
            <span style="font-size:14px;font-weight:600;color:#f5f7f6;">빌드 추이</span>
            <span class="q-tip" style="color:#828d91;" role="button" tabindex="0" aria-label="빌드 추이 설명" data-tip="data/metrics.jsonl의 실제 빌드 기록을 그립니다. 미측정(null) 지점은 0으로 채우지 않고 빈 원으로 표시합니다.">?</span>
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
                <h3 style="margin:0;font-size:16px;font-weight:600;">마일스톤</h3>
                <span class="q-tip" role="button" tabindex="0" aria-label="마일스톤 설명" data-tip="klaw-lean4 GitHub 저장소의 마일스톤별 닫힌 이슈 비율입니다.">?</span>
              </div>
              <span class="font-code muted" style="font-size:12px;">최근 7일</span>
            </div>
            <div style="display:flex;flex-direction:column;gap:12px;">{''.join(ms_html)}</div>
          </div>

          <div class="grid-3" style="padding-top:16px;border-top:1px solid var(--sm-border);">
            <div class="surface-secondary" style="padding:12px;border-radius:12px;">
              <div class="font-kpi" style="font-size:22px;">{st['gh']['merged_prs'] if st['gh']['merged_prs'] is not None else '—'}</div>
              <div class="muted" style="font-size:12px;margin-top:2px;">병합 PR</div>
            </div>
            <div class="surface-secondary" style="padding:12px;border-radius:12px;">
              <div class="font-kpi" style="font-size:22px;">{st['gh']['closed_issues'] if st['gh']['closed_issues'] is not None else '—'}</div>
              <div class="muted" style="font-size:12px;margin-top:2px;">닫힌 이슈</div>
            </div>
            <div class="surface-secondary" style="padding:12px;border-radius:12px;">
              <div class="font-kpi signal-text" style="font-size:22px;">{st['gh']['total_bugs']}</div>
              <div class="muted" style="font-size:12px;margin-top:2px;">열린 버그</div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- CLOSING: BUGS & ARCHIVE -->
    <section id="archive" aria-label="열린 버그 및 아카이브" class="grid-2">
      <div class="surface-card card-pad">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
          <div class="section-title-row">
            <h3 style="margin:0;font-size:14px;font-weight:600;">열린 버그</h3>
            <span class="q-tip" role="button" tabindex="0" aria-label="알려진 한계 설명" data-tip="앞단(파서·링커)의 충실도는 증명하지 않고 회귀 테스트·N-버전 교차검증으로 측정합니다. 구조 신호(A)에는 링커 오탐이 섞여 있으며 M은 기계적 후보입니다.">?</span>
          </div>
          <span class="font-num" style="font-size:12px;padding:2px 8px;border-radius:6px;background:var(--sm-danger-bg);color:var(--sm-danger);">{st['gh']['total_bugs']}건</span>
        </div>
        <ul class="clean-list">{''.join(bug_lis)}</ul>
      </div>

      <div class="surface-card card-pad">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
          <div class="section-title-row">
            <h3 style="margin:0;font-size:14px;font-weight:600;">지난 보고서</h3>
            <span class="q-tip" role="button" tabindex="0" aria-label="자동 배포 설명" data-tip="corpus-build 완료 후 klaw-ir-report가 지표를 커밋하면 GitHub Actions가 이 사이트와 OG 카드·Sitemap을 자동 검증·배포합니다.">?</span>
          </div>
          <button id="commentToggle" type="button" class="text-btn">운영자 코멘트</button>
        </div>
        <ul class="clean-list">{''.join(arch_lis)}</ul>
        <div id="commentBox" class="hidden muted" style="margin-top:12px;padding-top:12px;border-top:1px solid var(--sm-border);font-size:12px;">{comment_text}</div>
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


def md_to_html(md: str) -> str:
    """Minimal, deterministic GFM subset renderer for klaw-lean4 reports/*.md."""
    lines = md.splitlines()
    out: list[str] = []
    i = 0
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
            out.append(f"<h{lvl}>{md_inline(s[lvl:].strip())}</h{lvl}>")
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
            i += 2
            rows_html = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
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
        out.append(f'<section class="footnotes"><h2>출처</h2><ul>{fn_items}</ul></section>')

    body = "\n".join(out)
    body = re.sub(r"\[\^([^\]]+)\]", lambda m: f'<sup><a href="#fn-{esc(m.group(1))}">[{esc(m.group(1))}]</a></sup>', body)
    return body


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
    body_html = md_to_html(md_path.read_text(encoding="utf-8"))
    return f"""{head_block(title, desc, canon, "article", "../../", noindex=is_latest, json_ld=ld, css_v=st["css_v"])}
<body>
  {header_html("../../", False)}
  <main id="main" class="container" style="padding-top:32px;padding-bottom:80px;">
    <div style="margin-bottom:16px;display:flex;align-items:center;justify-content:space-between;gap:12px;font-size:13px;">
      <a href="../../" style="text-decoration:none;" class="muted">← 대시보드로 돌아가기</a>
      <a href="{REPORTS_REPO_URL}/blob/main/reports/{esc(canon_slug)}.md" target="_blank" rel="noopener" class="muted">원본 Markdown</a>
    </div>
    <article class="surface-card report-prose">
      {body_html}
    </article>
  </main>
  {footer_html(st)}
  <script src="../../assets/js/site.js?v={esc(st['js_v'])}" defer></script>
</body>
</html>
"""


def generate_og_assets(out_dir: Path, root: Path, st: dict) -> None:
    """Generate deterministic 1200x630 og.svg and og.png."""
    img_dir = out_dir / "assets/img"
    img_dir.mkdir(parents=True, exist_ok=True)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" width="1200" height="630">
  <rect width="1200" height="630" fill="#0d1113"/>
  <rect x="44" y="44" width="1112" height="542" rx="24" fill="#14191c" stroke="rgba(255,255,255,0.12)"/>
  <circle cx="96" cy="96" r="10" fill="#ff6b24"/>
  <text x="122" y="103" fill="#9aa6aa" font-size="22" font-family="sans-serif">klaw-lean4 · 정기 검증 보고서 · {esc(st['snap_date'])}</text>
  <text x="90" y="215" fill="#f5f7f6" font-size="56" font-weight="700" font-family="sans-serif">대한민국 법령 {st['core_laws']:,}건,</text>
  <text x="90" y="290" fill="#f5f7f6" font-size="56" font-weight="700" font-family="sans-serif">컴파일하고 증명했습니다.</text>
  <text x="90" y="420" fill="#ff8c42" font-size="44" font-weight="700" font-family="sans-serif">IR {esc(st['law_ir'])}</text>
  <text x="410" y="420" fill="#34d399" font-size="44" font-weight="700" font-family="sans-serif">유효 인용 {esc(st['law_refs'])}</text>
  <text x="800" y="420" fill="#f5f7f6" font-size="44" font-weight="700" font-family="sans-serif">LLM 0회</text>
  <text x="90" y="520" fill="#828d91" font-size="20" font-family="monospace">commit {esc(st['short_sha'])} · {st['all_units']:,} units · Apache-2.0</text>
</svg>
"""
    (img_dir / "og.svg").write_text(svg, encoding="utf-8")

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return

    img = Image.new("RGB", (1200, 630), (13, 17, 19))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([44, 44, 1156, 586], radius=24, fill=(20, 25, 28), outline=(48, 56, 61), width=2)
    draw.ellipse([86, 86, 104, 104], fill=(255, 107, 36))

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

    f_sm = get_font(22)
    f_lg = get_font(54)
    f_kpi = get_font(42)
    f_mono = get_font(20)

    draw.text((120, 81), f"klaw-lean4 · 정기 검증 보고서 · {st['snap_date']}", fill=(154, 166, 170), font=f_sm)
    draw.text((90, 170), f"대한민국 법령 {st['core_laws']:,}건,", fill=(245, 247, 246), font=f_lg)
    draw.text((90, 245), "컴파일하고 증명했습니다.", fill=(245, 247, 246), font=f_lg)

    draw.text((90, 385), f"IR {st['law_ir']}", fill=(255, 140, 66), font=f_kpi)
    draw.text((400, 385), f"유효 인용 {st['law_refs']}", fill=(52, 211, 153), font=f_kpi)
    draw.text((810, 385), "LLM 0회", fill=(245, 247, 246), font=f_kpi)

    draw.text((90, 505), f"commit {st['short_sha']}  ·  {st['all_units']:,} sentence units  ·  Apache-2.0", fill=(130, 141, 145), font=f_mono)
    img.save(img_dir / "og.png", format="PNG", optimize=True)


def build(root: Path, out_dir: Path, use_github_api: bool = False) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = read_jsonl(root / "data/metrics.jsonl")
    latest_date = sorted(rows, key=lambda r: r["finished"])[-1]["finished"][:10]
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
        f'<body>{header_html("/reports/", False)}'
        '<main id="main" class="container" style="padding:80px 20px;">'
        '<div class="surface-card card-pad" style="max-width:520px;margin:0 auto;text-align:center;">'
        '<h1 class="font-section" style="margin-bottom:12px;">페이지를 찾을 수 없습니다</h1>'
        '<p class="muted" style="font-size:14px;margin-bottom:20px;">주소가 바뀌었거나 없는 보고서입니다.</p>'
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
        f"> 대한민국 법령·자치법규({st['core_laws']:,}건) 및 8개 코퍼스({st['all_units']:,} 문장 단위)를 결정적 컴파일러와 Lean 4 커널로 검증한 정기 보고서 (LLM 0회).\n\n"
        f"- [보고서 홈]({BASE_URL}/)\n"
        f"- [시계열 지표 JSONL]({BASE_URL}/data/metrics.jsonl)\n"
        f"- [원문 대조 발견 목록]({BASE_URL}/data/findings.jsonl)\n"
        f"- [최신 빌드 세부 통계]({BASE_URL}/data/build.json)\n",
        encoding="utf-8",
    )

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    print(f"build_site: built {out_dir} (latest={st['latest_date']}, laws={st['core_laws']:,}, ir={st['law_ir']})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--out", type=Path, default=Path("_site"))
    ap.add_argument("--github-api", action="store_true")
    a = ap.parse_args()
    build(a.root, a.out if a.out.is_absolute() else a.root / a.out, a.github_api)
    return 0


if __name__ == "__main__":
    sys.exit(main())
