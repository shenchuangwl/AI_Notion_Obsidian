# AI_Notion_Obsidian

AI_Notion_Obsidian AI notion 自动同步 obsidian 与 obsidian 协调同步 notion

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Platform Linux / systemd](https://img.shields.io/badge/platform-Linux%20%2F%20systemd-FCC624?logo=linux&logoColor=black)
![Notion API 2026-03-11](https://img.shields.io/badge/Notion%20API-2026--03--11-000000?logo=notion&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

一套运行在 Linux 上的 Python 工具：把 Notion 工作区按原有层级、顺序和附件**定时单向导出**到 Obsidian 库；Obsidian 中的修改则先生成预览，**只有工作区所有者本人在自己的终端确认后**才写回 Notion，写入后立即读回并校验。

> 文档入口：[文档索引](docs/README.md) · [部署指南](docs/deployment/deployment-guide.md) · [操作手册](docs/usage/operations-manual.md) · [运维指南](docs/operations/operations-guide.md) · [故障排查](docs/troubleshooting/troubleshooting.md) · [开发者指南](docs/development/developer-guide.md) · [变更记录](CHANGELOG.md)

> **本版起可以部署到其他 Notion 工作区。** 工作区 ID、要同步的团队协作区、侧栏采集设置以及库、WORK、nmig 的路径都从 WORK 下的站点配置 `config/site.json` 读取（模板 [`examples/site.example.json`](examples/site.example.json)，部署到其他工作区的步骤见[部署指南 §2.2](docs/deployment/deployment-guide.md#dep-2-2)，键说明见[部署指南 §2](docs/deployment/deployment-guide.md#dep-2)与下文[移植性说明](#portability)）。建了这个文件就必须写全其中 7 个必填键。没有这个文件时使用内置默认值，也就是原工作区和 `/data120/Obsidian/` 下的原路径，行为与生成的库文件都与上一版相同。服务其他工作区的用法已用本机 `fake_notion` 假服务做过端到端测试，**尚未在真实的第二个 Notion 工作区上验证**（真实 Notion API、真实浏览器侧栏采集）。本版改动见 [CHANGELOG.md](CHANGELOG.md)。

## 目录

- [项目简介与建设背景](#intro)
- [主要功能](#features)
- [使用场景](#scenarios)
- [架构与数据流](#architecture)
- [技术栈及版本要求](#stack)
- [项目目录结构](#layout)
- [环境依赖与部署步骤](#deploy)
- [配置文件说明及环境变量示例](#config)
- [本地运行、构建和验证方法](#run)
- [常见问题及注意事项](#faq)
- [安全说明](#security)
- [文档索引](#docs)
- [移植性说明](#portability)
- [许可证](#license)
- [致谢与作者](#credits)

<a id="intro"></a>
## 项目简介与建设背景

项目所有者的知识库同时存在于 Notion 工作区 **Godcreate**（五个团队协作区：General、Quantitative Investing、x_to_notion、Godcreate Business、Godcreate AI工作空间）和 Obsidian 库中。Obsidian 库通过 Obsidian Sync 在多台设备间同步。目标是让 Notion 中的内容自动、完整地出现在 Obsidian 中，同时允许在 Obsidian 里做的修改**有控制地**回到 Notion，并保证不覆盖、不误改、不误删任何一侧的内容。

2026-11-17 完成首次全量迁移与每日增量同步部署；随后在开发沙箱中实现了经人工审批的写回功能，配套编写了导出契约 [SPEC v1.3](docs/design/SPEC.md)、写回规格 [WRITEBACK_SPEC v1.1](docs/design/WRITEBACK_SPEC.md) 和[设计稿](docs/design/BIDIRECTIONAL_DESIGN.md)。2026-11-21 部署到生产环境，并在一个测试页上完成了首次由所有者本人审批的真实写回（W1–W10 检查通过或有理由的不适用）。当前生产配置为只预览的 `plan` 模式，后续扩大写回范围须逐步授权（见[操作手册 §7.3](docs/usage/operations-manual.md#sec-7-3)）。

设计原则：**凡是不能证明安全的操作，一律不执行，只报告。** 自动管线对 Notion 只读；所有写入都必须经过预览、本人确认和写后核对。

<a id="features"></a>
## 主要功能

**Notion → Obsidian（自动、单向）**

- systemd 用户定时器：每天 00:30 / 06:30 / 12:30 / 18:30 增量刷新，每周日 05:30 全量重读。
- 通过浏览器只读采集 Notion 侧栏，按团队协作区和顶层页面的真实顺序建立目录；custom-sort 插件按 Notion 顺序显示文件。
- 只读快照（SQLite）+ 附件按 sha256 落盘；页面、目录笔记、数据库（含 `.base` 视图）、模板、内部链接、附件都转换为 Obsidian 格式。
- 导出到暂存库后由独立校验器检查 C01–C10（结构、身份、层级、顺序、排序配置、链接、附件、frontmatter、文件名、正文完整性），全部通过才发布；C11 敏感串只警告。
- 两阶段发布：先生成计划并评估暂停规则（源端大量改动或消失、冲突过多、本地大批删除、渲染器变化等），再按计划写入，每次替换前备份，发布后复验；可按日志撤销一次发布。
- 本地修改保护：本地改过的笔记不会被覆盖，两侧都改时把 Notion 版本另存到 `Notion_Obsidian/conflicts/`；工具从不删除库内文件。
- 库内运行记录（`Notion_Obsidian/运行记录/`）提示暂停、失败、未共享的新顶层页、侧栏采集失败与额度警告。

**Obsidian → Notion（手动、审批）**

- 模式逐级开放：`off` → `plan`（只预览）→ `whitelist`（只写白名单页面）→ `full`；工具只会自动降级，从不自动升级。
- `writeback.py plan` 生成带统一差异的预览，按 M（修改）/ N（新建）/ T（改名）/ D（删页）/ B（删块）/ MV（移动）/ C（冲突）分类，逐项列出拒绝原因。
- `apply` 只能由所有者本人在交互终端执行：终端检查 + 现场挑战短语 + 计划 SHA 与选择项绑定。
- 写入后定向读回、导出、复验并采纳为新基线，输出 W1–W10 写后检查；支持急停、续办、按项回退、未知结果人工核对。
- 安全阈值与熔断：单页操作数、修改笔记数、本地删除数、Sync 稳定期、批量变化、请求限速、Notion 免费额度预警等。

<a id="scenarios"></a>
## 使用场景

- 以 Notion 为主要编辑环境，希望在 Obsidian 中离线阅读、检索、做双链和图谱，并在多设备间同步。
- 需要一份可审计的 Notion 内容本地副本（快照、附件、发布日志和备份都在本机）。
- 偶尔在 Obsidian 中修订段落、待办或标题，希望在确认差异后安全地回写到 Notion，而不是手工复制粘贴。
- 需要在 AI 助手协助维护的环境中运行：AI 可以查看状态和预览，所有改变 Notion 的操作都留给本人确认。

<a id="architecture"></a>
## 架构与数据流

```mermaid
flowchart TB
  subgraph N2O["Notion → Obsidian：定时、单向（refresh.py）"]
    A["Notion 工作区"] -->|"浏览器只读（opencli）"| S["capture_sidebar.py<br/>侧栏证据"]
    A -->|"只读集成 API"| B["snapshot.py + assets_fetch.py<br/>只读快照与附件"]
    S -->|"顶层页面与顺序"| B
    B --> C["export_obsidian.py<br/>暂存库"]
    C --> D{"verify_vault.py<br/>C01–C10"}
    D -->|PASS| E["publish_vault.py<br/>计划 → 暂停评估 → 发布 → 复验"]
    D -->|FAIL| X["本轮失败<br/>不写库"]
  end
  V[("Obsidian 库<br/>Godcreate")]
  subgraph O2N["Obsidian → Notion：人工审批（writeback.py）"]
    H["wb_scan.py<br/>扫描本地改动"] --> I["plan / show<br/>预览与差异"]
    I --> J["所有者本人 apply<br/>终端检查 + 挑战短语"]
    J --> K["Notion<br/>写回集成"]
    K --> L["读回 → 导出 → 复验<br/>W1–W10"]
  end
  E -->|"发布"| V
  V -->|"本地编辑"| H
  L -->|"采纳为新基线"| V
```

两个方向共用 `state/refresh.lock`（不排队，遇锁即跳过或拒绝）和跨进程限速 `state/rate_gate.json`（合计 2.5 次/秒）。读令牌与写令牌严格分开：自动管线只用只读客户端，写客户端只在本人确认后的执行器中出现。

<a id="stack"></a>
## 技术栈及版本要求

| 组件 | 要求 | 实测版本 / 说明 |
|---|---|---|
| 操作系统 | Linux + systemd 用户实例 | Ubuntu 24.04.5 LTS，systemd 255 |
| Python | 3.12 | 3.12.3（纯 Python，无需编译） |
| requests | ≥ 2.31 | 2.31.0 |
| PyYAML | ≥ 6.0 | 6.0.1 |
| markdown-it-py | ≥ 3.0 | 3.0.0 |
| pexpect（仅测试） | ≥ 4.9 | 4.9 |
| SQLite（Python 内置） | ≥ 3.35 | 3.45.1 |
| Notion API | `Notion-Version: 2026-03-11` | 读写客户端固定此版本 |
| Obsidian | 桌面版（写回要求本机桌面端运行满 15 分钟） | 1.15.1；可选 Obsidian Sync |
| custom-sort 插件 | 3.2.0 | 按 Notion 顺序显示文件 |
| 侧栏采集 | Chrome + `opencli` 浏览器桥接 | `@jackwener/opencli` 1.8.6（源码构建），Node.js v24；安装方法见[部署指南 §8](docs/deployment/deployment-guide.md#dep-8)，以上游文档为准 |

<a id="layout"></a>
## 项目目录结构

```text
AI_Notion_Obsidian/
├── README.md
├── CHANGELOG.md                      # 变更记录
├── requirements.txt                  # requests、PyYAML、markdown-it-py；测试用 pexpect
├── .gitignore                        # 排除 *.env、*.db、运行时目录与缓存
├── docs/                             # 全部文档（见“文档索引”）
│   ├── README.md
│   ├── usage/ deployment/ operations/ troubleshooting/ development/
│   ├── design/                       # SPEC、WRITEBACK_SPEC、BIDIRECTIONAL_DESIGN
│   └── reference/                    # Obsidian Bases、custom-sort 核实记录
├── examples/                         # 站点配置、令牌文件、写回配置、根清单、长期授权的示例（占位符）
├── notion-migration/
│   └── nmig/                         # 内置的 Notion REST 工具包：client、config、rest_inventory
└── notion-obsidian/
    ├── deploy/                       # notion-obsidian-refresh@.service、-incremental.timer、-full.timer，
    │                                 # 以及供其他路径使用的 service 模板 notion-obsidian-refresh@.service.in
    └── tools/                        # 29 个模块
        ├── refresh.py                # 入口：一轮 Notion → Obsidian 刷新
        ├── writeback.py              # 入口：Obsidian → Notion 写回 CLI
        ├── site_config.py            # 站点配置 config/site.json 的读取与校验（只用标准库）
        ├── capture_sidebar.py  snapshot.py  assets_fetch.py  export_obsidian.py
        ├── verify_vault.py  publish_vault.py  rollback.py  rehearse.py  trash_archive.py
        ├── wb_*.py  md2blocks.py     # 写回：扫描、计划、执行、重抓、门禁、状态、配置、锁
        ├── readonly_client.py  writeback_client.py  notion_tokens.py  rate_gate.py
        ├── sortspec.py  plugin_bundle.py
        └── tests/                    # unittest 套件、fake_notion.py、两个手动回归脚本
```

运行时，WORK（`tools/` 的上级目录）下还会出现 `config/ state/ snapshots/ staging/ reports/ logs/ backup/ blobs/ approvals/ evidence/ plugins/ rehearsal/ rollback/` 等目录，它们都已列入 `.gitignore`，不进入版本库（站点配置 `config/site.json` 也在其中；其中 `evidence/`、`rehearsal/`、`rollback/` 会含真实页面标题、ID 或库内容，提交前请用 `git status` 确认没有误加）。各模块说明见[开发者指南 §1](docs/development/developer-guide.md#dev-layout)。

<a id="deploy"></a>
## 环境依赖与部署步骤

完整步骤见 **[部署指南](docs/deployment/deployment-guide.md)**。概要：

0. 决定站点配置。在原工作区、按原路径部署时可以不建 `config/site.json`，全部使用默认值。部署到**其他工作区**或**其他路径**时，把 [`examples/site.example.json`](examples/site.example.json) 复制为 `<WORK>/config/site.json`（WORK 即放 `tools/` 的目录），写全 7 个必填键 `workspace_id`、`workspace_label`、`teamspaces`、`sidebar_start_url`、`vault`、`prod_work`、`read_connection_name`（缺一个，所有工具都以 `site config error: … missing required keys: …` 退出）；`opencli_session`、`nmig_path` 和四个 `ui_*` 键可以省略（见[移植性说明](#portability)；工作区 ID 与团队协作区名称的取得方法见[部署指南 §2.2](docs/deployment/deployment-guide.md#dep-2-2)）。下文和其他文档里的 `/data120/Obsidian/...` 只是默认路径，按自己的 `site.json` 替换即可。
1. 准备 Ubuntu 24.04、Python 3.12 与依赖：`sudo apt install python3-requests python3-yaml python3-markdown-it python3-pexpect git jq util-linux`（默认的 systemd 单元用 `/usr/bin/python3 -I` 启动，依赖需装在系统 Python 中；也可用虚拟环境，并在第 7 步用模板生成使用该解释器的 service）。
2. 克隆仓库，把 `notion-obsidian/tools/*.py` 和 `notion-obsidian/deploy/` **复制**到 WORK（默认 `/data120/Obsidian/notion-obsidian/`），把 `notion-migration/nmig/` 复制到 `nmig_path` 目录下（默认是 WORK 旁边的 `notion-migration/`，默认布局即 `/data120/Obsidian/notion-migration/`）。不要用符号链接代替复制（见[移植性说明](#portability)）。
3. 在 Notion 创建只读集成并共享各顶层页面（读令牌必须属于 `site.json` 中 `workspace_id` 指定的工作区）；需要写回时另建只共享测试页的最小权限写回集成。
4. 按 `examples/` 创建令牌文件（600，目录 700）、`config/writeback.json`（默认 `off`）和 `approvals/standing_daily_refresh.approval.md`。
5. 在 Obsidian 中打开库目录（`site.json` 的 `vault`，默认 `/data120/Obsidian/Godcreate`），安装 custom-sort 3.2.0；配置 opencli 侧栏采集并试采一次。**侧栏采集至少成功一次之前，定时刷新会以 `no usable sidebar evidence` 失败**（首轮可按[部署指南 §9.2](docs/deployment/deployment-guide.md#dep-9) 用根清单离线完成，但定时轮次仍需要采集）。
6. `python3 -I -B tools/refresh.py --mode full --dry-run` 预演，确认 C01–C10 全部 PASS 后正式运行一轮。运行日志 `logs/refresh_<RUN>.log` 开头的 `site config: …` 一行写明本轮用的是哪个站点配置文件（或 `built-in defaults`），以及生效设置的 sha256 前 12 位。
7. 安装 systemd 单元：按默认路径和系统 Python 部署时，直接把 `deploy/` 下的 `notion-obsidian-refresh@.service` 与两个 timer 复制到 `~/.config/systemd/user/`；使用其他路径或解释器时，service 改由模板 `deploy/notion-obsidian-refresh@.service.in` 生成（按文件开头的 `sed` 命令替换 `@WORK@`、`@PYTHON@`、`@PATH@`，`@PATH@` 须包含 opencli 与 node 所在目录，WORK 不能含空格、`|` 或 `&`，见[部署指南 §10](docs/deployment/deployment-guide.md#dep-10)），两个 timer 照原样复制。然后 `daemon-reload`，`enable --now` 两个 timer，`loginctl enable-linger`。

<a id="config"></a>
## 配置文件说明及环境变量示例

| 文件 / 变量 | 位置 | 说明 |
|---|---|---|
| `config/site.json` | WORK 下，可选 | 站点配置：工作区 ID、团队协作区、侧栏采集、库 / WORK / nmig 路径等 13 个键。建了这个文件就必须写全 7 个必填键（`workspace_id`、`workspace_label`、`teamspaces`、`sidebar_start_url`、`vault`、`prod_work`、`read_connection_name`），只有 `opencli_session`、`nmig_path` 和四个 `ui_*` 键可以省略；以 `_` 开头的键是注释。文件不存在时全部使用内置默认值（原工作区与原路径）；这个位置上是悬空的符号链接或目录时报错，不当作没有文件。缺少必填键、JSON 损坏、未知键、重复键或取值不合规时，所有工具在启动时以 `site config error: …` 退出。[键说明](#portability) |
| `NOTION_OBSIDIAN_SITE_CONFIG` | 环境变量，可选 | 改用这个变量指定的站点配置文件，代替 `WORK/config/site.json`；值必须是绝对路径，不是绝对路径或文件不存在时同样报 `site config error`。`python3 -I` 只忽略 `PYTHON*` 变量，所以它对 `-I` 启动的工具有效，`refresh.py` 调用的子工具也会继承。主要用于测试与演练 |
| `NOTION_TARGET_TOKEN` | `~/.config/notion-migrate/.env`（600）或同名环境变量 | 读连接令牌（必需）；环境变量优先 |
| `NOTION_VERSION` | 同上，可选 | 默认 `2026-03-11`，只影响 snapshot / assets_fetch |
| `NOTION_MIGRATE_ENV_FILE` | 环境变量，可选 | 只改变 nmig 读取的文件位置；refresh / writeback 仍读默认路径，建议不用 |
| `NOTION_WRITEBACK_TOKEN` | `~/.config/notion-obsidian/writeback.env`（文件 600、目录 700，属主为当前用户） | 写回连接令牌，只有 `apply` / `rollback` / `audit-scope` 加载；不读环境变量。`writeback.py` 另有 `--token-file`（写回令牌文件，同样须 600 且目录 700）与 `--read-token-file`（读令牌文件）参数，开发者指南把它们列为演练用参数；`refresh.py` 没有对应参数，定时运行始终使用默认路径 |
| `config/writeback.json` | WORK 下 | 写回模式、白名单、阈值、限速等 26 个键；未知键会报错。[键说明](docs/deployment/deployment-guide.md#writeback-config) |
| `approvals/standing_daily_refresh.approval.md` | WORK 下 | 定时发布的长期授权记录；缺失时刷新在发布前失败 |
| `config/roots_sidebar.json` | WORK 下，可选 | 初始根清单，仅用于侧栏采集不可用时手工完成首轮快照；`refresh.py` 不读取 |
| systemd 单元 | `~/.config/systemd/user/` | 来自 `notion-obsidian/deploy/`：默认路径直接用 `notion-obsidian-refresh@.service`，其他路径或解释器由模板 `notion-obsidian-refresh@.service.in` 生成；两个 timer 通用 |

站点配置示例（7 个必填键；完整模板见 [`examples/site.example.json`](examples/site.example.json)，其中 `workspace_id` 是一句说明文字，故意无法通过校验，不填写就运行会以 `site config error` 停止）：

```json
{
  "workspace_id": "<32 位十六进制的 Notion 工作区 ID，可带连字符>",
  "workspace_label": "MyWorkspace",
  "teamspaces": ["Team A", "Team B"],
  "sidebar_start_url": "https://app.notion.com/p/<工作区内任意页面的 32 位 ID>",
  "vault": "/home/<user>/Obsidian/MyVault",
  "prod_work": "/home/<user>/Obsidian/notion-obsidian",
  "read_connection_name": "<读连接在 Notion 中的名称>"
}
```

这里省略了 `nmig_path`，它取默认值，即 WORK 旁边的 `notion-migration/`（WORK 为上面的 `/home/<user>/Obsidian/notion-obsidian` 时就是 `/home/<user>/Obsidian/notion-migration`）；`nmig/` 装在别处时再加上这个键。`vault`、`prod_work`、`nmig_path` 必须是三个互不包含的目录。

`workspace_id` 填错时（例如还不知道 ID、先填了 32 个 0），快照在读取任何页面之前以 `ABORT: token workspace mismatch (<ID>): …` 停止（退出码 5），括号里是读令牌实际所属的工作区 ID；刷新时这一行在库外日志 `logs/refresh_<RUN>.log` 中，运行记录会说明原因。确认它就是要同步的工作区后，把它填进 `workspace_id`（完整步骤见[部署指南 §2.2](docs/deployment/deployment-guide.md#dep-2-2)）。`users/me` 的返回中没有 `bot.workspace_id` 时（读令牌不是内部集成的令牌），快照以 `ABORT: users/me returned no bot.workspace_id …` 停止（退出码 1），刷新只报 `snapshot failed`。

令牌文件示例（[`examples/notion-migrate.env.example`](examples/notion-migrate.env.example)、[`examples/writeback.env.example`](examples/writeback.env.example)）：

```dotenv
# ~/.config/notion-migrate/.env
NOTION_TARGET_TOKEN=<your-read-only-integration-token>
# NOTION_VERSION=2026-03-11

# ~/.config/notion-obsidian/writeback.env
NOTION_WRITEBACK_TOKEN=<your-write-back-integration-token>
```

写回配置示例节选（完整文件见 [`examples/writeback.example.json`](examples/writeback.example.json)）：

```json
{
  "mode": "off",
  "whitelist_page_ids": [],
  "whitelist_scope": {},
  "test_page_id": null,
  "plan_ttl_hours": 24,
  "max_local_deletes": 5,
  "sync_settle_minutes": 15,
  "rate_limit_total_rps": 2.5,
  "read_integration_readonly_confirmed_at": null
}
```

另有 [`examples/roots_sidebar.example.json`](examples/roots_sidebar.example.json)（根清单格式）和 [`examples/standing_daily_refresh.approval.example.md`](examples/standing_daily_refresh.approval.example.md)（长期授权模板）。

<a id="run"></a>
## 本地运行、构建和验证方法

本项目是纯 Python，**没有构建步骤**。所有命令都用 `python3 -I -B` 运行（`-I` 忽略 `PYTHONPATH` 等 `PYTHON*` 环境变量和用户级 site-packages，也不把脚本目录加入 `sys.path`；`NOTION_TARGET_TOKEN` 等普通环境变量仍然生效。`-B` 不写字节码缓存）。

**1. 查看命令帮助（不访问 Notion）**

```bash
cd notion-obsidian
python3 -I -B tools/refresh.py --help
python3 -I -B tools/writeback.py --help
```

**2. 单元测试全套**（在仓库根目录执行）

```bash
# 测试按默认站点配置运行。WORK 是仓库里的 notion-obsidian/，nmig_path 的默认值（WORK 旁边的 notion-migration/）
# 就是仓库自带的 nmig，不需要另外安装（见开发者指南 §2）
mkdir -p notion-obsidian/state notion-obsidian/config                     # 测试夹具（已被 .gitignore 排除）
cp examples/writeback.example.json notion-obsidian/config/writeback.json

PY=/usr/bin/python3        # 依赖装在虚拟环境时改为其解释器，如 PY=~/.venvs/notion-obsidian/bin/python3
T=$(mktemp -d) && mkdir -p "$T/home" "$T/tmp"
env -i PATH=/usr/bin:/bin HOME="$T/home" TMPDIR="$T/tmp" LANG=C.UTF-8 \
  "$PY" -I -B -m unittest discover -s notion-obsidian/tools/tests -p 'test_*.py'
```

`env -i PATH=/usr/bin:/bin` 下的 `python3` 总是解析为系统解释器 `/usr/bin/python3`，即使已激活虚拟环境也一样，所以要用 `PY` 指定装有依赖的解释器。测试只使用本机的 `fake_notion.py` 假服务和临时目录，不访问真实 Notion。2026-11-21 实测共 1175 项、约 21 分钟（2026-11-29 实测；本版之前为 1088 项）；准备好夹具后预期为 1 个错误（该测试读取未收入仓库的内部实现约定文档 `IMPL_CONTRACT.md`）和 8 个跳过（5 项文档一致性测试找不到沙箱路径下的 README-DEV.txt / 规格文档，3 项依赖开发沙箱数据）。用 `requirements.txt` 在虚拟环境中安装的较新版本（markdown-it-py 4.3.0、requests 2.34.2、PyYAML 6.0.4）结果相同。详见[开发者指南 §4.1](docs/development/developer-guide.md#dev-tests)。

测试以仓库内的 `notion-obsidian/` 为 WORK，并假定那里**没有** `config/site.json`。不要在仓库的 `notion-obsidian/config/` 下创建 `site.json`：该目录被 `.gitignore` 排除，`git status` 看不到它，但它会悄悄改变所有测试和从仓库运行的工具所用的设置。需要用另一套站点配置测试时，把配置写到临时文件，只在子进程中设置 `NOTION_OBSIDIAN_SITE_CONFIG`（见[开发者指南 §8](docs/development/developer-guide.md#dev-site-config)）。

**3. 端到端测试**（fake_notion + 伪终端审批，需要 pexpect；沿用上一步的 `PY` 与 `T`）

```bash
env -i PATH=/usr/bin:/bin HOME="$T/home" TMPDIR="$T/tmp" LANG=C.UTF-8 \
  "$PY" -I -B -m unittest discover -s notion-obsidian/tools/tests -p 'test_e2e_*.py' -v
```

2026-11-29 实测 31 项（含本版新增的 `test_e2e_other_site.py` 9 项）、约 4 分钟（235 秒），全部通过。

**4. 在已部署的环境中验证**（在 WORK 中，默认 `/data120/Obsidian/notion-obsidian`）

```bash
python3 -I -B tools/refresh.py --mode incremental --dry-run      # 预演到发布前，不写库（仍写快照、暂存与报告）
python3 -I -B tools/writeback.py status                          # 只读：模式、计划、待确认改动、暂停对象
python3 -I -B tools/verify_vault.py --snapshot snapshots/snap_<TS>.db --sidebar <本轮使用的侧栏证据> \
  --vault staging/<RUN>/vault --out /tmp/verify-<RUN> \
  --roots-kinds snapshots/snap_<TS>.db.roots.json --snapshot-immutable \
  --expected-deviations reports/<RUN>/expected_deviations.json
```

以上参数与刷新时使用的一致（`refresh.py` 的 `verify_args`）；省略 `--expected-deviations` 时，已登记的本地偏差（本地新建、对象暂停、改名覆盖、Sync 冲突副本等）可能被判为 FAIL，与刷新记录的结论不一致。本轮实际使用的侧栏证据见 `reports/<RUN>/refresh_status.json` 的 `sidebar`（有 `sidebar_effective` 时以它为准）。`verify_vault.py` 的 `--out` 必须在库外；结果写入 `<out>/verify.json`，`status_by_check` 中 C01–C10 应为 `PASS`。

<a id="faq"></a>
## 常见问题及注意事项

| 问题 | 说明 |
|---|---|
| 历史里出现 `skipped_lock_busy` | 另一轮刷新或写回正在运行，本次直接跳过，不是故障。[详见](docs/troubleshooting/troubleshooting.md#tr-refresh) |
| 写回计划可执行数为 0、提示 `SYNC_SETTLING` | 本机 Obsidian 桌面端需运行满 15 分钟且 Sync 完成，然后重新生成计划。[详见](docs/troubleshooting/troubleshooting.md#tr-writeback) |
| 首次计划出现大量 `INITIAL_BACKLOG` | 启用前已有的差异，属正常；不要批量认可。[详见](docs/usage/operations-manual.md#sec-2) |
| 库里出现 `(Notion 版本 …)` 冲突副本 | 两边都改了同一笔记，原笔记保留，需自行合并。[详见](docs/usage/operations-manual.md#sec-5-1) |
| 一轮结果为 `paused_for_review` | 触发了整轮暂停规则，阅读库内 `-已暂停.md` 后由本人放行或放弃。[详见](docs/operations/operations-guide.md#ops-paused) |
| `sidebar_fresh=false` 或 `no usable sidebar evidence` | 侧栏采集失败；新部署必须先让 opencli 采集成功一次。[详见](docs/troubleshooting/troubleshooting.md#tr-sidebar) |
| 修改 `config/writeback.json` 后每轮刷新都失败 | JSON 损坏或出现未知键；用备份恢复并用 `json.tool` 和 `writeback.py status` 检查。[详见](docs/usage/operations-manual.md#sec-4-2) |
| 轮次失败：`sidebar teamspaces differ from config/site.json` | 本轮的侧栏证据是按另一份 `teamspaces` 生成的（常见于改了 `teamspaces` 后新的采集还没成功），刷新在读取 Notion 内容之前就停止了。核对 `teamspaces` 与侧栏后重新采集一次。[详见](docs/troubleshooting/troubleshooting.md#tr-sidebar) |
| 令牌权限报错或 `token workspace mismatch` | 写回令牌须 600 / 目录 700；读令牌必须属于 `config/site.json` 中 `workspace_id` 指定的工作区（没有 site.json 时为原工作区）。刷新失败原因为 `snapshot failed: token workspace mismatch` 时，按运行记录的提示核对 `workspace_id` 或换成本工作区的读令牌（见上文[站点配置示例](#config)）。[详见](docs/troubleshooting/troubleshooting.md#tr-env) |

注意事项：

- 不要手动删除生产快照、暂存库、锁文件、待决计划或备份；快照每份约 436 MiB，程序自动保留最新 4 份。
- 手工查看 SQLite 一律使用 `mode=ro`；不要手工迁移 `export.db`。升级时 `tools/` 与 `state/export.db` 必须一起部署、一起回退（[Runbook](docs/development/developer-guide.md#dev-runbook)）。
- 部署、回退或本地还原前要宣布编辑冻结，所有设备暂停编辑并退出 Obsidian。
- 生产工具即使改了 `--vault` 也会写自己的状态；演练请用独立完整的工作副本。

<a id="security"></a>
## 安全说明

- **仓库中没有任何真实令牌、密码或密钥。** 测试代码中的 `ntn_…` 字符串和私钥开头行（`notion-obsidian/tools/tests/test_clients.py`、`test_verify_vault.py`）都是假数据，不对应任何凭据。真实令牌只放在用户目录的令牌文件中（读令牌也可用环境变量 `NOTION_TARGET_TOKEN` 提供）；`.gitignore` 排除了 `*.env`、`.env*`、`*.db` 和 WORK 下的全部运行时目录（`config/ state/ snapshots/ staging/ reports/ logs/ backup/ blobs/ approvals/ evidence/ plugins/ rehearsal/ rollback/`）；`examples/` 只含 `<your-...-token>` 形式的占位符。校验器的 C11 会对库内类似 `ntn_` / `secret_` 的长串发出警告。
- **读写分离。** 自动管线只通过 `ReadOnlyClient` 访问 Notion，发送前拦截 GET / search / query 以外的任何请求；写回令牌只在 `apply`、`rollback`、`audit-scope` 中加载，且要求文件 600、目录 700、属主为当前用户。
- **本人审批门禁。** 写入、续办、回退以及各种 y/N 决定都要求交互终端；`apply` 还需原样输入程序现场生成的挑战短语。检测到管道、非交互或 AI / CI 环境标记时拒绝执行。
- **AI 边界。** AI 助手只能运行 `status`、`plan`、`show`、`whitelist-check` 等只读命令；不得运行 `apply`、`rollback`、`tools/rollback.py --apply`，不得获取、转述或代输挑战短语与令牌，也不得用其他 Notion 连接或脚本绕开审批。
- **急停与撤权。** `touch state/WRITEBACK_STOP` 立即阻止后续写回；也可在 Notion 中移除写回集成的页面访问或撤销该集成。
- 文档与代码中出现的 Notion 页面 / 工作区 ID 只是对象标识，访问仍需要对应集成的令牌。发现安全问题时，请使用仓库 Security 标签页中的 “Report a vulnerability” 私密报告（需所有者在仓库的 Settings → Code security 中启用 Private vulnerability reporting 后才会出现）；**不要在公开 Issue 中粘贴任何令牌、页面 ID 以外的笔记内容或日志全文**。

<a id="docs"></a>
## 文档索引

| 分类 | 文档 |
|---|---|
| 索引 | [docs/README.md](docs/README.md) |
| 使用 | [操作手册（用户侧）](docs/usage/operations-manual.md) |
| 部署 | [部署指南](docs/deployment/deployment-guide.md) |
| 运维 | [运维指南](docs/operations/operations-guide.md) |
| 排障 | [故障排查](docs/troubleshooting/troubleshooting.md) |
| 开发 | [开发者指南（含部署 / 回退 Runbook）](docs/development/developer-guide.md) |
| 设计 | [导出契约 SPEC v1.3](docs/design/SPEC.md) · [写回规格 WRITEBACK_SPEC v1.1](docs/design/WRITEBACK_SPEC.md) · [双向同步设计稿 v0.1](docs/design/BIDIRECTIONAL_DESIGN.md) |
| 参考 | [Obsidian Bases 语法核实](docs/reference/obsidian-bases.md) · [custom-sort 插件核实](docs/reference/obsidian-custom-sort.md) |
| 示例 | [examples/](examples/)（含站点配置模板 [`site.example.json`](examples/site.example.json)） |
| 变更 | [CHANGELOG.md](CHANGELOG.md) |

<a id="portability"></a>
## 移植性说明

本版起，与部署环境有关的值不再写死在各模块中，而是集中在站点配置里，由 `notion-obsidian/tools/site_config.py`（只用标准库）在各工具启动时读取一次：

1. 设置了环境变量 `NOTION_OBSIDIAN_SITE_CONFIG` 时读它指定的文件（必须是绝对路径，文件必须存在）；
2. 否则，`WORK/config/site.json` 这个位置上有东西时读它（悬空的符号链接或目录会报错，不当作没有文件）；
3. 都没有时使用内置默认值，即原工作区和原路径，与上一版写死的值逐项相同。

site.json 必须写全 7 个必填键：`workspace_id`、`workspace_label`、`teamspaces`、`sidebar_start_url`、`vault`、`prod_work`、`read_connection_name`，缺少任何一个都报 `missing required keys: …`。这样，一份不完整的文件不会悄悄沿用原部署的工作区、团队协作区或库路径。可以省略的只有 `opencli_session`、`nmig_path` 和四个 `ui_*` 键，省略时取默认值；以 `_` 开头的键是注释。校验是严格的，不会悄悄回退到默认值：缺少必填键、JSON 损坏、重复键、未知键、类型不对、空列表、控制字符、相对路径、不能用作库内文件夹名的名称（与校验器 C09 规则相同）、与界面文字相同的团队协作区名称、互相包含的路径等，都会让每个工具在导入时以 `site config error: …`（含文件路径与原因）退出，退出码为 1。定时刷新遇到这种情况时还没有打开运行日志，这条消息只出现在 `journalctl --user -u notion-obsidian-refresh@<模式>.service` 中。

| 键 | site.json 中 | 默认值 | 含义 | 使用位置（`notion-obsidian/tools/` 下，文件:行） |
|---|---|---|---|---|
| `workspace_id` | 必填 | 原工作区 ID | 读令牌必须属于的 Notion 工作区。32 位十六进制，连字符可有可无，统一为小写带连字符的形式。不一致时快照以 `ABORT: token workspace mismatch (<令牌所属工作区 ID>)` 中止（退出码 5），刷新报 `snapshot failed: token workspace mismatch`；`--use-snapshot` 也拒绝 `meta.workspace_id` 与它不同的快照 | `snapshot.py:265`、`refresh.py:1900` |
| `workspace_label` | 必填 | 原工作区名 | 生成的目录索引笔记 `Notion_Obsidian/<label> 目录索引.md` 的名称，以及库内说明中的工作区名；按这个文件名校验 C09 规则（同 `teamspaces`） | `export_obsidian.py:61`、`sortspec.py:20`、`verify_vault.py:3338` |
| `teamspaces` | 必填 | 原来的五个团队协作区 | 要同步的团队协作区，**按 Notion 侧栏顺序**排列；每个名称就是库中的一个顶层文件夹。不能为空，不能有重复名称（不区分大小写），不能与 `ui_skip_labels`、`ui_section_labels` 中的某一项相同。刷新在读取 Notion 之前核对侧栏证据是按这份列表生成的 | `capture_sidebar.py:47`、`refresh.py:178`、`export_obsidian.py:60`、`verify_vault.py:88`、`wb_scan.py:74`；第一个名称另用作写回渲染的团队协作区参数（`md2blocks.py:57`、`wb_plan.py:1186`、`:3409`） |
| `sidebar_start_url` | 必填 | 原工作区的一个页面 | 侧栏采集打开的页面：本工作区任意一个页面的 `https://` 链接 | `capture_sidebar.py:49`（`--start-url` 的默认值） |
| `opencli_session` | 可省略 | `nmig_ro_sidebar` | 侧栏采集使用的 opencli 浏览器会话名（1–64 个字母、数字或 `_` `-` `.`）；侧栏失败时的修复提示也用这个名称 | `capture_sidebar.py:48`（`--session` 的默认值）、`refresh.py:86` |
| `ui_add_prefixes`、`ui_skip_labels`、`ui_section_labels`、`ui_out_of_scope_skip` | 可省略 | 中文与英文界面文字 | 侧栏采集用来识别 Notion 网页界面的文字：“添加到 …”按钮的前缀、不能当作展开按钮的按钮（文字与团队协作区名称完全相同的除外）、侧栏分区标题、采集时完全忽略的分区（默认为最近、收藏、即将开始的活动）。设置后**整体替换**对应的默认列表，不是追加 | `capture_sidebar.py:50`–`:53` |
| `vault` | 必填 | `/data120/Obsidian/Godcreate` | 正式库（绝对路径）：刷新的默认库（在任何 WORK 中运行都是）；`refresh.py --vault`、发布器与回退工具拒绝其他库，除非加 `--allow-other-vault`（按解析符号链接后的真实路径比较）；在 `prod_work` 下运行时也是写回的默认库 | `wb_common.py:26`（`refresh.py:61`、`publish_vault.py:93`、`rollback.py:52`、`writeback.py:96`、`wb_apply.py:204` 经它引用）、`rehearse.py:23`、`plugin_bundle.py:22` |
| `prod_work` | 必填 | `/data120/Obsidian/notion-obsidian` | 生产 WORK（绝对路径）：只有在这个 WORK 下，写回工具才默认使用 `vault`，其他 WORK 必须显式 `--vault`。写回工具按解析符号链接后的真实路径判断（`writeback.py:95`、`wb_apply.py:203`）；提示中给出的命令是否带 `--vault` 按字面比较（`wb_common.py:149`），所以请照运行工具时 WORK 的写法填写 | `wb_common.py:27`（`writeback.py:67`、`wb_apply.py:168`、`wb_common.py:149` 经它引用）、`export_obsidian.py:123` |
| `nmig_path` | 可省略 | WORK 旁边的 `notion-migration/`（`<WORK 的上级目录>/notion-migration`；默认布局为 `/data120/Obsidian/notion-migration`，在仓库克隆中是仓库自带的 `notion-migration/`） | 包含 `nmig/` 包的目录（绝对路径），导入 `nmig` 前插入 `sys.path` | `snapshot.py:31`、`assets_fetch.py:24`、`readonly_client.py:41` |
| `read_connection_name` | 必填 | 原读连接名 | Notion 中只读集成的名称，只用于“请把新顶层页面添加到读连接 …”的提示 | `refresh.py:83` |

`vault`、`prod_work`、`nmig_path` 必须是三个不同的目录，且互不包含（按解析符号链接后的真实路径比较，`site_config.py:186`–`:191`）。

各键的默认值以 `site_config.py` 的 `DEFAULTS` 为准。`workspace_label`、`teamspaces`、`prod_work` 中任一项不是默认值时，库内的 `Notion_Obsidian/README.md` 改用通用模板生成（写入本站点的工作区名、团队协作区和 `prod_work` 路径，`export_obsidian.py:132`）；全部为默认值时，生成的文件与上一版逐字节相同。

仍然成立的部署要求：

- WORK 由 `tools/` 的上级目录推出（`os.path.abspath(__file__)`，不解析符号链接），`config/site.json` 和 `nmig_path` 的默认值也由它决定。所以请把工具**复制**到 WORK，不要用符号链接指向仓库；WORK 与库都必须是真实目录（发布器拒绝符号链接形式的库根目录）。本版起，库路径的上级目录是符号链接时不再导致发布中止。
- 一个 WORK 对应一份站点配置，也就是一个工作区和一个库。
- 已安装的 `notion-obsidian/deploy/notion-obsidian-refresh@.service` 写的是默认路径和 `/usr/bin/python3 -I`；其他路径或解释器请用模板 `notion-obsidian-refresh@.service.in` 生成（[部署指南 §10](docs/deployment/deployment-guide.md#dep-10)）。

仍然存在的限制：

- **侧栏采集依赖桌面浏览器。** 需要 Chrome、`opencli` 浏览器桥接，以及一个已登录该工作区的浏览器会话；没有可用的侧栏证据时定时刷新会失败（`no usable sidebar evidence`）。
- **界面语言。** 默认内置中文和英文的 Notion 界面文字（原生产环境使用中文界面，英文文字未在真实界面上实测）；其他界面语言需要自行在 `ui_*` 四个键中给出对应文字，或把 Notion 界面切换为中文或英文，前者未验证。
- **同步范围。** 只同步 `teamspaces` 列出的团队协作区里的顶层页面及其子页面。私人（Private）分区的页面从不同步；未列出的团队协作区和其他分区的顶层页面只在侧栏证据中记为范围外（`teamspaces_out_of_scope`、`out_of_scope_top_level`）。列出的每个团队协作区都必须出现在该浏览器会话的侧栏中、且顺序与配置一致，否则本次采集失败。
- **团队协作区名称即文件夹名。** 名称必须符合校验器 C09 的文件名规则：不得含 `\ / : * ? " < > | # ^ [ ]`、`%` 或 `...`，须为 Unicode NFC 形式，首尾不得有空格，不得以 `.` 结尾，不得有连续两个空格，UTF-8 编码不超过 255 字节；此外不得以 `.` 开头，不得是 `Notion_Obsidian`、`_attachments`、`_templates`（不区分大小写），也不得与 `ui_skip_labels`、`ui_section_labels` 中的界面文字相同（如 `More`、`Shared`）。这类团队协作区需要先在 Notion 中改名才能同步；以界面文字开头的名称（如 `Open Source`）没有问题。`workspace_label` 按生成的文件名 `<workspace_label> 目录索引.md` 检查 C09 规则，同样不得以 `.` 开头或是上述保留名。
- **首轮发布后改名。** 首轮发布后再改 `teamspaces` 或 `workspace_label`（包括在 Notion 中给团队协作区改名或调整顺序后同步修改配置）未经测试，库中旧名称的文件夹和笔记可能需要维护者处理。
- **只在原工作区实际运行过。** 服务其他工作区的用法只用 `fake_notion` 假服务做过端到端测试，尚未在真实的第二个 Notion 工作区上验证。

各键的校验规则与填写方法见[部署指南 §2](docs/deployment/deployment-guide.md#dep-2)（部署到其他工作区见 [§2.2](docs/deployment/deployment-guide.md#dep-2-2)，安装到自选路径见 [§3](docs/deployment/deployment-guide.md#dep-3)），开发侧的约定见[开发者指南 §8](docs/development/developer-guide.md#dev-site-config)。

<a id="license"></a>
## 许可证

本项目采用 [MIT 许可证](LICENSE) 发布，Copyright (c) 2026 shenchuangwl。可以自由使用、复制、修改、合并、发布和再分发，只需在副本中保留版权声明和许可声明；软件按“原样”提供，不附带任何担保。

<a id="credits"></a>
## 致谢与作者

- 作者 / 维护者：[shenchuangwl](https://github.com/shenchuangwl)
- 依赖与参考：[Notion API](https://developers.notion.com/)、[Obsidian](https://obsidian.md/)、[custom-sort 插件](https://github.com/SebastianMC/obsidian-custom-sort)（SebastianMC）、[opencli](https://github.com/jackwener/opencli)、[requests](https://requests.readthedocs.io/)、[PyYAML](https://pyyaml.org/)、[markdown-it-py](https://github.com/executablebooks/markdown-it-py)、[pexpect](https://github.com/pexpect/pexpect)。
- `notion-migration/nmig` 为项目早期的 Notion 跨工作区迁移工具包，本项目只导入使用、不做修改。
