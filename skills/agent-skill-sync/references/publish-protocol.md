# 跨 AI 技能发布规范（Publish Protocol）

本规范定义共享技能发布中心的标准校验、打包与双索引合并协议，在向远端注册表发布或更新技能时按需读取。

## 一、发布前门禁（`lint --strict`）

1. **目录与 Frontmatter**：单一顶层目录；`SKILL.md` 顶部包含合法 YAML frontmatter，`name` 与目录名完全一致，`description` 非空且不剧透内部步骤。
2. **版本与依赖**：存在合法语义化版本文件 `VERSION`；所有引用、脚本与资产均在包内且使用相对路径；所有 `.py` 文件通过 `py_compile` 语法校验。
3. **脱敏与洁净扫描（零容忍）**：
   - 严禁包含 `auth/`、`.env`、`logs/`、`.write-lock`、`tests/`、`*.log`、`*.pem`、`*.key`、`*credential*.json`、`*token*.json`、`*cookie*.json`。
   - 严禁包含 Muse 自动托管标记（`skill_improvement` 中 `managed: true` 或 Muse 容器 `/opt` 运行时路径）。
   - 严禁硬编码密钥（`sk-...`、`AKIA...`、`Bearer ...`）或个人绝对路径（如 `<home>/Documents/`、`<home>/Desktop/` 绝对展开路径）。
4. **体积健康**：主 `SKILL.md` 建议 <= 15,000 字符（超过 20,000 字符门禁直接拦截）。

## 二、打包与制品规范（`pack`）

1. ZIP 命名格式：`<skill_id>-v<version>.zip`，内部有且仅有一个顶层目录 `<skill_id>/`。
2. 自动排除 `__pycache__`、`.DS_Store`、`*.pyc`、`auth/`、`.env`、`logs/`。
3. 同步产出 `<skill_id>-v<version>.RELEASE.json`，记录 `id`、`version`、`package`、`sha256`、`install_dir`、`generated_at`、`files_count`、`validation`。

## 三、双注册表原子合并（`merge-registry`）

注册表由多个 AI/成员共享维护，严禁以本地旧副本整份覆盖：

1. **实时拉取基线**：发布前先拉取最新 `stable.json` 与 `registry.json`。
2. **单条目增量更新**：仅新增或更新当前发布技能的条目，严禁删改其他技能的 `compatibility`、`validation`、`category`、`description` 等字段。
3. **共有字段一致**：`id`、`install_dir`、`version`、`package`、`sha256`、`drive_file_id`、`category`、`source`、`compatibility`、`validation` 在两份索引中必须逐字一致。
4. **四项回读校验**（脚本自动拦截）：
   - 条目总数 >= 基线；
   - 原有 ID 集合无丢失；
   - 共有字段两表逐字一致；
   - 目标条目必填字段非空。

## 四、制品上传与旧版归档（需用户确认）

1. 新包上传至 `packages/`（ID 见 `config.json` 中 `packages_folder_id`）。
2. 同技能旧版 ZIP 移入 `history/`（`history_folder_id`），只增不删。
3. `*.RELEASE.json` 上传至 `release-docs/`（`release_docs_folder_id`）。
4. 更新后的 `stable.json` 与 `registry.json` 原地覆盖并再次回读验证；未完成远端写入前不得声称已发布。
