#!/usr/bin/env python3
"""Verification gate for klaw-lean4/reports static site build."""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def check_site(site: Path) -> None:
    required = [
        "index.html",
        "404.html",
        "sitemap.xml",
        "robots.txt",
        "feed.xml",
        "llms.txt",
        ".nojekyll",
        "assets/css/site.css",
        "assets/js/site.js",
        "assets/img/logo.svg",
        "assets/img/og.svg",
        "assets/img/og.png",
        "assets/fonts/SUIT-Variable.woff2",
        "data/metrics.jsonl",
        "reports/latest/index.html",
        "reports/latest.html",
    ]
    for rel in required:
        p = site / rel
        assert p.is_file() and p.stat().st_size > 0 or rel == ".nojekyll", f"Missing or empty: {rel}"

    idx = (site / "index.html").read_text(encoding="utf-8")
    assert "tailwindcss.min.js" not in idx, "External Tailwind CDN must not be present"
    assert '<html lang="ko" data-theme="mist">' in idx, "data-theme must be anchored on <html>"
    assert 'id="app" data-theme=' not in idx, "data-theme must not be scoped only to #app"
    assert 'id="themeColorMeta"' in idx, "Missing themeColorMeta"
    body_html = idx.split("<body>", 1)[1] if "<body>" in idx else idx
    assert not re.search(r'\btitle="', body_html), "Native HTML title= attribute in body is forbidden"
    for anchor in ('id="what"', 'id="how"', 'id="results"', 'id="growth"'):
        assert anchor in idx, f"Missing story anchor {anchor}"
    for ui_id in ('id="readProgress"', 'id="findingSearch"', 'id="toggleAllFindings"', 'class="exec-strip"', 'class="chart-point"'):
        assert ui_id in idx, f"Missing redesigned UI element: {ui_id}"
    for meta_tag in ('rel="canonical"', 'property="og:image"', 'name="twitter:card"', 'application/ld+json'):
        assert meta_tag in idx, f"Missing SEO tag: {meta_tag}"

    ld_m = re.search(r'<script type="application/ld\+json">(.*?)</script>', idx, re.S)
    assert ld_m, "Missing JSON-LD script"
    ld = json.loads(ld_m.group(1))
    assert "@graph" in ld, "JSON-LD must contain @graph"

    latest_html = (site / "reports/latest/index.html").read_text(encoding="utf-8")
    assert 'content="noindex, follow"' in latest_html, "latest archive must be noindex, follow"
    assert 'rel="canonical"' in latest_html, "latest archive must have canonical pointing to dated report"
    assert '<html lang="ko" data-theme="mist">' in latest_html, "archive <html> must carry data-theme"
    assert 'id="app" data-theme=' not in latest_html, "archive #app must not carry data-theme"
    assert 'class="report-toc"' in latest_html and 'id="sec-1"' in latest_html, "archive report must include generated TOC"
    assert 'id="printReportBtn"' in latest_html, "archive report must include print/PDF button"

    css = (site / "assets/css/site.css").read_text(encoding="utf-8")
    assert 'html[data-theme="obsidian"]' in css, "Missing html[data-theme=\"obsidian\"] selector"
    assert "color-scheme: dark;" in css, "Missing color-scheme: dark; in CSS"

    js = (site / "assets/js/site.js").read_text(encoding="utf-8")
    assert "document.documentElement" in js, "site.js must toggle data-theme on documentElement"
    assert 'appEl.setAttribute("data-theme"' not in js, "site.js must not scope theme to #app"

    # Data consistency: empty sources must not render as a 0/0 fact.
    assert "카탈로그 0건" not in idx, "Empty catalog rendered as 0"
    # EDITION must be the newest dated report, not the build finish date.
    archive = sorted(
        d.name for d in (site / "reports").iterdir()
        if d.is_dir() and re.fullmatch(r"20\d\d-\d\d-\d\d", d.name)
    )
    if archive:
        assert f"EDITION {archive[-1]}" in idx, f"EDITION is not newest report {archive[-1]}"
        feed = (site / "feed.xml").read_text(encoding="utf-8")
        feed_updated = re.search(r"<updated>([^<]+)</updated>", feed)
        assert feed_updated and feed_updated.group(1)[:10] >= archive[-1], "Feed updated before newest report"
    # Unknown GitHub state must not render as zero open bugs.
    assert not ("열린 버그 이슈가 없습니다" in idx and "집계 실패" in idx), "Unknown bug state rendered as zero"
    # Headline KPIs must carry their corpus basis on both dashboard and latest report.
    assert "IR 파싱률 (법령)" in idx, "KPI label missing law corpus basis"
    assert "유효 인용률 (법령)" in idx, "Citation KPI label missing law corpus basis"
    assert "통합 IR 파싱률 (전체 코퍼스)" in idx, "All-corpora IR KPI label missing basis"
    assert "통합 유효 인용률 (전체 코퍼스)" in idx, "All-corpora citation KPI label missing basis"
    assert "<td>모름</td>" not in latest_html, "Latest report rendered unknown IR rate despite metrics.jsonl data"
    assert "IR 파싱률 (전체 코퍼스)" in latest_html, "Latest report summary missing all-corpora IR basis"
    assert "유효 인용률 (전체 코퍼스)" in latest_html, "Latest report summary missing all-corpora citation basis"
    llms_txt = (site / "llms.txt").read_text(encoding="utf-8")
    assert "8개 코퍼스" not in llms_txt, "Hardcoded stale 8-corpus count in llms.txt"
    # Hierarchy table must not leak raw level code "9" or raw corpus keys.
    assert "<td>9</td>" not in latest_html, "Raw level code 9 leaked in latest report table"
    assert "<td>acr</td>" not in latest_html, "Raw corpus key acr leaked in latest report table"
    assert "<td>adapSpecialDecc</td>" not in latest_html, "Raw corpus key adapSpecialDecc leaked in latest report table"

    ET.fromstring((site / "sitemap.xml").read_text(encoding="utf-8"))
    ET.fromstring((site / "feed.xml").read_text(encoding="utf-8"))

    png_bytes = (site / "assets/img/og.png").read_bytes()
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "og.png is not a valid PNG"
    w, h = struct.unpack(">II", png_bytes[16:24])
    assert (w, h) == (1200, 630), f"og.png dimensions {w}x{h} != 1200x630"

    print(f"SITE CHECK OK ({site})")


def check_synthetic_edge_cases(repo_root: Path) -> None:
    """Positive & negative data-integrity controls for Issue #2."""
    import shutil
    import tempfile
    import build_site

    with tempfile.TemporaryDirectory(prefix="klaw-reports-test-") as tmp_s:
        tmp = Path(tmp_s)
        for sub in ("assets",):
            shutil.copytree(repo_root / sub, tmp / sub)
        (tmp / "data").mkdir(parents=True, exist_ok=True)
        (tmp / "reports").mkdir(parents=True, exist_ok=True)

        row_prev = {
            "finished": "2026-12-16T09:00:00+09:00",
            "commit": "1111111222222233333334444444555555566666",
            "snapshot": {"date": "2026-12-14"},
            "build": {"seconds": 3600, "peak_bytes": 1073741824},
            "corpora": {
                "law": {"laws": 100, "units": 1000, "parsed": 990, "refs": 500, "refs_ok": 490,
                        "grade_a": 10, "grade_c": 2, "grade_m": 5, "resolved": 3,
                        "roundtrip_ok": 100, "roundtrip_checked": 100, "audit_declarations": 2000},
                "ordin": {"laws": 200, "units": 2000, "parsed": 1980, "refs": 600, "refs_ok": 580,
                          "grade_a": 20, "grade_c": 4, "grade_m": 8, "resolved": 6,
                          "roundtrip_ok": 200, "roundtrip_checked": 200, "audit_declarations": None},
                "lsAbrv": {"laws": 1, "units": 500, "parsed": None, "refs": 0, "refs_ok": None,
                           "grade_a": 0, "grade_c": 0, "grade_m": 0, "resolved": 0,
                           "roundtrip_ok": 0, "roundtrip_checked": 0, "audit_declarations": None},
            },
        }
        row_curr = json.loads(json.dumps(row_prev))
        row_curr["finished"] = "2026-12-17T11:00:00+09:00"
        row_curr["commit"] = "abcdef1234567890abcdef1234567890abcdef12"
        row_curr["corpora"]["law"]["parsed"] = 995
        (tmp / "data/metrics.jsonl").write_text(
            json.dumps(row_prev) + "\n" + json.dumps(row_curr) + "\n", encoding="utf-8"
        )
        (tmp / "data/findings.jsonl").write_text("", encoding="utf-8")

        # Negative control: empty sources {}, missing GitHub bug section, report date newer than build date, and '모름' IR cell.
        (tmp / "data/build.json").write_text(json.dumps({"sources": {}, "levels": {}}), encoding="utf-8")
        md_neg = (
            "# klaw-lean4 보고서 2026-12-18\n\n## 1. 한 쪽 요약\n\n"
            "| 지표 | 값 | 증감 · 비교한 때 | 출처 |\n|---|---:|---|---|\n"
            "| 유효 인용률 | 97.27% | +0.00%p · 앞 빌드(2026-12-16) | [^m] |\n"
            "| IR 파싱률 | 모름 | 비교할 값 없음 · 앞 빌드(2026-12-16) | [^m] |\n\n"
            "## 3. 분야별 현황\n\n| 코퍼스 | 위계 | 문장 단위 | IR 파싱률 |\n|---|---|---:|---:|\n"
            "| acr | 9 | 10 | 100.00% |\n\n[^m]: metrics\n"
        )
        (tmp / "reports/2026-12-18.md").write_text(md_neg, encoding="utf-8")
        (tmp / "reports/latest.md").write_text(md_neg, encoding="utf-8")

        out_neg = tmp / "_out_neg"
        build_site.build(tmp, out_neg, use_github_api=False)
        idx_neg = (out_neg / "index.html").read_text(encoding="utf-8")
        lat_neg = (out_neg / "reports/latest/index.html").read_text(encoding="utf-8")
        assert "카탈로그 0건" not in idx_neg
        assert "EDITION 2026-12-18" in idx_neg and "BUILD 2026-12-17" in idx_neg
        assert "집계 실패" in idx_neg and "열린 버그 이슈가 없습니다" not in idx_neg
        assert "<td>모름</td>" not in lat_neg and "99.17%" in lat_neg
        assert "<td>9</td>" not in lat_neg and "<td>acr</td>" not in lat_neg

        # Positive control: populated sources and explicit 0 open bugs section.
        (tmp / "data/build.json").write_text(
            json.dumps({"sources": {"law": {"catalog": 120, "valid": 118}}, "levels": {}}),
            encoding="utf-8",
        )
        md_pos = md_neg + "\n## 6. 진행 상황\n\n### 열린 버그\n\n전체 0건\n"
        (tmp / "reports/latest.md").write_text(md_pos, encoding="utf-8")
        out_pos = tmp / "_out_pos"
        build_site.build(tmp, out_pos, use_github_api=False)
        idx_pos = (out_pos / "index.html").read_text(encoding="utf-8")
        assert "120건" in idx_pos and "118건" in idx_pos
        assert "열린 버그 이슈가 없습니다." in idx_pos and "집계 실패" not in idx_pos

    print("SYNTHETIC EDGE CONTROLS OK")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, default=Path("_site"))
    a = ap.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    repo_root = Path(__file__).resolve().parent.parent
    import check_supply_chain
    # Clear first so a forged early return in the checker cannot reuse
    # stale evidence, then independently verify the returned counts
    # against the execution evidence the checker actually recorded.
    check_supply_chain._EXECUTED_EVIDENCE.clear()
    check_supply_chain._EXECUTED_CONTROLS.clear()
    result = check_supply_chain.run_all(repo_root)
    assert isinstance(result, tuple) and len(result) == 2, (
        f"supply-chain gate returned {result!r}, expected (pos, neg) counts"
    )
    assert all(isinstance(n, int) and not isinstance(n, bool) for n in result), (
        f"supply-chain gate returned non-integer counts {result!r}"
    )
    assert result[0] >= check_supply_chain._MIN_POS_CONTROLS, (
        f"supply-chain POS controls {result[0]} below minimum "
        f"{check_supply_chain._MIN_POS_CONTROLS}"
    )
    assert result[1] >= check_supply_chain._MIN_NEG_CONTROLS, (
        f"supply-chain NEG controls {result[1]} below minimum "
        f"{check_supply_chain._MIN_NEG_CONTROLS}"
    )
    assert len(check_supply_chain._REQUIRED_EVIDENCE) >= 7, (
        "supply-chain required-evidence list was emptied"
    )
    assert (
        frozenset(check_supply_chain._EXECUTED_EVIDENCE)
        == check_supply_chain._REQUIRED_EVIDENCE
    ), (
        "supply-chain executed evidence "
        f"{sorted(check_supply_chain._EXECUTED_EVIDENCE)} != required "
        f"{sorted(check_supply_chain._REQUIRED_EVIDENCE)}"
    )
    pos_seen = [
        ordinal
        for kind, ordinal in check_supply_chain._EXECUTED_CONTROLS
        if kind == "pos"
    ]
    neg_seen = [
        ordinal
        for kind, ordinal in check_supply_chain._EXECUTED_CONTROLS
        if kind == "neg"
    ]
    assert pos_seen == list(range(1, result[0] + 1)), (
        f"supply-chain POS control evidence {pos_seen} does not prove "
        f"{result[0]} executed POS controls"
    )
    assert neg_seen == list(range(1, result[1] + 1)), (
        f"supply-chain NEG control evidence {neg_seen} does not prove "
        f"{result[1]} executed NEG controls"
    )
    assert len(check_supply_chain._EXECUTED_CONTROLS) == result[0] + result[1], (
        "supply-chain control evidence contains unknown control kinds: "
        f"{check_supply_chain._EXECUTED_CONTROLS!r}"
    )
    check_site(a.site)
    check_synthetic_edge_cases(repo_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
