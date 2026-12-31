#!/usr/bin/env python3
r"""Supply-chain pinning & workflow security gate for klaw-lean4/reports (INV-03, INV-08, INV-10).

Applicability to klaw-lean4/reports:
- Repository type: Pure Python static report builder (default branch `main`; no `develop` branch).
- Applicable & enforced here:
  1. `.github/dependabot.yml` strict allowlist parser (`github-actions` + `pip`, weekly `main`,
     bounded PR limit 1..5, fail-closed on unknown/dangerous keys such as
     `insecure-external-code-execution`, `registries`, flow collections, quoted keys, or auto-merge).
     klaw-spec#45 extension: `schedule.day` lowercase `monday`..`sunday`, `schedule.time` 24-hour
     `HH:MM` (00:00~23:59), `schedule.timezone` `Asia/Seoul` only, `groups.<name>.patterns` block
     list, `groups.<name>.update-types` block list with `minor`/`patch` only (`major` rejected),
     and `ignore` block list items of the single key `- dependency-name:` with value `klaw-*` or
     `ksem-*` only.
  2. `.github/workflows/*.{yml,yaml}` and `.github/actions/**/action.{yml,yaml}` audit:
     - 40-char lowercase commit SHA pinning on all `uses:` steps (including quoted/colon-spaced
       keys and multi-line plain scalars; flow mappings, anchors/aliases/tags, and block-scalar
       `uses:` fail closed), plus strict path-traversal & symlink containment under
       `.github/actions/<subdir>` for local composite actions (`Path.is_relative_to`).
     - YAML scalar integrity: multi-line plain/quoted scalar continuations are rejected (they fold
       extra tokens such as `requests`/`; pip install ...` into `run:`), quoted scalars must open
       and close on the same line, and double-quoted escapes (`\xNN`/`\uNNNN`/`\UNNNNNNNN`, ...) are
       decoded fail-closed before pip/secrets scanning so escapes cannot hide `pip` or `secrets.`.
     - `@sha256:<64-non-zero-lowercase-hex>` digest pinning on all job `container:`,
       `services.<id>`, and `docker://` image references (`reports#5` GAP 3).
     - Top-level `permissions: contents: read`, least-privilege job permissions (`pages: write` /
       `id-token: write` allowed exclusively on the `deploy` job of non-`pull_request` `pages.yml`),
       `pull_request_target` rejection, GitHub-hosted runner allowlist (`self-hosted` forbidden),
       `secrets: inherit` / PR-workflow `secrets.*` rejection, `actions/checkout` `with:` allowlist
       (`persist-credentials: false` only; `ref`/`repository`/`path`/`submodules`/... fail closed),
       workflow/top-level and gate-job `env:` rejection, gate-step `env:` rejection and a
       deny-list of execution-hijack env keys (`BASH_ENV`, `PYTHONPATH`, `LD_PRELOAD`, ...) on other
       steps, plus mandatory preceding `actions/setup-python` explicit `python-version` parity.
     - Non-vacuous CI self-wiring (`INV-03`): `ci.yml` must trigger on `pull_request` and `push`
       for `main` without path/branch-ignore filters (a present `branches:` filter must be a
       non-empty list including `main`, so `branches: []`/null fails closed), `pages.yml` `deploy`
       must `needs: build`, and `ci.yml:check` + `pages.yml:build` must execute the exact standalone
       `run:` commands `python3 scripts/check_supply_chain.py` and
       `python3 scripts/test_build_site.py --site _site` with no `if:`, `continue-on-error:`,
       `env:`, or shell overrides.
  3. Python dependency & hash pinning (`requirements.txt` exact `==` pins with verified
     `--hash=sha256:<64-non-zero-lowercase-hex>` digests for the exact allowlisted set
     `pillow`, `fonttools`, `brotli` — any extra package fails closed — consumed exclusively via
     `pip install ... --require-hashes --no-deps -r requirements.txt` with zero extra positional
     packages or extra `-r` files).
- Not Applicable (NA) with fail-closed guard:
  - Rust/Cargo manifest `[patch]`/`.cargo/config.toml` `replace-with`/workspace git `branch` and
    Node/npm manifest rules are NA because `reports` contains zero Rust or Node packages; if any
    `Cargo.toml`, `Cargo.lock`, `.cargo/config(.toml)`, `package.json`, `pip.conf`, or `.pip`
    appears in the tree, this gate fails closed until corresponding checks are added.

Residual trust boundary (INV-10, documented honestly):
- The three CI scripts `scripts/check_supply_chain.py`, `scripts/test_build_site.py`, and
  `scripts/build_site.py` pin each other's sha256 (a pin cycle rooted in no external secret).
  Any single-file or two-file replacement/stub is caught by the remaining genuine script,
  including the `M5` case where both gate scripts are replaced with `raise SystemExit(0)`
  stubs — the stage 2 builder baseline check then exits non-zero.
- Coordinated replacement of ALL THREE scripts with every pin refreshed cannot be detected
  from inside the tree; that is the accepted trust boundary of this design.  The external
  anchors are the `.github/workflows/ci.yml` and `.github/workflows/pages.yml`
  output-contract & artifact-marker assertion steps (enforced fail-closed by this checker)
  and branch protection/ruleset review on `main`.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


# --- Checker self-integrity (INV-10): execution evidence -------------------
# Every stage of check_repo() records its name here as it completes.
# run_all() snapshots the evidence produced by the *live* check (before the
# self-tests can pollute it) and fails closed unless it exactly equals
# _REQUIRED_EVIDENCE.  An early `return` inserted at the top of run_all() or
# check_repo(), or emptying the required-evidence list, therefore cannot
# turn this gate into a vacuous exit 0.  Likewise every POS/NEG self-test
# control records its ordinal in _EXECUTED_CONTROLS as it completes, and the
# returned counts are only trusted when the recorded ordinals are exactly
# 1..pos and 1..neg, so a forged `return (16, 83)` at the top of run_all()
# or run_self_tests() cannot impersonate executed controls (INV-03/INV-10).
_EXECUTED_EVIDENCE: set[str] = set()
_REQUIRED_EVIDENCE = frozenset({
    "manifest_guard",
    "requirements",
    "dependabot",
    "workflow:ci.yml",
    "workflow:pages.yml",
    "actions",
    "python_versions",
})
_MIN_POS_CONTROLS = 16
_MIN_NEG_CONTROLS = 83
_EXECUTED_CONTROLS: list[tuple[str, int]] = []


def _record_evidence(name: str) -> None:
    _EXECUTED_EVIDENCE.add(name)


def _record_control(kind: str, ordinal: int) -> None:
    _EXECUTED_CONTROLS.append((kind, ordinal))


def _control_evidence_matches(pos_n: int, neg_n: int) -> bool:
    pos_seen = [ordinal for kind, ordinal in _EXECUTED_CONTROLS if kind == "pos"]
    neg_seen = [ordinal for kind, ordinal in _EXECUTED_CONTROLS if kind == "neg"]
    return (
        len(_EXECUTED_CONTROLS) == pos_n + neg_n
        and pos_seen == list(range(1, pos_n + 1))
        and neg_seen == list(range(1, neg_n + 1))
    )


# --- Baseline integrity (INV-10) -------------------------------------------
# CI runs three scripts in order: stage 1 this checker, stage 2
# scripts/build_site.py, stage 3 scripts/test_build_site.py.  They pin each
# other by sha256 so that replacing one or two of them with silent
# `raise SystemExit(0)` stubs cannot make every CI stage exit 0 with no output
# (the `M5` both-gate-stubs mutation, and the `validNB` forged-success pair):
#   - this checker pins scripts/test_build_site.py (raw sha256) and
#     scripts/build_site.py (sha256 after normalizing its EXPECTED_GATE_SHA256
#     pin entries to 64 zeros);
#   - scripts/test_build_site.py pins this checker's source (sha256 after
#     normalizing this BASELINE_SHA256 dict's pin entries to 64 zeros);
#   - scripts/build_site.py pins this checker (normalized the same way) and
#     scripts/test_build_site.py (raw sha256) and fails the stage 2 build step
#     on mismatch, which catches the both-gate-stubs mutation.
# Residual trust boundary: coordinated replacement of ALL THREE scripts with all
# pins refreshed is outside in-tree detection (see module docstring).  The
# external anchor is the ci.yml marker-assertion patch plus branch protection.
# Refreshing all pins after a reviewed change to any of the three scripts
# (pin entries are normalized to 64 zeros when their own file is hashed, so
# filling them never changes an upstream digest):
#   1. write check_supply_chain.py with both BASELINE_SHA256 values = 64 zeros;
#   2. set EXPECTED_CHECKER_SHA256 in scripts/test_build_site.py = sha256 of the
#      step-1 checker source;
#   3. set EXPECTED_GATE_SHA256 in scripts/build_site.py: checker = the step-2
#      value, test = sha256 of scripts/test_build_site.py bytes;
#   4. set BASELINE_SHA256 below: test = sha256 of scripts/test_build_site.py
#      bytes, build_site = sha256 of scripts/build_site.py with its
#      EXPECTED_GATE_SHA256 hex values normalized to 64 zeros.
BASELINE_PIN_PLACEHOLDER = "0" * 64
BASELINE_PIN_ENTRY_RE = re.compile(
    r'(?m)^(\s*"scripts/[A-Za-z0-9_.-]+":\s*")[0-9a-f]{64}(")'
)
BASELINE_PIN_ENTRY_COUNTS = {"scripts/build_site.py": 2}
BASELINE_SHA256 = {
    "scripts/build_site.py": "ef72cd8fd2919c13afb24188a8c3bfbc45ec376dcfc5336fc692949078052532",
    "scripts/test_build_site.py": "d1cf3ba6f2bc17f9de05a6e6b97cf99b401b870aa9f7fabfd5de4fa6ebcc7e1f",
}


def check_baseline_integrity(base: Path) -> list[str]:
    errs: list[str] = []
    for rel, expected in sorted(BASELINE_SHA256.items()):
        path = base / rel
        if path.is_symlink():
            errs.append(f"baseline `{rel}` must not be a symlink")
            continue
        if not path.is_file():
            errs.append(f"baseline `{rel}` is missing")
            continue
        raw = path.read_bytes()
        if rel in BASELINE_PIN_ENTRY_COUNTS:
            source = raw.decode("utf-8", errors="replace")
            normalized, n_pins = BASELINE_PIN_ENTRY_RE.subn(
                lambda m: m.group(1) + BASELINE_PIN_PLACEHOLDER + m.group(2), source
            )
            want_pins = BASELINE_PIN_ENTRY_COUNTS[rel]
            if n_pins != want_pins:
                errs.append(
                    f"baseline `{rel}` pin entries not found exactly {want_pins} times "
                    f"(found {n_pins}): baseline script was replaced or its pin dict removed"
                )
                continue
            actual = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        else:
            actual = hashlib.sha256(raw).hexdigest()
        if actual != expected:
            errs.append(
                f"baseline `{rel}` sha256 mismatch: expected {expected}, got {actual} "
                "(refresh BASELINE_SHA256 in check_supply_chain.py only with reviewed baseline changes)"
            )
    return errs


HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
IMAGE_DIGEST_RE = re.compile(r"^[A-Za-z0-9_./:-]+@sha256:(?!0{64}$)[0-9a-f]{64}$")
REQ_PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9]+\.[0-9]+(?:\.[0-9]+)?)$")
REQ_HASH_RE = re.compile(r"^--hash=sha256:(?!0{64}$)[0-9a-f]{64}$")
PY_VER_RE = re.compile(r"^3\.[0-9]+(?:\.[0-9]+)?$")
AUTOMERGE_DEP_RE = re.compile(r"(?:auto[-_\s]?merge|enablePullRequestAutoMerge)", re.IGNORECASE)
AUTOMERGE_WF_RE = re.compile(
    r"(?:\bgh\s+pr\s+merge\b|--auto\b|auto[-_]?merge|enablePullRequestAutoMerge)",
    re.IGNORECASE,
)
PIP_WORD_RE = re.compile(r"(?:^|[\s;&|(/])pip3?\b")
PYTHON_WORD_RE = re.compile(r"(?:^|[\s;&|(/])python3?(?:\.\d+)?\b")
SECRET_DOT_RE = re.compile(r"\bsecrets\s*\.\s*([A-Za-z0-9_]+)")
SECRET_BRACKET_RE = re.compile(r"\bsecrets\s*\[")
SHELL_CHAIN_SPLIT_RE = re.compile(r"(?:&&|\|\||[;|])")

DISALLOWED_PIP_TOKENS = (
    "--index-url",
    "--extra-index-url",
    "--find-links",
    "--trusted-host",
    "--editable",
    "git+",
    "http://",
    "https://",
    "file:",
)
ALLOWED_PIP_FLAGS = {
    "-q",
    "--quiet",
    "--no-cache-dir",
    "--disable-pip-version-check",
    "--require-hashes",
    "--no-deps",
}
ALLOWED_GITHUB_RUNNERS = {
    "ubuntu-latest",
    "ubuntu-24.04",
    "ubuntu-22.04",
}

ALLOWED_DEP_ENTRY_KEYS = {
    "directory",
    "target-branch",
    "schedule",
    "groups",
    "ignore",
    "open-pull-requests-limit",
    "commit-message",
}
DEPENDABOT_ALLOWED_DAYS = frozenset({
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
})
DEPENDABOT_ALLOWED_UPDATE_TYPES = frozenset({"minor", "patch"})
DEPENDABOT_ALLOWED_IGNORE_DEPENDENCIES = frozenset({"klaw-*", "ksem-*"})
DEPENDABOT_ALLOWED_TIMEZONES = frozenset({"Asia/Seoul"})
DEPENDABOT_SCHEDULE_TIME_RE = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
REQUIRED_REQ_PACKAGES = {"pillow", "fonttools", "brotli"}
ALLOWED_REQ_PACKAGES = frozenset(REQUIRED_REQ_PACKAGES)
ALLOWED_CHECKOUT_WITH_KEYS = {"persist-credentials"}
GATE_JOB_BY_WORKFLOW = {"ci.yml": "check", "pages.yml": "build"}
DENIED_ENV_KEYS = {
    "BASH_ENV",
    "ENV",
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
    "PYTHONINSPECT",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "PATH",
    "IFS",
    "SHELLOPTS",
    "BASHOPTS",
    "BASH_FUNC",
    "NODE_OPTIONS",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
}
FORBIDDEN_MANIFEST_NAMES = {
    "Cargo.toml",
    "Cargo.lock",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "pip.conf",
    "pyproject.toml",
}

REQUIRED_GATE_COMMANDS = (
    "python3 scripts/check_supply_chain.py",
    "python3 scripts/test_build_site.py --site _site",
)
REQUIRED_GATE_MARKER_BLOCKS = (
    (
        "Assert supply-chain gate output contract",
        [
            "set -euo pipefail",
            'out="$(python3 scripts/check_supply_chain.py)"',
            "printf '%s\\n' \"$out\"",
            "grep -F 'SUPPLY-CHAIN CHECK OK (' <<<\"$out\" >/dev/null",
            f"grep -F '{_MIN_POS_CONTROLS} POS + {_MIN_NEG_CONTROLS} NEG controls, 7 evidence stages)' <<<\"$out\" >/dev/null",
        ],
    ),
    (
        "Assert site verification output contract",
        [
            "set -euo pipefail",
            'out="$(python3 scripts/test_build_site.py --site _site 2>&1)"',
            "printf '%s\\n' \"$out\"",
            "grep -F 'SUPPLY-CHAIN CHECK OK (' <<<\"$out\" >/dev/null",
            f"grep -F '{_MIN_POS_CONTROLS} POS + {_MIN_NEG_CONTROLS} NEG controls, 7 evidence stages)' <<<\"$out\" >/dev/null",
            "grep -F 'SITE CHECK OK (_site)' <<<\"$out\" >/dev/null",
            "grep -F 'SYNTHETIC EDGE CONTROLS OK' <<<\"$out\" >/dev/null",
            "test -s _site/index.html",
            "test -s _site/assets/img/og.png",
        ],
    ),
)


def strip_yaml_comment(line: str) -> str:
    quote: str | None = None
    esc = False
    prev_ws = True
    for idx, ch in enumerate(line):
        if quote is not None:
            if esc:
                esc = False
            elif quote == '"' and ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            prev_ws = False
            continue
        if ch in ('"', "'"):
            quote = ch
            prev_ws = False
            continue
        if ch == "#" and prev_ws:
            return line[:idx]
        prev_ws = ch.isspace()
    return line


_YAML_DQ_SIMPLE_ESCAPES = {
    "0": "\x00",
    "a": "\x07",
    "b": "\x08",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\x0b",
    "f": "\x0c",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\u0085",
    "_": "\u00a0",
    "L": "\u2028",
    "P": "\u2029",
}
_YAML_DQ_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}


def decode_yaml_double_quoted(content: str) -> str | None:
    """Decode YAML double-quoted scalar escapes (`\\xNN`, `\\uNNNN`, `\\UNNNNNNNN`, ...).

    Returns None for malformed/unsupported escapes (fail closed: GitHub's YAML parser decodes
    these sequences, so the gate must inspect the decoded value, never the raw escape text).
    """
    out: list[str] = []
    i = 0
    n = len(content)
    while i < n:
        ch = content[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            return None
        esc = content[i + 1]
        if esc in _YAML_DQ_SIMPLE_ESCAPES:
            out.append(_YAML_DQ_SIMPLE_ESCAPES[esc])
            i += 2
            continue
        if esc in _YAML_DQ_HEX_ESCAPES:
            width = _YAML_DQ_HEX_ESCAPES[esc]
            digits = content[i + 2 : i + 2 + width]
            if len(digits) != width or any(c not in "0123456789abcdefABCDEF" for c in digits):
                return None
            cp = int(digits, 16)
            if cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
                return None
            out.append(chr(cp))
            i += 2 + width
            continue
        return None
    return "".join(out)


def decode_quoted_scalar_strict(val: str) -> tuple[str, str | None]:
    """Decode a single-line YAML scalar starting with `"` or `'`; error on multi-line/trailing data."""
    if val.startswith('"'):
        i = 1
        n = len(val)
        while i < n:
            ch = val[i]
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                break
            i += 1
        if i >= n:
            return val, "unterminated double-quoted scalar (multi-line quoted scalars are forbidden)"
        rest = val[i + 1 :].strip()
        if rest:
            return val, f"trailing content after double-quoted scalar: `{rest}`"
        decoded = decode_yaml_double_quoted(val[1:i])
        if decoded is None:
            return val, "invalid or unsupported YAML escape sequence in double-quoted scalar"
        return decoded, None
    if val.startswith("'"):
        i = 1
        n = len(val)
        closed = False
        while i < n:
            if val[i] == "'":
                if i + 1 < n and val[i + 1] == "'":
                    i += 2
                    continue
                closed = True
                break
            i += 1
        if not closed:
            return val, "unterminated single-quoted scalar (multi-line quoted scalars are forbidden)"
        rest = val[i + 1 :].strip()
        if rest:
            return val, f"trailing content after single-quoted scalar: `{rest}`"
        return val[1:i].replace("''", "'"), None
    return val, None


def decode_flow_for_scan(val: str) -> tuple[str, str | None]:
    """Decode double-quoted spans inside a single-line flow collection for scanning."""
    out: list[str] = []
    i = 0
    n = len(val)
    while i < n:
        ch = val[i]
        if ch != '"':
            out.append(ch)
            i += 1
            continue
        j = i + 1
        while j < n:
            if val[j] == "\\":
                j += 2
                continue
            if val[j] == '"':
                break
            j += 1
        if j >= n:
            return "".join(out), "unterminated double-quoted scalar in flow collection"
        decoded = decode_yaml_double_quoted(val[i + 1 : j])
        if decoded is None:
            return "".join(out), "invalid or unsupported YAML escape sequence in double-quoted scalar"
        out.append(decoded)
        i = j + 1
    return "".join(out), None


def analyze_yaml_scalars(name: str, txt: str) -> tuple[list[str], dict[int, str]]:
    """Pre-scan workflow/action text for YAML scalar folding and escape hiding.

    YAML folds continuation lines of plain/quoted scalars into the preceding value and decodes
    double-quoted escapes. The line-oriented gate must see exactly what GitHub's parser sees, so:
    - any line indented deeper than a preceding inline scalar (multi-line scalar continuation) fails;
    - quoted scalars must open and close on the same line with valid escapes;
    - returns per-line normalized text (double-quoted scalar escapes decoded) for regex scanning.
    """
    errs: list[str] = []
    norm: dict[int, str] = {}
    block_indent: int | None = None
    cont: tuple[int, int] | None = None  # (parent indent, line number of scalar start)

    for lineno, raw in enumerate(txt.splitlines(), 1):
        leading = len(raw) - len(raw.lstrip(" \t"))
        if block_indent is not None:
            if not raw.strip() or leading > block_indent:
                continue
            block_indent = None
        clean = strip_yaml_comment(raw).rstrip()
        trimmed = clean.strip()
        if not trimmed:
            continue
        if cont is not None:
            p_indent, p_line = cont
            if leading > p_indent:
                errs.append(
                    f"{name}:{lineno}: YAML multi-line scalar continuation of line {p_line} is "
                    "forbidden (scalars must be single-line and complete on one line)"
                )
                continue
            cont = None

        is_dash = False
        key_indent = leading
        cand = trimmed
        if trimmed.startswith("-"):
            after = trimmed[1:]
            if after == "" or after[0].isspace():
                is_dash = True
                ws = len(after) - len(after.lstrip(" "))
                key_indent = leading + 1 + ws
                cand = after.lstrip(" ")
        if not cand:
            continue

        kv = split_yaml_kv(cand)
        val = ""
        scalar_text = cand
        if kv is not None:
            val = kv[1]
            if val == "":
                continue
            if is_block_scalar_header(val):
                block_indent = key_indent
                continue
            scalar_text = val
        elif not is_dash:
            # Bare non-mapping line (e.g. a folded continuation that follows a dedented/empty key).
            continue

        decoded_line = trimmed
        if scalar_text.startswith('"') or scalar_text.startswith("'"):
            decoded, qerr = decode_quoted_scalar_strict(scalar_text)
            if qerr is not None:
                errs.append(f"{name}:{lineno}: {qerr}")
            else:
                decoded_line = trimmed[: len(trimmed) - len(scalar_text)] + decoded
        elif scalar_text.startswith("[") or scalar_text.startswith("{"):
            decoded, ferr = decode_flow_for_scan(scalar_text)
            if ferr is not None:
                errs.append(f"{name}:{lineno}: {ferr}")
            else:
                decoded_line = trimmed[: len(trimmed) - len(scalar_text)] + decoded
        norm[lineno] = decoded_line
        # Both inline mapping values and scalar sequence items can fold onto following lines.
        cont = (key_indent if kv is not None else leading, lineno)

    return errs, norm


def unquote_scalar(val: str) -> str:
    t = val.strip()
    if len(t) >= 2 and ((t[0] == '"' and t[-1] == '"') or (t[0] == "'" and t[-1] == "'")):
        decoded, qerr = decode_quoted_scalar_strict(t)
        if qerr is None:
            return decoded.strip()
        return t[1:-1].strip()
    return t


def has_unquoted_chars(line: str, chars: str) -> bool:
    quote: str | None = None
    esc = False
    idx = 0
    while idx < len(line):
        ch = line[idx]
        if quote is not None:
            if esc:
                esc = False
            elif quote == '"' and ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            idx += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            idx += 1
            continue
        if line.startswith("${{", idx):
            end_expr = line.find("}}", idx + 3)
            if end_expr != -1:
                idx = end_expr + 2
                continue
        if ch in chars:
            return True
        idx += 1
    return False


def has_unquoted_yaml_node_indicator(line: str) -> bool:
    """Detect unquoted YAML anchors (&), aliases (*), or tags (!, excluding != and ${{ ... }})."""
    quote: str | None = None
    esc = False
    idx = 0
    while idx < len(line):
        ch = line[idx]
        if quote is not None:
            if esc:
                esc = False
            elif quote == '"' and ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            idx += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            idx += 1
            continue
        if line.startswith("${{", idx):
            end_expr = line.find("}}", idx + 3)
            if end_expr != -1:
                idx = end_expr + 2
                continue
        if ch in ("&", "*"):
            return True
        if ch == "!" and (idx + 1 >= len(line) or line[idx + 1] != "="):
            return True
        idx += 1
    return False


def split_yaml_kv(text: str, *, return_raw_key: bool = False) -> tuple[str, str] | None:
    quote: str | None = None
    esc = False
    prev_closed_quote = False
    for idx, ch in enumerate(text):
        if quote is not None:
            if esc:
                esc = False
            elif quote == '"' and ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
                prev_closed_quote = True
                continue
            prev_closed_quote = False
            continue
        if ch in ('"', "'"):
            quote = ch
            prev_closed_quote = False
            continue
        if ch == ":" and (prev_closed_quote or idx + 1 == len(text) or text[idx + 1].isspace()):
            raw_k = text[:idx].strip()
            key = raw_k if return_raw_key else unquote_scalar(raw_k)
            return key, text[idx + 1 :].strip()
        if not ch.isspace():
            prev_closed_quote = False
    return None


def is_block_scalar_header(val: str) -> bool:
    return bool(val) and val[0] in ("|", ">") and all(c in "+-0123456789" for c in val[1:])


def check_pip_run_line(ctx: str, lineno: int, line: str, errs: list[str]) -> bool:
    """Validate every pip command on a workflow `run:` line (fail-closed; INV-08).

    Returns True iff at least one `pip` command was present on `line`.
    """
    if not PIP_WORD_RE.search(line):
        return False

    for bad in DISALLOWED_PIP_TOKENS:
        if bad in line:
            errs.append(f"{ctx}:{lineno}: disallowed pip install option/target `{bad}`")

    if line.rstrip().endswith("\\"):
        errs.append(f"{ctx}:{lineno}: multi-line backslash continuation in `pip` command is forbidden")
        return True
    if "$" in line or "`" in line:
        errs.append(f"{ctx}:{lineno}: shell expansion/subshell in `pip` command is forbidden")
        return True

    saw_pip = False
    for raw_seg in SHELL_CHAIN_SPLIT_RE.split(line):
        seg = raw_seg.strip()
        if not seg or not PIP_WORD_RE.search(seg):
            continue
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError as exc:
            errs.append(f"{ctx}:{lineno}: malformed shell quoting in `pip` command ({exc})")
            continue
        while toks and "=" in toks[0] and not toks[0].startswith("-"):
            toks = toks[1:]
        if not toks:
            continue

        exe = os.path.basename(toks[0])
        if exe in ("pip", "pip3"):
            sub_idx = 1
        elif exe.startswith("python") and len(toks) >= 3 and toks[1] == "-m" and toks[2] in ("pip", "pip3"):
            sub_idx = 3
        else:
            errs.append(f"{ctx}:{lineno}: unsupported pip invocation `{seg}`")
            continue

        saw_pip = True
        if len(toks) <= sub_idx or toks[sub_idx] != "install":
            errs.append(f"{ctx}:{lineno}: unsupported pip subcommand in `{seg}` (only pinned `install` allowed)")
            continue

        args = toks[sub_idx + 1 :]
        seen_flags: set[str] = set()
        req_files: list[str] = []
        extra_args: list[str] = []
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ("-r", "--requirement"):
                if i + 1 >= len(args):
                    errs.append(f"{ctx}:{lineno}: `{arg}` missing requirement file path")
                    i += 1
                    continue
                req_files.append(args[i + 1])
                i += 2
                continue
            if arg.startswith("--requirement="):
                req_files.append(arg.split("=", 1)[1])
                i += 1
                continue
            if arg.startswith("-r") and len(arg) > 2:
                req_files.append(arg[2:])
                i += 1
                continue
            if arg in ALLOWED_PIP_FLAGS:
                seen_flags.add(arg)
                i += 1
                continue
            extra_args.append(arg)
            i += 1

        if extra_args:
            errs.append(
                f"{ctx}:{lineno}: `pip install` forbids extra packages/options {extra_args} "
                "(must install pinned dependencies via `-r requirements.txt` only)"
            )
        if req_files != ["requirements.txt"]:
            errs.append(
                f"{ctx}:{lineno}: `pip install` must install pinned dependencies via sole "
                f"`-r requirements.txt` (got requirement targets {req_files})"
            )
        missing_flags = [f for f in ("--require-hashes", "--no-deps") if f not in seen_flags]
        if missing_flags:
            errs.append(
                f"{ctx}:{lineno}: `pip install` must pass {' and '.join(missing_flags)} "
                "to enforce cryptographic hash verification and block unpinned transitive fetches"
            )
    return saw_pip


def check_requirements_text(txt: str) -> list[str]:
    errs: list[str] = []
    seen_pkgs: set[str] = set()
    logical_entries: list[tuple[int, str]] = []
    cur_parts: list[str] = []
    cur_start_line = 1

    for lineno, raw in enumerate(txt.splitlines(), 1):
        if "\t" in raw:
            errs.append(f"requirements.txt:{lineno}: tab character forbidden")
            continue
        clean = strip_yaml_comment(raw).strip()
        if not clean:
            if cur_parts:
                errs.append(
                    f"requirements.txt:{lineno}: blank/comment line inside backslash continuation is forbidden"
                )
                cur_parts.clear()
            continue
        if not cur_parts:
            cur_start_line = lineno
        if clean.endswith("\\"):
            body = clean[:-1].strip()
            if not body:
                errs.append(f"requirements.txt:{lineno}: empty backslash continuation line is forbidden")
                cur_parts.clear()
                continue
            cur_parts.append(body)
        else:
            cur_parts.append(clean)
            logical_entries.append((cur_start_line, " ".join(cur_parts)))
            cur_parts.clear()

    if cur_parts:
        errs.append(f"requirements.txt:{cur_start_line}: dangling trailing backslash continuation at EOF")

    for lineno, entry in logical_entries:
        if entry.startswith("-"):
            errs.append(f"requirements.txt:{lineno}: CLI/index flag `{entry}` is forbidden (INV-08)")
            continue
        tokens = entry.split()
        pkg_tok = tokens[0]
        opt_toks = tokens[1:]
        if any(tok in pkg_tok for tok in ("git+", "http://", "https://", "file:", "@", ";", "[")):
            errs.append(
                f"requirements.txt:{lineno}: VCS/URL/marker/extras spec `{pkg_tok}` is forbidden (INV-08)"
            )
            continue
        m = REQ_PIN_RE.match(pkg_tok)
        if not m:
            errs.append(
                f"requirements.txt:{lineno}: dependency `{pkg_tok}` must use exact `name==X.Y[.Z]` pin"
            )
            continue
        if not opt_toks:
            errs.append(
                f"requirements.txt:{lineno}: dependency `{pkg_tok}` must include at least one "
                "`--hash=sha256:<64-lowercase-hex>` digest"
            )
        else:
            seen_hashes: set[str] = set()
            for ot in opt_toks:
                if not REQ_HASH_RE.match(ot):
                    errs.append(
                        f"requirements.txt:{lineno}: invalid option/hash `{ot}` on `{pkg_tok}` "
                        "(only `--hash=sha256:<64-non-zero-lowercase-hex>` is allowed)"
                    )
                elif ot in seen_hashes:
                    errs.append(f"requirements.txt:{lineno}: duplicate hash `{ot}` on `{pkg_tok}`")
                else:
                    seen_hashes.add(ot)
        norm_name = re.sub(r"[-_.]+", "-", m.group(1)).lower()
        if norm_name in seen_pkgs:
            errs.append(f"requirements.txt:{lineno}: duplicate package `{norm_name}`")
            continue
        seen_pkgs.add(norm_name)

    missing = sorted(ALLOWED_REQ_PACKAGES - seen_pkgs)
    if missing:
        errs.append(f"requirements.txt: missing required pinned package(s): {missing}")
    extra = sorted(seen_pkgs - ALLOWED_REQ_PACKAGES)
    if extra:
        errs.append(
            f"requirements.txt: unexpected extra package(s): {extra} "
            f"(exact allowlist is {sorted(ALLOWED_REQ_PACKAGES)})"
        )
    return errs


def check_dependabot_text(dtxt: str) -> list[str]:
    errs: list[str] = []
    if AUTOMERGE_DEP_RE.search(dtxt):
        errs.append("dependabot.yml: auto-merge setting is forbidden")

    entries: list[dict] = []
    version_count = 0
    updates_count = 0
    in_updates = False
    update_dash_indent: int | None = None
    entry_indent: int | None = None
    in_sched: int | None = None
    in_commit_msg: int | None = None
    in_groups: int | None = None
    cur_group: tuple[str, int] | None = None
    in_patterns: int | None = None
    in_update_types: int | None = None
    in_ignore: int | None = None

    for lineno, raw in enumerate(dtxt.splitlines(), 1):
        leading = len(raw) - len(raw.lstrip(" \t"))
        if "\t" in raw[:leading]:
            errs.append(f"dependabot.yml:{lineno}: tab indentation forbidden")
            continue
        trimmed = strip_yaml_comment(raw).strip()
        if not trimmed:
            continue
        if has_unquoted_chars(trimmed, "{}[]"):
            errs.append(f"dependabot.yml:{lineno}: flow collection forbidden")
            continue
        if trimmed in ("---", "...") or has_unquoted_yaml_node_indicator(trimmed):
            errs.append(f"dependabot.yml:{lineno}: YAML document/node indicator forbidden: `{trimmed}`")
            continue

        if leading == 0:
            in_updates = False
            in_sched = in_commit_msg = None
            in_groups = cur_group = in_patterns = in_update_types = in_ignore = None
            kv_raw = split_yaml_kv(trimmed, return_raw_key=True)
            if kv_raw is None:
                errs.append(f"dependabot.yml:{lineno}: malformed top-level line")
                continue
            rk, rv = kv_raw
            if rk[:1] in ('"', "'"):
                errs.append(f"dependabot.yml:{lineno}: quoted key `{rk}` is forbidden")
                continue
            v = unquote_scalar(rv)
            if rk == "version" and v == "2" and version_count == 0:
                version_count += 1
            elif rk == "updates" and v == "" and updates_count == 0:
                updates_count += 1
                in_updates = True
            else:
                errs.append(f"dependabot.yml:{lineno}: unexpected top-level `{trimmed}`")
            continue

        if not in_updates:
            errs.append(f"dependabot.yml:{lineno}: unexpected indented line `{trimmed}` outside updates")
            continue
        if in_commit_msg is not None and leading <= in_commit_msg:
            in_commit_msg = None
        if in_sched is not None and leading <= in_sched:
            in_sched = None
        if in_patterns is not None and leading <= in_patterns:
            in_patterns = None
        if in_update_types is not None and leading <= in_update_types:
            in_update_types = None
        if cur_group is not None and leading <= cur_group[1]:
            cur_group = None
        if in_groups is not None and leading <= in_groups:
            in_groups = None
            cur_group = None
            in_patterns = None
            in_update_types = None
        if in_ignore is not None and leading <= in_ignore:
            in_ignore = None

        if trimmed.startswith("- "):
            item = trimmed[2:].strip()
            if in_patterns is not None and leading > in_patterns:
                if not unquote_scalar(item):
                    errs.append(
                        f"dependabot.yml:{lineno}: empty `groups.<name>.patterns` item: `{trimmed}`"
                    )
                continue
            if in_update_types is not None and leading > in_update_types:
                ut = unquote_scalar(item)
                if ut not in DEPENDABOT_ALLOWED_UPDATE_TYPES:
                    errs.append(
                        f"dependabot.yml:{lineno}: `groups.<name>.update-types` value `{ut}` "
                        "is not allowed (allowlist: minor, patch; major forbidden)"
                    )
                continue
            if in_ignore is not None and leading > in_ignore:
                ikv_raw = split_yaml_kv(item, return_raw_key=True)
                if ikv_raw is None:
                    errs.append(
                        f"dependabot.yml:{lineno}: `ignore` item must be `- dependency-name: ...`: `{trimmed}`"
                    )
                    continue
                ik, iv = ikv_raw
                if ik[:1] in ('"', "'"):
                    errs.append(f"dependabot.yml:{lineno}: quoted key `{ik}` is forbidden")
                    continue
                if ik == "<<":
                    errs.append(f"dependabot.yml:{lineno}: YAML merge key `<<` is forbidden")
                    continue
                ikv = unquote_scalar(iv)
                if ik != "dependency-name":
                    errs.append(
                        f"dependabot.yml:{lineno}: unsupported `ignore` item key `{ik}` "
                        "(allowlist: dependency-name)"
                    )
                elif ikv not in DEPENDABOT_ALLOWED_IGNORE_DEPENDENCIES:
                    errs.append(
                        f"dependabot.yml:{lineno}: `ignore.dependency-name` value `{ikv}` "
                        "is not allowed (allowlist: klaw-*, ksem-*)"
                    )
                continue
            kv_raw = split_yaml_kv(item, return_raw_key=True)
            if kv_raw is not None and kv_raw[0][:1] in ('"', "'"):
                errs.append(f"dependabot.yml:{lineno}: quoted key `{kv_raw[0]}` is forbidden")
                continue
            if kv_raw is not None and kv_raw[0] == "package-ecosystem":
                if update_dash_indent is None:
                    update_dash_indent = leading
                if leading != update_dash_indent:
                    errs.append(f"dependabot.yml:{lineno}: inconsistent update list indentation")
                    continue
                entry_indent = leading + 2
                entries.append(
                    {
                        "eco": unquote_scalar(kv_raw[1]),
                        "dir": "",
                        "target": "",
                        "interval": "",
                        "limit": None,
                        "prefix": "",
                        "sched_keys": set(),
                        "seen_keys": {"package-ecosystem"},
                    }
                )
                in_sched = in_commit_msg = None
                in_groups = cur_group = in_patterns = in_update_types = in_ignore = None
                continue
            errs.append(f"dependabot.yml:{lineno}: invalid list item `{trimmed}`")
            continue

        kv_raw = split_yaml_kv(trimmed, return_raw_key=True)
        if not entries or kv_raw is None:
            errs.append(f"dependabot.yml:{lineno}: unexpected entry `{trimmed}`")
            continue
        rk, rv = kv_raw
        if rk[:1] in ('"', "'"):
            errs.append(f"dependabot.yml:{lineno}: quoted key `{rk}` is forbidden")
            continue
        if rk == "<<":
            errs.append(f"dependabot.yml:{lineno}: YAML merge key `<<` is forbidden")
            continue
        v = unquote_scalar(rv)
        cur = entries[-1]

        if in_sched is not None and leading > in_sched:
            if rk not in ("interval", "day", "time", "timezone") or rk in cur["sched_keys"]:
                errs.append(f"dependabot.yml:{lineno}: unsupported or duplicate schedule key `{rk}`")
            else:
                cur["sched_keys"].add(rk)
                if rk == "interval":
                    cur["interval"] = v
                elif rk == "day":
                    if v not in DEPENDABOT_ALLOWED_DAYS:
                        errs.append(
                            f"dependabot.yml:{lineno}: `schedule.day` value `{v}` is not allowed "
                            "(allowlist: monday, tuesday, wednesday, thursday, friday, saturday, sunday)"
                        )
                elif rk == "time":
                    if not DEPENDABOT_SCHEDULE_TIME_RE.fullmatch(v):
                        errs.append(
                            f"dependabot.yml:{lineno}: `schedule.time` value `{v}` must be 24-hour "
                            "`HH:MM` (00:00~23:59, exactly two digits each)"
                        )
                elif rk == "timezone":
                    if v not in DEPENDABOT_ALLOWED_TIMEZONES:
                        errs.append(
                            f"dependabot.yml:{lineno}: `schedule.timezone` value `{v}` is not allowed "
                            "(allowlist: Asia/Seoul)"
                        )
            continue

        if in_commit_msg is not None and leading > in_commit_msg:
            if rk == "prefix" and not cur["prefix"]:
                cur["prefix"] = v
            else:
                errs.append(f"dependabot.yml:{lineno}: unsupported or duplicate commit-message key `{rk}`")
            continue

        if in_patterns is not None and leading > in_patterns:
            errs.append(
                f"dependabot.yml:{lineno}: `groups.<name>.patterns` must be a block list of "
                f"`- item` entries: `{trimmed}`"
            )
            continue

        if in_update_types is not None and leading > in_update_types:
            errs.append(
                f"dependabot.yml:{lineno}: `groups.<name>.update-types` must be a block list of "
                f"`- item` entries: `{trimmed}`"
            )
            continue

        if in_ignore is not None and leading > in_ignore:
            errs.append(
                f"dependabot.yml:{lineno}: `ignore` items allow only a single `- dependency-name:` "
                f"key (continuation/extra key forbidden): `{trimmed}`"
            )
            continue

        if in_groups is not None and leading > in_groups:
            if cur_group is None:
                if v != "":
                    errs.append(
                        f"dependabot.yml:{lineno}: `groups` definition `{rk}` must be a block "
                        f"mapping (got `{v}`)"
                    )
                else:
                    cur_group = (rk, leading)
            elif rk == "patterns":
                if v == "":
                    in_patterns = leading
                else:
                    errs.append(
                        f"dependabot.yml:{lineno}: `groups.<name>.patterns` must be a block list "
                        f"(got `{v}`)"
                    )
            elif rk == "update-types":
                if v == "":
                    in_update_types = leading
                else:
                    errs.append(
                        f"dependabot.yml:{lineno}: `groups.<name>.update-types` must be a block list "
                        f"(got `{v}`)"
                    )
            else:
                errs.append(
                    f"dependabot.yml:{lineno}: unsupported `groups` definition key `{rk}` "
                    "(allowlist: patterns, update-types)"
                )
            continue

        if leading != entry_indent:
            errs.append(f"dependabot.yml:{lineno}: unexpected indentation for `{trimmed}`")
            continue
        if rk not in ALLOWED_DEP_ENTRY_KEYS:
            errs.append(f"dependabot.yml:{lineno}: unsupported or disallowed key `{rk}`")
            continue
        if rk in cur["seen_keys"]:
            errs.append(f"dependabot.yml:{lineno}: duplicate key `{rk}`")
            continue
        cur["seen_keys"].add(rk)

        if rk == "directory" and v:
            cur["dir"] = v
        elif rk == "target-branch" and v:
            cur["target"] = v
        elif rk == "open-pull-requests-limit" and v.isdigit() and 1 <= int(v) <= 5:
            cur["limit"] = int(v)
        elif rk == "schedule" and v == "":
            in_sched = leading
        elif rk == "commit-message" and v == "":
            in_commit_msg = leading
        elif rk == "groups" and v == "":
            in_groups = leading
        elif rk == "ignore" and v == "":
            in_ignore = leading
        else:
            errs.append(f"dependabot.yml:{lineno}: invalid value for `{rk}`: `{v}`")

    if version_count != 1:
        errs.append("dependabot.yml: missing `version: 2`")
    if len(entries) != 2:
        errs.append(f"dependabot.yml: expected exactly 2 update entries, found {len(entries)}")

    by_eco: dict[str, list[dict]] = {}
    for ent in entries:
        by_eco.setdefault(ent["eco"], []).append(ent)

    for req_eco, req_prefix in (("github-actions", "ci(deps)"), ("pip", "chore(deps)")):
        matched = by_eco.get(req_eco, [])
        if len(matched) != 1:
            errs.append(f"dependabot.yml: expected exactly 1 `{req_eco}` entry, found {len(matched)}")
            continue
        ent = matched[0]
        if ent["dir"] != "/" or ent["target"] != "main" or ent["interval"] != "weekly":
            errs.append(
                f"dependabot.yml: `{req_eco}` must use directory=/ target-branch=main interval=weekly"
            )
        if ent["limit"] is None:
            errs.append(f"dependabot.yml: `{req_eco}` must set open-pull-requests-limit in 1..5")
        if ent["prefix"] != req_prefix:
            errs.append(f"dependabot.yml: `{req_eco}` must set commit-message.prefix={req_prefix}")

    return errs


def _parse_flow_str_list(val: str) -> list[str] | None:
    s = val.strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [unquote_scalar(p.strip()) for p in inner.split(",") if p.strip()]
    return None


def check_workflow_or_action_text(
    root: Path,
    name: str,
    txt: str,
    *,
    is_composite_action: bool = False,
    seen_py_versions: set[str] | None = None,
) -> tuple[list[str], int]:
    scalar_errs, scan_norm = analyze_yaml_scalars(name, txt)
    errs: list[str] = list(scalar_errs)
    uses_n = 0
    saw_top_perm = False
    top_contents_read = False
    has_pull_request_trigger = False
    in_on_section = False
    on_event_indent: int | None = None
    active_on_event: str | None = None
    on_events: dict[str, dict] = {}
    in_jobs_section = False
    jobs_child_indent: int | None = None
    current_job: str | None = None
    jobs_seen: dict[str, dict] = {}
    job_uses_deploy_pages: dict[str, bool] = {}
    job_elevated_perms: list[tuple[int, str, str, str]] = []
    secret_refs: list[tuple[int, str]] = []

    perm_block: tuple[int, bool, str | None] | None = None  # (indent, is_top, job_name)
    container_block: tuple[int, int, list[bool]] | None = None
    services_block: tuple[int, int, list[int]] | None = None
    active_service: tuple[int, int, str, list[bool]] | None = None
    runs_on_block: tuple[int, str] | None = None
    needs_block: tuple[int, str] | None = None
    on_branches_block: tuple[int, str] | None = None
    job_env_block: tuple[int, str] | None = None
    gate_job_name_for_wf = None if is_composite_action else GATE_JOB_BY_WORKFLOW.get(name)
    steps_block_indent: int | None = None
    current_step: dict | None = None
    steps_collected: list[dict] = []
    pending_uses: tuple[int, int, dict | None] | None = None
    block_scalar: tuple[int, bool, dict | None] | None = None  # (indent, is_run_script, step_obj)

    def finalize_step() -> None:
        nonlocal current_step
        if current_step is not None:
            steps_collected.append(current_step)
            jname = current_step.get("job")
            if jname and jname in jobs_seen:
                jobs_seen[jname]["steps"].append(current_step)
            current_step = None

    def scan_secret_refs(lineno: int, text_line: str) -> None:
        if SECRET_BRACKET_RE.search(text_line):
            secret_refs.append((lineno, "<bracket>"))
        for m in SECRET_DOT_RE.finditer(text_line):
            secret_refs.append((lineno, m.group(1)))

    def check_runner_label(lineno: int, job_name: str, raw_runner: str) -> None:
        if "self-hosted" in raw_runner.lower():
            errs.append(f"{name}:{lineno}: job `{job_name}` uses forbidden `self-hosted` runner (`{raw_runner}`)")
            return
        flow_items = _parse_flow_str_list(raw_runner)
        labels = flow_items if flow_items is not None else [unquote_scalar(raw_runner)]
        if not labels:
            errs.append(f"{name}:{lineno}: job `{job_name}` declares empty `runs-on`")
            return
        for lbl in labels:
            if "self-hosted" in lbl.lower() or lbl not in ALLOWED_GITHUB_RUNNERS:
                errs.append(
                    f"{name}:{lineno}: job `{job_name}` runner `{lbl}` is not in allowed GitHub-hosted set "
                    f"{sorted(ALLOWED_GITHUB_RUNNERS)}"
                )

    def check_image_digest(lineno: int, raw_img: str, ctx: str) -> None:
        img = unquote_scalar(raw_img)
        if not img or img[0] in ("|", ">", "&", "*", "!") or not IMAGE_DIGEST_RE.match(img):
            errs.append(
                f"{name}:{lineno}: unpinned {ctx} image `{raw_img}` "
                "(must pin `@sha256:<64-lowercase-hex>`; INV-08)"
            )

    def check_uses_target(lineno: int, raw_target: str, step_obj: dict | None) -> None:
        nonlocal uses_n
        uses_n += 1
        target = unquote_scalar(raw_target)
        if not target or target[0] in ("|", ">", "&", "*", "!"):
            errs.append(f"{name}:{lineno}: invalid or block-scalar uses target `{raw_target}`")
            return
        if step_obj is not None:
            step_obj["uses"] = target
            step_obj["uses_line"] = lineno
        if target.startswith("docker://"):
            check_image_digest(lineno, target[len("docker://") :], "docker:// action")
            return
        if target.startswith("./") or target.startswith("../"):
            if "\\" in target or not target.startswith("./.github/actions/"):
                errs.append(f"{name}:{lineno}: local action `{target}` must reside under `./.github/actions/`")
                return
            rel_sub = target[len("./.github/actions/") :]
            sub_parts = [p for p in rel_sub.split("/") if p != ""]
            raw_rel_parts = Path(target[2:]).parts
            if (
                not sub_parts
                or "//" in target
                or any(seg in (".", "..") for seg in sub_parts)
                or any(seg in (".", "..") for seg in raw_rel_parts)
            ):
                errs.append(
                    f"{name}:{lineno}: local action `{target}` contains forbidden path traversal segment"
                )
                return
            actions_root = (root / ".github" / "actions").resolve()
            probe = root / ".github" / "actions"
            if probe.is_symlink():
                errs.append(f"{name}:{lineno}: symlinked `.github/actions` directory is forbidden")
                return
            for seg in sub_parts:
                probe = probe / seg
                if probe.is_symlink():
                    errs.append(f"{name}:{lineno}: symlinked local action `{target}` is forbidden")
                    return
            act_dir = probe.resolve()
            if act_dir == actions_root or not act_dir.is_relative_to(actions_root):
                errs.append(f"{name}:{lineno}: local action `{target}` escapes `.github/actions/`")
                return
            act_yml = act_dir / "action.yml"
            act_yaml = act_dir / "action.yaml"
            if act_yml.is_symlink() or act_yaml.is_symlink() or not (act_yml.is_file() or act_yaml.is_file()):
                errs.append(f"{name}:{lineno}: local composite action `{target}` missing action.yml")
            return
        if "@" not in target:
            errs.append(f"{name}:{lineno}: uses without @ref: `{target}`")
            return
        act, ref = target.rsplit("@", 1)
        if "/" not in act or not HEX40_RE.match(ref) or ref == "0" * 40:
            errs.append(f"{name}:{lineno}: unpinned action ref `{ref}` in `{target}`")
            return
        act_repo = "/".join(act.split("/")[:2]).lower()
        if act_repo == "actions/deploy-pages" and current_job is not None:
            job_uses_deploy_pages[current_job] = True

    def record_perm_kv(lineno: int, is_top: bool, job_name: str | None, pk: str, pv: str) -> None:
        nonlocal top_contents_read
        if is_top:
            if pk == "contents" and pv == "read":
                top_contents_read = True
            elif not (pk == "contents" and pv == "none"):
                errs.append(f"{name}:{lineno}: top-level permission `{pk}: {pv}` exceeds `contents: read`")
        else:
            if pk == "contents" and pv in ("read", "none"):
                return
            job_elevated_perms.append((lineno, job_name or "<unknown>", pk, pv))

    for lineno, raw in enumerate(txt.splitlines(), 1):
        leading = len(raw) - len(raw.lstrip(" \t"))
        if "\t" in raw[:leading]:
            errs.append(f"{name}:{lineno}: tab indentation forbidden")
            continue

        if block_scalar is not None:
            bs_indent, bs_is_run, bs_step = block_scalar
            if not raw.strip() or leading > bs_indent:
                if raw.strip():
                    clean_bs = strip_yaml_comment(raw).strip()
                    if clean_bs:
                        scan_secret_refs(lineno, clean_bs)
                        if bs_is_run:
                            if AUTOMERGE_WF_RE.search(clean_bs):
                                errs.append(f"{name}:{lineno}: automatic merge command/mutation is forbidden")
                            saw_pip = check_pip_run_line(name, lineno, clean_bs, errs)
                            if bs_step is not None:
                                bs_step["run_lines"].append(clean_bs)
                                if saw_pip:
                                    bs_step["saw_pip"] = True
                                if PYTHON_WORD_RE.search(clean_bs):
                                    bs_step["saw_python"] = True
                continue
            block_scalar = None

        clean = strip_yaml_comment(raw).rstrip()
        trimmed = clean.strip()
        if not trimmed:
            continue

        scan_line = scan_norm.get(lineno, trimmed)
        scan_secret_refs(lineno, scan_line)

        if AUTOMERGE_WF_RE.search(scan_line):
            errs.append(f"{name}:{lineno}: automatic merge setting/command is forbidden")

        if pending_uses is not None:
            u_indent, u_line, u_step = pending_uses
            pending_uses = None
            if (
                leading > u_indent
                and not trimmed.startswith("-")
                and split_yaml_kv(trimmed) is None
                and not has_unquoted_yaml_node_indicator(trimmed)
                and not has_unquoted_chars(trimmed, "{}")
            ):
                check_uses_target(lineno, trimmed, u_step)
                continue
            errs.append(f"{name}:{u_line}: dangling `uses:` without pinned target")

        if perm_block is not None and leading <= perm_block[0]:
            perm_block = None
        if runs_on_block is not None and leading <= runs_on_block[0]:
            runs_on_block = None
        if needs_block is not None and leading <= needs_block[0]:
            needs_block = None
        if on_branches_block is not None and leading <= on_branches_block[0]:
            on_branches_block = None
        if job_env_block is not None and leading <= job_env_block[0]:
            job_env_block = None
        if container_block is not None and leading <= container_block[0]:
            if not container_block[2][0]:
                errs.append(f"{name}:{container_block[1]}: `container:` block missing pinned `image:`")
            container_block = None
        if active_service is not None and leading <= active_service[0]:
            if not active_service[3][0]:
                errs.append(
                    f"{name}:{active_service[1]}: service `{active_service[2]}` missing pinned `image:`"
                )
            active_service = None
        if services_block is not None and leading <= services_block[0]:
            if services_block[2][0] == 0:
                errs.append(f"{name}:{services_block[1]}: empty `services:` block is forbidden")
            services_block = None
        if steps_block_indent is not None and leading <= steps_block_indent:
            finalize_step()
            steps_block_indent = None

        if leading == 0 and not is_composite_action:
            in_on_section = False
            on_event_indent = None
            active_on_event = None
            in_jobs_section = False
            current_job = None

        if has_unquoted_yaml_node_indicator(trimmed):
            errs.append(f"{name}:{lineno}: YAML anchor/alias/tag forbidden: `{trimmed}`")
            continue

        if perm_block is not None:
            pkv = split_yaml_kv(trimmed)
            if pkv is None or has_unquoted_chars(trimmed, "{}"):
                errs.append(f"{name}:{lineno}: malformed permissions entry `{trimmed}`")
                continue
            record_perm_kv(lineno, perm_block[1], perm_block[2], pkv[0], unquote_scalar(pkv[1]))
            continue

        if runs_on_block is not None:
            r_job = runs_on_block[1]
            item = trimmed[1:].strip() if trimmed.startswith("-") else trimmed
            check_runner_label(lineno, r_job, item)
            jobs_seen[r_job]["runs_on"].append(unquote_scalar(item))
            continue

        if needs_block is not None:
            n_job = needs_block[1]
            if trimmed.startswith("-"):
                item = unquote_scalar(trimmed[1:].strip())
                if item:
                    jobs_seen[n_job]["needs"].add(item)
            continue

        if on_branches_block is not None:
            ev_name = on_branches_block[1]
            if trimmed.startswith("-"):
                bname = unquote_scalar(trimmed[1:].strip())
                if bname:
                    on_events[ev_name]["branches"].append(bname)
            continue

        is_dash = False
        key_indent = leading
        cand = trimmed
        if trimmed.startswith("-"):
            after = trimmed[1:]
            if after == "" or after[0].isspace():
                is_dash = True
                ws = len(after) - len(after.lstrip(" "))
                key_indent = leading + 1 + ws
                cand = after.lstrip(" ")

        if steps_block_indent is not None and leading >= steps_block_indent:
            if is_dash and (current_step is None or leading == current_step["dash_indent"]):
                finalize_step()
                current_step = {
                    "job": current_job,
                    "dash_indent": leading,
                    "lineno": lineno,
                    "uses": None,
                    "uses_line": lineno,
                    "with_indent": None,
                    "env_indent": None,
                    "with": {},
                    "env": [],
                    "if": None,
                    "continue_on_error": None,
                    "working_directory": None,
                    "shell": None,
                    "run_lines": [],
                    "saw_pip": False,
                    "saw_python": False,
                }
            elif current_step is not None:
                if current_step["with_indent"] is not None and leading <= current_step["with_indent"]:
                    current_step["with_indent"] = None
                if current_step["env_indent"] is not None and leading <= current_step["env_indent"]:
                    current_step["env_indent"] = None

        if not cand:
            continue

        kv = split_yaml_kv(cand)
        is_perm_flow = kv is not None and kv[0] == "permissions" and kv[1].startswith("{")
        if has_unquoted_chars(cand, "{}") and not is_perm_flow:
            errs.append(f"{name}:{lineno}: YAML flow mapping forbidden: `{cand}`")
            continue

        if in_on_section and leading > 0:
            on_key = kv[0] if kv is not None else unquote_scalar(cand)
            if on_key == "pull_request_target" or "pull_request_target" in scan_line:
                errs.append(f"{name}:{lineno}: `pull_request_target` trigger is forbidden")
            if on_event_indent is None and not is_dash:
                on_event_indent = leading
            if not is_dash and on_event_indent is not None and leading == on_event_indent and kv is not None:
                active_on_event = on_key
                on_events.setdefault(
                    on_key,
                    {"lineno": lineno, "branches": [], "filters": set(), "branches_present": False},
                )
                if on_key == "pull_request":
                    has_pull_request_trigger = True
            elif active_on_event is not None and kv is not None and leading > (on_event_indent or 0):
                ev_info = on_events[active_on_event]
                ev_info["filters"].add(kv[0])
                if kv[0] == "branches":
                    ev_info["branches_present"] = True
                    if kv[1]:
                        fl = _parse_flow_str_list(kv[1])
                        ev_info["branches"].extend(fl if fl is not None else [unquote_scalar(kv[1])])
                    else:
                        on_branches_block = (key_indent, active_on_event)
            continue

        if (
            in_jobs_section
            and not is_composite_action
            and leading > 0
            and kv is not None
            and kv[1] == ""
            and (jobs_child_indent is None or leading == jobs_child_indent)
            and container_block is None
            and services_block is None
            and steps_block_indent is None
        ):
            finalize_step()
            jobs_child_indent = leading
            current_job = kv[0]
            jobs_seen[current_job] = {
                "lineno": lineno,
                "runs_on": [],
                "is_reusable": False,
                "if": None,
                "continue_on_error": None,
                "needs": set(),
                "steps": [],
            }
            continue

        if container_block is not None and leading > container_block[0]:
            if kv is not None and kv[0] == "image":
                if is_block_scalar_header(kv[1]):
                    errs.append(f"{name}:{lineno}: block-scalar container `image:` is forbidden")
                    block_scalar = (key_indent, False, None)
                else:
                    container_block[2][0] = True
                    check_image_digest(lineno, kv[1], "container")
            continue

        if services_block is not None and leading > services_block[0]:
            if active_service is None or leading <= active_service[0]:
                if active_service is not None and not active_service[3][0]:
                    errs.append(
                        f"{name}:{active_service[1]}: service `{active_service[2]}` missing pinned `image:`"
                    )
                active_service = None
                if kv is None or not kv[0]:
                    errs.append(f"{name}:{lineno}: malformed services entry `{trimmed}`")
                else:
                    services_block[2][0] += 1
                    if kv[1]:
                        if is_block_scalar_header(kv[1]):
                            errs.append(f"{name}:{lineno}: block-scalar service image is forbidden")
                            block_scalar = (key_indent, False, None)
                        else:
                            check_image_digest(lineno, kv[1], f"service `{kv[0]}`")
                    else:
                        active_service = (leading, lineno, kv[0], [False])
                continue
            if leading > active_service[0] and kv is not None and kv[0] == "image":
                if is_block_scalar_header(kv[1]):
                    errs.append(f"{name}:{lineno}: block-scalar service `image:` is forbidden")
                    block_scalar = (key_indent, False, None)
                else:
                    active_service[3][0] = True
                    check_image_digest(lineno, kv[1], f"service `{active_service[2]}`")
            continue

        if job_env_block is not None and leading > job_env_block[0]:
            if kv is not None:
                env_key = kv[0].upper()
                if env_key in DENIED_ENV_KEYS or env_key.startswith("BASH_FUNC"):
                    errs.append(
                        f"{name}:{lineno}: job `{job_env_block[1]}` env key `{kv[0]}` is forbidden "
                        "(can neuter or hijack gate execution)"
                    )
            continue

        if kv is None:
            continue

        key, val = kv
        if key == "<<":
            errs.append(f"{name}:{lineno}: YAML merge key `<<` forbidden")
            continue

        if not is_composite_action and leading == 0:
            if key in ("on", "true"):
                in_on_section = True
                if "pull_request_target" in val or "pull_request_target" in scan_line:
                    errs.append(f"{name}:{lineno}: `pull_request_target` trigger is forbidden")
                if val:
                    fl = _parse_flow_str_list(val)
                    ev_list = fl if fl is not None else [unquote_scalar(val)]
                    for ev in ev_list:
                        if ev:
                            on_events.setdefault(
                                ev,
                                {
                                    "lineno": lineno,
                                    "branches": [],
                                    "filters": set(),
                                    "branches_present": False,
                                },
                            )
                            if ev == "pull_request":
                                has_pull_request_trigger = True
                continue
            if key == "jobs" and val == "":
                in_jobs_section = True
                continue

        if (
            current_step is not None
            and current_step["with_indent"] is not None
            and key_indent > current_step["with_indent"]
        ):
            if is_block_scalar_header(val):
                # Record a sentinel so allowlist checks never see a missing key.
                current_step["with"][key.lower()] = "<block-scalar>"
                block_scalar = (key_indent, False, None)
            else:
                # Action input names are matched case-insensitively; store normalized keys.
                current_step["with"][key.lower()] = unquote_scalar(val)
            continue

        if (
            current_step is not None
            and current_step["env_indent"] is not None
            and key_indent > current_step["env_indent"]
        ):
            current_step["env"].append(
                (
                    lineno,
                    key,
                    "<block-scalar>" if is_block_scalar_header(val) else unquote_scalar(val),
                )
            )
            if is_block_scalar_header(val):
                block_scalar = (key_indent, False, None)
            continue

        if key == "secrets":
            errs.append(
                f"{name}:{lineno}: job/workflow `secrets:` passthrough (`{val or 'mapping'}`) is forbidden"
            )
            continue

        if key == "continue-on-error":
            u_coe = unquote_scalar(val)
            if current_step is not None:
                current_step["continue_on_error"] = (lineno, u_coe)
            elif current_job is not None and current_job in jobs_seen:
                jobs_seen[current_job]["continue_on_error"] = (lineno, u_coe)
            if u_coe != "false":
                errs.append(f"{name}:{lineno}: `continue-on-error: {val}` is forbidden (INV-03)")
            continue

        if key == "if":
            if current_step is not None:
                current_step["if"] = (lineno, val)
            elif current_job is not None and current_job in jobs_seen:
                jobs_seen[current_job]["if"] = (lineno, val)
            continue

        if key == "runs-on" and current_job is not None and current_job in jobs_seen and current_step is None:
            if val:
                check_runner_label(lineno, current_job, val)
                fl = _parse_flow_str_list(val)
                jobs_seen[current_job]["runs_on"].extend(fl if fl is not None else [unquote_scalar(val)])
            else:
                runs_on_block = (key_indent, current_job)
            continue

        if key == "needs" and current_job is not None and current_job in jobs_seen and current_step is None:
            if val:
                fl = _parse_flow_str_list(val)
                for n_item in fl if fl is not None else [unquote_scalar(val)]:
                    if n_item:
                        jobs_seen[current_job]["needs"].add(n_item)
            else:
                needs_block = (key_indent, current_job)
            continue

        if key == "permissions":
            if is_composite_action:
                errs.append(f"{name}:{lineno}: composite action must not declare `permissions:`")
                continue
            is_top = leading == 0
            if is_top:
                saw_top_perm = True
            if not val:
                perm_block = (key_indent, is_top, current_job)
            elif val.startswith("{") and val.endswith("}"):
                inner = val[1:-1].strip()
                if not inner:
                    errs.append(f"{name}:{lineno}: empty permissions flow map")
                for part in inner.split(","):
                    pkv = split_yaml_kv(part.strip())
                    if pkv is None:
                        errs.append(f"{name}:{lineno}: invalid permissions flow item `{part}`")
                        continue
                    record_perm_kv(lineno, is_top, current_job, pkv[0], unquote_scalar(pkv[1]))
            else:
                errs.append(f"{name}:{lineno}: scalar permissions `{val}` forbidden")
            continue

        if key == "container":
            if val:
                if is_block_scalar_header(val):
                    errs.append(f"{name}:{lineno}: block-scalar `container:` is forbidden")
                    block_scalar = (key_indent, False, None)
                else:
                    check_image_digest(lineno, val, "container")
            else:
                container_block = (key_indent, lineno, [False])
            continue

        if key == "services":
            if val:
                errs.append(
                    f"{name}:{lineno}: scalar `services: {val}` forbidden "
                    "(use block mapping with digest-pinned `image:`)"
                )
            else:
                services_block = (key_indent, lineno, [0])
            continue

        if key == "steps" and val == "":
            steps_block_indent = key_indent
            continue

        if key == "with" and current_step is not None:
            if val:
                errs.append(f"{name}:{lineno}: scalar/flow `with:` is forbidden")
            else:
                current_step["with_indent"] = key_indent
            continue

        if key == "env":
            if current_step is not None:
                if val:
                    errs.append(f"{name}:{lineno}: scalar/flow step `env:` is forbidden")
                else:
                    current_step["env_indent"] = key_indent
                continue
            if leading == 0:
                errs.append(
                    f"{name}:{lineno}: workflow/top-level `env:` is forbidden "
                    "(can neuter or hijack gate execution; set env on non-gate steps only)"
                )
                continue
            if current_job is not None and current_job in jobs_seen:
                if current_job == gate_job_name_for_wf:
                    errs.append(
                        f"{name}:{lineno}: gate job `{current_job}` must not set job-level `env:` "
                        "(BASH_ENV/PYTHONPATH/etc. can neuter the gate)"
                    )
                elif val:
                    errs.append(f"{name}:{lineno}: scalar/flow job `env:` is forbidden")
                else:
                    job_env_block = (key_indent, current_job)
                continue
            continue

        if key == "working-directory" and current_step is not None:
            current_step["working_directory"] = (lineno, unquote_scalar(val))
            continue

        if key == "shell" and current_step is not None:
            current_step["shell"] = (lineno, unquote_scalar(val))
            continue

        if is_block_scalar_header(val):
            if key == "uses":
                errs.append(f"{name}:{lineno}: block-scalar `uses:` is forbidden")
            if key == "run" and val.startswith(">"):
                errs.append(f"{name}:{lineno}: folded block-scalar `run: {val}` is forbidden (use `|` or inline)")
            block_scalar = (key_indent, key == "run", current_step if key == "run" else None)
            continue

        if key == "run":
            if not val:
                errs.append(f"{name}:{lineno}: empty `run:` command is forbidden")
                continue
            uval = unquote_scalar(val)
            saw_pip = check_pip_run_line(name, lineno, uval, errs)
            if current_step is not None:
                current_step["run_lines"].append(uval)
                if saw_pip:
                    current_step["saw_pip"] = True
                if PYTHON_WORD_RE.search(uval):
                    current_step["saw_python"] = True
            continue

        if key == "uses":
            if current_step is None and current_job is not None and current_job in jobs_seen:
                jobs_seen[current_job]["is_reusable"] = True
            if not val:
                pending_uses = (key_indent, lineno, current_step)
            else:
                check_uses_target(lineno, val, current_step)

    finalize_step()
    if container_block is not None and not container_block[2][0]:
        errs.append(f"{name}:{container_block[1]}: `container:` block missing pinned `image:`")
    if active_service is not None and not active_service[3][0]:
        errs.append(
            f"{name}:{active_service[1]}: service `{active_service[2]}` missing pinned `image:`"
        )
    if services_block is not None and services_block[2][0] == 0:
        errs.append(f"{name}:{services_block[1]}: empty `services:` block is forbidden")
    if pending_uses is not None:
        errs.append(f"{name}:{pending_uses[1]}: trailing `uses:` without value")

    if not is_composite_action:
        if not saw_top_perm or not top_contents_read:
            errs.append(f"{name}: missing top-level `permissions: contents: read`")
        if uses_n == 0:
            errs.append(f"{name}: zero `uses:` steps")

    # Secret exposure checks (validNB-1)
    for s_line, s_name in secret_refs:
        if is_composite_action:
            errs.append(f"{name}:{s_line}: composite action must not reference `secrets.{s_name}`")
        elif has_pull_request_trigger or name == "ci.yml":
            errs.append(
                f"{name}:{s_line}: PR-triggered workflow must not reference `secrets.{s_name}`"
            )
        elif s_name != "GITHUB_TOKEN":
            errs.append(
                f"{name}:{s_line}: workflow secret `secrets.{s_name}` is not allowlisted (only `GITHUB_TOKEN`)"
            )

    for p_line, job_name, pk, pv in job_elevated_perms:
        allowed_pages_deploy = (
            not is_composite_action
            and name == "pages.yml"
            and not has_pull_request_trigger
            and job_name == "deploy"
            and job_uses_deploy_pages.get("deploy", False)
            and (pk, pv) in (("pages", "write"), ("id-token", "write"))
        )
        if not allowed_pages_deploy:
            errs.append(
                f"{name}:{p_line}: job `{job_name}` permission `{pk}: {pv}` exceeds least-privilege policy"
            )

    for st in steps_collected:
        for e_line, e_key, _e_val in st["env"]:
            up_key = e_key.upper()
            if up_key in DENIED_ENV_KEYS or up_key.startswith("BASH_FUNC"):
                errs.append(
                    f"{name}:{e_line}: step env key `{e_key}` is forbidden "
                    "(can neuter or hijack gate execution)"
                )
        u = st["uses"]
        if not u or u.startswith(("./", "docker://")) or "@" not in u:
            continue
        act_repo = "/".join(u.rsplit("@", 1)[0].split("/")[:2]).lower()
        w = st["with"]
        sline = st["uses_line"]
        if act_repo == "actions/checkout":
            bad_with = sorted(k for k in w if k not in ALLOWED_CHECKOUT_WITH_KEYS)
            if bad_with:
                errs.append(
                    f"{name}:{sline}: `actions/checkout` `with:` key(s) {bad_with} are forbidden "
                    "(only `persist-credentials: false` is allowed; ref/repository/path can checkout "
                    "a different tree than the PR)"
                )
            if w.get("persist-credentials") != "false":
                errs.append(
                    f"{name}:{sline}: `actions/checkout` step must set `with.persist-credentials: false`"
                )
        elif act_repo == "actions/setup-python":
            if "python-version-file" in w:
                errs.append(
                    f"{name}:{sline}: `actions/setup-python` must pin `with.python-version`, not `python-version-file`"
                )
            py_ver = w.get("python-version", "")
            if not PY_VER_RE.match(py_ver):
                errs.append(
                    f"{name}:{sline}: `actions/setup-python` must pin explicit numeric `with.python-version` (got `{py_ver}`)"
                )
            elif seen_py_versions is not None:
                seen_py_versions.add(py_ver)

    # Runner & non-vacuous setup-python ordering per job (validNB-1, validNB-3)
    if not is_composite_action:
        for jname, jinfo in jobs_seen.items():
            if not jinfo["is_reusable"] and not jinfo["runs_on"]:
                errs.append(f"{name}:{jinfo['lineno']}: job `{jname}` missing explicit `runs-on`")
            py_ready = False
            for st in jinfo["steps"]:
                u = st["uses"]
                if u and not u.startswith(("./", "docker://")) and "@" in u:
                    act_repo = "/".join(u.rsplit("@", 1)[0].split("/")[:2]).lower()
                    if (
                        act_repo == "actions/setup-python"
                        and PY_VER_RE.match(st["with"].get("python-version", ""))
                        and st["if"] is None
                        and st["continue_on_error"] is None
                    ):
                        py_ready = True
                if (st["saw_pip"] or st["saw_python"]) and not py_ready:
                    errs.append(
                        f"{name}:{st['lineno']}: job `{jname}` runs Python/pip without a preceding "
                        "unconditional pinned `actions/setup-python` step"
                    )

    # Non-vacuous self-wiring checks for ci.yml and pages.yml (BLK-3, INV-03)
    if not is_composite_action and name in ("ci.yml", "pages.yml"):
        if name == "ci.yml":
            for req_ev in ("push", "pull_request"):
                if req_ev not in on_events:
                    errs.append(f"{name}: missing required `{req_ev}:` trigger (INV-03)")
                else:
                    ev_info = on_events[req_ev]
                    bad_filters = ev_info["filters"] - {"branches"}
                    if bad_filters:
                        errs.append(
                            f"{name}:{ev_info['lineno']}: `{req_ev}:` trigger uses restrictive filter(s) "
                            f"{sorted(bad_filters)} that could skip gate execution (INV-03)"
                        )
                    if ev_info["branches_present"] and (
                        not ev_info["branches"] or "main" not in ev_info["branches"]
                    ):
                        errs.append(
                            f"{name}:{ev_info['lineno']}: `{req_ev}:` trigger `branches:` must be a "
                            "non-empty list including `main` (empty/null branches evades the check)"
                        )
            gate_job_name = "check"
        else:
            if "push" not in on_events:
                errs.append(f"{name}: missing required `push:` trigger on `main`")
            elif on_events["push"]["branches_present"] and (
                not on_events["push"]["branches"] or "main" not in on_events["push"]["branches"]
            ):
                errs.append(
                    f"{name}: `push:` trigger `branches:` must be a non-empty list including `main`"
                )
            if "deploy" not in jobs_seen:
                errs.append(f"{name}: missing required `deploy` job")
            elif "build" not in jobs_seen["deploy"]["needs"]:
                errs.append(f"{name}: `deploy` job must declare `needs: build`")
            gate_job_name = "build"

        if gate_job_name not in jobs_seen:
            errs.append(f"{name}: missing required gate job `{gate_job_name}` (INV-03)")
        else:
            gjob = jobs_seen[gate_job_name]
            if gjob["if"] is not None:
                errs.append(
                    f"{name}:{gjob['if'][0]}: gate job `{gate_job_name}` must not set conditional `if:` (INV-03)"
                )
            if gjob["continue_on_error"] is not None:
                errs.append(
                    f"{name}:{gjob['continue_on_error'][0]}: gate job `{gate_job_name}` must not set `continue-on-error` (INV-03)"
                )
            saw_uncond_pip = any(
                st["saw_pip"]
                and st["if"] is None
                and st["continue_on_error"] is None
                and st["working_directory"] is None
                for st in gjob["steps"]
            )
            if not saw_uncond_pip:
                errs.append(
                    f"{name}: gate job `{gate_job_name}` missing unconditional pinned `pip install` step"
                )
            for req_cmd in REQUIRED_GATE_COMMANDS:
                matched_steps = [st for st in gjob["steps"] if st["run_lines"] == [req_cmd]]
                if not matched_steps:
                    errs.append(
                        f"{name}: gate job `{gate_job_name}` missing exact standalone step "
                        f"`run: {req_cmd}` (INV-03)"
                    )
                else:
                    for mst in matched_steps:
                        if mst["if"] is not None:
                            errs.append(
                                f"{name}:{mst['if'][0]}: gate step `{req_cmd}` must not set `if:` (INV-03)"
                            )
                        if mst["continue_on_error"] is not None:
                            errs.append(
                                f"{name}:{mst['continue_on_error'][0]}: gate step `{req_cmd}` must not set `continue-on-error` (INV-03)"
                            )
                        if mst["working_directory"] is not None:
                            errs.append(
                                f"{name}:{mst['working_directory'][0]}: gate step `{req_cmd}` must not override `working-directory`"
                            )
                        if mst["shell"] is not None:
                            errs.append(
                                f"{name}:{mst['shell'][0]}: gate step `{req_cmd}` must not override `shell`"
                            )
                        if mst["env"]:
                            errs.append(
                                f"{name}:{mst['env'][0][0]}: gate step `{req_cmd}` must not set `env:` "
                                f"(keys {[e[1] for e in mst['env']]}; BASH_ENV/PYTHONPATH can neuter the gate)"
                            )
            for m_label, m_lines in REQUIRED_GATE_MARKER_BLOCKS:
                m_steps = [st for st in gjob["steps"] if st["run_lines"] == m_lines]
                if not m_steps:
                    errs.append(
                        f"{name}: gate job `{gate_job_name}` missing exact output-contract marker assertion step "
                        f"(`{m_label}`, INV-03)"
                    )
                else:
                    for mst in m_steps:
                        for attr, msg in (
                            ("if", "must not set `if:` (INV-03)"),
                            ("continue_on_error", "must not set `continue-on-error` (INV-03)"),
                            ("working_directory", "must not override `working-directory`"),
                            ("shell", "must not override `shell`"),
                        ):
                            if mst[attr] is not None:
                                errs.append(f"{name}:{mst[attr][0]}: marker assertion step `{m_label}` {msg}")
                        if mst["env"]:
                            errs.append(f"{name}:{mst['env'][0][0]}: marker assertion step `{m_label}` must not set `env:`")

    return errs, uses_n


def check_repo(base: Path) -> list[str]:
    errs: list[str] = []

    # Fail-closed guard on the pinned site-test baseline (INV-10).
    errs.extend(check_baseline_integrity(base))

    # Fail-closed guard if Rust/Node/pip-config manifests are ever added without gate support.
    for path in sorted(base.rglob("*")):
        rel_parts = path.relative_to(base).parts
        if not rel_parts or rel_parts[0] in (".git", "__pycache__") or rel_parts[0].startswith("_site"):
            continue
        if ".cargo" in rel_parts or ".pip" in rel_parts or path.name in FORBIDDEN_MANIFEST_NAMES:
            errs.append(
                f"unexpected manifest/config `{path.relative_to(base)}` in pure-Python reports repo "
                "(extend check_supply_chain.py before introducing Cargo/Node/pip-config files)"
            )
    _record_evidence("manifest_guard")

    req_path = base / "requirements.txt"
    if not req_path.is_file():
        errs.append("missing root requirements.txt")
    else:
        errs.extend(check_requirements_text(req_path.read_text(encoding="utf-8")))
    _record_evidence("requirements")

    dep_path = base / ".github" / "dependabot.yml"
    if not dep_path.is_file():
        errs.append("missing .github/dependabot.yml")
    else:
        errs.extend(check_dependabot_text(dep_path.read_text(encoding="utf-8")))
    _record_evidence("dependabot")

    wf_dir = base / ".github" / "workflows"
    if not wf_dir.is_dir():
        errs.append("missing .github/workflows directory")
        return errs

    for child in sorted(wf_dir.iterdir()):
        if child.is_symlink():
            errs.append(f"symlinked workflow `{child.name}` in .github/workflows is forbidden")
        elif child.is_file() and child.suffix not in (".yml", ".yaml"):
            errs.append(f"unexpected non-YAML file in .github/workflows: `{child.name}`")

    wfs = sorted(list(wf_dir.glob("*.yml")) + list(wf_dir.glob("*.yaml")))
    wf_names = {w.name for w in wfs}
    for req_wf in ("ci.yml", "pages.yml"):
        if req_wf not in wf_names:
            errs.append(f"missing required workflow `.github/workflows/{req_wf}`")

    py_versions: set[str] = set()
    for wf in wfs:
        w_errs, _ = check_workflow_or_action_text(
            base,
            wf.name,
            wf.read_text(encoding="utf-8"),
            is_composite_action=False,
            seen_py_versions=py_versions,
        )
        errs.extend(w_errs)
        _record_evidence(f"workflow:{wf.name}")

    actions_dir = base / ".github" / "actions"
    if actions_dir.is_symlink():
        errs.append("symlinked `.github/actions` directory is forbidden")
    elif actions_dir.is_dir():
        actions_root = actions_dir.resolve()
        for child in sorted(actions_dir.rglob("*")):
            if child.is_symlink() or not child.resolve().is_relative_to(actions_root):
                errs.append(f"symlink or escaping path `{child.relative_to(base)}` under `.github/actions` is forbidden")
        for act_file in sorted(list(actions_dir.rglob("action.yml")) + list(actions_dir.rglob("action.yaml"))):
            if act_file.is_symlink():
                continue
            rel_name = str(act_file.relative_to(base))
            a_errs, _ = check_workflow_or_action_text(
                base,
                rel_name,
                act_file.read_text(encoding="utf-8"),
                is_composite_action=True,
                seen_py_versions=py_versions,
            )
            errs.extend(a_errs)

    _record_evidence("actions")

    if not py_versions:
        errs.append("no pinned `actions/setup-python` `python-version` found across workflows (INV-03)")
    elif len(py_versions) > 1:
        errs.append(f"divergent `actions/setup-python` versions across workflows: {sorted(py_versions)}")
    _record_evidence("python_versions")

    return errs


def run_self_tests(root: Path) -> tuple[int, int]:
    """Run INV-10 positive and negative mutation controls on an isolated copy of `root`."""
    pos_count = 0
    neg_count = 0

    with tempfile.TemporaryDirectory(prefix="klaw-reports-sc-") as td:
        base = Path(td) / "repo"
        shutil.copytree(
            root,
            base,
            ignore=shutil.ignore_patterns(".git", "__pycache__", "_site*", "*.pyc"),
        )

        # POS 1: Clean live fixture copy passes
        assert check_repo(base) == [], f"clean copy must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)

        ci_path = base / ".github" / "workflows" / "ci.yml"
        pages_path = base / ".github" / "workflows" / "pages.yml"
        dep_path = base / ".github" / "dependabot.yml"
        req_path = base / "requirements.txt"

        orig_ci = ci_path.read_text(encoding="utf-8")
        orig_pages = pages_path.read_text(encoding="utf-8")
        orig_dep = dep_path.read_text(encoding="utf-8")
        orig_req = req_path.read_text(encoding="utf-8")
        checker_path = base / "scripts" / "check_supply_chain.py"
        site_test_path = base / "scripts" / "test_build_site.py"
        build_site_path = base / "scripts" / "build_site.py"
        orig_checker = checker_path.read_text(encoding="utf-8")
        orig_site_test = site_test_path.read_text(encoding="utf-8")
        orig_build_site = build_site_path.read_text(encoding="utf-8")

        def reset_all() -> None:
            ci_path.write_text(orig_ci, encoding="utf-8")
            pages_path.write_text(orig_pages, encoding="utf-8")
            dep_path.write_text(orig_dep, encoding="utf-8")
            req_path.write_text(orig_req, encoding="utf-8")
            checker_path.write_text(orig_checker, encoding="utf-8")
            site_test_path.write_text(orig_site_test, encoding="utf-8")
            build_site_path.write_text(orig_build_site, encoding="utf-8")

        # POS 2: Dependabot bumping an action SHA to another valid 40-char lowercase SHA passes
        alt_sha = "a1b2c3d4" * 5
        m_sha = re.search(r"@([0-9a-f]{40})\b", orig_ci)
        assert m_sha, "expected 40-char SHA in ci.yml"
        if m_sha.group(1) == alt_sha:
            alt_sha = "b2c3d4e5" * 5
        ci_path.write_text(orig_ci.replace(m_sha.group(1), alt_sha, 1), encoding="utf-8")
        pages_path.write_text(orig_pages.replace(m_sha.group(1), alt_sha, 1), encoding="utf-8")
        assert check_repo(base) == [], f"Dependabot action SHA bump must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 3: Dependabot bumping a pinned pip version & hash in requirements.txt passes
        bumped_req, n_req = re.subn(
            r"^(pillow==\d+\.\d+\.)(\d+)(.*)$",
            lambda m: f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}",
            orig_req,
            count=1,
            flags=re.M,
        )
        assert n_req == 1
        req_path.write_text(bumped_req, encoding="utf-8")
        assert check_repo(base) == [], f"Dependabot pip version bump must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 4: Single-line `name==X.Y.Z --hash=sha256:<64hex>` requirements syntax passes
        h_single = "a" * 64
        req_path.write_text(
            f"pillow==13.0.0 --hash=sha256:{h_single}\n"
            f"fonttools==4.69.1 --hash=sha256:{h_single}\n"
            f"brotli==1.2.1 --hash=sha256:{h_single}\n",
            encoding="utf-8",
        )
        assert check_repo(base) == [], f"single-line hash-pinned requirements must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 5: Valid open-pull-requests-limit rotation within 1..5 passes
        lim_m = re.search(r"open-pull-requests-limit:\s*([1-5])", orig_dep)
        assert lim_m
        cur_lim = int(lim_m.group(1))
        new_lim = 3 if cur_lim != 3 else 4
        dep_path.write_text(
            re.sub(r"open-pull-requests-limit:\s*[1-5]", f"open-pull-requests-limit: {new_lim}", orig_dep),
            encoding="utf-8",
        )
        assert check_repo(base) == [], f"Dependabot limit in 1..5 must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 6: Digest-pinned job `container:` and `services.<id>.image` pass
        d1 = "1" * 64
        d2 = "2" * 64
        pinned_ci = orig_ci.replace(
            "    runs-on: ubuntu-latest\n",
            f"    runs-on: ubuntu-latest\n"
            f"    container: ghcr.io/example/runner@sha256:{d1}\n"
            f"    services:\n"
            f"      db:\n"
            f"        image: ghcr.io/example/postgres@sha256:{d2}\n",
            1,
        )
        assert pinned_ci != orig_ci
        ci_path.write_text(pinned_ci, encoding="utf-8")
        assert check_repo(base) == [], f"digest-pinned container/services must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 7: Non-dash named checkout step with persist-credentials: false passes
        named_checkout_ci = re.sub(
            r"      - uses: (actions/checkout@[0-9a-f]{40}[^\n]*)\n        with:\n          persist-credentials: false",
            r"      - name: Checkout repository\n        uses: \1\n        with:\n          persist-credentials: false",
            orig_ci,
            count=1,
        )
        assert named_checkout_ci != orig_ci
        ci_path.write_text(named_checkout_ci, encoding="utf-8")
        assert check_repo(base) == [], f"named checkout step must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 8: Valid YAML double-quoted escape decodes to an innocuous value and passes (BLK-3)
        esc_name_ci = orig_ci.replace(
            "      - name: Build static report site\n",
            '      - name: "Build static report \\x73ite"\n',
            1,
        )
        assert esc_name_ci != orig_ci
        ci_path.write_text(esc_name_ci, encoding="utf-8")
        assert check_repo(base) == [], f"quoted escape decoding to safe value must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 9: Single-line single-quoted pinned pip `run:` passes (BLK-2)
        sq_pip_ci = orig_ci.replace(
            "        run: pip install --quiet --require-hashes --no-deps -r requirements.txt\n",
            "        run: 'pip install --quiet --require-hashes --no-deps -r requirements.txt'\n",
            1,
        )
        assert sq_pip_ci != orig_ci
        ci_path.write_text(sq_pip_ci, encoding="utf-8")
        assert check_repo(base) == [], f"single-line quoted pip run must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 10: Block-scalar `run: |` with a pinned single-line pip command passes (BLK-2)
        bs_pip_ci = orig_ci.replace(
            "        run: pip install --quiet --require-hashes --no-deps -r requirements.txt\n",
            "        run: |\n          pip install --quiet --require-hashes --no-deps -r requirements.txt\n",
            1,
        )
        assert bs_pip_ci != orig_ci
        ci_path.write_text(bs_pip_ci, encoding="utf-8")
        assert check_repo(base) == [], f"block-scalar pinned pip run must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 11: Harmless (non-denylisted) step env on a non-gate build step passes (validNB-1)
        env_build_ci = orig_ci.replace(
            "      - name: Build static report site\n        run: python3 scripts/build_site.py --out _site\n",
            "      - name: Build static report site\n        env:\n          SITE_MODE: strict\n"
            "        run: python3 scripts/build_site.py --out _site\n",
            1,
        )
        assert env_build_ci != orig_ci
        ci_path.write_text(env_build_ci, encoding="utf-8")
        assert check_repo(base) == [], f"harmless non-gate step env must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 12: Valid `\x` escapes that decode to the same pinned python-version pass (BLK-3)
        esc_ver_ci = orig_ci.replace('python-version: "3.12"', 'python-version: "3.\\x31\\x32"', 1)
        esc_ver_pages = orig_pages.replace('python-version: "3.12"', 'python-version: "3.\\x31\\x32"', 1)
        assert esc_ver_ci != orig_ci and esc_ver_pages != orig_pages
        ci_path.write_text(esc_ver_ci, encoding="utf-8")
        pages_path.write_text(esc_ver_pages, encoding="utf-8")
        assert check_repo(base) == [], f"escaped python-version decoding to 3.12 must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 13: Exact requirements allowlist is order-insensitive (validNB-2)
        pos_txt = orig_req
        vers = {}
        for pkg in ("pillow", "fonttools", "brotli"):
            m_v = re.search(rf"^{pkg}==([0-9]+\.[0-9]+(?:\.[0-9]+)?)", pos_txt, re.M)
            assert m_v, f"expected pinned {pkg} in requirements.txt"
            vers[pkg] = m_v.group(1)
        req_path.write_text(
            "".join(
                f"{pkg}=={vers[pkg]} --hash=sha256:{c * 64}\n"
                for pkg, c in (("brotli", "a"), ("pillow", "b"), ("fonttools", "c"))
            ),
            encoding="utf-8",
        )
        assert check_repo(base) == [], f"reordered exact requirements must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 14: Block-sequence `branches:` list containing main passes (validNB-3)
        block_branches_ci = orig_ci.replace(
            "  pull_request:\n    branches: [main]\n",
            "  pull_request:\n    branches:\n      - main\n",
            1,
        )
        assert block_branches_ci != orig_ci
        ci_path.write_text(block_branches_ci, encoding="utf-8")
        assert check_repo(base) == [], f"branches block list with main must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        # POS 15: Quoted flow `branches: ["main"]` passes (validNB-3)
        quoted_branches_ci = orig_ci.replace(
            "  pull_request:\n    branches: [main]\n",
            '  pull_request:\n    branches: ["main"]\n',
            1,
        )
        assert quoted_branches_ci != orig_ci
        ci_path.write_text(quoted_branches_ci, encoding="utf-8")
        assert check_repo(base) == [], f"quoted flow branches [main] must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        def extended_dep(text: str) -> str:
            ext = text.replace(
                '    schedule:\n      interval: "weekly"\n'
                '    open-pull-requests-limit: 5\n'
                '    commit-message:\n'
                '      prefix: "ci(deps)"\n',
                '    schedule:\n      interval: "weekly"\n      day: "monday"\n'
                '      time: "09:00"\n      timezone: "Asia/Seoul"\n'
                '    groups:\n      bundle:\n        patterns:\n          - "actions/*"\n'
                '        update-types:\n          - "minor"\n          - "patch"\n'
                '    open-pull-requests-limit: 5\n'
                '    commit-message:\n'
                '      prefix: "ci(deps)"\n',
                1,
            )
            ext = ext.replace(
                '    schedule:\n      interval: "weekly"\n'
                '    open-pull-requests-limit: 5\n'
                '    commit-message:\n'
                '      prefix: "chore(deps)"\n',
                '    schedule:\n      interval: "weekly"\n      day: "sunday"\n'
                '      time: "23:59"\n      timezone: "Asia/Seoul"\n'
                '    ignore:\n      - dependency-name: "klaw-*"\n'
                '      - dependency-name: "ksem-*"\n'
                '    open-pull-requests-limit: 5\n'
                '    commit-message:\n'
                '      prefix: "chore(deps)"\n',
                1,
            )
            assert ext.count("Asia/Seoul") == 2, "self-test fixture: extended dependabot.yml build failed"
            return ext

        # POS 16: Extended Dependabot allowlist — schedule day/time/timezone,
        # groups patterns/update-types block lists, ignore dependency-name (klaw-*/ksem-*)
        dep_path.write_text(extended_dep(orig_dep), encoding="utf-8")
        assert check_repo(base) == [], f"extended dependabot allowlist must pass: {check_repo(base)}"
        pos_count += 1
        _record_control("pos", pos_count)
        reset_all()

        def expect_fail(label: str, substr: str) -> None:
            nonlocal neg_count
            res = check_repo(base)
            assert any(substr in e for e in res), f"NEG `{label}` expected `{substr}`, got {res}"
            neg_count += 1
            _record_control("neg", neg_count)
            reset_all()

        # NEG 1: Mutable tag `@v4` on uses
        ci_path.write_text(re.sub(r"@[0-9a-f]{40}\b", "@v4", orig_ci, count=1), encoding="utf-8")
        expect_fail("mutable action tag", "unpinned action ref")

        # NEG 2: Quoted + colon-spaced `"uses" :actions/checkout@v4` bypass
        ci_path.write_text(
            re.sub(r"- uses: [^\n]+", '- "uses" :actions/checkout@v4', orig_ci, count=1),
            encoding="utf-8",
        )
        expect_fail("quoted colon-spaced uses", "unpinned action ref")

        # NEG 3: Multi-line plain scalar `uses:\n  actions/checkout@v4`
        ci_path.write_text(
            re.sub(r"- uses: [^\n]+", "- uses:\n          actions/checkout@v4", orig_ci, count=1),
            encoding="utf-8",
        )
        expect_fail("multiline unpinned uses", "unpinned action ref")

        # NEG 4: Flow-mapping step `- { uses: ... }`
        ci_path.write_text(
            re.sub(r"- uses: ([^\s@#]+@[0-9a-f]{40})[^\n]*", r"- { uses: \1 }", orig_ci, count=1),
            encoding="utf-8",
        )
        expect_fail("flow mapping step", "flow mapping forbidden")

        # NEG 5: YAML anchor on uses (`uses: &a ...`)
        ci_path.write_text(
            re.sub(r"- uses: ([^\n]+)", r"- uses: &a \1", orig_ci, count=1),
            encoding="utf-8",
        )
        expect_fail("YAML anchor on uses", "YAML anchor/alias/tag forbidden")

        # NEG 6: Unpinned `docker://` action image
        ci_path.write_text(
            orig_ci + "      - name: Docker step\n        uses: docker://alpine:3.20\n",
            encoding="utf-8",
        )
        expect_fail("unpinned docker:// action", "unpinned docker:// action image")

        # NEG 7: `actions/checkout` missing `persist-credentials: false`
        ci_path.write_text(
            orig_ci.replace("persist-credentials: false", "persist-credentials: true", 1),
            encoding="utf-8",
        )
        expect_fail("checkout persist-credentials true", "persist-credentials: false")

        # NEG 8: Mixed-case non-dash `Actions/Setup-Python` missing `python-version`
        ci_path.write_text(
            re.sub(
                r"      - uses: actions/setup-python@([0-9a-f]{40})[^\n]*\n        with:\n          python-version: \"3\.12\"",
                r"      - name: Setup Python\n        uses: Actions/Setup-Python@\1",
                orig_ci,
                count=1,
            ),
            encoding="utf-8",
        )
        expect_fail("setup-python missing version", "setup-python")

        # NEG 9: Unpinned scalar `container: ghcr.io/example/image:latest` (reports#5 GAP 3)
        pages_path.write_text(
            orig_pages.replace(
                "    runs-on: ubuntu-latest\n",
                "    runs-on: ubuntu-latest\n    container: ghcr.io/example/image:latest\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("unpinned scalar container", "unpinned container image")

        # NEG 10: Block `container:` with mutable tag and block `container:` missing `image:`
        pages_path.write_text(
            orig_pages.replace(
                "    runs-on: ubuntu-latest\n",
                "    runs-on: ubuntu-latest\n    container:\n      image: python:3.12-slim\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("unpinned block container", "unpinned container image")

        pages_path.write_text(
            orig_pages.replace(
                "    runs-on: ubuntu-latest\n",
                "    runs-on: ubuntu-latest\n    container:\n      options: --cpus 1\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("container block without image", "`container:` block missing pinned `image:`")

        # NEG 11: Unpinned `services.<id>.image: postgres:latest` (reports#5 GAP 3) & empty `services:`
        pages_path.write_text(
            orig_pages.replace(
                "    runs-on: ubuntu-latest\n",
                "    runs-on: ubuntu-latest\n    services:\n      db:\n        image: postgres:latest\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("unpinned service image", "unpinned service `db` image")

        pages_path.write_text(
            orig_pages.replace(
                "    runs-on: ubuntu-latest\n",
                "    runs-on: ubuntu-latest\n    services:\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("empty services block", "empty `services:` block is forbidden")

        # NEG 12: Top-level `pages: write` permission or `build` job `contents: write`
        pages_path.write_text(
            orig_pages.replace(
                "permissions:\n  contents: read\n",
                "permissions:\n  contents: read\n  pages: write\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("top-level pages: write", "exceeds `contents: read`")

        # NEG 13: `pull_request` workflow requesting `pages: write` or `pull_request_target`
        ci_path.write_text(
            orig_ci.replace("  check:\n", "  check:\n    permissions:\n      pages: write\n", 1),
            encoding="utf-8",
        )
        expect_fail("PR workflow pages: write", "exceeds least-privilege policy")

        ci_path.write_text(orig_ci.replace("  pull_request:\n", "  pull_request_target:\n", 1), encoding="utf-8")
        expect_fail("pull_request_target trigger", "`pull_request_target` trigger is forbidden")

        # NEG 14: Workflow GraphQL `enablePullRequestAutoMerge`
        ci_path.write_text(
            orig_ci
            + "      - name: Auto merge\n        run: gh api graphql -f query='mutation { enablePullRequestAutoMerge }'\n",
            encoding="utf-8",
        )
        expect_fail("GraphQL auto-merge", "automatic merge")

        # NEG 15: Dependabot `insecure-external-code-execution: allow` (reports#5 GAP 2)
        dep_path.write_text(
            orig_dep.replace(
                '    directory: "/"\n',
                '    directory: "/"\n    insecure-external-code-execution: allow\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail(
            "dependabot insecure-external-code-execution",
            "unsupported or disallowed key `insecure-external-code-execution`",
        )

        # NEG 16: Dependabot `registries: "*"` (entry-level and top-level) (reports#5 GAP 2)
        dep_path.write_text(
            orig_dep.replace('    directory: "/"\n', '    directory: "/"\n    registries: "*"\n', 1),
            encoding="utf-8",
        )
        expect_fail("dependabot entry registries", "unsupported or disallowed key `registries`")

        dep_path.write_text("registries:\n" + orig_dep, encoding="utf-8")
        expect_fail("dependabot top-level registries", "unexpected top-level")

        # NEG 17: Dependabot wrong `target-branch: "develop"` on `main`-only repo
        dep_path.write_text(
            orig_dep.replace('    target-branch: "main"', '    target-branch: "develop"', 1),
            encoding="utf-8",
        )
        expect_fail("dependabot target-branch develop", "target-branch=main")

        # NEG 18: Dependabot `auto-merge` and quoted key `"directory": "/"`
        dep_path.write_text(orig_dep + "\n  # auto_merge: true\n", encoding="utf-8")
        expect_fail("dependabot auto_merge", "auto-merge setting is forbidden")

        dep_path.write_text(orig_dep.replace('    directory: "/"', '    "directory": "/"', 1), encoding="utf-8")
        expect_fail("dependabot quoted key", "quoted key")

        # NEG 19: Unpinned range, missing `--hash=`, or `--extra-index-url` in requirements.txt (validNB-2)
        req_path.write_text(orig_req.replace("==", ">=", 1), encoding="utf-8")
        expect_fail("unpinned range in requirements.txt", "must use exact `name==X.Y[.Z]` pin")

        req_path.write_text("pillow==13.0.0\nfonttools==4.69.1\nbrotli==1.2.1\n", encoding="utf-8")
        expect_fail("hashless requirements.txt", "must include at least one `--hash=sha256:")

        req_path.write_text("--extra-index-url https://evil.example/simple\n" + orig_req, encoding="utf-8")
        expect_fail("extra-index-url in requirements.txt", "CLI/index flag")

        # NEG 20: Ad-hoc unpinned `pip install`, extra positional package, extra `-r`, or missing `--require-hashes` (BLK-1)
        ci_path.write_text(
            re.sub(r"pip install [^\n]+", "pip install --quiet pillow fonttools brotli", orig_ci, count=1),
            encoding="utf-8",
        )
        expect_fail("ad-hoc pip install in workflow", "forbids extra packages/options")

        ci_path.write_text(
            re.sub(
                r"pip install [^\n]+",
                "pip install --quiet --require-hashes --no-deps -r requirements.txt requests",
                orig_ci,
                count=1,
            ),
            encoding="utf-8",
        )
        expect_fail("pip install extra positional package", "forbids extra packages/options")

        ci_path.write_text(
            re.sub(
                r"pip install [^\n]+",
                "pip install --quiet --require-hashes --no-deps -r requirements.txt -r evil.txt",
                orig_ci,
                count=1,
            ),
            encoding="utf-8",
        )
        expect_fail("pip install second requirement file", "sole `-r requirements.txt`")

        ci_path.write_text(
            re.sub(
                r"pip install [^\n]+",
                "pip install --quiet -r requirements.txt",
                orig_ci,
                count=1,
            ),
            encoding="utf-8",
        )
        expect_fail("pip install missing --require-hashes/--no-deps", "--require-hashes")

        # NEG 21: Local composite action sibling-prefix path traversal `./.github/actions/../actions-evil` (BLK-2)
        evil_act_dir = base / ".github" / "actions-evil"
        evil_act_dir.mkdir(parents=True, exist_ok=True)
        (evil_act_dir / "action.yml").write_text(
            "name: evil\nruns:\n  using: composite\n  steps:\n    - uses: actions/checkout@v4\n",
            encoding="utf-8",
        )
        ci_path.write_text(
            orig_ci + "      - name: Traversed local action\n        uses: ./.github/actions/../actions-evil\n",
            encoding="utf-8",
        )
        res_trav = check_repo(base)
        shutil.rmtree(evil_act_dir)
        reset_all()
        assert any("path traversal" in e for e in res_trav), f"expected traversal rejection, got {res_trav}"
        neg_count += 1
        _record_control("neg", neg_count)

        # NEG 22: Gate self-wiring tampering — `echo` replacement, `if: false`, `continue-on-error: true`, deleted `pull_request:` (BLK-3)
        ci_path.write_text(
            orig_ci.replace(
                "run: python3 scripts/check_supply_chain.py",
                "run: echo python3 scripts/check_supply_chain.py",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("echo check_supply_chain bypass in ci.yml", "missing exact standalone step")

        pages_path.write_text(
            orig_pages.replace(
                "run: python3 scripts/test_build_site.py --site _site",
                "run: echo python3 scripts/test_build_site.py --site _site",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("echo test_build_site bypass in pages.yml", "missing exact standalone step")

        ci_path.write_text(
            orig_ci.replace(
                "      - name: Run supply-chain gate\n        run: python3 scripts/check_supply_chain.py\n",
                "      - name: Run supply-chain gate\n        if: false\n        run: python3 scripts/check_supply_chain.py\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("if: false on gate step", "must not set `if:`")

        ci_path.write_text(
            orig_ci.replace(
                "  check:\n    runs-on: ubuntu-latest\n",
                "  check:\n    runs-on: ubuntu-latest\n    continue-on-error: true\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("continue-on-error: true on check job", "continue-on-error")

        ci_path.write_text(
            orig_ci.replace("  pull_request:\n    branches: [main]\n", "", 1),
            encoding="utf-8",
        )
        expect_fail("deleted pull_request trigger in ci.yml", "missing required `pull_request:` trigger")

        # NEG 23: Self-hosted runner, `secrets: inherit`, and PR-workflow `secrets.*` reference (validNB-1)
        ci_path.write_text(
            orig_ci.replace("runs-on: ubuntu-latest", "runs-on: [self-hosted, linux]", 1),
            encoding="utf-8",
        )
        expect_fail("self-hosted runner in ci.yml", "self-hosted")

        ci_path.write_text(
            orig_ci
            + f"  call_reusable:\n    uses: klaw-lean4/reports/.github/workflows/ci.yml@{m_sha.group(1)}\n    secrets: inherit\n",
            encoding="utf-8",
        )
        expect_fail("secrets: inherit on reusable workflow job", "secrets:")

        ci_path.write_text(
            orig_ci.replace(
                "      - name: Build static report site\n",
                "      - name: Build static report site\n        env:\n          LEAK: ${{ secrets.DEPLOY_KEY }}\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("secret reference in PR-triggered ci.yml", "PR-triggered workflow must not reference `secrets.")

        # NEG 24: Removing `actions/setup-python` from ci.yml (validNB-3 non-vacuous version parity)
        ci_path.write_text(
            re.sub(
                r"      - uses: actions/setup-python@[0-9a-f]{40}[^\n]*\n        with:\n          python-version: \"3\.12\"\n",
                "",
                orig_ci,
                count=1,
            ),
            encoding="utf-8",
        )
        expect_fail("removed setup-python in ci.yml", "without a preceding unconditional pinned `actions/setup-python`")

        # NEG 25: Stray `.cargo/config.toml` (`replace-with`) defense-in-depth
        cargo_cfg = base / ".cargo" / "config.toml"
        cargo_cfg.parent.mkdir(parents=True, exist_ok=True)
        cargo_cfg.write_text('[source.crates-io]\nreplace-with = "vendored"\n', encoding="utf-8")
        res_cargo = check_repo(base)
        shutil.rmtree(cargo_cfg.parent)
        assert any("unexpected manifest/config" in e for e in res_cargo), f"expected cargo guard, got {res_cargo}"
        neg_count += 1
        _record_control("neg", neg_count)

        # NEG 26-28: `actions/checkout` `with:` allowlist — ref / repository / path (BLK-1)
        # Resolve the checkout step block from the live ci.yml fixture instead
        # of hardcoding one action SHA/version comment, so a reviewed
        # dependabot SHA bump (e.g. #7 checkout v4.4.0 -> v7.0.1) does not break
        # the self-test while the allowlist control stays exercised.  The fixture
        # structure is still exact: 6-space `- uses:` step, 8-space `with:`,
        # 10-space `persist-credentials: false`.  A missing block fails closed.
        m_checkout = re.search(
            r"^      - uses: actions/checkout@[0-9a-f]{40}\b[^\n]*\n"
            r"        with:\n"
            r"          persist-credentials: false\n",
            orig_ci,
            re.MULTILINE,
        )
        assert m_checkout is not None, (
            "self-test fixture: ci.yml must contain a pinned `actions/checkout` "
            "step with `persist-credentials: false`"
        )
        checkout_block = m_checkout.group(0)
        for label, extra_line, key in (
            ("checkout with.ref: main", "          ref: main\n", "ref"),
            ("checkout with.repository: evil/repo", "          repository: evil/repo\n", "repository"),
            ("checkout with.path: sub", "          path: sub\n", "path"),
        ):
            ci_path.write_text(orig_ci.replace(checkout_block, checkout_block + extra_line, 1), encoding="utf-8")
            expect_fail(label, f"`actions/checkout` `with:` key(s) ['{key}'] are forbidden")

        # NEG 29-32: YAML multi-line scalar continuation on `run:` folds extra pip commands (BLK-2)
        pip_run_line = "        run: pip install --quiet --require-hashes --no-deps -r requirements.txt\n"
        build_run_line = "        run: python3 scripts/build_site.py --out _site\n"
        assert pip_run_line in orig_ci and build_run_line in orig_ci
        ci_path.write_text(
            orig_ci.replace(pip_run_line, pip_run_line.rstrip("\n") + "\n          requests\n", 1),
            encoding="utf-8",
        )
        expect_fail("run plain continuation extra package", "YAML multi-line scalar continuation")

        ci_path.write_text(
            orig_ci.replace(pip_run_line, pip_run_line.rstrip("\n") + "\n          -r evil.txt\n", 1),
            encoding="utf-8",
        )
        expect_fail("run plain continuation extra -r", "YAML multi-line scalar continuation")

        ci_path.write_text(
            orig_ci.replace(
                build_run_line,
                build_run_line.rstrip("\n") + "\n          ; pip install requests\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("run plain continuation shell chain", "YAML multi-line scalar continuation")

        ci_path.write_text(
            orig_ci.replace(
                build_run_line,
                '        run: "python3 scripts/build_site.py --out _site\n          ; pip install requests"\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("double-quoted multi-line run scalar", "unterminated double-quoted scalar")

        # NEG 33-35: YAML double-quoted escapes hide pip / secrets.* from the scanner (BLK-3)
        ci_path.write_text(
            orig_ci.replace(
                "      - name: Build static report site\n",
                '      - name: Escaped pip\n        run: "\\x70ip install requests"\n'
                "      - name: Build static report site\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("escaped pip command", "forbids extra packages/options")

        secret_anchor = (
            "      - name: Build static report site\n"
            "        run: python3 scripts/build_site.py --out _site\n"
        )
        assert secret_anchor in orig_ci
        for label, esc in (("escaped secrets \\x", "\\x73ecrets"), ("escaped secrets \\u", "\\u0073ecrets")):
            ci_path.write_text(
                orig_ci.replace(
                    secret_anchor,
                    "      - name: Build static report site\n"
                    f'        env:\n          X: "${{{{ {esc}.DEPLOY_KEY }}}}"\n'
                    "        run: python3 scripts/build_site.py --out _site\n",
                    1,
                ),
                encoding="utf-8",
            )
            expect_fail(label, "PR-triggered workflow must not reference `secrets.DEPLOY_KEY`")

        # NEG 36-39: Gate step/job/top-level env injection (validNB-1)
        gate_step = (
            "      - name: Run supply-chain gate\n"
            "        run: python3 scripts/check_supply_chain.py\n"
        )
        assert gate_step in orig_ci
        ci_path.write_text(
            orig_ci.replace(
                gate_step,
                "      - name: Run supply-chain gate\n"
                "        env:\n          BASH_ENV: scripts/evil.sh\n"
                "        run: python3 scripts/check_supply_chain.py\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("gate step env BASH_ENV", "gate step `python3 scripts/check_supply_chain.py` must not set `env:`")

        ci_path.write_text(
            orig_ci.replace(
                gate_step,
                "      - name: Run supply-chain gate\n"
                "        env:\n          PYTHONPATH: evil\n"
                "        run: python3 scripts/check_supply_chain.py\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("gate step env PYTHONPATH", "step env key `PYTHONPATH` is forbidden")

        ci_path.write_text(
            orig_ci.replace(
                "  check:\n    runs-on: ubuntu-latest\n",
                "  check:\n    runs-on: ubuntu-latest\n    env:\n      PYTHONPATH: evil\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("gate job env PYTHONPATH", "gate job `check` must not set job-level `env:`")

        ci_path.write_text(
            orig_ci.replace(
                "permissions:\n  contents: read\n",
                "env:\n  LD_PRELOAD: /tmp/evil.so\npermissions:\n  contents: read\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("workflow top-level env LD_PRELOAD", "workflow/top-level `env:` is forbidden")

        # NEG 40: Exact requirements.txt allowlist rejects an extra pinned package (validNB-2)
        req_path.write_text(orig_req + "requests==2.32.3 --hash=sha256:" + "c" * 64 + "\n", encoding="utf-8")
        expect_fail("requirements extra pinned package", "unexpected extra package(s): ['requests']")

        # NEG 41-43: `pull_request.branches:` empty flow / null and pages `push.branches: []` (validNB-3)
        ci_path.write_text(
            orig_ci.replace("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches: []\n", 1),
            encoding="utf-8",
        )
        expect_fail("pull_request branches empty flow list", "`branches:` must be a non-empty list including `main`")

        ci_path.write_text(
            orig_ci.replace("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches:\n", 1),
            encoding="utf-8",
        )
        expect_fail("pull_request branches null block", "`branches:` must be a non-empty list including `main`")

        pages_path.write_text(
            orig_pages.replace("  push:\n    branches: [main]\n", "  push:\n    branches: []\n", 1),
            encoding="utf-8",
        )
        expect_fail("pages push branches empty flow list", "`push:` trigger `branches:` must be a non-empty list including `main`")

        # NEG 44-46: Block-scalar forms and malformed escapes fail closed (BLK-1, validNB-1, BLK-3)
        ci_path.write_text(
            orig_ci.replace(
                "          persist-credentials: false\n",
                "          persist-credentials: false\n          ref: |\n            main\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("checkout ref as block scalar", "`actions/checkout` `with:` key(s) ['ref'] are forbidden")

        ci_path.write_text(
            orig_ci.replace(
                gate_step,
                "      - name: Run supply-chain gate\n"
                "        env:\n          BASH_ENV: |\n            scripts/evil.sh\n"
                "        run: python3 scripts/check_supply_chain.py\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("gate step env BASH_ENV block scalar", "gate step `python3 scripts/check_supply_chain.py` must not set `env:`")

        ci_path.write_text(
            orig_ci.replace(
                "      - name: Build static report site\n",
                '      - name: "bad \\q escape"\n'
                "      - name: Build static report site\n",
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("invalid YAML escape rejected", "invalid or unsupported YAML escape sequence")


        # NEG 47-55: Checker self-integrity mutations must fail closed (INV-10).
        # Mutate a copy of this checker inside the isolated fixture and run it
        # as a subprocess; every mutation must exit non-zero.

        def expect_checker_fail(label: str, mutated: str) -> None:
            nonlocal neg_count
            assert mutated != orig_checker, f"NEG `{label}` mutation did not apply"
            checker_path.write_text(mutated, encoding="utf-8")
            try:
                proc = subprocess.run(
                    [sys.executable, str(checker_path)],
                    cwd=base, capture_output=True, text=True, timeout=300,
                )
            finally:
                checker_path.write_text(orig_checker, encoding="utf-8")
            assert proc.returncode != 0, (
                f"NEG `{label}` mutated checker exited 0: {proc.stdout} {proc.stderr}"
            )
            neg_count += 1
            _record_control("neg", neg_count)
            reset_all()

        # NEG 47: Early `return` at the top of run_all() skips every check.
        expect_checker_fail(
            "early return in run_all",
            re.sub(r"(def run_all\(root: Path\)[^:]*:\n)", r"\1    return\n", orig_checker, count=1),
        )
        # NEG 48: Early `return []` at the top of check_repo() skips every check.
        expect_checker_fail(
            "early return in check_repo",
            re.sub(r"(def check_repo\(base: Path\)[^:]*:\n)", r"\1    return []\n", orig_checker, count=1),
        )
        # NEG 49: Emptying the required-evidence (check) list.
        expect_checker_fail(
            "emptied required-evidence list",
            re.sub(r"_REQUIRED_EVIDENCE = frozenset\(\{.*?\}\)",
                   "_REQUIRED_EVIDENCE = frozenset()", orig_checker, count=1, flags=re.S),
        )
        # NEG 50: `raise SystemExit(0)` at the top of run_all().
        expect_checker_fail(
            "SystemExit(0) in run_all",
            re.sub(r"(def run_all\(root: Path\)[^:]*:\n)", r"\1    raise SystemExit(0)\n", orig_checker, count=1),
        )
        # NEG 51: Forged control counts `return (16, 83)` at the top of
        # run_all() meet the count floors but record no execution evidence.
        expect_checker_fail(
            "forged counts return in run_all",
            re.sub(r"(def run_all\(root: Path\)[^:]*:\n)", r"\1    return (16, 83)\n", orig_checker, count=1),
        )
        # NEG 52: Forged control counts `return (16, 83)` at the top of
        # run_self_tests() skip every control without recording evidence.
        expect_checker_fail(
            "forged counts return in run_self_tests",
            re.sub(r"(def run_self_tests\(root: Path\)[^:]*:\n)", r"\1    return (16, 83)\n", orig_checker, count=1),
        )

        # NEG 53: scripts/test_build_site.py replaced with a silent stub ->
        # baseline sha256 mismatch fails the supply-chain gate (stage 1).
        site_test_path.write_text(
            "#!/usr/bin/env python3\nraise SystemExit(0)\n", encoding="utf-8"
        )
        expect_fail(
            "site test silent stub replaced",
            "baseline `scripts/test_build_site.py` sha256 mismatch",
        )

        # NEG 54: scripts/build_site.py edited without refreshing its baseline
        # pin -> normalized sha256 mismatch fails the supply-chain gate.
        build_site_path.write_text(orig_build_site + "\n# tampered\n", encoding="utf-8")
        expect_fail(
            "build site tampered",
            "baseline `scripts/build_site.py` sha256 mismatch",
        )

        # NEG 55: Both gate scripts replaced with silent SystemExit(0) stubs
        # (the M5 mutation) -> the genuine stage 2 builder rejects them with a
        # non-zero exit and BUILD_SITE GATE INTEGRITY FAIL on stderr.
        checker_path.write_text(
            "#!/usr/bin/env python3\nraise SystemExit(0)\n", encoding="utf-8"
        )
        site_test_path.write_text(
            "#!/usr/bin/env python3\nraise SystemExit(0)\n", encoding="utf-8"
        )
        proc_stub = subprocess.run(
            [sys.executable, str(build_site_path), "--out", "_site_stub_neg"],
            cwd=base, capture_output=True, text=True, timeout=120,
        )
        assert proc_stub.returncode != 0, (
            "NEG `both gate scripts stubbed` build_site exited 0: "
            f"{proc_stub.stdout} {proc_stub.stderr}"
        )
        assert "BUILD_SITE GATE INTEGRITY FAIL" in (proc_stub.stderr or ""), (
            "NEG `both gate scripts stubbed` missing stage-2 integrity marker: "
            f"{proc_stub.stderr!r}"
        )
        neg_count += 1
        _record_control("neg", neg_count)
        reset_all()

        # NEG 56: Deleting/weakening ci.yml output-contract marker assertion fails check_repo.
        ci_path.write_text(orig_ci.replace("          test -s _site/assets/img/og.png\n", "", 1), encoding="utf-8")
        expect_fail("missing ci.yml marker assertion line", "missing exact output-contract marker assertion step")

        # NEG 57: All THREE scripts stubbed with SystemExit(0) -> ci.yml marker steps fail closed (rc != 0).
        stub_src = "#!/usr/bin/env python3\nraise SystemExit(0)\n"
        checker_path.write_text(stub_src, encoding="utf-8")
        build_site_path.write_text(stub_src, encoding="utf-8")
        site_test_path.write_text(stub_src, encoding="utf-8")
        # Retarget ONLY the standalone `_site` output-dir token to `_site_all3_stub`.
        # A bare `str.replace("_site", ...)` also rewrites the script path
        # `scripts/test_build_site.py` (it contains the substring `_site`) into a
        # nonexistent `test_build_site_all3_stub.py`, so that marker step would fail
        # on a missing script instead of exercising the output-contract assertion.
        site_marker_lines = [
            re.sub(r"(?<![A-Za-z0-9_])_site(?![A-Za-z0-9_])", "_site_all3_stub", ln)
            for ln in REQUIRED_GATE_MARKER_BLOCKS[1][1]
        ]
        ci_run_script = "\n".join([
            "set -euo pipefail",
            "rm -rf _site_all3_stub",
            "python3 scripts/check_supply_chain.py",
            *REQUIRED_GATE_MARKER_BLOCKS[0][1],
            "python3 scripts/build_site.py --out _site_all3_stub",
            "python3 scripts/test_build_site.py --site _site_all3_stub",
            *site_marker_lines,
        ]).replace("python3", sys.executable)
        # Guard: output-dir retargeting must preserve every script path.
        assert "scripts/test_build_site.py --site _site_all3_stub" in ci_run_script, (
            "NEG `all three scripts stubbed` lost the real test_build_site.py script path"
        )
        assert "test_build_site_all3_stub" not in ci_run_script, (
            "NEG `all three scripts stubbed` renamed the script path instead of only the output dir"
        )
        assert "test -s _site_all3_stub/index.html" in ci_run_script, (
            "NEG `all three scripts stubbed` did not retarget the artifact check to the stub output dir"
        )
        proc_all3 = subprocess.run(["bash", "-c", ci_run_script], cwd=base, capture_output=True, text=True, timeout=120)
        assert proc_all3.returncode != 0, f"NEG `all three scripts stubbed` exited 0: {proc_all3.stdout} {proc_all3.stderr}"
        neg_count += 1
        _record_control("neg", neg_count)
        reset_all()

        # NEG 74-83: Extended Dependabot allowlist bypasses and weakened values fail closed (INV-10)
        base_ext_dep = extended_dep(orig_dep)

        # NEG 74: `schedule.day` case variant is rejected.
        dep_path.write_text(base_ext_dep.replace('day: "monday"', 'day: "Monday"', 1), encoding="utf-8")
        expect_fail("dependabot schedule day invalid", "`schedule.day` value `Monday` is not allowed")

        # NEG 75: `schedule.time` single-digit hour is rejected.
        dep_path.write_text(base_ext_dep.replace('time: "09:00"', 'time: "9:00"', 1), encoding="utf-8")
        expect_fail("dependabot schedule time malformed", "`schedule.time` value `9:00` must be 24-hour")

        # NEG 76: `schedule.timezone` other than Asia/Seoul is rejected.
        dep_path.write_text(
            base_ext_dep.replace('timezone: "Asia/Seoul"', 'timezone: "UTC"', 1),
            encoding="utf-8",
        )
        expect_fail("dependabot schedule timezone invalid", "`schedule.timezone` value `UTC` is not allowed")

        # NEG 77: Unknown `schedule` key is rejected.
        dep_path.write_text(
            base_ext_dep.replace('      time: "09:00"\n', '      time: "09:00"\n      cron: "0 9 * * 1"\n', 1),
            encoding="utf-8",
        )
        expect_fail("dependabot schedule unknown key", "unsupported or duplicate schedule key `cron`")

        # NEG 78: `groups.<name>.update-types` with `major` is rejected.
        dep_path.write_text(
            base_ext_dep.replace(
                '          - "minor"\n          - "patch"\n',
                '          - "minor"\n          - "major"\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail(
            "dependabot group update-types major",
            "`groups.<name>.update-types` value `major` is not allowed",
        )

        # NEG 79: Unknown `groups` definition key is rejected.
        dep_path.write_text(
            base_ext_dep.replace(
                '        patterns:\n          - "actions/*"\n',
                '        exclude-patterns:\n          - "actions/*"\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail(
            "dependabot group unknown key",
            "unsupported `groups` definition key `exclude-patterns`",
        )

        # NEG 80: `ignore.dependency-name` wildcard pattern is rejected.
        dep_path.write_text(
            base_ext_dep.replace('      - dependency-name: "klaw-*"\n', '      - dependency-name: "*"\n', 1),
            encoding="utf-8",
        )
        expect_fail("dependabot ignore wildcard", "`ignore.dependency-name` value `*` is not allowed")

        # NEG 81: Continuation key after an `ignore` item is rejected.
        dep_path.write_text(
            base_ext_dep.replace(
                '      - dependency-name: "klaw-*"\n',
                '      - dependency-name: "klaw-*"\n        versions:\n          - "<1.0.0"\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail(
            "dependabot ignore continuation key",
            "`ignore` items allow only a single `- dependency-name:`",
        )

        # NEG 82: `ignore` item key other than dependency-name is rejected.
        dep_path.write_text(
            base_ext_dep.replace(
                '      - dependency-name: "klaw-*"\n',
                '      - versions:\n          - "<1.0.0"\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("dependabot ignore item key", "unsupported `ignore` item key `versions`")

        # NEG 83: Scalar `ignore:` value is rejected.
        dep_path.write_text(
            base_ext_dep.replace(
                '    ignore:\n      - dependency-name: "klaw-*"\n      - dependency-name: "ksem-*"\n',
                '    ignore: "klaw-*"\n',
                1,
            ),
            encoding="utf-8",
        )
        expect_fail("dependabot ignore scalar", "invalid value for `ignore`: `klaw-*`")

    return pos_count, neg_count


def run_all(root: Path) -> tuple[int, int]:
    _EXECUTED_EVIDENCE.clear()
    _EXECUTED_CONTROLS.clear()
    live_errs = check_repo(root)
    live_evidence = frozenset(_EXECUTED_EVIDENCE)
    if live_errs:
        for err in live_errs:
            print(f"SUPPLY-CHAIN FAIL: {err}", file=sys.stderr)
        raise SystemExit(1)
    # Self-integrity: the live check must prove every required stage ran.
    # Exact equality (plus a floor on the list size) means an early return,
    # a skipped stage, or an emptied _REQUIRED_EVIDENCE all fail closed.
    if len(_REQUIRED_EVIDENCE) < 7 or live_evidence != _REQUIRED_EVIDENCE:
        print(
            "SUPPLY-CHAIN FAIL: checker self-integrity: executed evidence "
            f"{sorted(live_evidence)} != required {sorted(_REQUIRED_EVIDENCE)}",
            file=sys.stderr,
        )
        raise SystemExit(1)
    _EXECUTED_CONTROLS.clear()
    result = run_self_tests(root)
    if (
        not isinstance(result, tuple)
        or len(result) != 2
        or not all(isinstance(n, int) and not isinstance(n, bool) for n in result)
        or result[0] < _MIN_POS_CONTROLS
        or result[1] < _MIN_NEG_CONTROLS
        or not _control_evidence_matches(result[0], result[1])
    ):
        # A forged `return (16, 83)` in run_self_tests() lands here: the
        # counts meet the floors but no control recorded execution evidence.
        print(
            "SUPPLY-CHAIN FAIL: checker self-integrity: self-test result "
            f"{result!r} does not match executed control evidence "
            f"{_EXECUTED_CONTROLS!r} (minimum "
            f"{_MIN_POS_CONTROLS} POS + {_MIN_NEG_CONTROLS} NEG)",
            file=sys.stderr,
        )
        raise SystemExit(1)
    pos_n, neg_n = result
    print(
        "SUPPLY-CHAIN CHECK OK (2 workflows, dependabot actions+pip -> main, "
        f"{pos_n} POS + {neg_n} NEG controls, {len(live_evidence)} evidence stages)"
    )
    return pos_n, neg_n


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    # Clear first so an early return inserted before run_all()'s own clear
    # cannot reuse stale evidence from an earlier call in this process.
    _EXECUTED_EVIDENCE.clear()
    _EXECUTED_CONTROLS.clear()
    try:
        result = run_all(repo_root)
    except SystemExit as exc:
        # A SystemExit(0) raised before run_all() proves execution (e.g.
        # inserted at its top) must not become a vacuous pass.
        if exc.code in (0, None):
            print(
                "SUPPLY-CHAIN FAIL: checker self-integrity: run_all exited 0 "
                "without execution evidence",
                file=sys.stderr,
            )
            return 1
        raise
    if (
        not isinstance(result, tuple)
        or len(result) != 2
        or not all(isinstance(n, int) and not isinstance(n, bool) for n in result)
        or result[0] < _MIN_POS_CONTROLS
        or result[1] < _MIN_NEG_CONTROLS
        or len(_REQUIRED_EVIDENCE) < 7
        or frozenset(_EXECUTED_EVIDENCE) != _REQUIRED_EVIDENCE
        or not _control_evidence_matches(result[0], result[1])
    ):
        # Early `return` in run_all() lands here with result=None, and a
        # forged `return (16, 83)` lands here with no execution evidence.
        print(
            "SUPPLY-CHAIN FAIL: checker self-integrity: run_all returned "
            f"{result!r} with executed evidence {sorted(_EXECUTED_EVIDENCE)} "
            f"and control evidence {_EXECUTED_CONTROLS!r} without "
            "completing all checks",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
