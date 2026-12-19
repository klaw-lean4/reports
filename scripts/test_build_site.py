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
    # Headline KPIs must carry their corpus basis.
    assert "IR 파싱률 (법령)" in idx, "KPI label missing corpus basis"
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, default=Path("_site"))
    a = ap.parse_args()
    check_site(a.site)
    return 0


if __name__ == "__main__":
    sys.exit(main())
