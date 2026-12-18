# 跨平台适配分级与同机单源策略（Compatibility Matrix）

在执行跨平台状态诊断（`status`）、同机软链（`link`）或安装（`install`）时按需读取。

## 一、适配分级（`compatibility.tier`）

| 级别 | 名称 | 定义与执行边界 | 同步默认策略 |
|---|---|---|---|
| **L1** | 纯知识型 | 方法论、规范或提示词规程，无脚本与会话绑定，任何 AI 直接加载可用 | 正常同步 / 软链 |
| **L2** | 工具型（同机通用） | 自带脚本或依赖本机 CLI/工具链，同机各 AI 均可执行 | 正常同步 / 软链（跨机需补齐依赖） |
| **L3** | 通道绑定型 | 依赖特定 AI 运行时通道（如云浏览器会话、Secure Vault 自动填充、平台令牌） | 默认拦截跳过，仅提示；需显式 `--allow-l3` 才安装 |

## 二、Muse 原生托管技能识别

满足以下任一特征即判定为 `MUSE_NATIVE`：
1. 目录内存在 `.write-lock` 文件；
2. `SKILL.md` 或 `skill.yaml` 包含 `skill_improvement` 托管标记（`managed` 为真）；
3. 正文直接引用 `muse.*` 工具或 Muse 容器 `/opt` 运行时路径。

此类技能由 Muse 运行时自动演进管理，通用技能同步默认跳过，不纳入通用软链覆盖。

## 三、同机单源软链策略（`link`）

同一台机器上，Antigravity（`~/.gemini/config/`）与 Codex（`~/.codex/skills/`）共用同一份权威技能目录（SSOT 仓库或插件/全局目录），通过软链消除双份漂移：

- **允许自动批量软链（`--batch-safe`）**：状态为 `IDENTICAL`（字节完全一致）或 `CODEX_BEHIND`（Codex 版本明显落后且无反向改动），且不在 `protected_forks` 与 `management_migrated_ids` 中。
- **默认拦截（需人工确认 + `--force`）**：
  - `DIVERGED`（双端均独立改过）或 `AG_BEHIND`（Codex 反而更新）；
  - 列入 `protected_forks` 的受保护分叉技能（如 `protected-ppt-template`、`protected-approval-flow`）；
  - 列入 `management_migrated_ids` 的已迁移/重构技能（如 `legacy-financial-monitor` → `peer-financial-benchmark`、`legacy-inventory-skill` → `inventory-accounting`）。
- **备份兜底**：任何替换 Codex 实体目录的操作前，自动备份至 `~/.gemini/config/.backups/codex-skills/<YYYYMMDD-HHMMSS>/<skill>/`。
