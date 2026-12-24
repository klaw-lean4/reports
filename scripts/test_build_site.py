#!/usr/bin/env python3
"""Verification gate for klaw-lean4/reports static site build."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


# Output contract for scripts/check_supply_chain.py.  The checker is invoked as
# a child process and its success line must match these exact counts, so a
# replaced/no-op checker (stub, import-time `raise SystemExit(0)`, early
# `return`) cannot turn this test script into a silent exit-0 success.
EXPECTED_SUPPLY_CHAIN_WORKFLOWS = 2
EXPECTED_SUPPLY_CHAIN_POS = 15
EXPECTED_SUPPLY_CHAIN_NEG = 73
EXPECTED_SUPPLY_CHAIN_EVIDENCE_STAGES = 7
# Baseline integrity: pin the checker source itself by sha256 so even a stub
# that prints the exact success line is rejected.  Three CI scripts pin each
# other (checker <-> site test <-> builder) without a circular digest:
#   - this file pins the checker (EXPECTED_CHECKER_SHA256, computed after
#     normalizing the checker's BASELINE_SHA256 pin entries to 64 zeros);
#   - the checker pins this file's raw sha256 and scripts/build_site.py's
#     normalized sha256 in BASELINE_SHA256;
#   - scripts/build_site.py pins both gate scripts and fails the stage 2 build
#     step on mismatch, which kills the `M5` both-gate-stubs mutation.
# Any single-file or two-file replacement/stub is caught by the remaining
# genuine script; coordinated replacement of ALL THREE scripts with refreshed
# pins is the documented residual trust boundary (the external anchor is the
# ci.yml marker-assertion patch plus branch protection).
# Refreshing pins after a reviewed baseline change (see check_supply_chain.py):
#   1. write check_supply_chain.py with BASELINE_SHA256 values = 64 zeros;
#   2. set EXPECTED_CHECKER_SHA256 below = sha256 of the step-1 checker source;
#   3. set EXPECTED_GATE_SHA256 in scripts/build_site.py (checker = step 2,
#      test = sha256 of this file's bytes);
#   4. set BASELINE_SHA256 in check_supply_chain.py (test = raw sha256 of this
#      file, build_site = normalized sha256 of scripts/build_site.py).
CHECKER_HASH_PLACEHOLDER = "0" * 64
EXPECTED_CHECKER_SHA256 = "1344c9191010651b277ef81d1ce291579d62f2768c953cf6fb9c7d938477e96c"
CHECKER_BASELINE_PIN_COUNT = 2
CHECKER_BASELINE_ENTRY_RE = re.compile(
    r'(?m)^(\s*"scripts/[A-Za-z0-9_.-]+":\s*")[0-9a-f]{64}(")'
)
SUPPLY_CHAIN_OK_RE = re.compile(
    r"^SUPPLY-CHAIN CHECK OK \("
    r"(\d+) workflows, "
    r"dependabot actions\+pip -> main, "
    r"(\d+) POS \+ (\d+) NEG controls, "
    r"(\d+) evidence stages\)$"
)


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


def check_supply_chain_gate(repo_root: Path) -> None:
    """Run the supply-chain checker as a child process and assert its output contract.

    Importing the checker in-process let a replaced checker's import-time
    `raise SystemExit(0)` end this whole test process successfully before any
    assertion ran (CI stages 1-3 all rc=0 with zero output).  A subprocess makes
    the checker an external command whose exit status AND output are checked:
    rc must be 0, stdout must carry exactly one canonical
    `SUPPLY-CHAIN CHECK OK (...)` line with the pinned counts, and a silent
    exit-0 (stub, import-time SystemExit, early return) or a downgraded count
    fails the output-contract assertions below.
    """
    checker = repo_root / "scripts" / "check_supply_chain.py"
    assert checker.is_file(), f"Missing supply-chain checker: {checker}"
    checker_src = checker.read_bytes().decode("utf-8")
    normalized, n_match = CHECKER_BASELINE_ENTRY_RE.subn(
        lambda m: m.group(1) + CHECKER_HASH_PLACEHOLDER + m.group(2), checker_src
    )
    assert n_match == CHECKER_BASELINE_PIN_COUNT, (
        f"checker baseline pin entries `scripts/*.py` not found exactly "
        f"{CHECKER_BASELINE_PIN_COUNT} times in check_supply_chain.py (found {n_match}); "
        "checker source was replaced or the BASELINE_SHA256 pin was removed"
    )
    checker_digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    assert checker_digest == EXPECTED_CHECKER_SHA256, (
        f"Supply-chain checker baseline sha256 mismatch: expected {EXPECTED_CHECKER_SHA256}, "
        f"got {checker_digest} (replaced/edited checker source without refreshing the pin)"
    )
    proc = subprocess.run(
        [sys.executable, str(checker)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=600,
    )
    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    assert proc.returncode == 0, (
        f"Supply-chain gate exited {proc.returncode} (expected 0)\n"
        f"stdout: {stdout!r}\nstderr: {stderr!r}"
    )
    assert "SUPPLY-CHAIN FAIL" not in stdout and "SUPPLY-CHAIN FAIL" not in stderr, (
        "Supply-chain gate emitted FAIL markers despite rc=0\n"
        f"stdout: {stdout!r}\nstderr: {stderr!r}"
    )
    assert "Traceback (most recent call last)" not in stderr, (
        f"Supply-chain gate wrote a traceback to stderr: {stderr!r}"
    )
    ok_lines = [
        line.strip()
        for line in stdout.splitlines()
        if line.strip().startswith("SUPPLY-CHAIN CHECK OK")
    ]
    assert len(ok_lines) == 1, (
        "Supply-chain gate exited 0 without exactly one `SUPPLY-CHAIN CHECK OK` "
        f"success line (stub or replaced checker?); stdout: {stdout!r}, stderr: {stderr!r}"
    )
    m = SUPPLY_CHAIN_OK_RE.match(ok_lines[0])
    assert m is not None, (
        f"Supply-chain gate success line violates the output contract: {ok_lines[0]!r}"
    )
    workflows, pos, neg, stages = (int(group) for group in m.groups())
    assert workflows == EXPECTED_SUPPLY_CHAIN_WORKFLOWS, (
        f"Supply-chain workflow count {workflows} != expected "
        f"{EXPECTED_SUPPLY_CHAIN_WORKFLOWS}"
    )
    assert pos == EXPECTED_SUPPLY_CHAIN_POS, (
        f"Supply-chain POS control count {pos} != expected {EXPECTED_SUPPLY_CHAIN_POS}"
    )
    assert neg == EXPECTED_SUPPLY_CHAIN_NEG, (
        f"Supply-chain NEG control count {neg} != expected {EXPECTED_SUPPLY_CHAIN_NEG}"
    )
    assert stages == EXPECTED_SUPPLY_CHAIN_EVIDENCE_STAGES, (
        f"Supply-chain evidence stage count {stages} != expected "
        f"{EXPECTED_SUPPLY_CHAIN_EVIDENCE_STAGES}"
    )
    print(ok_lines[0])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, default=Path("_site"))
    a = ap.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    repo_root = Path(__file__).resolve().parent.parent
    check_supply_chain_gate(repo_root)
    check_site(a.site)
    check_synthetic_edge_cases(repo_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
