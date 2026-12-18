#!/usr/bin/env python3
"""Cross-platform Skill Manager for Antigravity, Codex, and Google Drive 技能管理."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import py_compile
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = HERE.parent / "config.json"

IGNORE_DIRS = {"__pycache__", ".git", "auth", ".venv", "venv", "node_modules", "logs"}
IGNORE_FILES = {".DS_Store", ".env", ".write-lock"}

FORBIDDEN_DIR_NAMES = {"auth", "logs", "tests"}
FORBIDDEN_FILE_NAMES = {".env", ".write-lock"}
FORBIDDEN_SUFFIXES = (".log", ".pem", ".key")
FORBIDDEN_JSON_KEYWORDS = ("credential", "token", "cookie")

MUSE_OPT_PREFIX = "/opt/" + "muse/"
MUSE_SI_KEY = "skill_" + "improvement:"

SECRET_PATTERNS = [
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("bearer_token", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{20,}")),
]
PERSONAL_PATH_PATTERN = re.compile(r"/Users/[^/\s]+/(Documents|Desktop)/")


def expand(path_str: str) -> Path:
    return Path(path_str).expanduser()


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    path = config_path or DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_state(state_path: Path) -> dict[str, Any]:
    if state_path.exists():
        with state_path.open("r", encoding="utf-8") as f:
            return json.load(f)
    return {"schema_version": "1.0", "skills": {}}


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with state_path.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_semver(v: str | None) -> tuple[int, int, int] | None:
    if not v:
        return None
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", v.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def parse_frontmatter(skill_md: Path) -> tuple[bool, dict[str, str], str]:
    if not skill_md.is_file():
        return False, {}, ""
    text = skill_md.read_text(encoding="utf-8", errors="ignore")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return False, {}, text
    fm_text, body = m.group(1), m.group(2)
    fields: dict[str, str] = {}
    lines = fm_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        kv = re.match(r"^([A-Za-z0-9_\-]+):\s*(.*)$", line)
        if kv:
            k, val = kv.group(1), kv.group(2).strip()
            if val in (">-", "|", ">", "|-"):
                block: list[str] = []
                i += 1
                while i < len(lines) and (lines[i].startswith("  ") or lines[i].strip() == ""):
                    block.append(lines[i].strip())
                    i += 1
                fields[k] = " ".join(b for b in block if b)
                continue
            fields[k] = val.strip('"').strip("'")
        i += 1
    return True, fields, body


def parse_local_version(skill_dir: Path) -> tuple[str | None, bool, str | None]:
    """Return (version, has_valid_frontmatter, fm_name) for a skill directory."""
    version: str | None = None
    vf = skill_dir / "VERSION"
    if vf.is_file():
        vtxt = vf.read_text(encoding="utf-8", errors="ignore").strip().lstrip("v")
        if vtxt:
            version = vtxt
    sy = skill_dir / "skill.yaml"
    if not version and sy.is_file():
        m = re.search(r'^version:\s*["\']?([0-9]+\.[0-9]+[^\s"\']*)', sy.read_text(encoding="utf-8", errors="ignore"), re.M)
        if m:
            version = m.group(1).strip()

    skill_md = skill_dir / "SKILL.md"
    has_fm = False
    fm_name: str | None = None
    if skill_md.is_file():
        ok, fields, _ = parse_frontmatter(skill_md)
        if ok and fields.get("name") and fields.get("description"):
            has_fm = True
            fm_name = fields["name"]
        if not version and ok and fields.get("version"):
            version = fields["version"].lstrip("v")
        if not version:
            head = skill_md.read_text(encoding="utf-8", errors="ignore")[:3000]
            mv = re.search(r"^\s*version:\s*[\"']?([0-9]+\.[0-9]+[^\"'\n]*)", head, re.M)
            if mv:
                version = mv.group(1).strip()
            else:
                mv2 = re.search(r"版本[：:]\s*v?([0-9]+\.[0-9]+\.[0-9]+)", head)
                if mv2:
                    version = mv2.group(1).strip()
    return version, has_fm, fm_name


def compute_dir_fingerprint(skill_dir: Path) -> tuple[int, str, float]:
    """Return (file_count, content_hash_12, max_mtime) ignoring runtime/cache files."""
    files: dict[str, str] = {}
    max_mt = 0.0
    if not skill_dir.exists():
        return 0, "", 0.0
    for root, dirs, fnames in os.walk(skill_dir, followlinks=True):
        dirs[:] = [d for d in sorted(dirs) if d not in IGNORE_DIRS and not d.startswith(".")]
        for fn in sorted(fnames):
            if fn in IGNORE_FILES or fn.endswith(".pyc"):
                continue
            fp = Path(root) / fn
            if not fp.is_file():
                continue
            rel = str(fp.relative_to(skill_dir))
            st = fp.stat()
            if st.st_mtime > max_mt:
                max_mt = st.st_mtime
            files[rel] = hashlib.sha256(fp.read_bytes()).hexdigest()[:16]
    digest = hashlib.sha256(json.dumps(sorted(files.items())).encode("utf-8")).hexdigest()[:12]
    return len(files), digest, max_mt


def is_muse_native(skill_dir: Path) -> bool:
    if (skill_dir / ".write-lock").exists():
        return True
    for fn in ("SKILL.md", "skill.yaml"):
        fp = skill_dir / fn
        if fp.is_file():
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            if (MUSE_SI_KEY in txt and "managed: true" in txt) or "muse." in txt or MUSE_OPT_PREFIX in txt:
                return True
    return False


def scan_antigravity_skills(cfg: dict[str, Any]) -> dict[str, tuple[str, Path, bool]]:
    """Map skill_name -> (root_label, path, is_management_plugin)."""
    found: dict[str, tuple[str, Path, bool]] = {}
    ag = cfg.get("hosts", {}).get("antigravity", {})
    for label in ("skills", "plugin", "personal"):
        rstr = ag.get(label) or cfg.get("local_roots", {}).get(label)
        if not rstr:
            continue
        rpath = expand(rstr)
        if not rpath.is_dir():
            continue
        for item in sorted(rpath.iterdir()):
            if item.is_dir() and not item.name.startswith("."):
                found.setdefault(item.name, (label, item, False))
    for mp in ag.get("management_plugins", []):
        mpath = expand(mp)
        if not mpath.is_dir():
            continue
        plug_name = mpath.parent.name
        for item in sorted(mpath.iterdir()):
            if item.is_dir() and not item.name.startswith("."):
                found.setdefault(item.name, (plug_name, item, True))
    return found


def scan_codex_skills(cfg: dict[str, Any]) -> dict[str, Path]:
    cstr = cfg.get("hosts", {}).get("codex", {}).get("skills", "~/.codex/skills")
    cpath = expand(cstr)
    if not cpath.is_dir():
        return {}
    return {
        item.name: item
        for item in sorted(cpath.iterdir())
        if item.is_dir() and not item.name.startswith(".")
    }


def resolve_ag_match(
    skill_id: str,
    ag_map: dict[str, tuple[str, Path, bool]],
    cfg: dict[str, Any],
) -> tuple[str | None, str | None, Path | None, bool]:
    alias = cfg.get("alias_map", {}).get(skill_id)
    for cand in (skill_id, alias):
        if cand and cand in ag_map:
            loc, path, is_mgmt = ag_map[cand]
            return cand, loc, path, is_mgmt
    return None, None, None, False


def classify_codex_relation(
    skill_id: str,
    codex_dir: Path | None,
    ag_dir: Path | None,
    is_mgmt: bool,
    cfg: dict[str, Any],
) -> str:
    if codex_dir is None:
        return "MANAGED_IN_PLUGIN" if is_mgmt else "AG_ONLY"

    if not codex_dir.is_symlink():
        entries = [x for x in codex_dir.iterdir() if x.name != ".DS_Store"]
        if len(entries) == 0:
            return "EMPTY_DIR"

    if is_muse_native(codex_dir):
        return "MUSE_NATIVE"

    if codex_dir.is_symlink():
        if ag_dir is not None and codex_dir.resolve() == ag_dir.resolve():
            return "LINKED"
        return "SYMLINK_OTHER"

    if ag_dir is None:
        return "CODEX_ONLY"

    if is_mgmt or skill_id in set(cfg.get("management_migrated_ids", [])):
        return "MANAGED_IN_PLUGIN"

    protected = set(cfg.get("protected_forks", []))
    _, c_hash, c_mt = compute_dir_fingerprint(codex_dir)
    _, a_hash, a_mt = compute_dir_fingerprint(ag_dir)
    if c_hash == a_hash:
        return "IDENTICAL"

    c_ver, _, _ = parse_local_version(codex_dir)
    a_ver, _, _ = parse_local_version(ag_dir)
    c_sv = parse_semver(c_ver)
    a_sv = parse_semver(a_ver)

    if c_sv and a_sv:
        if c_sv < a_sv:
            return "CODEX_BEHIND"
        if c_sv > a_sv:
            return "AG_BEHIND"
        if skill_id not in protected and a_mt > c_mt + 60:
            return "CODEX_BEHIND"
        return "DIVERGED"

    if skill_id in protected:
        return "DIVERGED"
    if c_sv and not a_sv and c_mt > a_mt:
        return "AG_BEHIND"
    if a_sv and not c_sv and a_mt > c_mt:
        return "CODEX_BEHIND"
    return "DIVERGED"


def build_status_rows(cfg: dict[str, Any], stable_path: Path | None) -> list[dict[str, Any]]:
    ag_map = scan_antigravity_skills(cfg)
    codex_map = scan_codex_skills(cfg)
    stable_items: dict[str, dict[str, Any]] = {}
    if stable_path and stable_path.is_file():
        with stable_path.open("r", encoding="utf-8") as f:
            for item in json.load(f).get("skills", []):
                stable_items[item["id"]] = item

    mgmt_ids = set(cfg.get("management_migrated_ids", []))
    all_ids: list[str] = list(stable_items.keys())
    seen = set(all_ids)
    for cname in sorted(codex_map):
        if cname not in seen:
            all_ids.append(cname)
            seen.add(cname)

    # Also include non-management standalone/office/personal AG skills not yet covered
    reverse_alias = {v: k for k, v in cfg.get("alias_map", {}).items()}
    for ag_name, (_, _, is_mgmt) in sorted(ag_map.items()):
        if is_mgmt:
            continue
        mapped = reverse_alias.get(ag_name, ag_name)
        if mapped not in seen:
            all_ids.append(mapped)
            seen.add(mapped)

    rows: list[dict[str, Any]] = []
    for sid in all_ids:
        st_item = stable_items.get(sid, {})
        cat = st_item.get("category", "-")
        tier = st_item.get("compatibility", {}).get("tier", "-")
        d_ver = st_item.get("version", "-")
        _, ag_loc, ag_dir, is_mgmt = resolve_ag_match(sid, ag_map, cfg)
        a_ver = "-"
        if ag_dir:
            av, _, _ = parse_local_version(ag_dir)
            a_ver = av or "unver"
        codex_dir = codex_map.get(sid)
        c_ver = "-"
        if codex_dir:
            cv, _, _ = parse_local_version(codex_dir)
            c_ver = cv or "unver"
        sync_state = classify_codex_relation(sid, codex_dir, ag_dir, is_mgmt or sid in mgmt_ids, cfg)
        rows.append({
            "id": sid,
            "category": cat,
            "tier": tier,
            "drive_version": d_ver,
            "ag_location": ag_loc or "-",
            "ag_version": a_ver,
            "codex_version": c_ver,
            "codex_symlink": bool(codex_dir and codex_dir.is_symlink()),
            "sync_state": sync_state,
            "ag_path": str(ag_dir) if ag_dir else None,
            "codex_path": str(codex_dir) if codex_dir else None,
        })
    return rows


def cmd_status(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    stable_path = Path(args.stable) if args.stable else None
    rows = build_status_rows(cfg, stable_path)
    if args.category:
        rows = [r for r in rows if r["category"] == args.category]
    if args.installed_only:
        rows = [r for r in rows if r["ag_location"] != "-" or r["codex_path"] is not None]

    if args.json:
        print(json.dumps({"skills": rows}, ensure_ascii=False, indent=2))
        return 0

    print(f"{'SKILL_ID':<34} {'CAT':<8} {'TIER':<4} {'DRIVE':<18} {'AG':<24} {'CODEX':<10} {'SYNC_STATE'}")
    print("-" * 116)
    counts: dict[str, int] = {}
    for r in rows:
        ag_disp = f"{r['ag_location']}:{r['ag_version']}" if r["ag_location"] != "-" else "-"
        c_disp = f"@{r['codex_version']}" if r["codex_symlink"] else r["codex_version"]
        st = r["sync_state"]
        counts[st] = counts.get(st, 0) + 1
        print(f"{r['id']:<34} {r['category']:<8} {r['tier']:<4} {r['drive_version']:<18} {ag_disp:<24} {c_disp:<10} {st}")
    print("-" * 116)
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    print(f"Total={len(rows)} | {summary}")
    return 0


def run_lint(skill_dir: Path, strict: bool = False) -> dict[str, Any]:
    skill_dir = skill_dir.resolve()
    fails: list[str] = []
    warns: list[str] = []

    if not skill_dir.is_dir():
        return {"skill": skill_dir.name, "status": "FAIL", "fails": [f"Directory not found: {skill_dir}"], "warns": []}

    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        fails.append("Missing SKILL.md")
    else:
        raw_md = skill_md.read_text(encoding="utf-8", errors="ignore")
        char_len = len(raw_md)
        if char_len > 20000:
            fails.append(f"SKILL.md too long: {char_len} chars (>20000 limit)")
        elif char_len > 15000:
            warns.append(f"SKILL.md length warning: {char_len} chars (>15000)")

        ok, fields, _ = parse_frontmatter(skill_md)
        if not ok:
            fails.append("SKILL.md missing valid YAML frontmatter")
        else:
            if fields.get("name") != skill_dir.name:
                fails.append(f"Frontmatter name '{fields.get('name')}' != dir '{skill_dir.name}'")
            if not fields.get("description"):
                fails.append("Frontmatter description is empty")

        # Relative markdown link check
        for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", raw_md):
            target = m.group(1).strip().split("#")[0]
            if not target or target.startswith(("http://", "https://", "mailto:", "file://", "~/")):
                continue
            if not (skill_dir / target).exists():
                fails.append(f"Broken relative link in SKILL.md: {target}")

    vf = skill_dir / "VERSION"
    if not vf.is_file():
        msg = "Missing VERSION file"
        (fails if strict else warns).append(msg)
    else:
        vtxt = vf.read_text(encoding="utf-8", errors="ignore").strip()
        if not parse_semver(vtxt):
            fails.append(f"Invalid semver in VERSION: '{vtxt}'")

    for root, dirs, fnames in os.walk(skill_dir):
        rel_root = Path(root).relative_to(skill_dir)
        for d in list(dirs):
            if d in FORBIDDEN_DIR_NAMES:
                fails.append(f"Forbidden directory inside skill: {rel_root / d}")
        for fn in fnames:
            fp = Path(root) / fn
            rel_fp = str(fp.relative_to(skill_dir))
            low = fn.lower()
            if fn in FORBIDDEN_FILE_NAMES or low.endswith(FORBIDDEN_SUFFIXES):
                fails.append(f"Forbidden file inside skill: {rel_fp}")
                continue
            if low.endswith(".json") and any(k in low for k in FORBIDDEN_JSON_KEYWORDS):
                fails.append(f"Potential credential JSON inside skill: {rel_fp}")
                continue
            if fn.endswith(".py"):
                try:
                    py_compile.compile(str(fp), doraise=True)
                except py_compile.PyCompileError as exc:
                    fails.append(f"Python syntax error in {rel_fp}: {exc.msg}")
            if fn.endswith((".md", ".yaml", ".yml", ".py", ".sh", ".json")):
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                if fn.endswith((".md", ".yaml", ".yml")):
                    if (MUSE_SI_KEY in txt and "managed: true" in txt) or MUSE_OPT_PREFIX in txt:
                        fails.append(f"Muse managed runtime marker in {rel_fp}")
                if PERSONAL_PATH_PATTERN.search(txt):
                    fails.append(f"Hardcoded personal path in {rel_fp}")
                for rule_name, pat in SECRET_PATTERNS:
                    if pat.search(txt):
                        fails.append(f"Potential hardcoded secret ({rule_name}) in {rel_fp}")

    status = "FAIL" if fails else ("WARN" if warns else "PASS")
    return {"skill": skill_dir.name, "status": status, "fails": fails, "warns": warns}


def cmd_lint(args: argparse.Namespace) -> int:
    res = run_lint(Path(args.skill_dir), strict=args.strict)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"LINT {res['skill']}: {res['status']} (fails={len(res['fails'])}, warns={len(res['warns'])})")
        for w in res["warns"]:
            print(f"  WARN: {w}")
        for f in res["fails"]:
            print(f"  FAIL: {f}")
    return 0 if res["status"] != "FAIL" else 1


def cmd_pack(args: argparse.Namespace) -> int:
    skill_dir = Path(args.skill_dir).resolve()
    lint_res = run_lint(skill_dir, strict=True)
    if lint_res["status"] == "FAIL":
        print(f"BLOCKED by lint --strict for {skill_dir.name}:", file=sys.stderr)
        for f in lint_res["fails"]:
            print(f"  FAIL: {f}", file=sys.stderr)
        return 1

    ver = args.version or (skill_dir / "VERSION").read_text(encoding="utf-8").strip().lstrip("v")
    if not parse_semver(ver):
        print(f"ERROR: invalid version '{ver}'", file=sys.stderr)
        return 1

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    pkg_name = f"{skill_dir.name}-v{ver}.zip"
    zip_path = out_dir / pkg_name
    file_count = 0

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, fnames in os.walk(skill_dir):
            dirs[:] = [d for d in sorted(dirs) if d not in IGNORE_DIRS]
            for fn in sorted(fnames):
                if fn in IGNORE_FILES or fn.endswith(".pyc"):
                    continue
                fp = Path(root) / fn
                if not fp.is_file():
                    continue
                arcname = Path(skill_dir.name) / fp.relative_to(skill_dir)
                zf.write(fp, str(arcname))
                file_count += 1

    with zipfile.ZipFile(zip_path, "r") as zf:
        top_dirs = {n.split("/")[0] for n in zf.namelist() if "/" in n}
        if top_dirs != {skill_dir.name}:
            print(f"ERROR: invalid top-level dirs in zip: {top_dirs}", file=sys.stderr)
            return 1

    digest = sha256_file(zip_path)
    release_info = {
        "id": skill_dir.name,
        "install_dir": skill_dir.name,
        "version": ver,
        "package": pkg_name,
        "sha256": digest,
        "files_count": file_count,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "validation": "lint --strict + single top-level dir + zip integrity passed",
    }
    rel_path = out_dir / f"{skill_dir.name}-v{ver}.RELEASE.json"
    rel_path.write_text(json.dumps(release_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"PACKED {pkg_name} (sha256={digest}, files={file_count}) -> {rel_path}")
    return 0


def cmd_merge_registry(args: argparse.Namespace) -> int:
    stable_base = json.loads(Path(args.stable).read_text(encoding="utf-8"))
    registry_base = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    release = json.loads(Path(args.release).read_text(encoding="utf-8"))

    sid = release["id"]
    baseline_ids = {s["id"] for s in stable_base.get("skills", [])}
    baseline_reg_ids = {s["id"] for s in registry_base.get("skills", [])}
    if baseline_ids != baseline_reg_ids:
        print("ERROR: baseline stable.json and registry.json ID sets already differ", file=sys.stderr)
        return 1

    shared = {
        "id": sid,
        "install_dir": release["install_dir"],
        "version": release["version"],
        "package": release["package"],
        "sha256": release["sha256"],
        "drive_file_id": args.drive_file_id,
        "drive_file_url": f"https://drive.google.com/file/d/{args.drive_file_id}/view",
        "category": args.category,
        "source": args.source,
        "validation": release.get("validation", "lint --strict passed"),
        "compatibility": {
            "tier": args.tier,
            "basis": args.basis,
            "verified_on": ["antigravity"],
        },
    }

    def upsert(skills_list: list[dict[str, Any]], extra_desc: str | None) -> list[dict[str, Any]]:
        out = [dict(x) for x in skills_list]
        idx = next((i for i, x in enumerate(out) if x["id"] == sid), None)
        entry = dict(shared)
        if extra_desc is not None:
            entry["description"] = extra_desc
        if idx is None:
            out.append(entry)
        else:
            merged = dict(out[idx])
            merged.update(entry)
            out[idx] = merged
        return out

    desc = args.description or ""
    new_stable = dict(stable_base)
    new_stable["skills"] = upsert(stable_base.get("skills", []), desc)
    new_registry = dict(registry_base)
    new_registry["skills"] = upsert(registry_base.get("skills", []), None)

    # 4-point read-back consistency verification
    st_map = {x["id"]: x for x in new_stable["skills"]}
    rg_map = {x["id"]: x for x in new_registry["skills"]}
    if len(st_map) < len(baseline_ids) or not baseline_ids.issubset(st_map.keys()):
        print("ERROR: verification failed - baseline IDs lost", file=sys.stderr)
        return 1
    if set(st_map.keys()) != set(rg_map.keys()):
        print("ERROR: verification failed - stable vs registry ID mismatch", file=sys.stderr)
        return 1
    for check_key in ("id", "install_dir", "version", "package", "sha256", "drive_file_id", "category", "source", "compatibility", "validation"):
        if st_map[sid].get(check_key) != rg_map[sid].get(check_key):
            print(f"ERROR: verification failed - shared field '{check_key}' differs", file=sys.stderr)
            return 1
    for req in ("id", "version", "package", "sha256", "drive_file_id"):
        if not st_map[sid].get(req):
            print(f"ERROR: verification failed - empty required field '{req}'", file=sys.stderr)
            return 1

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "stable.json").write_text(json.dumps(new_stable, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "registry.json").write_text(json.dumps(new_registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"MERGED {sid} v{release['version']} into {out_dir}/stable.json and registry.json (4-point check PASS)")
    return 0


def link_single_skill(
    skill_id: str,
    cfg: dict[str, Any],
    codex_name: str | None = None,
    target_path_override: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    backup_ts: str | None = None,
) -> tuple[bool, str]:
    ag_map = scan_antigravity_skills(cfg)
    codex_root = expand(cfg.get("hosts", {}).get("codex", {}).get("skills", "~/.codex/skills"))
    cname = codex_name or skill_id
    codex_dir = codex_root / cname

    if target_path_override:
        canonical = target_path_override.expanduser().resolve()
        is_mgmt = False
    else:
        _, _, ag_dir, is_mgmt = resolve_ag_match(skill_id, ag_map, cfg)
        if ag_dir is None:
            return False, f"SKIP {cname}: canonical Antigravity directory not found"
        canonical = ag_dir.resolve()

    if not canonical.is_dir():
        return False, f"ERROR {cname}: canonical path does not exist: {canonical}"

    if codex_dir.is_symlink() and codex_dir.resolve() == canonical:
        return True, f"ALREADY_LINKED {cname} -> {canonical}"

    protected = set(cfg.get("protected_forks", []))
    mgmt_ids = set(cfg.get("management_migrated_ids", []))

    if codex_dir.exists() or codex_dir.is_symlink():
        state = classify_codex_relation(skill_id, codex_dir, canonical, is_mgmt or skill_id in mgmt_ids, cfg)
        if not force:
            if skill_id in protected:
                return False, f"BLOCKED {cname}: in protected_forks (state={state}); pass --force to override"
            if state in ("DIVERGED", "AG_BEHIND", "MUSE_NATIVE", "MANAGED_IN_PLUGIN"):
                return False, f"BLOCKED {cname}: state={state}; pass --force to override"

    if dry_run:
        action = "REPLACE_WITH_SYMLINK" if (codex_dir.exists() or codex_dir.is_symlink()) else "CREATE_SYMLINK"
        return True, f"DRY_RUN {action}: {codex_dir} -> {canonical}"

    codex_root.mkdir(parents=True, exist_ok=True)
    if codex_dir.exists() or codex_dir.is_symlink():
        ts = backup_ts or datetime.now().strftime("%Y%m%d-%H%M%S")
        bdir = expand(cfg.get("codex_backup_dir", "~/.gemini/config/.backups/codex-skills")) / ts
        bdir.mkdir(parents=True, exist_ok=True)
        bdst = bdir / codex_dir.name
        if codex_dir.is_symlink():
            codex_dir.unlink()
        else:
            shutil.copytree(codex_dir, bdst, symlinks=True)
            shutil.rmtree(codex_dir)

    codex_dir.symlink_to(canonical)
    return True, f"LINKED {codex_dir} -> {canonical}"


def cmd_link(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    if args.batch_safe:
        rows = build_status_rows(cfg, None)
        protected = set(cfg.get("protected_forks", []))
        mgmt_ids = set(cfg.get("management_migrated_ids", []))
        candidates = [
            r for r in rows
            if r["sync_state"] in ("IDENTICAL", "CODEX_BEHIND")
            and r["id"] not in protected
            and r["id"] not in mgmt_ids
        ]
        if not candidates:
            print("No safe batch-link candidates found.")
            return 0
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        failures = 0
        for r in candidates:
            ok, msg = link_single_skill(r["id"], cfg, dry_run=args.dry_run, backup_ts=ts)
            print(msg)
            if not ok:
                failures += 1
        return 0 if failures == 0 else 1

    if not args.skill:
        print("ERROR: specify --skill <id> or --batch-safe", file=sys.stderr)
        return 1
    target = Path(args.target_path) if args.target_path else None
    ok, msg = link_single_skill(
        args.skill,
        cfg,
        codex_name=args.codex_name,
        target_path_override=target,
        force=args.force,
        dry_run=args.dry_run,
    )
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 2


def ensure_frontmatter(skill_dir: Path, expected_name: str, fallback_desc: str) -> None:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        raise RuntimeError(f"Missing SKILL.md in {skill_dir}")
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.S)
    if m:
        fm = m.group(1)
        if re.search(r"^name:\s*.+$", fm, re.M):
            new_fm = re.sub(r"^name:\s*.+$", f"name: {expected_name}", fm, count=1, flags=re.M)
        else:
            new_fm = f"name: {expected_name}\n{fm}"
        if not re.search(r"^description:\s*.+$", new_fm, re.M):
            new_fm += f"\ndescription: {json.dumps(fallback_desc, ensure_ascii=False)}"
        updated = f"---\n{new_fm.strip()}\n---\n\n{text[m.end():].lstrip()}"
    else:
        desc_line = json.dumps(fallback_desc or expected_name, ensure_ascii=False)
        updated = f"---\nname: {expected_name}\ndescription: {desc_line}\n---\n\n{text.lstrip()}"
    skill_md.write_text(updated, encoding="utf-8")


def cmd_install(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    stable = json.loads(Path(args.stable).read_text(encoding="utf-8"))
    entry = next((s for s in stable.get("skills", []) if s["id"] == args.id), None)
    if not entry:
        print(f"ERROR: skill '{args.id}' not found in {args.stable}", file=sys.stderr)
        return 1

    tier = entry.get("compatibility", {}).get("tier", "L1")
    if tier == "L3" and not args.allow_l3:
        print(f"BLOCKED: '{args.id}' is tier L3 (channel-bound). Re-run with --allow-l3 to install.", file=sys.stderr)
        return 2

    if args.id in set(cfg.get("protected_forks", [])) and not args.allow_fork:
        print(f"BLOCKED: '{args.id}' is a protected local fork. Re-run with --allow-fork to overwrite.", file=sys.stderr)
        return 2

    zip_path = Path(args.zip).resolve()
    actual_sha = sha256_file(zip_path)
    expected_sha = entry.get("sha256", "")
    if expected_sha and actual_sha != expected_sha:
        print(f"SHA256 MISMATCH for {args.id}: got {actual_sha}, expected {expected_sha}", file=sys.stderr)
        return 1

    ag_map = scan_antigravity_skills(cfg)
    _, existing_loc, existing_dir, _ = resolve_ag_match(args.id, ag_map, cfg)
    default_root = "personal" if entry.get("category") == "personal" and "personal" in cfg.get("local_roots", {}) else "skills"
    target_root_key = args.target or (existing_loc if existing_loc in cfg.get("local_roots", {}) else default_root)
    target_root = expand(cfg["local_roots"][target_root_key])
    target_root.mkdir(parents=True, exist_ok=True)
    target_dir = existing_dir if (existing_dir and not args.target) else (target_root / entry["install_dir"])

    with tempfile.TemporaryDirectory(prefix="skill-sync-") as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp_path)
        top_dirs = [p for p in tmp_path.iterdir() if p.is_dir() and p.name != "__MACOSX"]
        if len(top_dirs) != 1:
            print(f"ERROR: expected single top-level directory in zip, found {[p.name for p in top_dirs]}", file=sys.stderr)
            return 1
        src_dir = top_dirs[0]

        if target_dir.exists():
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            bdir = expand(cfg["backup_dir"]) / ts
            bdir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(target_dir, bdir / target_dir.name, symlinks=True)

            preserved: dict[str, Path] = {}
            for rel in cfg.get("preserve_paths", []):
                p = target_dir / rel
                if p.exists():
                    keep = tmp_path / "_preserve" / rel
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    if p.is_dir():
                        shutil.copytree(p, keep, symlinks=True)
                    else:
                        shutil.copy2(p, keep)
                    preserved[rel] = keep

            shutil.rmtree(target_dir)
            shutil.copytree(src_dir, target_dir, symlinks=True)
            for rel, keep in preserved.items():
                dst = target_dir / rel
                if dst.exists():
                    continue
                if keep.is_dir():
                    shutil.copytree(keep, dst, symlinks=True)
                else:
                    shutil.copy2(keep, dst)
        else:
            shutil.copytree(src_dir, target_dir, symlinks=True)

    ensure_frontmatter(target_dir, target_dir.name, entry.get("description", ""))

    state_path = expand(cfg["state_file"])
    state = load_state(state_path)
    state.setdefault("skills", {})[args.id] = {
        "version": entry["version"],
        "sha256": actual_sha,
        "package": entry["package"],
        "target_root": target_root_key,
        "install_path": str(target_dir),
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }
    save_state(state_path, state)
    print(f"INSTALLED {args.id} v{entry['version']} -> {target_dir} (sha256 verified)")

    if args.host in ("codex", "all"):
        ok, msg = link_single_skill(args.id, cfg, target_path_override=target_dir, force=args.allow_fork)
        print(msg)
        if not ok:
            return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Cross-platform Skill Manager (Antigravity / Codex / Drive)")
    parser.add_argument("--config", help="Optional override path to config.json")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_stat = sub.add_parser("status", help="Compare Drive, Antigravity, and Codex skills")
    p_stat.add_argument("--stable", help="Path to downloaded stable.json")
    p_stat.add_argument("--category", choices=["team", "personal", "shared"], help="Filter by category")
    p_stat.add_argument("--installed-only", action="store_true", help="Only show locally installed skills")
    p_stat.add_argument("--json", action="store_true", help="Output JSON")

    p_lint = sub.add_parser("lint", help="Validate skill structure, frontmatter, syntax, and security")
    p_lint.add_argument("skill_dir", help="Path to skill directory")
    p_lint.add_argument("--strict", action="store_true", help="Treat missing VERSION as FAIL")
    p_lint.add_argument("--json", action="store_true", help="Output JSON")

    p_pack = sub.add_parser("pack", help="Lint, package ZIP, and generate RELEASE.json")
    p_pack.add_argument("skill_dir", help="Path to skill directory")
    p_pack.add_argument("--out", required=True, help="Output directory")
    p_pack.add_argument("--version", help="Override version")

    p_merge = sub.add_parser("merge-registry", help="Atomic single-entry merge into stable.json & registry.json")
    p_merge.add_argument("--stable", required=True)
    p_merge.add_argument("--registry", required=True)
    p_merge.add_argument("--release", required=True)
    p_merge.add_argument("--drive-file-id", required=True)
    p_merge.add_argument("--category", choices=["team", "personal", "shared"], required=True)
    p_merge.add_argument("--tier", choices=["L1", "L2", "L3"], required=True)
    p_merge.add_argument("--basis", required=True)
    p_merge.add_argument("--out-dir", required=True)
    p_merge.add_argument("--source", choices=["local", "antigravity"], default="local")
    p_merge.add_argument("--description", help="Optional description override for stable.json")

    p_link = sub.add_parser("link", help="Create same-machine single-source symlink to Codex")
    p_link.add_argument("--skill", help="Skill id to link")
    p_link.add_argument("--codex-name", help="Target name inside ~/.codex/skills")
    p_link.add_argument("--target-path", help="Explicit canonical directory path")
    p_link.add_argument("--batch-safe", action="store_true", help="Batch-link safe non-forked skills")
    p_link.add_argument("--force", action="store_true", help="Override fork/divergence guard")
    p_link.add_argument("--dry-run", action="store_true", help="Preview without modifying filesystem")

    p_inst = sub.add_parser("install", help="Verify sha256 and install/update a skill from zip")
    p_inst.add_argument("--stable", required=True, help="Path to downloaded stable.json")
    p_inst.add_argument("--id", required=True, help="Skill id in stable.json")
    p_inst.add_argument("--zip", required=True, help="Path to downloaded zip")
    p_inst.add_argument("--host", choices=["antigravity", "codex", "all"], default="antigravity")
    p_inst.add_argument("--target", choices=["skills", "plugin", "personal"], help="Override target root")
    p_inst.add_argument("--allow-fork", action="store_true", help="Allow overwriting a protected local fork")
    p_inst.add_argument("--allow-l3", action="store_true", help="Allow installing tier L3 skill")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "status": cmd_status,
        "lint": cmd_lint,
        "pack": cmd_pack,
        "merge-registry": cmd_merge_registry,
        "link": cmd_link,
        "install": cmd_install,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
