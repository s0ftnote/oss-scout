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

## 验证

在已安装本项目的虚拟环境运行 `python -m unittest discover -s tests -v`。PowerShell 先设置 `$env:SCOUT_LIVE='1'` 可加入真正访问 GitHub 和 PyPI 的两项测试。联网测试依赖服务可用性和 GitHub 配额。

本地测试使用隔离工作区、脚本化模型输出和模拟周榜快照，覆盖原生 AgentLoop、话题隔离、定时任务、重读会话、历史期次、条件变更和 Local Trigger。联网测试读 [Chatwoot 处理测试](https://github.com/chatwoot/chatwoot/blob/bd8fd880b44165deb1e44b1e832764747929e88b/spec/models/message_spec.rb#L288-L310)、[django-helpdesk 邮件测试](https://github.com/django-helpdesk/django-helpdesk/blob/649be7b084f888042f79a6a744a279bfd342417a/tests/test_email_reopen.py#L49-L84) 与具体 SKILL.md，并回放 NumPy 1.25.2 和 1.26.0。测试通过不代表真实模型的推荐质量已达标。

[产品需求](docs/PRD.md) · [技术架构](docs/ARCHITECTURE.md) · [静态交互示例](prototype/index.html) · [MIT 许可](LICENSE)