# OSS Scout · 开源项目发现与选型助手

“上次因为 Python 版本不兼容放弃的那个库，现在能用了吗？”

小屿在 [nanobot 0.5.0](https://github.com/HKUDS/nanobot/tree/v0.5.0) 的原生 WebUI 里工作。可以从一个业务问题开始，接着选组件、查具体 Skill，或让助手在有依据时回到同一话题。单人本地使用，周榜、一次询问和版本提醒均需单独开启。

## 启动

使用 Python 3.11 以上版本，Windows 已用 3.13 验证。在仓库根目录双击 `start.cmd`。首次会创建虚拟环境、安装官方包和本项目插件，随后打开浏览器。启动链接含本地登录信息，请勿分享。其他系统在仓库根目录执行以下命令。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m scout.setup
python -m nanobot --home .nanobot webui --port 18795 --yes --detach
```

- 打开 WebUI 设置中的 Models，连接支持工具调用的模型。也可将 `.env.example` 复制为 `.env`，填写 OpenAI 兼容接口地址（含 API 前缀）、模型和密钥，停掉现有网关再启动。配置会写进本地 `.nanobot/config.json`。无模型可采样和执行测试，对话、周榜投递及自然语言核验需要模型。
- 可选在 Apps → MCP 配置 GitHub (remote)，只启用公开检索、读取文件和发行版工具。未连接时用匿名 GitHub 接口，受公共配额限制。后台采样始终匿名。默认禁用 Shell 和 CLI 应用，仅在专用工作区使用。
- Windows 在项目根目录执行 `.\.venv\Scripts\python -m nanobot --home .nanobot gateway stop` 可停止后台网关。关闭浏览器不停止服务。电脑重启后需再次启动。升级本项目后在虚拟环境重新执行 `python -m pip install -e .`，停止并重启网关。
- `workspace/` 和 `.nanobot/` 存放私有记录、缓存、原生会话与配置，均不提交。启动会同步 [助手指引](assistant.md) 和两份 Skill，编辑源文件以保留更改。模型与检索服务会收到完成相应任务所需的上下文或查询，避免输入机密。

## 在同一话题试试

> 我在做客服系统。关单后客户又回复，帮我比较两个成熟项目怎么处理。
>
> 如果要直接复用，我们只能部署 Python 服务。证据不全的先别推荐。
>
> 两分钟后只在这里问我一次，要不要继续看依赖。

另开一个话题聊其他项目。回到第一条对话，可以说“我们现在能部署其他语言了，重新看看之前排除的方案”。找 Skill 可以说“找一个能在本地提取 PDF 表格的 Skill，列出依赖和权限，不要安装”。

> 每周五下班前，上海时间 18 点发我增长榜，额外关注 Python。
>
> 上期第二个具体怎么用？先暂停周榜。

首批跟踪 [6 个仓库](scout/stars.py)。网关启动时检查当天快照，之后在 UTC 零点附近采样，缺数不补零。周榜只比较相隔七个 UTC 日期的两端快照，首周显示数据积累中。个性化按已设关键词与学习入口匹配，不能代表全站趋势。

跟进需要已有的选型记录和明确的阻塞点。每六小时查看指定仓库最新正式发布，或已确认对应的 PyPI 包。Python 小版本可核对 PyPI 分类与版本限制，其他条件依据发布材料由模型核验。证据不足保持静默。旧版本回放仅用于测试。

同名项目可以跨话题接续。例如在 A 里说“数据项目要求 Python 3.12”，完成选型后，在 B 里说“继续数据项目，帮我跟进之前排除的 NumPy”。首次跟进会把提醒发回 B。重复请求不会另建一份。若要换投递位置，请先取消再重新跟进。

## 后台与调试

| 任务 | 运行方式 | 手动检查 |
|---|---|---|
| 通用检查 | 原生心跳读取 `workspace/HEARTBEAT.md` 的 `## Active Tasks`，为空时跳过。结果可能进入最近活跃的话题 | 单独发送“调试心跳”，查看网关日志中的 heartbeat |
| 记忆整理 | Dream 默认每两小时整理新增摘要，首次配置会安装[记忆规则](prompts/dream.md)，保留已有自定义文件 | 在聊天里依次执行 `/compact`、`/dream`，完成后用 `/dream-log` 查看最近改动 |
| 指定版本跟进 | 后台每六小时检查，满足条件才触发绑定话题 | 说“立即检查我跟进的 NumPy 版本”，会实际查源，可能触发提醒 |
| 周榜和一次询问 | 原生 Cron 按指定时间投递 | 在 Automations 中查看任务与运行记录 |

新工作区沿用 nanobot 默认心跳设置。旧工作区如已关闭心跳，停掉网关后在虚拟环境运行 `python -m scout.setup --heartbeat`，再启动网关。关闭用 `--no-heartbeat`。普通启动保留原开关。心跳开关不影响周榜、版本跟进和 Dream。

## 探索和选型

- “这次帮我找几个跟踪列表以外的 Python 客服项目，看看从哪段示例读起。” 只查一次，不创建订阅。
- “每周五发增长榜，另外用 `helpdesk language:python` 在 GitHub 搜索新项目。” 明确设置后，周榜会另列最多三个学习项目，固定到 README 的具体提交和行号。用“停止搜新项目，保留周榜”单独关闭。
- “以后多看看音频处理，少推视频工具。” 兴趣和少推词在本地匹配仓库名、简介和主题。同一个词改口后以最后一次为准。只设置兴趣或榜单主题不会自动对外检索。
- “找一个能提取 PDF 表格的 Skill。” 选型需逐项核对功能、具体 SKILL.md、环境、依赖和权限。只读候选仓库，不运行第三方脚本。

探索使用匿名 GitHub 搜索，每期翻一页，仅发送指定公开检索词和筛选参数。仓库简介来自项目作者，入门或用法章节只作为学习线索。探索结果不会自动加入跟踪池，七天排名不变。

可选在启动网关的终端设置环境变量 `SCOUT_GITHUB_TOKEN`，使用仅可读取公开仓库的令牌。停掉网关，运行 `python -m scout.setup --github-mcp` 后重启。此配置通过 [GitHub 官方远程 MCP](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md) 供对话调研使用，仅注册仓库搜索、文件、提交和版本读取工具。配置只保存环境变量引用，启动时需要该变量，单独写在项目 `.env` 里不会传给网关。若已用 WebUI 连接 GitHub，无需重复配置。用 `--no-github-mcp` 移除本项目的连接。

### 助手怎么知道我最近在学什么

例如，周一问“我想学 Rust 的所有权”，周四换个话题问“能用例子讲讲 Rust 的借用吗”。模型识别到两次学习意图后，助手会把 Rust 当作近期兴趣。推荐时可以解释“近 30 天有 2 天问过 Rust”。你明确说喜欢的方向排在前面。推断只用于个性化推荐，不改变增长排名或选型条件，也不会自动发起搜索或订阅。

兴趣推断默认开启。额外的本地记录只保存开关、技术主题和日期，同一 UTC 日只算一次。最近 30 天内不足两天就不再采用。可以直接说“最近你觉得我在学什么”“猜错了，忘掉 Rust”或“关闭兴趣推断”。关闭会清空推断记录，保留明确偏好、历史消息和已发周榜。重新开启后从新对话开始积累。

## 验证

在已安装本项目的虚拟环境运行 `python -m unittest discover -s tests -v`。PowerShell 先设置 `$env:SCOUT_LIVE='1'` 可加入真正访问 GitHub 和 PyPI 的两项测试。联网测试依赖服务可用性和 GitHub 配额。

本地测试使用隔离工作区、脚本化模型输出和模拟周榜快照，覆盖原生 AgentLoop、话题隔离、定时任务、重读会话、历史期次、条件变更和 Local Trigger。联网测试读 [Chatwoot 处理测试](https://github.com/chatwoot/chatwoot/blob/bd8fd880b44165deb1e44b1e832764747929e88b/spec/models/message_spec.rb#L288-L310)、[django-helpdesk 邮件测试](https://github.com/django-helpdesk/django-helpdesk/blob/649be7b084f888042f79a6a744a279bfd342417a/tests/test_email_reopen.py#L49-L84) 与具体 SKILL.md，并回放 NumPy 1.25.2 和 1.26.0。测试通过不代表真实模型的推荐质量已达标。

[产品需求](docs/PRD.md) · [技术架构](docs/ARCHITECTURE.md) · [静态交互示例](prototype/index.html) · [MIT 许可](LICENSE)
