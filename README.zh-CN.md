# agent-skill-sync

[English](README.md)

跨平台 **AI Agent Skill 治理、安全门禁与同机单源软链同步器**（`v2.0.0`，纯 Python 3 标准库实现，零第三方依赖）。

统一打通 **Git 源码真源（SSOT）→ 跨机发布中心（`stable.json` + `registry.json`）→ 同机多 AI 宿主（Antigravity / Codex）** 的全链路同步、发前安全扫描与受控安装升级。

## 核心能力

1. **多端全景状态对账（`status`）**：自动识别 `LINKED`、`IDENTICAL`、`CODEX_BEHIND`、`AG_BEHIND`、`DIVERGED`、`MUSE_NATIVE`、`MANAGED_IN_PLUGIN` 与 `EMPTY_DIR`。
2. **同机单源软链（`link`）**：消除 Antigravity（`~/.gemini/config/`）与 Codex（`~/.codex/skills/`）之间的双份漂移；替换前自动备份，默认拦截分叉与受保护技能（需显式 `--force`）。
3. **发前安全与规范门禁（`lint --strict`）**：拦截 `auth/`、`.env`、`logs/`、`.write-lock`、`tests/`、硬编码密钥、个人绝对路径、超大 `SKILL.md`、断链与 Python 语法错误。
4. **规范打包（`pack`）**：生成单一顶层目录 `<skill>-v<ver>.zip` 与含 SHA-256 的 `.RELEASE.json`。
5. **双索引原子合并（`merge-registry`）**：仅增量更新当前条目并执行四项一致性回读校验，防止误覆盖他人维护的注册表。
6. **校验安装与升级（`install`）**：强制校验 SHA-256，默认拦截 L3 通道绑定技能（需 `--allow-l3`），升级时保留用户本地 `auth/`、`.env` 与 `logs/`。

## 快速命令示例

```bash
# 1. 复制并填写你的 Drive / 注册表占位配置
cp skills/agent-skill-sync/config.example.json skills/agent-skill-sync/config.json

# 2. 发前安全与规范门禁（严格模式）
python3 skills/agent-skill-sync/scripts/skill_manager.py lint skills/agent-skill-sync --strict

# 3. 打包与生成 RELEASE.json
python3 skills/agent-skill-sync/scripts/skill_manager.py pack skills/agent-skill-sync --out ./dist

# 4. 同机安全批量软链预览
python3 skills/agent-skill-sync/scripts/skill_manager.py link --batch-safe --dry-run

# 5. 运行单元测试
python3 -m unittest discover -s tests -v
```

## 开源协议

MIT License，详见 [LICENSE](LICENSE)。
