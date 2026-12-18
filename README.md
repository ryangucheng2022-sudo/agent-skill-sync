# agent-skill-sync

[中文文档](README.zh-CN.md)

Cross-platform **AI Agent Skill Governance & Same-Machine Symlink Synchronizer** (`v2.0.0`, zero external dependencies — Python 3 standard library only).

Manage the full lifecycle across **Git Source-of-Truth (`SSOT`) → Artifact Registry (`stable.json` & `registry.json` on Drive/object store) → Multiple Local AI Hosts (`Antigravity` / `Codex`)** with strict pre-publish security linting, atomic dual-registry merging, SHA-256 verified installs, and fork/drift protection.

## Core Capabilities

1. **Multi-Host Panoramic Status (`status`)**: Detects `LINKED`, `IDENTICAL`, `CODEX_BEHIND`, `AG_BEHIND`, `DIVERGED`, `MUSE_NATIVE`, `MANAGED_IN_PLUGIN`, and `EMPTY_DIR`.
2. **Same-Machine Single-Source Symlinking (`link`)**: Eliminates drift between `~/.gemini/config/` (Antigravity) and `~/.codex/skills/` (Codex), backing up displaced directories automatically and blocking `protected_forks` / `DIVERGED` skills unless `--force` is passed.
3. **Pre-Publish Security & Quality Linting (`lint --strict`)**: Blocks `auth/`, `.env`, `logs/`, `.write-lock`, `tests/`, hardcoded secrets (`sk-...`, `Bearer ...`), personal absolute paths (`/Users/...`), oversized `SKILL.md`, broken relative links, and Python syntax errors.
4. **Deterministic Packaging (`pack`)**: Produces single-top-dir `<skill>-v<version>.zip` + `<skill>-v<version>.RELEASE.json` with SHA-256 digests.
5. **Atomic Dual-Registry Merge (`merge-registry`)**: Safely updates a single skill entry across `stable.json` and `registry.json` without clobbering other teams' entries, verified with 4 consistency invariants.
6. **SHA-256 Verified Install (`install`)**: Enforces checksum verification, blocks `L3` channel-bound skills unless `--allow-l3`, and preserves local `auth/`, `.env`, and `logs/`.

## Quick Start

```bash
# 1. Configure Drive/registry IDs (placeholder template included)
cp skills/agent-skill-sync/config.example.json skills/agent-skill-sync/config.json

# 2. Run strict pre-publish lint gate
python3 skills/agent-skill-sync/scripts/skill_manager.py lint skills/agent-skill-sync --strict

# 3. Pack ZIP + RELEASE.json
python3 skills/agent-skill-sync/scripts/skill_manager.py pack skills/agent-skill-sync --out ./dist

# 4. Dry-run safe same-machine symlinks
python3 skills/agent-skill-sync/scripts/skill_manager.py link --batch-safe --dry-run

# 5. Run unit tests (Python 3.10+, stdlib only)
python3 -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE).
