# 贡献指南 (Contributing Guide)

感谢你对本项目的关注！无论你是开发者还是普通用户，你的参与对项目都至关重要。

## 多样化的贡献方式

参与一个开源项目不仅限于提交代码。如果你发现了一个 Bug，或者有一个很棒的新功能想法，即使你不打算亲自编写代码，我们也**强烈鼓励**你通过 Issue 与我们分享：

*   **报告问题 (Bug Report)**：如果你在使用过程中遇到异常，请详细描述问题现象、你的预期行为，并尽可能提供截图或日志。这能极大节省我们的排查时间。
*   **提出建议 (Feature Request)**：如果你觉得项目可以更好，欢迎分享你的想法。请简要描述新功能及其应用场景和必要性。
*   **贡献代码 (Code Contribution)**：如果你有兴趣参与开发，请提出 RFC 与我们讨论，并参考下文的贡献流程和代码规范。

你可以在提交 Issue 时选择相应的模板（Bug 报告或功能建议），以帮助我们更好地理解你的反馈。

## 沟通与反馈流程

除 **紧急修复 (Hotfix)** 外，所有代码提交建议遵循以下流程：

1. **先开 Issue 讨论 (Issue/RFC)**：重大功能或架构调整必须先通过 Issue 进行讨论。在维护者确认方向符合项目规划后再开始编写代码，以避免无效的开发。
2. **使用草稿模式 (Draft PR)**：如果你希望在代码未完全完成时提前获取反馈，请将 Pull Request 设置为 **Draft** 状态。
3. **PR 处理策略**：对于未经沟通、且不符合项目方向的非紧急 PR，维护者可能会为了维护项目结构而直接关闭。

---

## 术语表 (Glossary)

修改对应部分前，请先阅读对应的术语表；行为或术语发生变化时同步更新。术语表也记录了已知歧义与 AI 容易误解的地方，遇到说法不一致时以代码与对应术语表为准：

- 后端 / 识别 / 扫描 / 翻页：[src/endfield_essence_recognizer/GLOSSARY.md](src/endfield_essence_recognizer/GLOSSARY.md)
- 前端界面：[frontend/GLOSSARY.md](frontend/GLOSSARY.md)
- 可视化调试器（开发专用，不进入用户分发包）：[devtools/visual_debugger/GLOSSARY.md](devtools/visual_debugger/GLOSSARY.md)

---

## 代码质量与风格规范

本规范主要针对 `src/` 目录下的 Python 代码，其核心原则（如命名与逻辑清晰度）同样适用于 `frontend/` 目录。

### 1. 命名规范

* **避免过短的变量名**：避免使用如 `x`, `y`, `i` 等无明确语义的单字母变量名。变量名应能准确描述其承载的数据含义。
* **例外情况**：仅允许在极短的循环索引（如 `for i in range(...)`）或通用的数学背景下使用简写。

### 2. Python 后端规范 (`src/`)

* **文档字符串 (Docstrings)**：公有函数和类必须包含完整的 Docstring。如果修改了函数或类的行为，其文档字符串也必须同步更新。
* **类型标注 (Type Hints)**：强烈建议为函数参数和返回值添加类型注解，以增强代码的健壮性。
* **代码一致性**：新代码应在风格、布局和设计模式上与项目现有代码保持高度一致。

### 3. 前端规范 (`frontend/`)

* **模式一致性**：新开发的组件或状态管理应参考项目现有的设计模式，确保风格统一。
* **变量命名**：同样需遵守语义化命名的原则，避免混淆。

### 4. Rust 更新器规范 (`updater/`)

`_internal/eer_updater.exe` 是应用内热更新的最后执行者，修改时请优先保证安全边界和可回滚性：

* **协议保持稳定**：Python 侧生成的 `_plan.json` 与 updater 命令行参数是内部协议。新增能力应优先添加可选字段，避免破坏 installer 与 updater 的调用关系。
* **路径必须收敛在根目录内**：所有来自 manifest 或 plan 的路径都必须拒绝绝对路径、盘符路径、`..`、根路径和空路径。
* **拒绝链接绕路**：更新执行路径不得穿过符号链接或 Windows 重解析点；目录清理也不能递归进入链接目标。
* **失败优先保旧版本可用**：覆盖前必须先把新文件写入同目录临时文件，再备份旧文件并 rename 替换；复制失败、缺少源文件或路径非法时，应写入失败状态并尽量回滚。
* **复制前校验完整性**：新版 `_plan.json` 会携带 `copy_hashes`，Rust updater 在复制前校验 SHA-256；修改 manifest 或增量包生成逻辑时必须保持该字段向后兼容。
* **更新器位置固定**：`eer_updater.exe` 必须放在 `_internal/` 下，并参与 manifest 复制；不要把 `_internal/eer_updater.exe` 加入 manifest protected 列表。
* **protected 必须白名单化**：运行时只信任 installer 内硬编码的用户数据白名单，不能直接信任 manifest 中新增的 protected 程序路径。
* **测试要求**：涉及路径解析、复制、删除、回滚、protected 规则、临时目录或 plan schema 的变更，必须补充 Rust 单元测试或 Python 侧计划生成测试。

常用检查命令：

```bash
cargo fmt --manifest-path updater/Cargo.toml --check
cargo clippy --manifest-path updater/Cargo.toml -- -D warnings
cargo test --manifest-path updater/Cargo.toml
```

### 5. 修改配置 Schema

如果需要修改 `UserSetting` 配置结构（位于 `src/endfield_essence_recognizer/schemas/user_setting.py`），**先查已有提交，再决定是否递增版本号**：

1. **检查本轮 release 是否已升级过 Schema**：以上一个 release tag 为界，查看本轮开发提交里 `UserSetting._VERSION` 是否已经递增、是否已新增迁移函数。
2. **若本轮尚未升级**：递增 `UserSetting._VERSION`，创建 `_migrate_vN_to_vN+1` 静态方法，在 `_MIGRATIONS` 字典中注册，并在 `tests/test_user_setting_manager.py` 中添加迁移测试。
3. **若本轮已经升级过**（已有新的迁移大类）：不要再递增版本号，把本次新字段的 `setdefault` 默认值补进本轮已有的迁移函数。
4. **更新 Schema 测试**：更新 `test_user_setting_schema_stability()` 中的 `expected_fields` 集合。
5. **同步前端版本**：如果递增了版本号，同步更新 `frontend/src/pages/settings.vue` 中的 `version`。

**关键点**：同一未发布周期不要反复递增版本号，也不能因为“未发布”就跳过版本检查；必须确保每个已发布版本的旧配置都能通过迁移或默认值补齐。

**示例（v4 → v5）：**
```python
# 1. 更新后端版本号
_VERSION: ClassVar[int] = 5
# 从 4 改为 5

# 2. 更新前端版本号
将 frontend/src/pages/settings.vue 中的 version 改为 5
# 从 4 改为 5

# 3. 添加迁移函数
@staticmethod
def _migrate_v4_to_v5(data: dict) -> None:
    """v4 → v5: 添加新字段"""
    data.setdefault("new_field", "default_value")

# 4. 注册到迁移映射表
_MIGRATIONS: ClassVar[dict[int, Any]] = {
    3: _migrate_v3_to_v4,
    4: _migrate_v4_to_v5,  # 新增
}
```

**为什么这样做？**
- 保证用户升级时配置不丢失
- 链式迁移支持跨版本升级（v2 → v5 会自动执行 v2→v3→v4→v5）
- 自动化测试会在你忘记更新时提醒你
- 避免用户手动重新配置

### 6. 注释与可读性

* **逻辑清晰**：复杂逻辑块必须配有必要的行内注释，解释其目的和实现思路。
* **可读性优先**：我们推崇编写自解释的代码。在代码简洁性与可读性发生冲突时，请优先选择可读性。
* **拒绝臃肿**：避免过长的函数和过深的嵌套分支。必要时应拆分为更小的函数。

---

## 更新日志 (CHANGELOG.md)

仓库根目录的 [CHANGELOG.md](CHANGELOG.md) 会随安装包分发，也是应用内「更新日志」的数据源。用户可见的新增、修复与调整，请在提交 PR 前写入顶部的「未发布」小节：

* 按 `### 新增`、`### 修复`、`### 调整` 分类。
* 每条用一句用户能理解的话描述变化，不写实现细节、版本号或日期。
* 同一项改动在多个提交中完成时合并为一条，避免重复。
* 如果顶部暂时没有 `## 未发布`，在最新版本小节之前补一个。

只涉及文档、测试、重构、依赖或 CI，且没有用户可见变化时，无需填写更新日志；PR 模板中有对应的确认项。版本号和日期的归档由维护者发版时自动完成，贡献者不要把「未发布」改成版本标题。

自动化发布只支持稳定版 tag `vX.Y.Z`；预发布或实验 tag 不会触发构建工作流。

---

## 审核与接受标准

维护者在进行代码审查 (Review) 时将重点关注以下几点：

1. **代码一致性**：新代码是否自然地融入了现有代码体系？
2. **长期维护成本**：逻辑是否清晰？是否缺乏必要的注释或文档？
3. **架构合理性**：是否遵循了已达成的 Issue 讨论共识？

对于严重违反命名规范、缺乏必要注释、或未经讨论便进行大规模架构变动的 PR，维护者保留直接关闭的权利。

---

## 如何开始？

1. **Fork** 本仓库并创建你的功能分支。
2. 确保本地环境配置了 `pre-commit` （运行 `uv run pre-commit install`），并在提交前通过所有静态检查。
3. 提交 PR 时，请在描述中关联对应的 Issue 编号。


### 环境准备

本项目目前只支持 Windows 平台的开发环境。

#### 1. 安装依赖管理器

本项目使用 [uv](https://docs.astral.sh/uv/) 管理 Python 依赖：

```bash
# 安装 uv（Windows PowerShell）
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

#### 2. 安装 Node.js

前端开发需要 [Node.js](https://nodejs.org/) 环境（推荐 LTS 版本）。

#### 2.5 安装 Rust 工具链（可选，仅打包时需要）

更新器 `_internal/eer_updater.exe` 使用 Rust 编写。如果需要本地构建完整包，需安装 [Rust 工具链](https://rustup.rs/)：

```bash
# 安装 rustup（Windows）
winget install Rustlang.Rustup
```

仅开发后端/前端功能可跳过此步骤。

#### 3. 准备游戏数据

游戏数据体积较大，未包含在代码仓库中。请从任一[发行版](https://github.com/Logical-Byte/endfield-essence-recognizer/releases)中下载并解压游戏数据到 `src/endfield_essence_recognizer/data` 目录。

目录结构应类似：
```
src/endfield_essence_recognizer/data/
├── endfielddata/
│   └── TableCfg/
│       ├── GemTable.json
│       ├── ItemTable.json
│       └── ...
```

#### 4. 配置环境变量

复制环境变量模板文件并根据需要修改：

```bash
cp .env.example .env
```

环境变量说明：
- `EER_DEV_MODE`: 开发模式开关（`true`/`false`）
- `EER_DEV_URL`: 开发模式下前端服务地址（默认 `http://localhost:3000`）
- `EER_DIST_DIR`: 生产模式下前端构建文件夹路径
- `EER_API_HOST`: API 服务器主机地址
- `EER_API_PORT`: API 服务器端口

### 开发流程

#### Backend 开发

后端位于 `src/endfield_essence_recognizer` 目录，使用 Python 3.12+ 开发。

1. **安装依赖**

```bash
# 安装所有依赖
uv sync --all-groups
```

2. **运行后端服务**

```bash
# 运行后端服务
uv run eer
```

3. **代码检查**

Python 代码使用 Ruff 进行检查和格式化，Rust 更新器代码使用 clippy 和 rustfmt：

```bash
# 一键检查 Python + 前端 + Rust（推荐，pre-commit 已包含全部钩子）
uv run pre-commit run --all-files

# 仅 Python 侧 manifest / installer 测试
uv run pytest tests/unit/updater/test_manifest.py

# 仅 Python 侧 lint
uv run ruff check scripts/generate_manifest.py scripts/generate_incremental_package.py src/endfield_essence_recognizer/updater/installer.py tests/unit/updater/test_manifest.py

# 仅 Rust: 检查更新器代码（需要 Rust 工具链，pre-commit 会自动触发）
cargo fmt --manifest-path updater/Cargo.toml --check
cargo clippy --manifest-path updater/Cargo.toml -- -D warnings
cargo test --manifest-path updater/Cargo.toml
```

4. **运行测试**

```bash
# 运行所有测试
uv run pytest
```

#### Frontend 开发

前端位于 `frontend` 目录，使用 Vue 3 + Vite + Vuetify + TypeScript 开发。

1. **安装依赖**

```bash
cd frontend
npm install
```

2. **运行开发服务器**

```bash
npm run dev
```

前端开发服务器默认运行在 `http://localhost:3000`。

3. **构建生产版本**

```bash
npm run build
```

构建产物将输出到 `frontend/dist` 目录。

4. **类型检查**

```bash
npm run type-check
```

5. **代码检查和格式化**

```bash
# 检查代码
npm run lint

# 自动修复
npm run lint:fix

# 检查代码格式
npm run format:check
```

6. **运行测试**

```bash
npm run test
```

前端单元测试使用 [Vitest](https://vitest.dev/)，测试文件位于 `frontend/src/**/__tests__/` 目录（目前覆盖 `useProfiles` 等组合式函数）。新增或修改前端状态逻辑时请同步补充对应测试。

### 完整开发流程

**开发模式：**

1. 确保 `.env` 中设置 `EER_DEV_MODE=true`
2. 启动前端开发服务器：
   ```bash
   cd frontend
   npm run dev
   ```
3. 新开一个终端，启动后端服务：
   ```bash
   uv run eer
   ```
4. 访问 `http://localhost:3000` 即可看到应用界面

**生产模式：**

1. 构建前端：
   ```bash
   cd frontend
   npm run build
   ```
2. 设置 `.env` 中 `EER_DEV_MODE=false`
3. 启动后端服务：
   ```bash
   uv run eer
   ```
4. 访问 `http://localhost:325`

### 打包发布

使用 PyInstaller 打包成可执行文件，需要以下步骤：

#### 前置条件

- Python 3.12+（通过 uv 管理）
- Node.js LTS（前端构建）
- Rust 工具链（更新器构建，安装：https://rustup.rs/）

#### 构建步骤

```bash
# 1. 安装构建依赖
uv sync --group build --no-dev

# 2. 构建前端
cd frontend
npm run build
cd ..

# 3. 构建更新器 (eer_updater.exe)
cargo build --release --manifest-path updater/Cargo.toml

# 4. PyInstaller 打包（main.spec 会自动复制 release updater）
uv run pyinstaller main.spec -y

# 5. 生成更新清单（manifest.json）
uv run python scripts/generate_manifest.py --dist-dir dist/endfield-essence-recognizer
```

打包产物位于 `dist/endfield-essence-recognizer` 目录。

> **注意**：第 3 步需要 Rust 工具链。如果不需要本地构建更新器，可以跳过第 3 步，
> 但打包产物中将不包含 `_internal/eer_updater.exe`，应用内更新功能将无法使用。

---

## 发版流程 (Release Process)

以下为完整的发版步骤，供维护者参考。

### 1. 更新游戏数据

如有需要，按以下顺序更新游戏数据文件：

1. **更新模板匹配模板** — 如有新版本游戏界面变更，需要更新模板匹配所用的截图模板。

2. **更新武器 / 基质数据** — 使用数据转换脚本更新游戏数据：
   ```bash
   uv run .\scripts\transform_weapon_data.py ...\TableCfg
   ```
   该脚本会读取原始游戏数据，生成 JSON 文件。

3. **更新武器图片**：参考 <https://data.akedata.wiki/asset-sync-index.json>

### 2. 运行发版脚本

确认当前位于 `dev` 分支、工作区干净，且已同步目标 remote 的 `dev`。在仓库根目录执行：

```bash
# 可选：做本地前置检查并预览将执行的步骤（不联网校验远端同步与远端 tag）
uv run python scripts/release.py X.Y.Z --remote origin --dry-run

# 更新版本号、整理 CHANGELOG、提交、打标签并推送
uv run python scripts/release.py X.Y.Z --remote origin
```

`--remote` 指定目标仓库对应的 `git remote` 名称，可用 `git remote -v` 查看；官方仓库通常为 `origin`，fork 开发时常见为 `upstream`。如果不指定 `--remote`，脚本会列出可用 remote 并在执行前要求选择并再次确认目标仓库；非交互环境必须显式传入 `--remote`。脚本只允许当前分支为 `dev`，并会校验本地 `dev` 与目标 remote 的 `dev` 一致、远端没有同名 tag。

脚本会完成：

1. 将 `pyproject.toml` 中的版本号改为 `X.Y.Z`；
2. 执行 `uv sync`，同步 `uv.lock`；
3. 将 `CHANGELOG.md` 顶部的「未发布」改为 `## vX.Y.Z - YYYY-MM-DD`（日期为运行当天），并在最上方插入新的空「未发布」；
4. 提交 `pyproject.toml`、`uv.lock`、`CHANGELOG.md`，提交信息为 `chore: release X.Y.Z`；
5. 创建 tag `vX.Y.Z`，并将 `dev` 与新 tag 一起推送到目标 remote。

其中任意一步失败，脚本会回滚本轮写入的文件、创建的本地提交与 tag。推送 tag 后，GitHub Actions 会自动构建并创建 Release。构建工作流会在打包前校验 tag、`pyproject.toml` 的版本号和 `CHANGELOG.md` 的版本段是否一致；如果绕过脚本手动发版且遗漏了更新日志，构建会直接失败。

### 3. 等待工作流自动完成

推送标签后，`build-and-release.yml` 工作流会自动完成以下全部步骤，**无需人工干预**：

1. 构建前端、更新器与 PyInstaller 产物
2. 生成完整包与增量更新包（若无历史稳定版本则跳过增量包）
3. 创建 GitHub Release 并上传产物
4. 通过 `coscli` 将完整包与增量包上传至一图流 CDN（`cos.yituliu.cn/endfield/endfield-essence-recognizer/`）
5. 生成 `version.json` 并上传至一图流 CDN

只在最后确认一下即可：打开 `https://cos.yituliu.cn/endfield/endfield-essence-recognizer/version.json`，
检查 `latestVersion` 是否为本次版本号。

#### 工作流所需的 Secrets

在仓库 `Settings → Secrets and variables → Actions` 中配置以下 Secrets（用于 CDN 上传）：

| Secret           | 必填 | 说明                                                               |
| ---------------- | ---- | ------------------------------------------------------------------ |
| `COS_SECRET_ID`  | 是   | 腾讯云 COS 的 SecretId（建议使用仅授予目标桶写权限的子账号密钥）   |
| `COS_SECRET_KEY` | 是   | 腾讯云 COS 的 SecretKey                                            |
| `COS_BUCKET`     | 是   | 存储桶全称，格式 `<bucketname>-<appid>`，例如 `example-1250000000` |
| `COS_REGION`     | 是   | 存储桶地域，例如 `ap-guangzhou`                                    |

> 这些步骤仅在由标签（`refs/tags/*`）触发时执行，`workflow_dispatch` 手动触发会跳过。

#### 本地手动兜底（可选）

若需要手动执行，可先下载构建产物：

```bash
gh release download vX.Y.Z --dir dist
```

再生成 `version.json`：

```bash
uv run python scripts/generate_yituliu_json.py --output version.json --use-api
```

然后把 `version.json` 上传到 CDN（例如使用 `coscli`）：

```bash
coscli upload version.json cos://<bucketname>-<appid>/endfield/endfield-essence-recognizer/version.json
```

### 4. 更新 GitHub Release 描述

### 5. 发公告、上传到 QQ 群

### 6. （可选）发动态
