# 变更记录

本文件记录 AI_Notion_Obsidian 面向部署者和使用者的变更，格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，最新的版本在最上面。每个版本按“新增 / 变更 / 修复 / 兼容性 / 已知限制 / 验证”分节。返回[项目首页](README.md)。

## [未发布]

## [1.0.0] - 2026-12-21

首个带版本号的发布：从这一版起，版本用语义化版本号和 Git 标签（`vX.Y.Z`）管理，每个版本在 GitHub Releases 提供源码包和校验和。本版内容即原来按日期记录的条目：

**2026-11-29：支持部署到其他 Notion 工作区（site.json）**

此前代码只能服务原工作区：工作区 ID 守卫、五个团队协作区名称（分散在四个模块中）、侧栏起始页、opencli 浏览器会话以及 `/data120/Obsidian/` 下的库、WORK 和 nmig 路径都写死在源码里，别人无法直接部署。本版把这些值集中到一个站点配置文件，内置默认值等于原来写死的值。

### 新增

- `notion-obsidian/tools/site_config.py`：站点配置的读取与校验，只用标准库。查找顺序为环境变量 `NOTION_OBSIDIAN_SITE_CONFIG` 指定的文件（必须是绝对路径，设置了就必须存在）→ `WORK/config/site.json`（这个位置上有东西时：悬空的符号链接或目录会报错，而不是当作没有文件）→ 内置默认值。共 13 个键：`workspace_id`、`workspace_label`、`teamspaces`、`sidebar_start_url`、`opencli_session`、`ui_add_prefixes`、`ui_skip_labels`、`ui_section_labels`、`ui_out_of_scope_skip`、`vault`、`prod_work`、`nmig_path`、`read_connection_name`。其中 7 个必填（见“变更”），以 `_` 开头的键是注释。各键说明见 [README · 移植性说明](README.md#portability)与[部署指南 §2](docs/deployment/deployment-guide.md#dep-2)，部署到其他工作区的步骤见[部署指南 §2.2](docs/deployment/deployment-guide.md#dep-2-2)。
- 严格校验，不静默回退：拒绝缺少必填键（`missing required keys: …`）、未知键、重复键、类型错误、空列表、相对路径、控制字符（Unicode Cc 类）与孤立代理字符，以及首尾空格（四组界面文字除外，例如 `"添加到 "` 末尾的空格是有意的）；`workspace_id` 须为 32 位十六进制（连字符可选）。团队协作区名称与 `workspace_label`（按 `<workspace_label> 目录索引.md` 检查）必须通过与校验器 C09 相同的文件名规则（新函数 `site_config.name_problems()`），不得以 `.` 开头，不得是 `Notion_Obsidian`、`_attachments`、`_templates`（不区分大小写），团队协作区不得重复（不区分大小写）。跨键规则：团队协作区名称不得等于 `ui_skip_labels` / `ui_section_labels` 中的界面文字（不区分大小写）；`vault`、`prod_work`、`nmig_path` 必须是三个互不相同、互不包含的目录（按 realpath 比较）。配置无效时每个工具在导入时以 `site config error: …` 退出。
- `examples/site.example.json`：站点配置模板（只含占位符，列出全部 7 个必填键）。其中 `workspace_id` 是一句说明文字，故意无法通过校验，未填写就使用会以 `site config error` 停止；这一行不能删除，还不知道 ID 时先填 32 个 0（部署指南 §2.2 第 1 步）。
- `notion-obsidian/deploy/notion-obsidian-refresh@.service.in`：供其他路径或其他解释器使用的 systemd service 模板，含 `@WORK@`、`@PYTHON@`、`@PATH@` 三个占位符。文件开头给出用 `sed` 生成并安装的命令：两者都找到时才生成（找不到时只打印提示，不会关闭当前终端），WORK 须为不含空格以及 `|`、`&`、`%`、`\` 的绝对路径。
- 刷新运行日志 `logs/refresh_<RUN>.log` 开头记录本轮的站点配置来源：`site config: <文件路径或 built-in defaults> (sha256 <生效设置的前 12 位>)`。
- 刷新在使用侧栏证据之前核对它的团队协作区（`refresh.py` 的 `check_sidebar_teamspaces`，普通轮次与 `--use-snapshot` 轮次都检查，在通过 API 读取任何 Notion 内容之前）：证据的 `teamspace_order_required` 与 site.json 的 `teamspaces` 不同，或有根页面的团队协作区不在 `teamspaces` 中时，本轮以 `sidebar teamspaces differ from config/site.json: …` 失败，不写库。
- 运行记录的失败说明（`refresh.py` 的 `FAILURE_HELP`）新增两条：“令牌（或所用的快照）属于另一个工作区”（`token workspace mismatch`，排在 `snapshot failed` 之前），提示把日志中 ABORT 行括号里的工作区 ID 填进 `config/site.json` 的 `workspace_id`，或换成本工作区的读令牌；“侧栏证据里的团队协作区与 site.json 不一致”（`sidebar teamspaces differ`），提示核对 `teamspaces` 后重新采集侧栏。

### 变更

- **site.json 必须写全 7 个必填键**：`workspace_id`、`workspace_label`、`teamspaces`、`sidebar_start_url`、`vault`、`prod_work`、`read_connection_name`（`site_config.REQUIRED`）。缺少任何一个，所有工具都以 `site config error: <文件>: missing required keys: …` 退出，一份不完整的文件因此不会悄悄沿用原部署的工作区、团队协作区或库路径。只有 `opencli_session`、`nmig_path` 和四个 `ui_*` 键可以省略，省略时取默认值。没有 site.json 时仍全部使用内置默认值。
- 站点配置的校验更严格（规则见“新增”第 2 条与[部署指南 §2.1](docs/deployment/deployment-guide.md#dep-2)）：名称规则与校验器 C09 完全一致（含 NFC、`%`、`...`、结尾的 `.`、连续空格、255 字节上限），保留名不区分大小写，团队协作区名称不得等于界面文字，三个路径不得重叠，`NOTION_OBSIDIAN_SITE_CONFIG` 必须是绝对路径，`WORK/config/site.json` 位置上的悬空符号链接或目录报错。
- 以下模块改为从站点配置取值（默认值下与原字面量逐项相等；`nmig_path` 的默认值按 WORK 计算，见本节下文）：
  - nmig 导入路径：`snapshot.py`、`assets_fetch.py`、`readonly_client.py`（先把 `tools/` 放进 `sys.path` 导入 `site_config`，再插入 `nmig_path` 导入 `nmig`）。
  - 团队协作区：`capture_sidebar.py`、`export_obsidian.py`、`verify_vault.py`、`wb_scan.py`；`md2blocks.py` 与 `wb_plan.py` 中写回渲染时写死的团队协作区名称改为配置中的第一个团队协作区。
  - 侧栏采集：`capture_sidebar.py` 的起始页、会话名与四组界面文字；页面脚本 `PICK_JS` 中原来写死的两组界面文字改为 `%SKIP%` / `%SECTION%` 占位符，由 `_js()` 填入。
  - 正式库与生产 WORK：`wb_common.py` 新增 `PROD_WORK`，`PROD_VAULT` 取自 `vault`；`refresh.py`、`publish_vault.py`、`rollback.py`、`writeback.py`、`wb_apply.py` 经 `wb_common` 引用，`rehearse.py`、`plugin_bundle.py` 直接读取；`wb_common.cli_command` 用 `PROD_WORK` 判断提示命令是否需要带 `--vault`。
  - 提示文字：`refresh.py` 中“添加读连接”的提示使用 `read_connection_name`；`writeback.py` 的 `--vault` 帮助改为“库路径（正式部署默认 config/site.json 的 vault）”。
  - 校验项标题：`verify_vault.py` 的 C01 标题按 `teamspaces` 的个数生成（`库顶层：<个数> 个团队协作区文件夹 + Notion_Obsidian，无其他非隐藏项`），默认值下与原文字相同。
- `nmig_path` 的默认值改为 WORK 旁边的 `notion-migration/`（`<WORK 的上级目录>/notion-migration`）。对原生产 WORK 它就是原来写死的 `/data120/Obsidian/notion-migration`；在仓库克隆中运行时是仓库自带的 `notion-migration/`，所以运行测试不再需要在 `/data120/Obsidian/notion-migration` 下安装 nmig 或建符号链接。
- `snapshot.py` 的工作区守卫改为与 `workspace_id` 比较。不一致时在标准错误打印 `ABORT: token workspace mismatch (<令牌所属工作区 ID>): this deployment serves workspace …`（含配置来源和修改方法），退出码由 1 改为 5（`EXIT_WORKSPACE_MISMATCH`）；`refresh.py` 把退出码 5 报告为 `snapshot failed: token workspace mismatch …`。`users/me` 的返回中没有 `bot.workspace_id` 时，改为打印 `ABORT: users/me returned no bot.workspace_id (use the token of the read-only internal integration)`，退出码仍为 1，刷新报普通的 `snapshot failed`（以前打印的是 `ABORT: token workspace mismatch (None)`）。
- `refresh.py --use-snapshot` 也核对工作区：快照的 `meta.workspace_id` 与 `workspace_id` 不同时，本轮以 `snapshot failed: token workspace mismatch (<快照的工作区 ID>): the snapshot is of another workspace than config/site.json workspace_id …` 失败（没有记录 `meta.workspace_id` 的快照不检查）。对应的运行记录说明改为“读连接令牌（或所用的快照）属于另一个 Notion 工作区”。
- 目录索引笔记的名称由 `workspace_label` 生成：`Notion_Obsidian/<workspace_label> 目录索引.md`（`export_obsidian.py`、`sortspec.py`、`verify_vault.py` 三处一致）。
- `workspace_label`、`teamspaces`、`prod_work` 中任一项不是默认值时，库内 `Notion_Obsidian/README.md` 改用通用模板生成，写入本站点的工作区名、团队协作区和 `prod_work` 路径；全部为默认值时仍生成原来的文字。
- 工具模块由 28 个变为 29 个（新增 `site_config.py`）；升级时必须一起复制。
- 文档：README 的部署概要、配置说明、测试步骤与移植性说明，部署指南（站点配置、部署到其他工作区、安装到自选路径、报错顺序），开发者指南（新增第 8 节“站点配置”）、故障排查、运维指南和文档索引按本版更新；新增本文件。

### 修复

- **令牌属于另一个工作区时，失败被解释成网络问题。** 以前快照以退出码 1 中止，刷新只记 `snapshot failed`，运行记录写“可能是网络或 Notion 接口暂时不可用”，并建议等待下一轮重试；但在更换令牌或修改配置之前，重试不会成功。现在报 `snapshot failed: token workspace mismatch`，并给出正确的处理方法。
- **侧栏失败的修复提示写错了浏览器会话名。** 提示让用户检查会话 `wb_dev_sidebar2`，而采集实际使用的是 `nmig_ro_sidebar`，前者并不存在。现在提示中的会话名取自 `opencli_session`，与采集一致。
- **库路径的上级目录是符号链接时，发布会中止。** `publish_vault.py` 与 `rollback.py` 把命令行库路径解析后的真实路径与未解析的期望路径比较，上级目录经过符号链接时两者不等，于是以 `ABORT: vault must be …` 中止；`refresh.py` 的 `publish_args` 也用未解析的路径判断是否需要 `--allow-other-vault`。现在这几处，以及写回采纳流程决定是否给发布器加 `--allow-other-vault` 的判断（`wb_apply.py:3554`），都对两侧使用 `os.path.realpath`；`refresh.py` 对 `--vault` 的检查（`_dispatch`）只解析上级目录（`wb_common.parent_realpath`），所以库路径本身是符号链接时仍在读取 Notion 之前就被拒绝。库根目录本身仍不能是符号链接。
- **WORK 路径经过符号链接时，写回要求显式 `--vault`。** `writeback.py` 判断“是否在生产 WORK 中运行”时比较的是未解析的路径，而 `wb_apply.py` 比较的是真实路径；现在 `writeback.py` 也比较 `os.path.realpath(work)` 与 `os.path.realpath(prod_work)`。
- **侧栏采集失败时看不出原因。** `capture_sidebar.py` 以前只打印异常类名（如 `capture failed: RuntimeError`），现在附带异常信息的前 300 个字符。
- **名称以界面文字开头的团队协作区无法展开。** 侧栏采集的页面脚本 `PICK_JS` 中，`labelFits()` 不采用文字以 `ui_skip_labels` 中某项开头的按钮，所以 `Open Source`、`More Ideas` 这类团队协作区的标题行不会被当作展开开关；它们折叠时，采集报 `teamspace <名称>: expand toggle not identified (nothing clicked), no root rendered` 并以退出码 2 结束。现在按钮文字与团队协作区名称完全相同（不区分大小写，且不是“添加到 …”按钮）时先行采用。名称与界面文字完全相同的团队协作区由站点配置拒绝（见“变更”）。原工作区的五个名称不受影响。
- **数据库属性名为 `tag`、`alias` 或 `cssclass`（不区分大小写，如 `Tag`、`Alias`）时，每一轮都在校验 C03 / C08 失败。** 这是本版之前就有的问题。导出器把 `aliases`、`tags`、`cssclasses`、`cssclass`、`alias`、`tag` 六个名称（不区分大小写，`export_obsidian.RESERVED_FM`）的属性都写成 `prop_<名称>`，而校验器的 `row_prop_keys` 只对前三个接受 `prop_` 形式，于是判定数据库视图 `.base` 缺列（C03）、记录笔记缺属性（C08，`row_property_missing`）；暂存库校验每轮都不通过（`blocking checks failed`），直到在 Notion 中给属性改名。现在 `verify_vault.row_prop_keys` 对这六个名称都接受 `prop_<名称>`（`EXPORT_PREFIXED_PROP_KEYS`，不区分大小写）。

### 兼容性

- 没有 `config/site.json`、也没有设置 `NOTION_OBSIDIAN_SITE_CONFIG` 时，所有设置取内置默认值，即原来写死的值（`nmig_path` 按 WORK 计算，在原 WORK 下等于原值）：行为不变，生成的库文件（笔记、库内 README、目录索引、`sortspec.md`）逐字节不变，渲染器版本（`RENDERER_VERSION`）未改动。
- 已安装的 systemd 单元 `notion-obsidian-refresh@.service` 与两个 timer 都未改动，不需要重新安装；新模板只用于其他路径或其他解释器的部署。
- 已有部署不需要任何操作，也不要为它创建 `config/site.json`。升级仍按 Runbook 把 `tools/` 整体部署（新文件 `site_config.py` 必须一并复制，否则各工具在导入时报 `ModuleNotFoundError: No module named 'site_config'`）。
- 有 `config/site.json` 时它必须写全 7 个必填键；不存在“只写要改的键”的部分配置。
- 默认值下（原工作区与原路径）新增的两项核对都会通过：侧栏证据由同一份默认 `teamspaces` 生成，`snapshot.py` 写入快照的 `meta.workspace_id` 就是默认的 `workspace_id`。`check_sidebar_teamspaces` 只会拦下按其他 `teamspaces` 生成的证据。
- `snapshot.py` 在工作区不一致时的退出码由 1 变为 5；`refresh.py` 自身的退出码（0/1/2/3）不变。
- `config/site.json` 位于 WORK 的 `config/` 下；仓库中的 `notion-obsidian/config/` 已被 `.gitignore` 排除。

### 已知限制

- 服务其他工作区的用法只用本机 `fake_notion` 假服务做过端到端测试，**尚未在真实的第二个 Notion 工作区上验证**（真实 Notion API、真实浏览器侧栏采集）。
- 侧栏采集仍依赖 Chrome、`opencli` 浏览器桥接和一个已登录该工作区的浏览器会话。
- 默认内置中文和英文的 Notion 界面文字（原生产环境使用中文界面，英文文字未在真实界面上实测）；其他界面语言需要自行填写 `ui_*` 四个键，未验证。
- 只同步 `teamspaces` 列出的团队协作区的顶层页面及其子页面；私人（Private）分区从不同步。列出的团队协作区必须全部出现在浏览器侧栏中，且顺序与配置一致。
- 团队协作区名称直接作为库的顶层文件夹名：不符合 C09 文件名规则、是保留名，或与 `ui_skip_labels` / `ui_section_labels` 中的界面文字相同的名称无法配置，需要先在 Notion 中改名。
- 首轮发布后再改 `teamspaces` 或 `workspace_label`（例如 Notion 中的团队协作区改名后同步修改配置）未经测试，库中旧名称的文件夹和笔记可能需要维护者处理。改了 `teamspaces` 之后，在新的侧栏采集成功之前，每一轮都会以 `sidebar teamspaces differ from config/site.json` 停止。
- 一个 WORK 只对应一份站点配置，即一个工作区和一个库。
- `refresh.py` 在任何 WORK 中都默认发布到 site.json 的 `vault`（与以前写死正式库的行为相同）；在演练副本中运行时，要用 `--vault <库副本> --allow-other-vault` 指定副本库。
- `refresh.py` 启动的子工具各自在导入时重新读取站点配置，进程之间不核对 sha256；一轮进行中修改 site.json，后面启动的子工具会用到新设置。请不要在刷新运行时修改它。
- 各文档中的命令仍按默认路径（`/data120/Obsidian/...`）书写，按其他路径部署时请替换成自己 `site.json` 中的路径。

### 验证

2026-11-29 在 Ubuntu 24.04.5、Python 3.12.3（系统 `/usr/bin/python3`）、Node.js v24 上实测，命令见[开发者指南 §4](docs/development/developer-guide.md)（`env -i` 精简环境、临时 `HOME` / `TMPDIR`，没有 `config/site.json`）：

| 项目 | 改动前（3da57e5） | 本版 |
|---|---|---|
| 全量单元测试 `test_*.py` | 1088 项：1 个预期错误、8 个跳过 | 1175 项：1 个预期错误、8 个跳过，约 21 分钟（1259 秒） |
| 端到端测试 `test_e2e_*.py` | 22 项全部通过 | 31 项全部通过（新增 `test_e2e_other_site.py` 9 项），约 4 分钟（235 秒） |
| 生成文件逐字节比对（`test_export_block_lines.py` 的黄金哈希） | 通过 | 通过（42 项），默认配置下笔记、库内 README、目录索引、`sortspec.md` 字节不变 |

- 那 1 个预期错误与改动前相同：`test_v2_mode_guidance` 读取仓库中没有的 `_resume_20261118/impl/IMPL_CONTRACT.md`（见[开发者指南 §4.1](docs/development/developer-guide.md)）。
- 新增 `test_site_config.py`（78 项）：默认值与原字面量逐项相等、加载顺序与全部校验规则、子进程中自定义配置传到每个模块、无效配置使每个工具以 `site config error` 退出、快照工作区守卫（退出码 5 与 `users/me` 无工作区 ID 两种情况）、刷新中的工作区与团队协作区核对、realpath 判断、`row_prop_keys`、侧栏采集按名称精确匹配（在 node 中运行真实页面脚本）。
- 新增 `test_e2e_other_site.py`（9 项）：在 `fake_notion` 上用另一个工作区 ID、另一个工作区名和三个不同的团队协作区（含空格与中文名称）跑两轮真实刷新：发布成功，C01–C10 全部 PASS，库顶层恰好是配置的团队协作区加 `Notion_Obsidian/`，目录索引和库内 README 使用本站点的名称，含名为 `Tag` 的数据库属性（写为 `prop_Tag`），写回计划可生成，测试期间不向 Notion 写入任何内容。
- `test_e2e_writeback.py` 的测试夹具把临时 WORK 旁边的 `notion-migration` 指向仓库自带的副本（配合 `nmig_path` 的新默认值），所以端到端测试不再依赖本机 `/data120/Obsidian/notion-migration`。
- 未验证：真实的第二个 Notion 工作区（真实 API 与浏览器侧栏采集）、英文及其他语言的 Notion 界面、把本版部署到原生产环境（原生产环境仍运行改动前的代码，本版不需要它做任何改动）。
