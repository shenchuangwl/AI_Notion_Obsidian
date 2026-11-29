# 部署指南：在一台全新的 Ubuntu 机器上部署

> 面向要在新机器上独立部署本工具的开发者或维护者。按顺序完成第 1–10 节即可得到一套能定时运行的 Notion → Obsidian 同步，写回保持关闭；启用写回预览与审批见第 11 节。命令均已对照 `notion-obsidian/tools/` 的代码与 `--help` 核对，未能在全新机器上实测的步骤会标注“未验证”。返回[文档索引](../README.md)。

**目录**

- [0. 部署前须知](#dep-0)
- [1. 先决条件](#dep-1)
- [2. 站点配置 `config/site.json`](#dep-2)
  - [2.2 部署到其他工作区（朋友部署）](#dep-2-2)
- [3. 获取代码并安装（默认路径或自选路径）](#dep-3)
- [4. 安装 Python 依赖](#dep-4)
- [5. 创建 Notion 集成并共享页面](#dep-5)
- [6. 配置令牌文件](#dep-6)
- [7. 写回配置、根清单与长期授权文件](#dep-7)
- [8. 准备 Obsidian 库与侧栏采集](#dep-8)
- [9. 首次快照、导出、校验与发布](#dep-9)
- [10. 安装 systemd 定时器并验证首轮](#dep-10)
- [11. （可选）启用写回预览](#dep-11)
- [12. 生产升级与回退 Runbook 摘要](#dep-12)
- [13. 部署检查清单](#dep-13)

<a id="dep-0"></a>
## 0. 部署前须知

- **工具服务的是 `config/site.json` 中配置的工作区。** 要同步哪个 Notion 工作区、哪些团队协作区，以及库和工具放在哪里，都由 `WORK/config/site.json`（第 2 节）决定；**没有这个文件时使用内置默认值，也就是原 Godcreate 工作区和 `/data120` 下的原路径**，行为与引入站点配置之前完全相同。`tools/snapshot.py` 会核对读连接令牌所属的工作区 ID 是否等于 `workspace_id`，不一致就打印 `ABORT: token workspace mismatch (<令牌所属的工作区 ID>)` 并以退出码 5 结束。在原工作区重新部署（例如换一台机器）不需要 site.json；部署到**自己的工作区**请按[第 2.2 节](#dep-2-2)操作。这条路径已用仓库内的 fake_notion 端到端测试验证，**尚未在真实的第二个工作区上实测**。
- **路径可以配置。** 默认布局中，工具工作目录（下文称 WORK）为 `/data120/Obsidian/notion-obsidian`，库为 `/data120/Obsidian/Godcreate`，`nmig` 从 WORK 旁边的 `notion-migration/`（即 `/data120/Obsidian/notion-migration`）导入；三者都可以在 site.json 中改成任意绝对路径，但必须是三个互不包含的目录（第 2、3 节）。**下文命令按默认布局书写**，安装到其他位置时，把其中的这三个路径换成你自己的。
- **角色。** “所有者 / 本人”是 Notion 工作区与 Obsidian 库的主人，负责凭据、模式、白名单和全部写回审批；“维护者”负责安装、升级与排障。AI 助手只能运行只读命令，不得运行 `writeback.py apply`、`rollback`、`tools/rollback.py --apply` 等改变 Notion 或正式库的操作，也不得读取或转述令牌与挑战短语（详见[操作手册开头的界限说明](../usage/operations-manual.md#ops-boundaries)）。
- **两种场景。** 本文描述**全新部署**（空库、空状态）。若要把一套正在运行的部署**迁移**到新机器，建议在编辑冻结窗口内停表，把旧机器上的整个 WORK（`config/ state/ snapshots/ blobs/ evidence/ approvals/ backup/ reports/ logs/`）和库一起迁移，而不是在已有笔记的库上重新首发：新状态库不知道这些笔记是工具发布的，发布器会把同路径的已有文件判为覆盖风险并暂停对应对象。迁移流程未在本仓库中验证，请先在隔离副本演练。

<a id="dep-1"></a>
## 1. 先决条件

| 类别 | 要求 | 生产实测版本 / 说明 |
|---|---|---|
| 操作系统 | Linux，带 systemd 用户实例 | Ubuntu 24.04.5 LTS，systemd 255；其他发行版未验证 |
| 账户 | 一个普通用户（下文用 `$USER`），部署时需要 sudo（§3 建目录、§4 apt 安装、§10 开启 linger） | 生产为 `ubuntu`；令牌文件必须属于运行工具的用户 |
| Python | 3.12 | 3.12.3；SQLite 3.45.1（需 ≥ 3.35） |
| Python 依赖 | `requests>=2.31`、`PyYAML>=6.0`、`markdown-it-py>=3.0`（测试另需 `pexpect>=4.9`） | Ubuntu 24.04 系统包 |
| 命令行工具 | `git`、`jq`（手册里的查询命令用到）、`flock`（util-linux，Runbook 用到） | — |
| Obsidian | 桌面版，同一用户登录图形会话 | 1.15.1；写回计划要求本机桌面主进程已运行满 15 分钟 |
| Obsidian 插件 | custom-sort 3.2.0（按 Notion 顺序显示文件） | 见[custom-sort 核实记录](../reference/obsidian-custom-sort.md) |
| Obsidian Sync | 可选，多设备时使用 | 生产连接远程库 “Godcreate” |
| 侧栏采集 | Chrome（保持运行）+ `opencli` 浏览器桥接（Browser Bridge 扩展），浏览器已登录要同步的 Notion 工作区 | `@jackwener/opencli` 1.8.6（源码构建），Node.js v24；安装见第 8 节，以其上游文档为准，本仓库未验证 |
| Notion | 工作区管理员权限（创建内部集成、共享页面） | API 版本 `2026-03-11` |
| Notion 界面语言 | 中文或英文（侧栏采集按界面文字识别团队协作区） | 中文界面已在生产实测；英文字符串已内置但未实测；其他语言需在 site.json 中配置 `ui_*` 键（第 2 节） |
| 磁盘 | 建议 WORK 所在分区至少 10 GB 可用 | 生产 WORK 约 4.5 GB：快照 2.6 GB（单份约 436 MiB，保留 4 份 + 基线）、暂存 1.0 GB、状态 0.25 GB |
| 时区 | 定时器按本机时区触发 | 生产为 UTC+7 |

<a id="dep-2"></a>
## 2. 站点配置 `config/site.json`

要同步的工作区和团队协作区、侧栏采集的参数以及库和工具的位置，都由站点配置提供（`tools/site_config.py`，只用标准库）。每个工具启动时按以下顺序取得配置：

1. 环境变量 `NOTION_OBSIDIAN_SITE_CONFIG` 指定的文件（必须是绝对路径，且文件必须存在；空值视为未设置）；
2. 否则，只要 `WORK/config/site.json` 这个位置上有东西就读它。它必须是普通文件（指向普通文件的符号链接也可以）；悬空的符号链接或一个目录会报 `site config error: <路径> exists but is not a readable regular file`，不会被当作“没有 site.json”；
3. 否则使用内置默认值，即原 Godcreate 工作区与 `/data120` 下的默认布局，行为与引入站点配置之前完全相同（生成的库文件字节也不变）。

**site.json 必须写全 7 个必填键**：`workspace_id`、`workspace_label`、`teamspaces`、`sidebar_start_url`、`vault`、`prod_work`、`read_connection_name`。缺少任何一个，所有工具都以 `site config error: <文件>: missing required keys: …` 退出。这样，一份不完整的 site.json 不会悄悄沿用原部署的工作区、团队协作区或库路径。可以省略的只有 `opencli_session`、`nmig_path` 和四个 `ui_*` 键，省略时取下表中的内置默认值。列表类的键（`teamspaces` 和四个 `ui_*` 键）是**整体替换**，不与默认值合并。带占位符的示例见 [`examples/site.example.json`](../../examples/site.example.json)，7 个必填键都已列出。

### 2.1 各键说明与校验规则

“内置默认值”在没有 site.json 时全部使用；有 site.json 时，只有可省略的键会用到它。

| 键 | site.json 中 | 内置默认值 | 含义 |
|---|---|---|---|
| `workspace_id` | 必填 | 原 Godcreate 工作区的 ID | 读连接令牌必须属于这个工作区。`snapshot.py` 用 `users/me` 返回的 `bot.workspace_id` 与它比较，不一致时打印 `ABORT: token workspace mismatch (<令牌所属的工作区 ID>)` 并以退出码 5 结束，刷新随之报 `snapshot failed: token workspace mismatch`；`users/me` 的返回中没有 `bot.workspace_id` 时打印 `ABORT: users/me returned no bot.workspace_id …` 并以退出码 1 结束。`refresh.py --use-snapshot` 也会拒绝 `meta.workspace_id` 与它不同的快照 |
| `workspace_label` | 必填 | `Godcreate` | 用于生成的文件和说明：目录索引 `Notion_Obsidian/<workspace_label> 目录索引.md`、库内 `Notion_Obsidian/README.md`。首轮发布后再改，目录索引会换名 |
| `teamspaces` | 必填 | General、Quantitative Investing、x_to_notion、Godcreate Business、Godcreate AI工作空间 | 要同步的团队协作区，**按 Notion 侧栏中的先后顺序逐字填写**，每个成为库的一个顶层文件夹。侧栏采集、刷新对侧栏证据的核对、导出、库扫描和校验（C01、C08 等）都使用这份列表。可以只列出侧栏中的一部分，未列出的团队协作区不会同步（依据代码，未实测） |
| `sidebar_start_url` | 必填 | 原工作区 General 团队主页的链接 | 侧栏采集打开的页面：工作区中任意一个页面的 `https://` 链接（在 Notion 中“复制链接”即可）。侧栏显示的就是这个页面所在的工作区 |
| `opencli_session` | 可省略 | `nmig_ro_sidebar` | 侧栏采集使用的浏览器会话（`opencli browser <会话> …`）；侧栏失败时运行记录里的修复提示也写这个会话名 |
| `ui_add_prefixes` | 可省略 | `"添加到 "`、`"Add a page to "`、`"Add page to "`、`"Add to "` | 团队协作区行上“添加页面”按钮的 `aria-label` 前缀（注意结尾的空格），采集从这些按钮读出团队协作区名称 |
| `ui_skip_labels` | 可省略 | `团队协作区设置`、`Teamspace settings`、`打开`、`Open`、`更多`、`More` | 文字以这些开头的按钮不会被当作团队协作区的展开开关。例外：按钮文字与该团队协作区名称完全相同（不区分大小写）时照样采用，所以 `Open Source`、`More Ideas` 这类以界面文字开头的名称也能识别 |
| `ui_section_labels` | 可省略 | `即将开始的活动`、`最近`、`团队协作区`、`私人`、`收藏`、`共享`，以及英文 `Upcoming`、`Recents`、`Teamspaces`、`Private`、`Favorites`、`Shared` | 侧栏分区标题；文字与之完全相同的按钮不会被当作展开开关 |
| `ui_out_of_scope_skip` | 可省略 | `最近`、`Recents`、`收藏`、`Favorites`、`即将开始的活动`、`Upcoming` | 这些分区中的页面不列入证据的 `out_of_scope_top_level`（该列表只供参考，不影响同步） |
| `vault` | 必填 | `/data120/Obsidian/Godcreate` | 正式库。刷新默认发布到这里（在任何 WORK 中运行都是如此）；`refresh.py --vault`、`publish_vault.py`、`rollback.py` 拒绝其他库（除非加 `--allow-other-vault`），比较的是解析符号链接后的真实路径。最后一级必须是真实目录，不能是符号链接 |
| `prod_work` | 必填 | `/data120/Obsidian/notion-obsidian` | 生产 WORK。只有在这个 WORK 中运行时，写回工具才默认使用 `vault`；在其他 WORK 中必须显式给出 `--vault`。写回工具按解析符号链接后的真实路径判断；工具打印的提示命令是否带 `--vault` 则按字面比较（`wb_common.cli_command`），所以请照运行工具时 WORK 的写法填写（WORK 由 `tools/` 的位置推出，不解析符号链接） |
| `nmig_path` | 可省略 | WORK 旁边的 `notion-migration/`，即 `<WORK 的上级目录>/notion-migration`：默认布局为 `/data120/Obsidian/notion-migration`，在仓库克隆中运行时是仓库自带的 `notion-migration/` | 包含 `nmig` 包的目录，`snapshot.py`、`assets_fetch.py`、`readonly_client.py` 从这里导入（`python3 -I` 忽略 `PYTHONPATH`，只能在这里配置）。按第 3 节把 `nmig/` 装在 WORK 旁边时不必写 |
| `read_connection_name` | 必填 | `Godcreate` | 读连接（Notion 内部集成）的名称，只用于提示文字（例如新顶层页面未共享时，提示把哪个读连接添加到该页面）。填第 5 节所建读连接的名称 |

**校验规则。** site.json 会被严格检查，任何一项不合格都**不会悄悄回落到默认值**：每个工具（包括 `refresh.py`）在启动时就以 `site config error: <文件>: <原因>` 退出（退出码 1）。刷新因此不会生成轮次编号和报告，定时运行时只能在 `journalctl --user -u notion-obsidian-refresh@<模式>.service` 中看到这条消息。

- 文件必须是一个 JSON 对象，并写全上面 7 个必填键（缺少时报 `missing required keys: …`）；未知键（键名区分大小写）、重复键（`_` 注释键内部的重复键也算）、类型不对、空字符串和空列表都会被拒绝。标准 JSON 不能写注释，所以**以 `_` 开头的键视为注释**，会被忽略（如示例中的 `_comment`）。
- 字符串不能含控制字符（Unicode Cc 类，包括换行和制表符），也不能含无法编码为 UTF-8 的字符（孤立的代理字符）；除 `ui_*` 列表中的项外，也不能以空格开头或结尾。
- `workspace_id` 为 32 位十六进制数字，连字符可有可无，大小写不限（内部统一为带连字符的小写形式）。**示例文件中的占位符故意不合格**，复制后必须替换；这一行不能删除（必填键）。还不知道 ID 时先填 32 个 0，再按第 2.2 节第 2 步取得真实 ID。
- `teamspaces` 的每一项和 `workspace_label` 都会成为文件夹名或文件名（`workspace_label` 按生成的文件名 `<workspace_label> 目录索引.md` 检查），因此必须满足校验 C09 的文件名规则：不能含 `\ / : * ? " < > | # ^ [ ]` 和 `%`，不能含 `...`，必须是 Unicode NFC 形式，不能以空格开头或结尾，不能以 `.` 结尾，不能有连续两个空格，UTF-8 编码后不超过 255 字节。此外不能以 `.` 开头（隐藏文件夹），不能是 `Notion_Obsidian`、`_attachments`、`_templates`（不区分大小写）；`teamspaces` 中不能有重复名称（不区分大小写）。名称不合格的团队协作区需要先在 Notion 中改名。
- `teamspaces` 中的名称不能与 `ui_skip_labels` 或 `ui_section_labels` 中的某一项相同（不区分大小写，忽略首尾空格），例如不能叫 `More` 或 `Shared`，否则侧栏采集无法把团队协作区与界面按钮区分开；以这些文字**开头**的名称（如 `Open Source`）可以使用。
- `sidebar_start_url` 必须以 `https://` 开头；`opencli_session` 为 1–64 个字母、数字或 `_`、`-`、`.`。
- `vault`、`prod_work`、`nmig_path` 必须是绝对路径（JSON 中不能写 `~` 或 `$HOME`），读取时会被规范化（例如去掉 `..`）。三者还必须是不同的目录，且互不包含（按解析符号链接后的真实路径比较；省略 `nmig_path` 时按它的默认值比较），例如库不能放在 WORK 里面，否则报 `vault and prod_work must be separate directories, neither inside the other`。
- `NOTION_OBSIDIAN_SITE_CONFIG` 不是绝对路径或指向不存在的文件时同样报错；`WORK/config/site.json` 的位置上是悬空的符号链接或目录时也报错（见上文查找顺序）。

**环境变量 `NOTION_OBSIDIAN_SITE_CONFIG`。** 用于临时换用另一份配置（例如在演练副本中），值必须是绝对路径。`python3 -I` 只忽略 `PYTHON` 开头的环境变量，所以这个变量也会传给 `refresh.py` 启动的各个子工具。systemd 单元不设置它，定时运行总是读取 `WORK/config/site.json`，所以**生产配置请放在 `WORK/config/site.json`**，不要只在终端里设置环境变量，否则手动运行和定时运行会用两份不同的配置。

**检查当前生效的配置**（在 WORK 中运行，只读）：

```bash
python3 -I -B -c 'import sys; sys.path.insert(0, "tools"); import site_config as s; print(s.describe()); print(s.WORKSPACE_ID, list(s.TEAMSPACES)); print(s.VAULT, s.PROD_WORK, s.NMIG_PATH)'
```

第一行是 `site config: <所用的文件> (sha256 <前 12 位>)`，没有 site.json 时是 `site config: built-in defaults (sha256 …)`。每轮刷新的日志 `logs/refresh_<轮次>.log` 开头也会写这一行，排障时可据此确认那一轮用的是哪份配置。

**路径与目录。**

- 库、WORK 和 nmig 不必再放在 `/data120` 下，第 3 节给出了安装到自选位置的命令；三者必须是互不包含的目录。
- WORK 仍然是 `tools/` 的上级目录，由 `os.path.abspath(__file__)` 推出、不解析符号链接，所以 `tools/` 要**复制**而不是链接（原因见第 3 节）；`config/site.json` 放在 `WORK/config/` 下，`nmig_path` 的默认值（WORK 旁边的 `notion-migration/`）也由 WORK 推出。
- WORK 与库本身都必须是真实目录；它们的**上级目录**可以是符号链接，因为发布器、回退工具、刷新（`--vault` 检查与 `--allow-other-vault` 的判断）和写回工具（是否在 `prod_work` 中运行）比较的都是解析符号链接后的真实路径（realpath）。

**仍然写死、但不影响新部署的内容：**

| 内容 | 位置 | 说明 |
|---|---|---|
| 基线快照名 `snap_20261117T0145` | `tools/refresh.py` 的 `BASELINE_SNAPSHOT` | 清理时永不删除该名称的快照；新部署中不存在，无影响 |
| 库内说明的默认文字 | `tools/export_obsidian.py` 的 `README_LINES`、`README_LINES_NEXT` | 写的是原工作区与原路径；`workspace_label`、`teamspaces` 或 `prod_work` 不是默认值时，改用按站点配置生成的说明（`site_readme_lines()`） |
| systemd 单元 | `notion-obsidian/deploy/notion-obsidian-refresh@.service` | 指向默认路径，解释器 `/usr/bin/python3 -I`，默认布局照常使用；其他路径改用模板 `notion-obsidian-refresh@.service.in`（第 10 节） |

<a id="dep-2-2"></a>
### 2.2 部署到其他工作区（朋友部署）

在自己的 Notion 工作区部署时，按下面的顺序填写 site.json。前提：已完成第 3 节（安装代码并创建 `config/site.json`）、第 4 节（依赖）、第 5 节（创建读连接并共享顶层页面）、第 6 节（读令牌文件），并按第 8 节准备好 opencli 与 Chrome。下文的 `$WORK` 指你的 WORK。

> 验证情况：站点配置的改动已用仓库内的 fake_notion 端到端测试（127.0.0.1 上的模拟 Notion）验证；**尚未在真实的第二个工作区上实测**。下面的取值步骤依据代码整理，遇到问题请按第 7 步的报错顺序排查。

1. **先填不需要探测的键。** 编辑 `$WORK/config/site.json`，7 个必填键都要保留（少一个，所有工具都以 `site config error: … missing required keys: …` 退出）：
   - `vault`、`prod_work`：第 3 节选定的绝对路径，`prod_work` 就是 `$WORK`。`nmig_path` 填 `nmig/` 所在目录（`nmig/` 的上级）；它就是 `$WORK` 旁边的 `notion-migration/` 时可以删掉这一行，那正是默认值。三个目录必须互不包含；
   - `workspace_label`：给这个工作区起的名称（如 `MyWorkspace`），用于目录索引和库内说明；
   - `read_connection_name`：第 5 节读连接在 Notion 中的名称；
   - `sidebar_start_url`：工作区中任意一个页面的链接（`https://` 开头）。采集打开这个页面，侧栏显示的就是它所在的工作区；Chrome 同时登录了多个工作区时尤其要选对；
   - **`workspace_id` 先填 32 个 0**：`"workspace_id": "00000000000000000000000000000000"`。示例中的占位符文字故意不合格，留着它，所有工具都会以 `site config error` 退出；这一行也不能删除（删除后报 `missing required keys: workspace_id`）。第 2 步再换成真实 ID；
   - `teamspaces` 暂时保留占位名称（如 `["Team A", "Team B"]`），第 3 步再改。

   然后运行第 2.1 节的检查命令，第一行应为 `site config: <你的 WORK>/config/site.json (sha256 …)`。
2. **取得工作区 ID。** 在 WORK 中做一次快照探测，它只发出一次 `users/me` 请求，不读取任何页面：

   ```bash
   cd "$WORK" && python3 -I -B tools/snapshot.py --roots /dev/null --db "$(mktemp -d)/probe.db"; echo "exit=$?"
   ```

   `workspace_id` 还是第 1 步填的 32 个 0，与你的令牌必然不符：命令以退出码 5 结束，stderr 中有 `ABORT: token workspace mismatch (<你的工作区 ID>): this deployment serves workspace …`。把括号中的 ID 原样填入 `"workspace_id"`，再运行一次同一命令：这次不再出现 `ABORT` 行，而是因为 `/dev/null` 不是根清单而以 `JSONDecodeError` 退出。这是预期结果，说明工作区 ID 已经一致。若输出的是 `ABORT: users/me returned no bot.workspace_id (use the token of the read-only internal integration)`（退出码 1），说明读令牌文件里的不是内部集成的令牌，换成第 5 节所建读连接的令牌后再探测。探测会在 WORK 下创建 `blobs/tmp/` 和 `state/rate_gate.json`，属正常。另一种取法是用读连接令牌调用 Notion API `GET /v1/users/me`，返回中的 `bot.workspace_id` 就是这个 ID；不要把令牌写进命令行参数。
3. **取得团队协作区的准确名称和顺序。** 保持 Chrome 运行并登录你的工作区，用占位名称手动采集一次：

   ```bash
   cd "$WORK" && E=$(python3 -I -B tools/capture_sidebar.py); echo "exit=$? $E"
   jq '{order_match, teamspaces_out_of_scope, teamspace_order_observed, roots_per_teamspace, problems}' "$E"
   ```

   名称不对时退出码为 2，但仍会写出证据 `evidence/sidebar_<时间>.json`（命令输出的就是它的路径）：`teamspaces_out_of_scope` 按侧栏顺序列出侧栏里有、但不在 `teamspaces` 中的团队协作区名称（从每行“添加到 <名称>”按钮读出），`problems` 中有 `teamspace <名称> not found`。把要同步的名称**逐字**（含大小写和空格）按这个顺序填进 `teamspaces`；可以只选其中一部分（依据代码，未实测），但先后顺序必须与侧栏一致。再采集一次，期望退出码为 0、`order_match` 为 `true`、`problems` 为空、`roots_per_teamspace` 每项至少为 1。
   - 只在 stderr 输出 `capture failed: <类>: <消息>`、没有证据路径：opencli、浏览器桥接或会话不可用，见第 8 节和[故障排查 §2](../troubleshooting/troubleshooting.md#tr-sidebar)。
   - `teamspaces_out_of_scope` 和 `teamspace_order_observed` 都为空：一个团队协作区也没有识别出来，通常是 Notion 界面语言既不是中文也不是英文，或侧栏没有显示团队协作区分区（见第 4 步）。
   - 列出的名称属于另一个工作区：`sidebar_start_url` 不是你这个工作区的页面。
4. **核对同步范围的限制。**
   - **界面语言。** 采集按 Notion 网页界面的文字识别团队协作区和分区。中文界面已在生产实测；英文字符串已内置但未实测；其他语言需要把该语言的对应文字写进 `ui_add_prefixes`、`ui_skip_labels`、`ui_section_labels`、`ui_out_of_scope_skip`（列表整体替换默认值，要保留中文、英文就一并写上），或者把 Notion 界面切换为中文或英文。
   - **私人分区永远不同步。** 根页面只取自 `teamspaces` 中的团队协作区；“私人”（Private）、“共享”（Shared）等分区里的顶层页面不会同步，只记录在证据的 `out_of_scope_top_level` 中。需要同步的页面请移到某个团队协作区里。
   - **每个列出的团队协作区都要有共享给读连接的顶层页面。** 侧栏中没有顶层页面的团队协作区会让采集报 `teamspace <名称>: no root rendered` 并以退出码 2 结束；未共享给读连接的顶层页面会以 `new_roots_unshared` 提示并跳过（某个团队协作区的顶层页面全部未共享的情况未测试）。
   - **名称必须通过 C09 文件名规则，且不能与界面文字相同**（第 2.1 节的校验规则），否则 site.json 本身就会被拒绝。以界面文字开头的名称（如 `Open Source`、`More Ideas`）可以正常采集。
5. **预演。** 在 WORK 中预演一轮（预演不需要第 7.3 节的长期授权文件）：

   ```bash
   cd "$WORK" && python3 -I -B tools/refresh.py --mode full --dry-run; echo "exit=$?"
   ```

   期望：退出码 0、结果 `planned`；本轮日志 `logs/refresh_<轮次>.log` 的第一行为 `site config: <你的 WORK>/config/site.json (sha256 …)`；按第 9.1 节查看，`verify` 中 C01–C10 全部为 `PASS`；暂存库 `staging/<轮次>/vault/` 的顶层恰好是 `teamspaces` 中的各个文件夹和 `Notion_Obsidian/`，其中有 `Notion_Obsidian/<workspace_label> 目录索引.md`。
6. **正式首轮**：确认无误后按第 7.3 节准备长期授权文件，再按第 9 节运行，按第 10 节安装定时器。首轮发布后尽量不要再改 `teamspaces` 和 `workspace_label`。在 Notion 中给团队协作区改名或调整顺序后，要同步修改 `teamspaces`，否则采集失败、刷新退回旧证据（新顶层页面不会被发现）。反过来，改了 `teamspaces` 之后、新的采集成功之前，可用的旧证据都是按旧名称生成的，每一轮都会在读取 Notion 之前以 `sidebar teamspaces differ from config/site.json` 停止，所以改完要立即按第 3 步重新采集。改名后库中旧名称的文件夹可能需要维护者处理（未测试）。
7. **配置有误时的报错顺序。** 一轮刷新按“读取配置 → 侧栏采集 → 核对侧栏证据中的团队协作区 → 快照（先核对令牌所属的工作区）→ 导出 → 校验”的顺序执行，配置有误时报错通常按下表的先后出现，请先解决前面的。第 3 项在通过 API 读取任何 Notion 内容之前检查（此前只有侧栏采集在浏览器中读过侧栏），排在第 4 项的工作区核对之前。`--use-snapshot` 轮次不采集侧栏，也不调用 `snapshot.py`，先核对所给快照的工作区（第 4 项），再核对侧栏证据（第 3 项）：

   | 顺序 | 现象 | 常见原因 |
   |---|---|---|
   | 1 | 所有工具立即退出：`site config error: <文件>: <原因>`（退出码 1，刷新不生成轮次） | site.json 缺少必填键、语法或取值不合规（第 2.1 节） |
   | 2 | `capture_sidebar.py` 退出码 2（证据的 `problems` 中有原因，或 stderr 中有 `capture failed: …`）；从未成功采集过时，刷新以 `no usable sidebar evidence` 失败 | `teamspaces` 的名称或顺序与侧栏不符、界面语言不匹配、Chrome / 桥接 / 会话不可用、`sidebar_start_url` 不在该工作区 |
   | 3 | 刷新失败：`sidebar teamspaces differ from config/site.json: <证据文件> was made for [...], roots outside site.json: …`，运行记录说明本轮在读取 Notion 内容之前就停止了 | 本轮使用的侧栏证据是按另一份 `teamspaces` 生成的（证据的 `teamspace_order_required` 与 `teamspaces` 不同），或其中有团队协作区不在 `teamspaces` 里的根页面：最常见的是改了 `teamspaces` 后新的采集失败，刷新退回了按旧名称生成的旧证据；`--use-snapshot` 时是快照的根清单 `<快照>.roots.json`（第 7.2、9.2 节）或 `--sidebar` 指定的证据用了其他名称 |
   | 4 | 刷新失败：`snapshot failed: token workspace mismatch …` | `workspace_id` 与读连接令牌所属的工作区不符（`snapshot.py` 退出码 5，日志中有 `ABORT: token workspace mismatch` 行）；`--use-snapshot` 时是快照记录的 `meta.workspace_id` 与 `workspace_id` 不同。日志中是 `ABORT: users/me returned no bot.workspace_id …` 时，刷新只报 `snapshot failed`，原因是读令牌不是内部集成的令牌 |
   | 5 | 刷新失败：`export failed`，日志中有 `KeyError: '<名称>'` | 第 3 项已拦下大多数情况，只剩 `--use-snapshot` 同时给了 `--sidebar` 时还会出现：`--sidebar` 的证据与 `teamspaces` 一致，但快照的根清单 `<快照>.roots.json` 中有不在 `teamspaces` 里的名称（导出按快照的根清单建目录，第 3 项只核对证据） |
   | 6 | 校验 C01 / C08 为 `FAIL`（发布前为 `blocking checks failed`，发布后复验为 `published_post_verify_failed`） | 库中有不属于 `teamspaces` 的顶层文件夹，或笔记 frontmatter 的 `notion_teamspace` 不在 `teamspaces` 中：例如首轮发布后又改了 `teamspaces`，旧名称的文件夹和笔记仍在库里；或者库根目录放了其他文件 |

<a id="dep-3"></a>
## 3. 获取代码并安装（默认路径或自选路径）

### 3.1 默认布局（`/data120/Obsidian`）

```bash
# 1) 克隆仓库到任意位置，作为源码与升级来源
git clone https://github.com/shenchuangwl/AI_Notion_Obsidian.git ~/src/AI_Notion_Obsidian
cd ~/src/AI_Notion_Obsidian && git log -1 --oneline

# 2) 创建默认目录（需要 sudo）
sudo install -d -o "$USER" -g "$USER" /data120/Obsidian
mkdir -p /data120/Obsidian/notion-obsidian/tools /data120/Obsidian/notion-migration

# 3) 安装工具（只复制模块，不带 tests/）、systemd 单元与模板、nmig
cp -p ~/src/AI_Notion_Obsidian/notion-obsidian/tools/*.py /data120/Obsidian/notion-obsidian/tools/
cp -a ~/src/AI_Notion_Obsidian/notion-obsidian/deploy /data120/Obsidian/notion-obsidian/
cp -a ~/src/AI_Notion_Obsidian/notion-migration/nmig /data120/Obsidian/notion-migration/

# 4) 检查
ls /data120/Obsidian/notion-obsidian/tools | wc -l      # 期望 29
ls /data120/Obsidian/notion-migration/nmig              # __init__.py client.py config.py rest_inventory.py
```

不建 `config/site.json` 时同步的是原工作区。要在默认布局下同步自己的工作区，仍需按第 2.2 节创建 `config/site.json`，并且写全 7 个必填键：`vault` 与 `prod_work` 不能省略，填默认布局的路径即可；`nmig_path` 可以删除，它的默认值就是 WORK 旁边的 `/data120/Obsidian/notion-migration`：

```bash
install -d -m 700 /data120/Obsidian/notion-obsidian/config
install -m 640 ~/src/AI_Notion_Obsidian/examples/site.example.json /data120/Obsidian/notion-obsidian/config/site.json
nano /data120/Obsidian/notion-obsidian/config/site.json
# vault 改为 /data120/Obsidian/Godcreate，prod_work 改为 /data120/Obsidian/notion-obsidian，nmig_path 一行可删除；
# workspace_id 先填 32 个 0（不能删除），其余按第 2.2 节填写
```

### 3.2 安装到自选位置

WORK、库和 nmig 可以放在任意位置，只要把路径写进 `WORK/config/site.json`：`vault` 与 `prod_work` 必填，`nmig_path` 在 `nmig/` 装在 WORK 旁边的 `notion-migration/` 时可以省略。三个目录必须互不包含（例如库不能建在 WORK 里面）。下面以家目录为例（三个路径都可以换成你自己的）：

```bash
# 1) 克隆仓库（同 3.1）
git clone https://github.com/shenchuangwl/AI_Notion_Obsidian.git ~/src/AI_Notion_Obsidian

# 2) 选定路径并建目录（自己有写权限的位置不需要 sudo）
WORK=$HOME/Obsidian/notion-obsidian          # 工具工作目录 = tools/ 的上级目录
NMIG_DIR=$HOME/Obsidian/notion-migration     # 其中放 nmig/ 包；在 WORK 旁边，正是 nmig_path 的默认值
VAULT=$HOME/Obsidian/MyVault                 # 正式库，第 8 节创建并在 Obsidian 中打开
mkdir -p "$WORK/tools" "$NMIG_DIR"

# 3) 安装工具、systemd 单元与模板、nmig
cp -p ~/src/AI_Notion_Obsidian/notion-obsidian/tools/*.py "$WORK/tools/"
cp -a ~/src/AI_Notion_Obsidian/notion-obsidian/deploy "$WORK/"
cp -a ~/src/AI_Notion_Obsidian/notion-migration/nmig "$NMIG_DIR/"

# 4) 站点配置：把 vault / prod_work / nmig_path 改成上面的 $VAULT / $WORK / $NMIG_DIR 的展开值（绝对路径）；
#    nmig_path 等于 WORK 旁边的 notion-migration 时也可以删掉这一行（默认值相同）
install -d -m 700 "$WORK/config"
install -m 640 ~/src/AI_Notion_Obsidian/examples/site.example.json "$WORK/config/site.json"
echo "vault=$VAULT  prod_work=$WORK  nmig_path=$NMIG_DIR"   # 照这一行填写
nano "$WORK/config/site.json"   # 其余键按第 2.2 节填写；拿到真实 ID 前 workspace_id 先填 32 个 0（不能删除这一行）

# 5) 检查
ls "$WORK/tools" | wc -l       # 期望 29
ls "$NMIG_DIR/nmig"            # __init__.py client.py config.py rest_inventory.py
cd "$WORK" && python3 -I -B -c 'import sys; sys.path.insert(0, "tools"); import site_config as s; print(s.describe()); print(s.VAULT, s.PROD_WORK, s.NMIG_PATH)'
```

检查命令的第一行应为 `site config: <WORK>/config/site.json (sha256 …)`，第二行是三个路径（省略了 `nmig_path` 时第三项是默认值 `<WORK 的上级目录>/notion-migration`）；报 `site config error` 时按消息改正（规则见第 2.1 节），例如 `missing required keys: …` 表示删掉了必填键。之后各节命令中的 `/data120/Obsidian/notion-obsidian` 换成 `$WORK`，`/data120/Obsidian/Godcreate` 换成 `$VAULT`，`/data120/Obsidian/notion-migration` 换成 `$NMIG_DIR`；新开终端时要重新设置这三个变量。第 10 节的 systemd 单元要用模板渲染。

### 3.3 为什么复制而不用符号链接

- WORK 由 `os.path.abspath(__file__)` 推出，不解析符号链接。若 `tools/` 是指向仓库的链接，在 `tools/` 目录里用相对路径运行脚本（如 `cd tools && python3 refresh.py`）时，WORK 会变成仓库里的路径，状态会写到错误的位置，也读不到 WORK 下的 `config/site.json`。
- 升级 Runbook（第 12 节）用 `cp -a tools "$B/tools"` 备份当前工具；对符号链接只会备份链接本身，起不到备份作用。
- WORK 必须是真实目录，库（site.json 的 `vault`，默认 `/data120/Obsidian/Godcreate`）也必须是真实目录：发布器和写回工具拒绝符号链接形式的库。上级目录是符号链接没有关系，比较的是 realpath。

<a id="dep-4"></a>
## 4. 安装 Python 依赖

**方式 A（推荐，与生产一致）**：systemd 单元用 `/usr/bin/python3 -I` 启动，`-I` 会忽略用户级 site-packages，所以依赖要装在系统 Python 中。Ubuntu 24.04 的系统包版本满足 `requirements.txt`：

```bash
sudo apt update
sudo apt install python3 python3-requests python3-yaml python3-markdown-it python3-pexpect git jq util-linux
/usr/bin/python3 -I -c 'import requests, yaml, markdown_it, sqlite3; print("deps ok", sqlite3.sqlite_version)'
```

**方式 B（虚拟环境，Ubuntu 上需先 `sudo apt install python3-venv`）**：

```bash
python3 -m venv ~/.venvs/notion-obsidian
~/.venvs/notion-obsidian/bin/pip install -r ~/src/AI_Notion_Obsidian/requirements.txt
```

采用方式 B 时，后续所有命令里的 `python3` 都要换成 `~/.venvs/notion-obsidian/bin/python3`，并把第 10 节复制到 `~/.config/systemd/user/` 的 service 文件中 `ExecStart=` 的 `/usr/bin/python3` 改成同一个解释器。Ubuntu 24.04 的系统 Python 受 PEP 668 保护，直接 `pip install` 会被拒绝；`pip install --user` 装的包又会被 `-I` 忽略，所以不要用这两种方式。

工具在帮助、运行记录和暂停笔记中打印的命令一律写作 `python3 -I tools/…`（例如 `wb_common.cli_command` 生成的修复提示）。采用方式 B 时，先 `source ~/.venvs/notion-obsidian/bin/activate` 让 `python3` 指向虚拟环境，或把提示中的 `python3` 换成虚拟环境解释器再运行；否则会用到没有依赖的系统解释器。

<a id="dep-5"></a>
## 5. 创建 Notion 集成并共享页面

在 Notion 开发者门户的集成管理页（规格中记录的地址为 `https://app.notion.com/developers/connections`）创建内部集成。两个集成的权限要分开，规格依据见 [WRITEBACK_SPEC §2](../design/WRITEBACK_SPEC.md)。

| 项目 | 读连接（必需） | 写回连接（仅启用写回时） |
|---|---|---|
| 建议名称 | 任意，例如 `Notion Obsidian 只读`；把实际名称填进 site.json 的 `read_connection_name`（原工作区为 `Godcreate`） | 任意，例如 `<读连接名称>-Writeback`（原工作区为 `Godcreate-Writeback`） |
| 能力（Capabilities） | **只勾选** Read content；另勾选 Read user information without email addresses（用于成员数监控，不勾选时每轮都会出现成员数未知的额度警告）；不勾选 Update / Insert content 与评论 | Read content、Update content、Insert content；不勾选评论和用户信息 |
| 共享范围 | site.json `teamspaces` 中各团队协作区里要同步的每个顶层页面（每个团队协作区至少一个；默认为原工作区的五个团队协作区）：页面右上角 “••• → 连接 → 添加” | **只**共享测试用的叶子页面（正文任何深度都没有子页、子数据库或内联数据库）。共享父页会把全部后代一起授权 |
| 令牌变量 | `NOTION_TARGET_TOKEN` | `NOTION_WRITEBACK_TOKEN` |

注意：

- 新增的顶层页面必须共享给读连接，刷新才会纳入；未共享的顶层页面会在运行记录里以 `new_roots_unshared` 提示。
- 读连接在 Notion 中确认只读后，由所有者把确认时间写入 `config/writeback.json` 的 `read_integration_readonly_confirmed_at`（第 11 节）。不要靠发送写请求来“测试”它是否只读。
- 不要用读连接运行 `notion-migrate` 的 `relink`、`repair`、`cleanup` 等写命令，也不要用其他脚本绕开写回审批。

<a id="dep-6"></a>
## 6. 配置令牌文件

令牌只放在用户目录的两个文件中，绝不进入仓库、命令行参数、日志或聊天。下面用 `install` 从示例创建文件，再用编辑器把占位符替换成真实值（不要用 `echo` 写令牌，以免留在 shell 历史里）：

```bash
cd ~/src/AI_Notion_Obsidian
install -d -m 700 ~/.config/notion-migrate ~/.config/notion-obsidian
install -m 600 examples/notion-migrate.env.example ~/.config/notion-migrate/.env
nano ~/.config/notion-migrate/.env                      # 填入读连接令牌

# 仅在启用写回时：
install -m 600 examples/writeback.env.example ~/.config/notion-obsidian/writeback.env
nano ~/.config/notion-obsidian/writeback.env            # 填入写回连接令牌

# 只检查权限，不显示内容
stat -c '%a %U %n' ~/.config/notion-migrate/.env ~/.config/notion-obsidian/writeback.env ~/.config/notion-obsidian
```

期望前两行为 `600 <你的用户名> …`，第三行为 `700 <你的用户名> …`。

| 文件 | 变量 | 读取方与规则 |
|---|---|---|
| `~/.config/notion-migrate/.env` | `NOTION_TARGET_TOKEN`（必需）、`NOTION_VERSION`（可选，默认 `2026-03-11`） | `tools/notion_tokens.py`（refresh、writeback 的读取）与 `notion-migration/nmig/config.py`（snapshot、assets_fetch）。同名环境变量优先于文件。`NOTION_MIGRATE_ENV_FILE` 只改变 nmig 读取的文件，`notion_tokens.py` 仍读默认路径，所以请使用默认位置。权限非 600 时 nmig 只给出警告。`writeback.py` 另有 `--read-token-file` 参数可指定其他读令牌文件（开发者指南列为演练用参数）；`refresh.py` 没有对应参数，定时运行始终使用默认路径 |
| `~/.config/notion-obsidian/writeback.env` | `NOTION_WRITEBACK_TOKEN` | 只有 `writeback.py apply`、`rollback`、`audit-scope` 加载。必须是属于当前用户的普通文件、权限恰好 600，所在目录属于当前用户、权限恰好 700，否则拒绝运行；不读取环境变量。`writeback.py --token-file <路径>` 可指定其他写回令牌文件（同样要求 600 / 700，开发者指南列为演练用参数） |

需要立即撤销写权限时：在 Notion 测试页 “••• → 连接” 移除写回连接，或在开发者门户撤销该集成，见[操作手册 §5.4](../usage/operations-manual.md#sec-5-4)。

<a id="dep-7"></a>
## 7. 写回配置、根清单与长期授权文件

以下命令都在 WORK 中执行：

```bash
cd /data120/Obsidian/notion-obsidian
install -d -m 700 config
install -m 640 ~/src/AI_Notion_Obsidian/examples/writeback.example.json config/writeback.json
python3 -I -B -m json.tool config/writeback.json >/dev/null && echo 'JSON 格式正确'
python3 -I -B tools/writeback.py status          # 期望：模式 mode：off（配置 off）
```

示例配置的 `mode` 为 `"off"`，与代码默认值和 Runbook D4 一致：写回子命令只打印说明，不生成计划、不访问 Notion；刷新按 off 模式处理本地删除（下一轮按 Notion 恢复）。配置文件缺失时同样按 `off` 处理。

<a id="writeback-config"></a>
### 7.1 `config/writeback.json` 各键说明

配置以 `tools/wb_config.py` 的 `DEFAULTS` 为底，文件中的键覆盖默认值。**未知键、重复键、类型错误、NaN/Infinity 都会报错**，标准 JSON 不允许注释，所以说明只能写在这里。完整示例见 [`examples/writeback.example.json`](../../examples/writeback.example.json)。

| 键 | 默认值 | 含义 |
|---|---|---|
| `mode` | `"off"` | `off` → `plan`（只生成预览）→ `whitelist`（只写白名单页面）→ `full`。只能由所有者手工提高，工具只会自动降低 |
| `workspace_members` | `1` | 工作区成员数（配置值）；与 API 读到的人数取较大者，未知或 ≥ 2 时发出免费额度警告 `warn_block_limit` |
| `notion_plan` | `"free"` | Notion 套餐；非 `free` 时不按免费额度预警 |
| `whitelist_page_ids` | `[]` | 允许写回的页面 ID，按精确 ID 匹配，不含后代 |
| `whitelist_scope` | `{}` | `{页面ID: "page" 或 "subtree"}`；当前只支持逐页授权，出现 `subtree` 时有效模式被压到 `plan` |
| `whitelist_database_ids` | `[]` | 允许更新 / 新建行的数据库 ID |
| `automation_free_database_ids` | `[]` | 确认没有 Notion 自动化的数据库；数据库行写回只允许这些库 |
| `test_page_id` | `null` | 测试页 ID，与白名单页面同样被视为可写范围 |
| `plan_ttl_hours` | `24` | 计划有效期（小时，上限 168），过期后须重新生成 |
| `max_ops_per_page` | `50` | 单页拟操作块数上限，超出触发写回熔断（本人核对后用 `ack-anomaly` 认可） |
| `max_modified_notes` | `20` | 一次计划中本地修改笔记数上限，超出同样触发熔断 |
| `max_local_deletes` | `5` | 一轮新出现的本地缺失文件上限；刷新中超出则整轮暂停，写回计划中超出则熔断 |
| `max_batch_deletes` | `5` | 一次批准的页面删除（D 项）上限 |
| `pending_delete_ttl_days` | `14` | 本地删除登记为“待决删除”后的保留天数，到期未决定则按 Notion 恢复 |
| `allow_block_trash` | `false` | 是否允许删除块（B 项）；初始禁用 |
| `allow_page_move` | `false` | 是否允许跨父级移动页面（MV 项，仅 `full` 模式）；初始禁用 |
| `sync_settle_minutes` | `15` | Obsidian 桌面端启动后需等待的分钟数，未满时计划提示 `SYNC_SETTLING`，可执行项为 0 |
| `sync_burst_files` | `20` | 120 秒内集中变化达到该文件数时，相关文件暂缓写回 |
| `rate_limit_total_rps` | `2.5` | 所有 Notion 进程合计的请求速率上限（不得超过 3.0） |
| `rate_limit_writeback_during_refresh_rps` | `1.0` | 刷新进行期间写回的速率上限（不得超过合计上限） |
| `conflict_pause_threshold` | `20` | 一轮新冲突达到该数量时整轮暂停 |
| `source_trash_pause_threshold` | `10` | 一轮 Notion 端消失对象达到该数量时整轮暂停 |
| `source_change_pause_ratio` | `0.10` | 一轮 Notion 端改动页面比例达到该值时整轮暂停（0–1） |
| `send_silent_notifications` | `true` | 写回请求尽量不触发 Notion 通知 |
| `max_pages_per_plan` | `50` | 规格中的单计划页面数上限；当前代码只校验取值，未见其他使用 |
| `read_integration_readonly_confirmed_at` | `null` | 所有者确认读连接只读的时间或说明；为 `null` 时有效模式最高为 `plan` |

### 7.2 根清单（`config/roots_sidebar.json`，可选）

当前 `refresh.py` **不读取** `config/roots_sidebar.json`。每轮刷新从侧栏证据 `evidence/sidebar_<时间>.json` 生成 `state/roots_<时间>.json`，再作为 `snapshot.py --roots` 的输入。生产上的 `config/roots_sidebar.json` 是首次全量快照前准备的初始根清单。在新部署中，只有在侧栏采集尚不可用、需要按第 9.2 节手工完成首轮时才需要它。格式是一个数组，每项包含 `id`、`title`、`teamspace`、`teamspace_order`（按 site.json `teamspaces` 的顺序，从 1 开始）和 `root_order`（团队协作区内的顺序，从 1 开始），见 [`examples/roots_sidebar.example.json`](../../examples/roots_sidebar.example.json)。根对象是页面还是数据库由 `snapshot.py` 首次运行时自动识别，写入 `<快照>.roots.json`。

要求比字段列表更严格：`teamspace` 必须与 site.json `teamspaces` 中的名称逐字一致，每个列出的团队协作区各至少一个根，`teamspace_order` 与名称顺序一致。**示例文件中的 `teamspace` 是原工作区的名称**，部署到其他工作区时必须换成你的名称，例如 `teamspaces` 为 `["Team A", "Team B"]` 时：

```json
[
 {"id": "<顶层页面 ID>", "title": "<页面标题>", "teamspace": "Team A", "teamspace_order": 1, "root_order": 1},
 {"id": "<顶层页面 ID>", "title": "<页面标题>", "teamspace": "Team A", "teamspace_order": 1, "root_order": 2},
 {"id": "<顶层页面 ID>", "title": "<页面标题>", "teamspace": "Team B", "teamspace_order": 2, "root_order": 1}
]
```

否则 `--use-snapshot` 生成的侧栏证据为 `order_match=false`（`refresh.py` 的 `sidebar_from_snapshot` 要求观察到的团队协作区顺序与 `teamspaces` 完全相同）；出现 `teamspaces` 以外的名称时，刷新在导出之前就以 `sidebar teamspaces differ from config/site.json: …` 失败（`check_sidebar_teamspaces`；同时用 `--sidebar` 指定了与 `teamspaces` 一致的证据时，这项核对不看快照的根清单，导出会以 `export failed` 失败，日志中为 `KeyError: '<名称>'`）；缺少某个团队协作区时校验 C01（库顶层须恰好是 `teamspaces` 中的文件夹和 `Notion_Obsidian/`）/ C04 可能失败，`teamspace_order` 与名称不符时校验器还会给出警告。

### 7.3 长期授权文件（必需）

非 `--dry-run` 的刷新在读取快照和发布笔记之前检查 `approvals/standing_daily_refresh.approval.md` 是否存在，缺失时本轮以 `missing standing approval` 失败。程序不解析正文，正文是人工授权记录，发布时作为 `publish_vault.py --approval` 写入发布日志。

```bash
cd /data120/Obsidian/notion-obsidian
install -d -m 700 approvals
cp ~/src/AI_Notion_Obsidian/examples/standing_daily_refresh.approval.example.md approvals/standing_daily_refresh.approval.md
nano approvals/standing_daily_refresh.approval.md      # 按实际授权人、时间、范围改写
```

<a id="dep-8"></a>
## 8. 准备 Obsidian 库与侧栏采集

**库。** 创建一个专用的空目录作为库，并在 Obsidian 桌面端用“打开本地文件夹作为仓库”打开它：

```bash
mkdir -p /data120/Obsidian/Godcreate          # 默认布局；自选位置时为 site.json 的 vault（"$VAULT"）。必须是真实目录，不能是符号链接
```

- 发布后的库顶层只应有 site.json `teamspaces` 中各团队协作区的文件夹和 `Notion_Obsidian/`（校验 C01），请不要在库根目录放其他笔记。
- 在 Obsidian 的社区插件中安装并启用 custom-sort 3.2.0，它读取工具生成的 `sortspec` 按 Notion 顺序显示文件。`tools/plugin_bundle.py` 只在 `WORK/plugins/custom-sort/3.2.0/` 有经过哈希校验的插件文件时才可用，这些文件不在仓库中，新部署直接从社区插件安装即可。该工具没有 `--help`（会把参数当作输出路径并报错），用法见[开发者指南 §1](../development/developer-guide.md#dev-layout)。
- 多设备使用时，在首轮发布完成后再连接 Obsidian Sync 远程库。远程库里若已有旧机器的笔记，请改用第 0 节的迁移方式。

**侧栏采集。** 每轮刷新先运行 `capture_sidebar.py`，通过 `opencli browser <会话> ...`（会话名为 site.json 的 `opencli_session`，默认 `nmig_ro_sidebar`）在后台窗口打开 `sidebar_start_url`，只读读取 Notion 网页侧栏，确定顶层页面及其顺序。要求：

1. 已安装 `opencli`，并且 systemd 用户实例的 `PATH` 能找到它。生产为源码构建的 1.8.6；如需与生产版本一致，可以安装 npm 上的同版本 `npm install -g @jackwener/opencli@1.8.6`（**未验证**：此命令未在本仓库验证；不指定版本会装到 2.x，与 `opencli browser <会话> eval` 用法的兼容性也未验证）。浏览器桥接（Browser Bridge 扩展）与会话的建立方式以 opencli 上游文档为准。检查：

   ```bash
   command -v opencli node
   systemctl --user show-environment | grep '^PATH='     # 默认单元：必须包含 opencli 与 node 所在目录
   ```

   定时运行时 `opencli`（及它调用的 `node`）必须能在 service 的 `PATH` 中找到。默认单元 `notion-obsidian-refresh@.service` 不设置 `PATH`，沿用 systemd 用户实例的 `PATH`：若不包含，可在 `~/.config/environment.d/` 中添加 `PATH` 配置后重新登录，或把 `opencli` 安装到 `/usr/local/bin`（未在本仓库中验证）。用第 10 节模板渲染的单元在 `Environment=PATH=…` 中写明 `PATH`，渲染时要包含这两个目录。
2. 本机 Chrome **保持运行**，装有 opencli 的 Browser Bridge 扩展且已连接，并且已登录**你要同步的工作区**（即 `workspace_id` 对应的工作区）；侧栏中能看到 site.json `teamspaces` 列出的全部团队协作区。Chrome 关闭、扩展断开或登录失效时采集会失败（刷新退回旧证据，见下文）。
3. 手动试采一次：

   ```bash
   cd /data120/Obsidian/notion-obsidian && python3 -I -B tools/capture_sidebar.py
   ```

   成功时输出 `evidence/sidebar_<时间>.json` 的路径，退出码为 0，文件中 `order_match` 为 `true`。退出码 2 有两种情况：团队协作区名称或顺序与 `teamspaces` 不符、某个团队协作区读不到根页面或采集中止时，证据文件照样写出，原因在其中的 `problems`；桥接不可用等调用失败时不写证据文件，只在 stderr 打印 `capture failed: <类>: <消息>`。部署到其他工作区时，用这一步取得团队协作区名称的方法见第 2.2 节第 3 步。

采集失败时，刷新会退回使用最近一份 `order_match=true` 的旧证据，并在运行记录中警告；如果从未有过成功的证据，刷新会以 `no usable sidebar evidence` 失败。所以**定时刷新需要侧栏采集可用**。

<a id="dep-9"></a>
## 9. 首次快照、导出、校验与发布

一轮刷新依次执行：侧栏采集 → 快照（`snapshot.py`）→ 附件补抓（`assets_fetch.py`）→ 源端消失归档 → 只读库扫描 → 导出到 `staging/<轮次>/vault`（`export_obsidian.py`）→ 暂存库校验 C01–C10（`verify_vault.py`）→ 发布计划与暂停评估 → 发布（`publish_vault.py`）→ 发布后复验。

### 9.1 推荐方式：侧栏采集可用时

```bash
cd /data120/Obsidian/notion-obsidian

# 1) 预演：抓侧栏、全量快照、导出、校验、生成发布计划，但不写库
python3 -I -B tools/refresh.py --mode full --dry-run; echo "exit=$?"
```

预演结束时结果为 `planned`、退出码为 0。预演仍会在 WORK 写入侧栏证据、根清单、快照、暂存库、日志和报告，这是正常的。查看本轮编号和校验结果：

```bash
tail -n 1 logs/refresh_history.jsonl | python3 -I -B -c 'import json,sys; r=json.loads(sys.stdin.read()); print(r.get("run_id"), r.get("result"), r.get("verify"))'
```

`verify` 中 C01–C10 应全部为 `PASS`（C11 是敏感串警告，不阻断）。本轮日志 `logs/refresh_<轮次>.log` 的第一行 `site config: …` 应指向你的 site.json（使用默认值时为 `built-in defaults`）。确认无误后正式运行一轮：

```bash
# 2) 正式首轮：发布到 site.json 的 vault（默认 /data120/Obsidian/Godcreate）
python3 -I -B tools/refresh.py --mode full; echo "exit=$?"
```

首轮需要全量读取所有已共享页面，耗时取决于页面数量（生产上的增量轮约 40 分钟，service 超时为 6 小时）。退出码含义：0 = 已发布 / 预演 / 遇锁跳过；1 = 失败；2 = 整轮暂停待审阅；3 = 本人终端检查未通过。

### 9.2 备用方式：侧栏采集暂不可用时（仅用于首轮）

可以先按根清单手工做一份快照，再用 `--use-snapshot` 离线完成导出、校验和发布。这条路径不调用侧栏采集，但之后的定时轮次仍需要第 8 节的采集。

```bash
cd /data120/Obsidian/notion-obsidian
mkdir -p snapshots
cp ~/src/AI_Notion_Obsidian/examples/roots_sidebar.example.json config/roots_sidebar.json
nano config/roots_sidebar.json      # 换成真实的顶层页面 ID、标题与顺序，teamspace 换成 site.json teamspaces 中的名称（第 7.2 节）

TS=$(date +%Y%m%dT%H%M)
python3 -I -B tools/snapshot.py --roots config/roots_sidebar.json --db "snapshots/snap_$TS.db" --workers 4 --rate 2.5
python3 -I -B tools/assets_fetch.py --db "snapshots/snap_$TS.db"

python3 -I -B tools/refresh.py --use-snapshot "snapshots/snap_$TS.db" --dry-run; echo "exit=$?"
python3 -I -B tools/refresh.py --use-snapshot "snapshots/snap_$TS.db"; echo "exit=$?"
```

说明：`snapshot.py` 中断后用同一命令重跑会续抓；`--use-snapshot` 要求快照已完成（`meta.finished_at` 存在）；快照记录的 `meta.workspace_id`（`snapshot.py` 首次运行时写入）与 site.json 的 `workspace_id` 不同时，以 `snapshot failed: token workspace mismatch (<快照的工作区 ID>): …` 拒绝（没有记录该值的快照不做这项检查）。它从 `<快照>.roots.json` 生成本轮的侧栏证据，其中的团队协作区必须都在 `teamspaces` 中，否则以 `sidebar teamspaces differ from config/site.json` 停止（第 7.2 节）；这种轮次不会更新 `state/latest_snapshot.txt`，所以下一次定时增量轮会做一次完整读取。该备用路径依据代码整理，未在全新机器上实测。

### 9.3 检查首轮结果

```bash
cd /data120/Obsidian/notion-obsidian
RUN=$(tail -n 1 logs/refresh_history.jsonl | python3 -I -B -c 'import json,sys; print(json.loads(sys.stdin.read()).get("run_id") or "")'); echo "$RUN"
python3 -I -B -c 'import json,sys; s=json.load(open(sys.argv[1])); print(s.get("result"), s.get("verify"), (s.get("post_publish_verify") or {}))' "reports/$RUN/refresh_status.json"
less "reports/$RUN/run_record.md"
ls /data120/Obsidian/Godcreate               # site.json 的 vault：teamspaces 中各团队协作区的文件夹 + Notion_Obsidian
```

期望结果为 `published`（或 `published_with_holds`，表示部分对象被暂停，见[运维指南](../operations/operations-guide.md#ops-results)）。发布前的校验在 `reports/$RUN/verify/verify.json`，发布后的复验在 `reports/$RUN/post_publish_verify/verify.json`。打开 Obsidian 确认笔记、附件和排序正常。

<a id="dep-10"></a>
## 10. 安装 systemd 定时器并验证首轮

**第一步：安装 service 单元和两个 timer。** 默认布局（WORK 为 `/data120/Obsidian/notion-obsidian`）直接复制仓库中的单元文件，它对默认布局仍然有效：

```bash
mkdir -p ~/.config/systemd/user
cp /data120/Obsidian/notion-obsidian/deploy/notion-obsidian-refresh@.service \
   /data120/Obsidian/notion-obsidian/deploy/notion-obsidian-refresh-incremental.timer \
   /data120/Obsidian/notion-obsidian/deploy/notion-obsidian-refresh-full.timer \
   ~/.config/systemd/user/
# 采用虚拟环境（第 4 节方式 B）时，先把 ~/.config/systemd/user/notion-obsidian-refresh@.service 中
# ExecStart 的 /usr/bin/python3 改为虚拟环境的解释器
```

**安装在其他路径时**（第 3.2 节），不要复制 `notion-obsidian-refresh@.service`（其中写死了默认路径），改为用 `sed` 渲染模板 `deploy/notion-obsidian-refresh@.service.in`。模板有三个占位符：`@WORK@`（含 `tools/` 与 `config/site.json` 的 WORK）、`@PYTHON@`（装有依赖的解释器）、`@PATH@`（本次运行的 `PATH`，必须包含 `opencli` 和 `node` 所在目录，侧栏采集要用）：

```bash
WORK=$HOME/Obsidian/notion-obsidian      # 与 site.json 的 prod_work 写法完全相同
PY=/usr/bin/python3                       # 第 4 节方式 B 时换成虚拟环境的 python3
OPENCLI=$(command -v opencli) || echo '找不到 opencli：先按第 8 节安装，再重新执行本段'
NODE=$(command -v node) || echo '找不到 node：先安装 Node.js，再重新执行本段'
RUN_PATH="$(dirname "$OPENCLI"):$(dirname "$NODE"):/usr/local/bin:/usr/bin:/bin"
echo "$RUN_PATH"                          # 前两段应是 opencli 与 node 所在目录；出现 "." 说明没找到该命令
mkdir -p ~/.config/systemd/user
sed -e "s|@WORK@|$WORK|g" -e "s|@PYTHON@|$PY|g" -e "s|@PATH@|$RUN_PATH|g" \
    "$WORK/deploy/notion-obsidian-refresh@.service.in" > ~/.config/systemd/user/notion-obsidian-refresh@.service
cp "$WORK/deploy/notion-obsidian-refresh-incremental.timer" "$WORK/deploy/notion-obsidian-refresh-full.timer" ~/.config/systemd/user/
grep -n '@[A-Z]\+@' ~/.config/systemd/user/notion-obsidian-refresh@.service || echo '占位符已全部替换'
grep -E '^(WorkingDirectory|Environment|ExecStart)=' ~/.config/systemd/user/notion-obsidian-refresh@.service
```

WORK 必须是不含空格以及 `|`、`&`、`%`、`\` 的绝对路径（模板开头的说明也这样要求），解释器路径和 `RUN_PATH` 同样不要含这些字符：`|`、`&`、`\` 会破坏 `sed` 替换，`%` 是 systemd 的说明符前缀，空格会让 systemd 把未加引号的 `ExecStart=`、`Environment=PATH=` 拆成多段。渲染出的单元不设置 `NOTION_OBSIDIAN_SITE_CONFIG`，定时运行读取 `$WORK/config/site.json`。两个 timer 文件只引用 `notion-obsidian-refresh@<模式>.service`，不含路径，两种布局通用。

**第二步：校验并启用两个 timer**（两种布局相同）：

```bash
systemd-analyze --user verify ~/.config/systemd/user/notion-obsidian-refresh-incremental.timer ~/.config/systemd/user/notion-obsidian-refresh-full.timer
systemctl --user daemon-reload
systemctl --user enable --now notion-obsidian-refresh-incremental.timer notion-obsidian-refresh-full.timer
sudo loginctl enable-linger "$USER"       # 用户未登录时定时器也运行
loginctl show-user "$USER" -p Linger      # 期望 Linger=yes
systemctl --user list-timers --all 'notion-obsidian-*' --no-pager
```

只启用两个 timer，不要单独启用 service 模板。调度为：

| 单元 | 触发时间 | 内容 |
|---|---|---|
| `notion-obsidian-refresh-incremental.timer` | 每天 00:30、06:30、12:30、18:30（`OnCalendar=*-*-* 00/6:30:00`），随机推迟最多 10 分钟 | `notion-obsidian-refresh@incremental.service` → `refresh.py --mode incremental` |
| `notion-obsidian-refresh-full.timer` | 每周日 05:30，随机推迟最多 15 分钟 | `notion-obsidian-refresh@full.service` → `refresh.py --mode full` |

两个 timer 都设置了 `Persistent=true`，停机错过的轮次会在恢复后补跑。service 为 `Type=oneshot`、`Nice=10`、`TimeoutStartSec=6h`。

**验证第一次定时运行**（或立即手动触发一次增量服务）：

```bash
systemctl --user start notion-obsidian-refresh@incremental.service      # 可选：立即跑一轮，命令会等待本轮结束
journalctl --user -u notion-obsidian-refresh@incremental.service -n 50 --no-pager
cd /data120/Obsidian/notion-obsidian && tail -n 3 logs/refresh_history.jsonl | jq -r '[(.run_id // "-"),.mode,.result,(.finished // .at // "-")] | @tsv'
```

服务管理器会把退出码 2（暂停）和 3（拒绝）显示为 failed，请结合 `refresh_status.json` 判断。`skipped_lock_busy` 表示当时另一轮正在运行，本次直接跳过，不是故障。

<a id="dep-11"></a>
## 11. （可选）启用写回预览

写回始终需要所有者本人在自己的终端审批，按以下顺序逐步开放，详细操作见[操作手册 §2](../usage/operations-manual.md#sec-2) 与 [§4](../usage/operations-manual.md#sec-4)：

1. 所有者在 Notion 确认读连接只读后，编辑 `config/writeback.json`：`mode` 改为 `"plan"`，`read_integration_readonly_confirmed_at` 填写确认时间（如 `"2026-11-17T18:30+07:00"`），`test_page_id` 和 `whitelist_page_ids` 填测试叶子页的 ID。编辑前先备份，编辑后运行 `python3 -I -B -m json.tool config/writeback.json >/dev/null && python3 -I -B tools/writeback.py status`。配置损坏会使后续每一轮刷新失败。
2. 检查范围：`python3 -I -B tools/writeback.py whitelist-check`（只读）。
3. 在编辑任何笔记之前建立基线：`python3 -I -B tools/writeback.py plan --scope whitelist`。首次计划会把已有差异列为 `INITIAL_BACKLOG`，可执行数为 0，属正常。
4. 创建写回令牌文件（第 6 节）后，由所有者运行 `python3 -I -B tools/writeback.py audit-scope`，结果须含 `"ok": true`、`"extra": []`、`"unreachable": []`。
5. 真正写入时，由所有者临时把 `mode` 改为 `"whitelist"`、重新生成计划，再在自己的终端运行 `apply` 并输入现场挑战短语；验收后改回 `"plan"`。AI 不得代为执行这一步。

写回计划还要求本机 Obsidian 桌面主进程已运行满 `sync_settle_minutes`（默认 15 分钟），否则可执行项为 0（`SYNC_SETTLING`）。只有命令行、没有桌面的服务器上，写回无法通过这项检查。

<a id="dep-12"></a>
## 12. 生产升级与回退 Runbook 摘要

升级不只是“替换 tools/”：新版发布器第一次发布时会迁移 `state/export.db`，此后旧版发布器每一轮都会失败，所以 **`tools/` 与 `state/export.db` 必须一起部署、一起回退**。完整命令见[开发者指南 §6.2](../development/developer-guide.md#dev-runbook)，要点如下（全部在 WORK 中执行，期间编辑冻结，只由一位指定执行者操作）：

| 步骤 | 内容 |
|---|---|
| D1 | 前提：测试套件通过，发布物已校验签署 |
| D2 | 停两个 timer；确认两个 service 都不是 `active` / `activating`；`flock -n state/refresh.lock true` 直到空闲；`state/export.db-journal` 不得存在 |
| D3 | 新建 `backup/deploy-<时间>/`，备份 `tools/`、`config/`、状态文件清单，并用 SQLite 在线备份 `export.db`，核对 `integrity_check` 为 `ok` 和 6 个旧列，记录 SHA256 |
| D4 | 安装新 `tools/`（不含 `__pycache__`），必要时创建 `config/writeback.json`（默认 `off`） |
| D5 | 手动运行一轮 `python3 -I -B tools/refresh.py --mode incremental`，确认 C01–C10 为 PASS、`published_files` 已有 `staged_sha256`，再启动两个 timer |
| R1 | 停 timer，等待 `refresh.lock` 和 `writeback.lock` 空闲 |
| R2 | 新建 `backup/rollback-<时间>/` 备份当前状态，把当前 `tools/` 移走，恢复 D3 备份的旧 `tools/` |
| R3 | `export.db` 二选一：(a) 恢复部署前副本；(b) 删除 `staged_sha256` 列（SQLite ≥ 3.35）。绝不在已迁移的库上直接启动旧工具 |
| R4 | 把只有新工具使用的状态文件（`writeback.db`、`base/`、`auto_sync_hold.json` 等）移入回退目录，不删除 |
| R5 | 用旧工具手动跑一轮，退出码为 0 后启动两个 timer |

从仓库升级时，先 `git pull` 并核对版本，在 D4 把新版工具装入新的空目录后再替换，避免上游已删除的模块残留（旧 `tools/` 已在 D3 备份）：

```bash
mkdir tools.new && cp -p ~/src/AI_Notion_Obsidian/notion-obsidian/tools/*.py tools.new/ \
  && mv tools "$B/tools.replaced" && mv tools.new tools
for f in ~/src/AI_Notion_Obsidian/notion-migration/nmig/*.py; do cmp "$f" "/data120/Obsidian/notion-migration/nmig/${f##*/}"; done   # 无输出表示 nmig 无需更新
```

`config/site.json` 在 `config/` 中，替换 `tools/` 不会影响它（D3 会一并备份 `config/`）。仓库只收录了本工具用到的 nmig 4 个模块（原生产机上的 `nmig/` 还有迁移工具包的其他模块），所以只逐个比较仓库中的文件；有差异时用仓库中的版本替换对应文件。上述替换方式依据代码整理，未在生产升级中实测。回退**不会**撤销已写入 Notion 的内容；运行过写回的计划须先用新版工具处理（所有者本人运行 `writeback.py rollback` / `resolve`）。用户侧的冻结与恢复说明见[操作手册 §7.2](../usage/operations-manual.md#sec-7-2)。

<a id="dep-13"></a>
## 13. 部署检查清单

默认布局中的路径为 `/data120/Obsidian/...`；按第 3.2 节安装到其他位置时，以 site.json 中的 `vault`、`prod_work`、`nmig_path` 为准。

- [ ] WORK 的 `tools/` 有 29 个模块（含 `site_config.py`），`nmig_path` 下的 `nmig/` 存在，二者都是真实目录（复制，不是符号链接）
- [ ] 站点配置检查命令（第 2.1 节）的第一行为 `site config: <WORK>/config/site.json (sha256 …)`（在原工作区按默认布局部署、没有 site.json 时为 `built-in defaults`），`workspace_id`、`teamspaces`、`vault`、`prod_work`、`nmig_path` 都是预期值；`prod_work` 与实际运行工具的 WORK 路径写法完全相同；`vault`、`prod_work`、`nmig_path` 是三个互不包含的目录
- [ ] site.json 写全 7 个必填键，没有示例占位符（`workspace_id` 已换成真实 ID，不是占位文字或 32 个 0；路径键不含 `<…>`），`config/site.json` 只在 WORK 中，没有放进仓库
- [ ] 第 2.2 节第 2 步的快照探测不再出现 `ABORT: token workspace mismatch`
- [ ] `teamspaces` 与 Notion 侧栏中的名称逐字一致、先后顺序一致；每个团队协作区至少有一个共享给读连接的顶层页面
- [ ] `/usr/bin/python3 -I -c 'import requests, yaml, markdown_it'` 成功
- [ ] 读连接只读、已共享全部要同步的顶层页面，名称与 site.json 的 `read_connection_name` 一致；令牌文件 600、目录 700
- [ ] `config/writeback.json` 通过 JSON 检查，`writeback.py status` 显示预期模式
- [ ] `approvals/standing_daily_refresh.approval.md` 已按实际授权填写
- [ ] `capture_sidebar.py` 退出码 0，`order_match` 为 `true`、`problems` 为空；Chrome 保持运行且已登录要同步的工作区；service 的 `PATH` 能找到 `opencli` 和 `node`
- [ ] 预演结果 `planned`，日志第一行的 `site config:` 指向预期的配置
- [ ] 首轮结果 `published`，C01–C10 全部 PASS，库中 `teamspaces` 各团队协作区的文件夹和 `Notion_Obsidian/` 齐全
- [ ] 安装在其他路径时，`~/.config/systemd/user/notion-obsidian-refresh@.service` 由模板渲染，没有残留 `@…@` 占位符，`WorkingDirectory`、`ExecStart` 指向你的 WORK
- [ ] 两个 timer 已启用，`Linger=yes`，`list-timers` 中 NEXT 有时间
- [ ] 第一次定时运行后 `logs/refresh_history.jsonl` 新增记录且结果正常
- [ ] 仓库与 WORK 中没有任何令牌文件或真实凭据
