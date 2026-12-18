---
name: agent-skill-sync
description: >-
  跨平台技能管理与同步工具。当用户需要检查远端注册表（如 Google Drive）、Antigravity 与 Codex 之间的技能版本差异、执行同机单源软链同步、对技能包做脱敏与规范门禁检查（lint）、打包制品并合并更新双注册表，或按 SHA-256 校验安装/升级技能时使用。
metadata:
  author: "ryan.song"
  repository: "https://github.com/ryangucheng2022-sudo/agent-skill-sync"
---

# 跨平台技能管理器（`agent-skill-sync` v2.0.0）

统一管理 **Git 源码真源（SSOT）→ 共享发布中心（`stable.json` / `registry.json`）→ 本机多 AI 宿主（Antigravity / Codex）** 的全链路同步、安全门禁与同机单源软链。

- **主 CLI**：`scripts/skill_manager.py`（零外部依赖，Python 3 标准库实现）
- **兼容入口**：`scripts/sync_skills.py`（向后兼容旧版 `status` / `install` 调用）
- **配置文件**：`config.json`（参考模板 `config.example.json`）

---

## 一、核心命令路由

### 1. 多端全景状态对账（只读）
```bash
# 先拉取最新 stable.json（如有需要）
gdrive readonly download <STABLE_INDEX_FILE_ID> --out /tmp/skill-stable.json

# 对比远端注册表 / Antigravity / Codex 状态
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py status --stable /tmp/skill-stable.json
```
支持过滤与机读输出：`--category team|personal`、`--installed-only`、`--json`。

### 2. 同机单源软链（Antigravity ↔ Codex）
执行软链或判断分叉策略前，按需读取 `references/compatibility-matrix.md`。
```bash
# 预览安全批量软链（仅处理 IDENTICAL / CODEX_BEHIND，自动跳过分叉与迁移项）
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py link --batch-safe --dry-run

# 执行安全批量软链（自动备份原 Codex 目录）
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py link --batch-safe

# 定向软链单个技能（若为分叉技能需显式确认后加 --force）
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py link --skill <skill_id>
```

### 3. 校验安装 / 升级（确认后执行）
```bash
gdrive readonly download <drive_file_id> --out /tmp/<package>.zip
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py install \
  --stable /tmp/skill-stable.json \
  --id <skill_id> \
  --zip /tmp/<package>.zip \
  --host all
```
- `--host` 可选 `antigravity`（默认）、`codex`、`all`（安装后自动建立 Codex 软链）。
- L3 通道绑定技能默认拦截，须显式加 `--allow-l3`；受保护分叉须加 `--allow-fork`。
- 升级时自动备份旧目录至 `~/.gemini/config/.backups/skills/` 并保留 `auth/`、`.env`、`logs/`。

### 4. 发前门禁、打包与注册表合并（发布链路）
执行发布流程前，实时读取 `references/publish-protocol.md`。
```bash
# 严格门禁检查（frontmatter、体积、语法、相对链接、敏感信息与个人路径扫描）
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py lint <skill_dir> --strict

# 打包单一顶层目录 ZIP 并生成 .RELEASE.json
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py pack <skill_dir> --out ./dist

# 拉取最新双索引后做单条目增量合并与四项一致性校验（写本地 --out-dir，不直接改远端）
python3 ~/.gemini/config/skills/agent-skill-sync/scripts/skill_manager.py merge-registry \
  --stable /tmp/skill-stable.json \
  --registry /tmp/skill-registry.json \
  --release ./dist/<skill>-v<ver>.RELEASE.json \
  --drive-file-id <uploaded_zip_id> \
  --category team \
  --tier L2 \
  --basis "说明依据" \
  --out-dir /tmp/reg-out
```
远端上传或更新（如 `gdrive mutate`）必须经用户确认后执行。

---

## 二、交付自检清单（完成后逐项核对）

- [ ] **隐私与安全**：打包或同步目标内不存在 `auth/`、`.env`、`logs/`、`.write-lock`、`tests/`、硬编码密钥或个人绝对路径。
- [ ] **分叉保护**：未在未经确认的情况下覆盖 `DIVERGED`、`AG_BEHIND` 或 `protected_forks` 技能。
- [ ] **L3 隔离**：未在未显式授权 `--allow-l3` 时将 L3 通道绑定技能强行同步到非原属宿主。
- [ ] **诚实交付**：未完成远端上传与回读校验前，绝不声称已发布到注册表；实际执行与未执行项均如实报告。
