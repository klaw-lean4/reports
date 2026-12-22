#!/usr/bin/env python3
"""Supply-chain pinning & workflow security gate for klaw-lean4/reports (INV-08, INV-10).

Applicability to klaw-lean4/reports:
- Repository type: Pure Python static report builder (default branch `main`; no `develop` branch).
- Applicable & enforced here:
  1. `.github/dependabot.yml` strict allowlist parser (`github-actions` + `pip`, weekly `main`,
     bounded PR limit 1..5, fail-closed on unknown/dangerous keys such as
     `insecure-external-code-execution`, `registries`, flow collections, quoted keys, or auto-merge).
  2. `.github/workflows/*.{yml,yaml}` and `.github/actions/**/action.{yml,yaml}` audit:
     - 40-char lowercase commit SHA pinning on all `uses:` steps (including quoted/colon-spaced
       keys and multi-line plain scalars; flow mappings, anchors/aliases/tags, and block-scalar
       `uses:` fail closed).
     - `@sha256:<64-non-zero-lowercase-hex>` digest pinning on all job `container:`,
       `services.<id>`, and `docker://` image references (`reports#5` GAP 3).
     - Top-level `permissions: contents: read`, least-privilege job permissions (`pages: write` /
       `id-token: write` allowed exclusively on the `deploy` job of non-`pull_request` `pages.yml`),
       `pull_request_target` rejection, and `actions/checkout` `persist-credentials: false` +
       `actions/setup-python` explicit `python-version` parity.
  3. Python dependency pinning (`requirements.txt` exact `==` pins for `pillow`, `fonttools`,
     `brotli`, forbidding custom index/VCS/URL/editable flags and ad-hoc unpinned `pip install`).
- Not Applicable (NA) with fail-closed guard:
  - Rust/Cargo manifest `[patch]`/`.cargo/config.toml` `replace-with`/workspace git `branch` and
    Node/npm manifest rules are NA because `reports` contains zero Rust or Node packages; if any
    `Cargo.toml`, `Cargo.lock`, `.cargo/config(.toml)`, `package.json`, `pip.conf`, or `.pip`
    appears in the tree, this gate fails closed until corresponding checks are added.
"""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
IMAGE_DIGEST_RE = re.compile(r"^[A-Za-z0-9_./:-]+@sha256:(?!0{64}$)[0-9a-f]{64}$")
REQ_PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9]+\.[0-9]+(?:\.[0-9]+)?)$")
PY_VER_RE = re.compile(r"^3\.[0-9]+(?:\.[0-9]+)?$")
AUTOMERGE_DEP_RE = re.compile(r"(?:auto[-_\s]?merge|enablePullRequestAutoMerge)", re.IGNORECASE)
AUTOMERGE_WF_RE = re.compile(
    r"(?:\bgh\s+pr\s+merge\b|--auto\b|auto[-_]?merge|enablePullRequestAutoMerge)",
    re.IGNORECASE,
)
PIP_INSTALL_RE = re.compile(r"\bpip3?\s+install\b")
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

ALLOWED_DEP_ENTRY_KEYS = {
    "directory",
    "target-branch",
    "schedule",
    "open-pull-requests-limit",
    "commit-message",
}
REQUIRED_REQ_PACKAGES = {"pillow", "fonttools", "brotli"}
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


def unquote_scalar(val: str) -> str:
    t = val.strip()
    if len(t) >= 2 and ((t[0] == '"' and t[-1] == '"') or (t[0] == "'" and t[-1] == "'")):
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


def check_pip_run_line(ctx: str, lineno: int, line: str, errs: list[str]) -> None:
    if not PIP_INSTALL_RE.search(line):
        return
    for bad in DISALLOWED_PIP_TOKENS:
        if bad in line:
            errs.append(f"{ctx}:{lineno}: disallowed pip install option/target `{bad}`")
    if not re.search(r"(?:-r|--requirement)\s+requirements\.txt(?:\s|$)", line):
        errs.append(
            f"{ctx}:{lineno}: `pip install` must install pinned dependencies via `-r requirements.txt`"
        )


def check_requirements_text(txt: str) -> list[str]:
    errs: list[str] = []
    seen_pkgs: set[str] = set()
    for lineno, raw in enumerate(txt.splitlines(), 1):
        if "\t" in raw:
            errs.append(f"requirements.txt:{lineno}: tab character forbidden")
            continue
        clean = strip_yaml_comment(raw).strip()
        if not clean:
            continue
        if clean.startswith("-"):
            errs.append(f"requirements.txt:{lineno}: CLI/index flag `{clean}` is forbidden (INV-08)")
            continue
        if any(tok in clean for tok in ("git+", "http://", "https://", "file:", "@", ";", "[")):
            errs.append(
                f"requirements.txt:{lineno}: VCS/URL/marker/extras spec `{clean}` is forbidden (INV-08)"
            )
            continue
        m = REQ_PIN_RE.match(clean)
        if not m:
            errs.append(
                f"requirements.txt:{lineno}: dependency `{clean}` must use exact `name==X.Y[.Z]` pin"
            )
            continue
        norm_name = re.sub(r"[-_.]+", "-", m.group(1)).lower()
        if norm_name in seen_pkgs:
            errs.append(f"requirements.txt:{lineno}: duplicate package `{norm_name}`")
            continue
        seen_pkgs.add(norm_name)
    missing = sorted(REQUIRED_REQ_PACKAGES - seen_pkgs)
    if missing:
        errs.append(f"requirements.txt: missing required pinned package(s): {missing}")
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

        if trimmed.startswith("- "):
            item = trimmed[2:].strip()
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
                        "seen_keys": {"package-ecosystem"},
                    }
                )
                in_sched = in_commit_msg = None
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
            if rk == "interval" and not cur["interval"]:
                cur["interval"] = v
            else:
                errs.append(f"dependabot.yml:{lineno}: unsupported or duplicate schedule key `{rk}`")
            continue

        if in_commit_msg is not None and leading > in_commit_msg:
            if rk == "prefix" and not cur["prefix"]:
                cur["prefix"] = v
            else:
                errs.append(f"dependabot.yml:{lineno}: unsupported or duplicate commit-message key `{rk}`")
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


def check_workflow_or_action_text(
    root: Path,
    name: str,
    txt: str,
    *,
    is_composite_action: bool = False,
    seen_py_versions: set[str] | None = None,
) -> tuple[list[str], int]:
    errs: list[str] = []
    uses_n = 0
    saw_top_perm = False
    top_contents_read = False
    has_pull_request_trigger = False
    in_on_section = False
    in_jobs_section = False
    jobs_child_indent: int | None = None
    current_job: str | None = None
    job_uses_deploy_pages: dict[str, bool] = {}
    job_elevated_perms: list[tuple[int, str, str, str]] = []

    perm_block: tuple[int, bool, str | None] | None = None  # (indent, is_top, job_name)
    container_block: tuple[int, int, list[bool]] | None = None
    services_block: tuple[int, int, list[int]] | None = None
    active_service: tuple[int, int, str, list[bool]] | None = None
    steps_block_indent: int | None = None
    current_step: dict | None = None
    steps_collected: list[dict] = []
    pending_uses: tuple[int, int, dict | None] | None = None
    block_scalar: tuple[int, bool] | None = None  # (indent, is_run_script)

    def finalize_step() -> None:
        nonlocal current_step
        if current_step is not None:
            steps_collected.append(current_step)
            current_step = None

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
        if target.startswith("./"):
            if not target.startswith("./.github/actions/"):
                errs.append(f"{name}:{lineno}: local action `{target}` must reside under `./.github/actions/`")
                return
            act_dir = (root / target[2:]).resolve()
            actions_root = (root / ".github" / "actions").resolve()
            if not str(act_dir).startswith(str(actions_root)) or not (
                (act_dir / "action.yml").is_file() or (act_dir / "action.yaml").is_file()
            ):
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
            bs_indent, bs_is_run = block_scalar
            if not raw.strip() or leading > bs_indent:
                if bs_is_run and raw.strip():
                    clean_run = strip_yaml_comment(raw).strip()
                    if AUTOMERGE_WF_RE.search(clean_run):
                        errs.append(f"{name}:{lineno}: automatic merge command/mutation is forbidden")
                    check_pip_run_line(name, lineno, clean_run, errs)
                continue
            block_scalar = None

        clean = strip_yaml_comment(raw).rstrip()
        trimmed = clean.strip()
        if not trimmed:
            continue

        if AUTOMERGE_WF_RE.search(trimmed):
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
                    "dash_indent": leading,
                    "lineno": lineno,
                    "uses": None,
                    "uses_line": lineno,
                    "with_indent": None,
                    "with": {},
                }
            elif current_step is not None and current_step["with_indent"] is not None:
                if leading <= current_step["with_indent"]:
                    current_step["with_indent"] = None

        if not cand:
            continue

        kv = split_yaml_kv(cand)
        is_perm_flow = kv is not None and kv[0] == "permissions" and kv[1].startswith("{")
        if has_unquoted_chars(cand, "{}") and not is_perm_flow:
            errs.append(f"{name}:{lineno}: YAML flow mapping forbidden: `{cand}`")
            continue

        if in_on_section and leading > 0:
            on_key = kv[0] if kv is not None else unquote_scalar(cand)
            if on_key == "pull_request_target" or "pull_request_target" in cand:
                errs.append(f"{name}:{lineno}: `pull_request_target` trigger is forbidden")
            if on_key == "pull_request" or re.search(r"\bpull_request\b", cand):
                has_pull_request_trigger = True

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
            jobs_child_indent = leading
            current_job = kv[0]
            continue

        if container_block is not None and leading > container_block[0]:
            if kv is not None and kv[0] == "image":
                if is_block_scalar_header(kv[1]):
                    errs.append(f"{name}:{lineno}: block-scalar container `image:` is forbidden")
                    block_scalar = (key_indent, False)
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
                            block_scalar = (key_indent, False)
                        else:
                            check_image_digest(lineno, kv[1], f"service `{kv[0]}`")
                    else:
                        active_service = (leading, lineno, kv[0], [False])
                continue
            if leading > active_service[0] and kv is not None and kv[0] == "image":
                if is_block_scalar_header(kv[1]):
                    errs.append(f"{name}:{lineno}: block-scalar service `image:` is forbidden")
                    block_scalar = (key_indent, False)
                else:
                    active_service[3][0] = True
                    check_image_digest(lineno, kv[1], f"service `{active_service[2]}`")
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
                if "pull_request_target" in val:
                    errs.append(f"{name}:{lineno}: `pull_request_target` trigger is forbidden")
                elif re.search(r"\bpull_request\b", val):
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
                block_scalar = (key_indent, False)
            else:
                current_step["with"][key] = unquote_scalar(val)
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
                    block_scalar = (key_indent, False)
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

        if is_block_scalar_header(val):
            if key == "uses":
                errs.append(f"{name}:{lineno}: block-scalar `uses:` is forbidden")
            block_scalar = (key_indent, key == "run")
            continue

        if key == "run" and val:
            check_pip_run_line(name, lineno, val, errs)
            continue

        if key == "uses":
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
        u = st["uses"]
        if not u or u.startswith(("./", "docker://")) or "@" not in u:
            continue
        act_repo = "/".join(u.rsplit("@", 1)[0].split("/")[:2]).lower()
        w = st["with"]
        sline = st["uses_line"]
        if act_repo == "actions/checkout":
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

    return errs, uses_n


def check_repo(base: Path) -> list[str]:
    errs: list[str] = []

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

    req_path = base / "requirements.txt"
    if not req_path.is_file():
        errs.append("missing root requirements.txt")
    else:
        errs.extend(check_requirements_text(req_path.read_text(encoding="utf-8")))

    dep_path = base / ".github" / "dependabot.yml"
    if not dep_path.is_file():
        errs.append("missing .github/dependabot.yml")
    else:
        errs.extend(check_dependabot_text(dep_path.read_text(encoding="utf-8")))

    wf_dir = base / ".github" / "workflows"
    if not wf_dir.is_dir():
        errs.append("missing .github/workflows directory")
        return errs

    for child in sorted(wf_dir.iterdir()):
        if child.is_file() and child.suffix not in (".yml", ".yaml"):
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

    actions_dir = base / ".github" / "actions"
    if actions_dir.is_dir():
        for act_file in sorted(list(actions_dir.rglob("action.yml")) + list(actions_dir.rglob("action.yaml"))):
            rel_name = str(act_file.relative_to(base))
            a_errs, _ = check_workflow_or_action_text(
                base,
                rel_name,
                act_file.read_text(encoding="utf-8"),
                is_composite_action=True,
                seen_py_versions=py_versions,
            )
            errs.extend(a_errs)

    if len(py_versions) > 1:
        errs.append(f"divergent `actions/setup-python` versions across workflows: {sorted(py_versions)}")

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

        ci_path = base / ".github" / "workflows" / "ci.yml"
        pages_path = base / ".github" / "workflows" / "pages.yml"
        dep_path = base / ".github" / "dependabot.yml"
        req_path = base / "requirements.txt"

        orig_ci = ci_path.read_text(encoding="utf-8")
        orig_pages = pages_path.read_text(encoding="utf-8")
        orig_dep = dep_path.read_text(encoding="utf-8")
        orig_req = req_path.read_text(encoding="utf-8")

        def reset_all() -> None:
            ci_path.write_text(orig_ci, encoding="utf-8")
            pages_path.write_text(orig_pages, encoding="utf-8")
            dep_path.write_text(orig_dep, encoding="utf-8")
            req_path.write_text(orig_req, encoding="utf-8")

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
        reset_all()

        # POS 3: Dependabot bumping a pinned pip version in requirements.txt passes
        bumped_req, n_req = re.subn(
            r"^(pillow==\d+\.\d+\.)(\d+)$",
            lambda m: f"{m.group(1)}{int(m.group(2)) + 1}",
            orig_req,
            count=1,
            flags=re.M,
        )
        assert n_req == 1
        req_path.write_text(bumped_req, encoding="utf-8")
        assert check_repo(base) == [], f"Dependabot pip version bump must pass: {check_repo(base)}"
        pos_count += 1
        reset_all()

        # POS 4: Valid open-pull-requests-limit rotation within 1..5 passes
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
        reset_all()

        # POS 5: Digest-pinned job `container:` and `services.<id>.image` pass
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
        reset_all()

        # POS 6: Non-dash named checkout step with persist-credentials: false passes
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
        reset_all()

        def expect_fail(label: str, substr: str) -> None:
            nonlocal neg_count
            res = check_repo(base)
            assert any(substr in e for e in res), f"NEG `{label}` expected `{substr}`, got {res}"
            neg_count += 1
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
            orig_pages.replace("permissions:\n  contents: read\n", "permissions:\n  contents: read\n  pages: write\n", 1),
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
            orig_ci + "      - name: Auto merge\n        run: gh api graphql -f query='mutation { enablePullRequestAutoMerge }'\n",
            encoding="utf-8",
        )
        expect_fail("GraphQL auto-merge", "automatic merge")

        # NEG 15: Dependabot `insecure-external-code-execution: allow` (reports#5 GAP 2)
        dep_path.write_text(
            orig_dep.replace('    directory: "/"\n', '    directory: "/"\n    insecure-external-code-execution: allow\n', 1),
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

        # NEG 19: Unpinned range or `--extra-index-url` in requirements.txt
        req_path.write_text(orig_req.replace("==", ">=", 1), encoding="utf-8")
        expect_fail("unpinned range in requirements.txt", "must use exact `name==X.Y[.Z]` pin")

        req_path.write_text("--extra-index-url https://evil.example/simple\n" + orig_req, encoding="utf-8")
        expect_fail("extra-index-url in requirements.txt", "CLI/index flag")

        # NEG 20: Ad-hoc unpinned `pip install pillow` in workflow
        ci_path.write_text(
            orig_ci.replace("pip install --quiet -r requirements.txt", "pip install --quiet pillow fonttools brotli"),
            encoding="utf-8",
        )
        expect_fail("ad-hoc pip install in workflow", "must install pinned dependencies via `-r requirements.txt`")

        # NEG 21: Stray `.cargo/config.toml` (`replace-with`) defense-in-depth
        cargo_cfg = base / ".cargo" / "config.toml"
        cargo_cfg.parent.mkdir(parents=True, exist_ok=True)
        cargo_cfg.write_text('[source.crates-io]\nreplace-with = "vendored"\n', encoding="utf-8")
        res_cargo = check_repo(base)
        shutil.rmtree(cargo_cfg.parent)
        assert any("unexpected manifest/config" in e for e in res_cargo), f"expected cargo guard, got {res_cargo}"
        neg_count += 1

    return pos_count, neg_count


def run_all(root: Path) -> None:
    live_errs = check_repo(root)
    if live_errs:
        for err in live_errs:
            print(f"SUPPLY-CHAIN FAIL: {err}", file=sys.stderr)
        raise SystemExit(1)
    pos_n, neg_n = run_self_tests(root)
    print(f"SUPPLY-CHAIN CHECK OK (2 workflows, dependabot actions+pip -> main, {pos_n} POS + {neg_n} NEG controls)")


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    run_all(repo_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
