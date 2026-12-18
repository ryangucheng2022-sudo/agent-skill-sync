#!/usr/bin/env python3
"""Unit tests for skills/agent-skill-sync/scripts/skill_manager.py."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "agent-skill-sync" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import skill_manager as sm  # noqa: E402


def make_skill(
    root: Path,
    name: str,
    version: str = "1.0.0",
    fm_name: str | None = None,
    desc: str = "Trigger when user asks for demo.",
    body: str = "# Demo Skill\n\nUse this skill.\n",
) -> Path:
    sdir = root / name
    sdir.mkdir(parents=True, exist_ok=True)
    actual_fm_name = fm_name if fm_name is not None else name
    (sdir / "SKILL.md").write_text(
        f"---\nname: {actual_fm_name}\ndescription: {desc}\n---\n\n{body}",
        encoding="utf-8",
    )
    if version:
        (sdir / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    return sdir


class TestSkillManager(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def make_test_config(self) -> tuple[Path, dict[str, Path]]:
        ag_skills = self.tmp / "ag" / "skills"
        ag_office = self.tmp / "ag" / "plugins" / "team-office" / "skills"
        ag_personal = self.tmp / "ag" / "plugins" / "personal" / "skills"
        ag_mgmt = self.tmp / "ag" / "plugins" / "team-analytics" / "skills"
        codex_skills = self.tmp / "codex" / "skills"
        for d in (ag_skills, ag_office, ag_personal, ag_mgmt, codex_skills):
            d.mkdir(parents=True, exist_ok=True)

        cfg = {
            "hosts": {
                "antigravity": {
                    "skills": str(ag_skills),
                    "plugin": str(ag_office),
                    "personal": str(ag_personal),
                    "management_plugins": [str(ag_mgmt)],
                },
                "codex": {"skills": str(codex_skills)},
            },
            "local_roots": {
                "skills": str(ag_skills),
                "plugin": str(ag_office),
                "personal": str(ag_personal),
            },
            "state_file": str(self.tmp / "skill-sync-state.json"),
            "backup_dir": str(self.tmp / "backups" / "skills"),
            "codex_backup_dir": str(self.tmp / "backups" / "codex-skills"),
            "preserve_paths": ["auth", ".env", "logs"],
            "alias_map": {
                "legacy-financial-monitor": "peer-financial-benchmark",
            },
            "management_migrated_ids": ["legacy-financial-monitor"],
            "protected_forks": ["protected-ppt-template"],
        }
        cfg_path = self.tmp / "config.json"
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        return cfg_path, {
            "ag_skills": ag_skills,
            "ag_office": ag_office,
            "ag_personal": ag_personal,
            "ag_mgmt": ag_mgmt,
            "codex_skills": codex_skills,
        }

    # 1. Lint tests
    def test_lint_pass_and_failure_gates(self) -> None:
        good = make_skill(self.tmp / "src", "good-skill")
        res = sm.run_lint(good, strict=True)
        self.assertEqual(res["status"], "PASS", res)

        # Frontmatter name mismatch
        bad_name = make_skill(self.tmp / "src", "bad-name", fm_name="other-name")
        res = sm.run_lint(bad_name, strict=True)
        self.assertEqual(res["status"], "FAIL")
        self.assertTrue(any("Frontmatter name" in f for f in res["fails"]))

        # Oversized SKILL.md (> 20000 chars)
        big = make_skill(self.tmp / "src", "big-skill", body="x" * 20500)
        res = sm.run_lint(big, strict=True)
        self.assertEqual(res["status"], "FAIL")
        self.assertTrue(any("too long" in f for f in res["fails"]))

        # Forbidden auth/ and .env
        sec = make_skill(self.tmp / "src", "sec-skill")
        (sec / "auth").mkdir()
        (sec / ".env").write_text("TOKEN=123\n", encoding="utf-8")
        res = sm.run_lint(sec, strict=True)
        self.assertEqual(res["status"], "FAIL")
        self.assertTrue(any("auth" in f for f in res["fails"]))
        self.assertTrue(any(".env" in f for f in res["fails"]))

        # Muse .write-lock and skill_improvement: managed: true
        muse = make_skill(self.tmp / "src", "muse-skill")
        (muse / ".write-lock").write_text("", encoding="utf-8")
        (muse / "skill.yaml").write_text("skill_improvement:\n  managed: true\n", encoding="utf-8")
        res = sm.run_lint(muse, strict=True)
        self.assertEqual(res["status"], "FAIL")
        self.assertTrue(any(".write-lock" in f for f in res["fails"]))
        self.assertTrue(any("Muse managed" in f for f in res["fails"]))

        # Hardcoded personal path
        p_path = make_skill(self.tmp / "src", "path-skill", body="See /Users/someone/Documents/secret.md\n")
        res = sm.run_lint(p_path, strict=True)
        self.assertEqual(res["status"], "FAIL")
        self.assertTrue(any("Hardcoded personal path" in f for f in res["fails"]))

        # Python syntax error
        py_err = make_skill(self.tmp / "src", "py-err-skill")
        (py_err / "scripts").mkdir()
        (py_err / "scripts" / "broken.py").write_text("def bad(:\n", encoding="utf-8")
        res = sm.run_lint(py_err, strict=True)
        self.assertEqual(res["status"], "FAIL")
        self.assertTrue(any("Python syntax error" in f for f in res["fails"]))

    # 2. Pack tests
    def test_pack_creates_single_top_dir_zip_and_release_json(self) -> None:
        sk = make_skill(self.tmp / "src", "demo-pack", version="1.2.3")
        (sk / "__pycache__").mkdir()
        (sk / "__pycache__" / "x.cpython-312.pyc").write_bytes(b"pyc")
        (sk / ".DS_Store").write_bytes(b"ds")

        out_dir = self.tmp / "dist"
        rc = sm.main(["pack", str(sk), "--out", str(out_dir)])
        self.assertEqual(rc, 0)

        zip_path = out_dir / "demo-pack-v1.2.3.zip"
        rel_path = out_dir / "demo-pack-v1.2.3.RELEASE.json"
        self.assertTrue(zip_path.is_file())
        self.assertTrue(rel_path.is_file())

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            self.assertEqual({n.split("/")[0] for n in names}, {"demo-pack"})
            self.assertFalse(any("__pycache__" in n or ".DS_Store" in n for n in names))

        rel = json.loads(rel_path.read_text(encoding="utf-8"))
        self.assertEqual(rel["sha256"], sm.sha256_file(zip_path))
        self.assertEqual(rel["version"], "1.2.3")

    # 3. Merge-registry tests
    def test_merge_registry_preserves_other_entries_and_matches_shared_fields(self) -> None:
        other_entry = {
            "id": "existing-other",
            "install_dir": "existing-other",
            "version": "1.0.0",
            "package": "existing-other-v1.0.0.zip",
            "sha256": "abc",
            "drive_file_id": "id1",
            "category": "team",
            "source": "muse",
            "validation": "passed",
            "compatibility": {"tier": "L1", "basis": "doc", "verified_on": ["antigravity"]},
            "custom_note": "must-not-be-lost",
        }
        stable_path = self.tmp / "stable.json"
        registry_path = self.tmp / "registry.json"
        stable_path.write_text(json.dumps({"channel": "stable", "skills": [dict(other_entry, description="keep")]}), encoding="utf-8")
        registry_path.write_text(json.dumps({"channel": "stable", "skills": [other_entry]}), encoding="utf-8")

        rel_path = self.tmp / "new-skill-v1.0.0.RELEASE.json"
        rel_path.write_text(
            json.dumps({
                "id": "new-skill",
                "install_dir": "new-skill",
                "version": "1.0.0",
                "package": "new-skill-v1.0.0.zip",
                "sha256": "def456",
                "validation": "lint --strict passed",
            }),
            encoding="utf-8",
        )
        out_dir = self.tmp / "reg_out"
        rc = sm.main([
            "merge-registry",
            "--stable", str(stable_path),
            "--registry", str(registry_path),
            "--release", str(rel_path),
            "--drive-file-id", "drv123",
            "--category", "personal",
            "--tier", "L2",
            "--basis", "cli tool",
            "--out-dir", str(out_dir),
            "--description", "New skill desc",
        ])
        self.assertEqual(rc, 0)

        merged_st = json.loads((out_dir / "stable.json").read_text(encoding="utf-8"))
        merged_rg = json.loads((out_dir / "registry.json").read_text(encoding="utf-8"))
        self.assertEqual(len(merged_st["skills"]), 2)
        self.assertEqual(len(merged_rg["skills"]), 2)

        st_other = next(x for x in merged_st["skills"] if x["id"] == "existing-other")
        self.assertEqual(st_other["custom_note"], "must-not-be-lost")

        st_new = next(x for x in merged_st["skills"] if x["id"] == "new-skill")
        rg_new = next(x for x in merged_rg["skills"] if x["id"] == "new-skill")
        for k in ("id", "version", "package", "sha256", "drive_file_id", "category", "compatibility"):
            self.assertEqual(st_new[k], rg_new[k])

    # 4. Link tests
    def test_link_backups_and_blocks_diverged_without_force(self) -> None:
        cfg_path, dirs = self.make_test_config()
        ag_same = make_skill(dirs["ag_office"], "same-skill", version="1.0.0")
        make_skill(dirs["codex_skills"], "same-skill", version="1.0.0")

        # Safe link should succeed and back up Codex copy
        rc = sm.main(["--config", str(cfg_path), "link", "--skill", "same-skill"])
        self.assertEqual(rc, 0)
        codex_same = dirs["codex_skills"] / "same-skill"
        self.assertTrue(codex_same.is_symlink())
        self.assertEqual(codex_same.resolve(), ag_same.resolve())
        self.assertTrue((self.tmp / "backups" / "codex-skills").exists())

        # Re-linking is idempotent
        rc2 = sm.main(["--config", str(cfg_path), "link", "--skill", "same-skill"])
        self.assertEqual(rc2, 0)

        # Diverged / protected fork must block without --force
        make_skill(dirs["ag_office"], "protected-ppt-template", version="1.8.0")
        make_skill(dirs["codex_skills"], "protected-ppt-template", version="1.7.2")
        rc_blk = sm.main(["--config", str(cfg_path), "link", "--skill", "protected-ppt-template"])
        self.assertNotEqual(rc_blk, 0)
        self.assertFalse((dirs["codex_skills"] / "protected-ppt-template").is_symlink())

        rc_frc = sm.main(["--config", str(cfg_path), "link", "--skill", "protected-ppt-template", "--force"])
        self.assertEqual(rc_frc, 0)
        self.assertTrue((dirs["codex_skills"] / "protected-ppt-template").is_symlink())

    # 5. Install tests
    def test_install_gates_sha_l3_fork_and_preserves_auth(self) -> None:
        cfg_path, dirs = self.make_test_config()

        # Prepare a skill zip
        pkg_src = make_skill(self.tmp / "pkg_src", "my-tool", version="1.1.0")
        zip_path = self.tmp / "my-tool-v1.1.0.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for p in pkg_src.rglob("*"):
                if p.is_file():
                    zf.write(p, f"my-tool/{p.relative_to(pkg_src)}")
        sha = sm.sha256_file(zip_path)

        # Existing installation with auth/ and .env
        old_dir = make_skill(dirs["ag_skills"], "my-tool", version="1.0.0")
        (old_dir / "auth").mkdir()
        (old_dir / "auth" / "secret.json").write_text("{}", encoding="utf-8")
        (old_dir / ".env").write_text("KEY=VAL\n", encoding="utf-8")

        stable_path = self.tmp / "stable.json"
        stable_path.write_text(json.dumps({
            "skills": [
                {
                    "id": "my-tool",
                    "install_dir": "my-tool",
                    "version": "1.1.0",
                    "package": "my-tool-v1.1.0.zip",
                    "sha256": sha,
                    "category": "team",
                    "description": "Trigger demo",
                    "compatibility": {"tier": "L3", "basis": "browser session"},
                }
            ]
        }), encoding="utf-8")

        # L3 blocked without --allow-l3
        rc_l3 = sm.main(["--config", str(cfg_path), "install", "--stable", str(stable_path), "--id", "my-tool", "--zip", str(zip_path)])
        self.assertEqual(rc_l3, 2)

        # SHA mismatch blocked
        bad_zip = self.tmp / "bad.zip"
        bad_zip.write_bytes(b"not-valid")
        rc_sha = sm.main(["--config", str(cfg_path), "install", "--stable", str(stable_path), "--id", "my-tool", "--zip", str(bad_zip), "--allow-l3"])
        self.assertEqual(rc_sha, 1)

        # Install with --allow-l3 --host all succeeds and preserves auth/.env + symlinks Codex
        rc_ok = sm.main([
            "--config", str(cfg_path), "install",
            "--stable", str(stable_path), "--id", "my-tool", "--zip", str(zip_path),
            "--allow-l3", "--host", "all",
        ])
        self.assertEqual(rc_ok, 0)
        self.assertTrue((dirs["ag_skills"] / "my-tool" / "auth" / "secret.json").is_file())
        self.assertTrue((dirs["ag_skills"] / "my-tool" / ".env").is_file())
        self.assertTrue((dirs["codex_skills"] / "my-tool").is_symlink())

    # 6. Status classification tests
    def test_status_detects_all_states(self) -> None:
        cfg_path, dirs = self.make_test_config()
        cfg = sm.load_config(cfg_path)

        # LINKED
        ag_linked = make_skill(dirs["ag_skills"], "sk-linked", version="1.0.0")
        (dirs["codex_skills"] / "sk-linked").symlink_to(ag_linked)

        # IDENTICAL
        make_skill(dirs["ag_office"], "sk-ident", version="1.0.0")
        make_skill(dirs["codex_skills"], "sk-ident", version="1.0.0")

        # CODEX_BEHIND
        make_skill(dirs["ag_office"], "sk-behind", version="1.2.0")
        make_skill(dirs["codex_skills"], "sk-behind", version="1.0.0")

        # DIVERGED
        make_skill(dirs["ag_office"], "sk-div", version="1.0.0", body="AG body\n")
        make_skill(dirs["codex_skills"], "sk-div", version="1.0.0", body="Codex body\n")
        # Ensure mtime diff doesn't accidentally classify as behind
        now = time.time()
        os.utime(dirs["ag_office"] / "sk-div" / "SKILL.md", (now, now))
        os.utime(dirs["codex_skills"] / "sk-div" / "SKILL.md", (now, now))

        # MUSE_NATIVE
        muse = make_skill(dirs["codex_skills"], "sk-muse", version="1.0.0")
        (muse / ".write-lock").write_text("", encoding="utf-8")

        # EMPTY_DIR
        (dirs["codex_skills"] / "sk-empty").mkdir()

        # MANAGED_IN_PLUGIN
        make_skill(dirs["ag_mgmt"], "peer-financial-benchmark", version="2.10.0")
        make_skill(dirs["codex_skills"], "legacy-financial-monitor", version="2.10.0")

        rows = {r["id"]: r["sync_state"] for r in sm.build_status_rows(cfg, None)}
        self.assertEqual(rows["sk-linked"], "LINKED")
        self.assertEqual(rows["sk-ident"], "IDENTICAL")
        self.assertEqual(rows["sk-behind"], "CODEX_BEHIND")
        self.assertEqual(rows["sk-div"], "DIVERGED")
        self.assertEqual(rows["sk-muse"], "MUSE_NATIVE")
        self.assertEqual(rows["sk-empty"], "EMPTY_DIR")
        self.assertEqual(rows["legacy-financial-monitor"], "MANAGED_IN_PLUGIN")


if __name__ == "__main__":
    unittest.main()
