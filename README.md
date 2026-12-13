# OSS Scout · 开源项目发现与选型助手

“上次因为 Python 版本不兼容放弃的那个库，现在能用了吗？”

OSS Scout 希望记住开发者排除一个候选的原因。用户同意跟进后，等正式版本满足项目要求，再带着新证据回到原话题。

**当前阶段为设计与开发交接。** 仓库包含产品需求、技术方案、两份 nanobot Skill 模板和可交互的静态原型。真实检索、周榜采集和主动来信尚待集成。

## 三种使用方式

- **平时发现项目**　按周浏览跟踪仓库的七天增长，找到一个值得读的实现入口。
- **接手陌生业务**　比较两个系统如何处理“关单后客户再次回复”，弄清各自的规则、配置和例外。
- **决定复用什么**　按环境、功能和依赖筛选开源项目、库或具体 Skill。证据不足时说明还要验证什么。

## 从这里开始

| 目标 | 入口 |
|---|---|
| 看功能和验收场景 | [产品需求文档](docs/PRD.md) |
| 接手开发 | [AGENTS.md](AGENTS.md) · [技术架构与试用步骤](docs/ARCHITECTURE.md) |
| 体验一次主动提醒 | 下载仓库后用浏览器打开 [prototype/index.html](prototype/index.html)，可追问依据、停止与恢复跟进。页面使用模拟数据，刷新后重置 |
| 试用领域技能 | [成熟实践调研](skills/compare-practices/SKILL.md) · [组件选型](skills/select-component/SKILL.md) |
| 记录实际结果 | [验收记录模板](docs/ACCEPTANCE.md) |

计划采用 [HKUDS/nanobot](https://github.com/HKUDS/nanobot) 的官方包与 WebUI。上游代码和模型凭据均不随仓库分发。本仓库使用 [MIT 许可](LICENSE)。
