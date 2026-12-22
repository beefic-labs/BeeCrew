# 平台识别

仅采用宿主明确身份或与之相符的用户指定。模型名称、环境变量、命令或配置目录不足以确认平台。未知、冲突或尚未适配（如 Claude Code、Qoder、Gemini CLI）时用[通用模式](../workspace/README.md)，不运行平台脚本或写专属配置。仅确需专属安装且身份不明时询问。已知未适配时说明限制并继续通用任务。

## 项目规范

[项目集成](../../skills/project-integration/SKILL.md)时，按当前宿主或用户指定的工具补查相关规范。Codex 项目先核对 `AGENTS.override.md`，必要时定位 `.codex/`、`.agents/` 中与任务相关的规则文件。其他工具可按需核对 `CLAUDE.md`、`.claude/`、`GEMINI.md`、`.cursor/` 或 `.github/copilot-instructions.md`。

仅在授权的项目内核实，跳过链接和敏感配置。将确认的规则文件相对路径并入 `guidelines`。目录存在不能证明规则生效，也不作为宿主识别依据。

## Codex

在工作空间根运行 `python3 BeeCrew/bootstrap/platforms/codex.py`，使用 Python 3.9+。后接以下参数：

| 参数 | 用途 |
| --- | --- |
| `init` | 准备通用目录、返回清单并同步全部角色的[委派规则](../workspace/README.md#角色委派)，不安装入口。 |
| `update <完整目标提交号>` | 按[更新流程](../update/README.md)确认后拉取。复核通过后原命令追加 `--reviewed <原提交号>` 快进。核对版本后直接运行 `sync`。 |
| `sync` | 刷新全部角色的委派规则，自动迁移旧学习库，同步带 BeeCrew 摘要的角色入口及已注册的 Skill，保留手改冲突和无摘要副本。已移除的定义需人工核对旧入口。 |
| `list` | 列出定义头和入口状态。无参数默认执行此操作。`--check` 仅做离线只读预检。角色「有入口」仅表示文件存在。 |
| `status agent java-developer` | 仅需精确诊断时校验单项，如 `status skill project-integration`。 |
| `install agent java-developer` | 检查并复用、安装或同步指定角色，成功后刷新主指令中的委派规则。 |
| `install skill project-integration` | 检查并复用或补齐 Skill 入口及注册。 |

仅 `init` 和 `install` 成功后尝试[自动检查](../update/README.md)，检查异常不影响基础操作。无参数、`list`、`--check` 和 `status` 均只读，不触发更新检查。`--offline` 跳过自动检查，不能与 `update` 同用。

只处理匹配项。已有有效校验结果且源和配置未变时直接复用。否则需要使用时执行一次 `install`，无需前后再跑 `list` 或 `status`。先核对同名能力和用户禁用项，不并发写同一目标。失败或冲突时报告并保留用户设置，允许时转通用模式。不绕过限制或更改模型、信任、权限和全局配置。

## 安装与调用

平台通过通用模块校验 Skill 自行声明的[必需资源](../../skills/README.md#必需资源)，通过后再注册和安装。共享定义使用单行 `name` 和 `description`，名称为小写字母、数字及分隔用连字符。安装后另核对会话可见性，检查根目录、信任状态和[主指令覆盖](https://developers.openai.com/codex/guides/agents-md/)。

- [角色](https://developers.openai.com/codex/subagents/)生成 `.codex/agents/<name>.toml`。平台只将通用模块组装的角色指令写入入口。直接执行和委派见[通用工作空间说明](../workspace/README.md#读取角色增强)。规则变化无需重装，查询指令更新后按需同步旧入口。仅更新摘要匹配的未改动生成文件，相同旧副本复用。角色可见且允许委派时调用，否则由当前 Agent 执行。若要求独立委派，提示从同一根目录开启新会话。
- [Skill](https://developers.openai.com/codex/skills/)原生调用前复用有效的安装或校验结果，确认 `.agents/skills/<name>` 的相对链接与 `.beecrew/skills/<name>.json` 的源引用指向同一共享定义。注册保留额外字段。来源冲突时停用该原生入口。可见时按名称调用，未显示时尝试刷新（App Server 的 `skills/list` 传 `forceReload: true`）。仍不可见时直接读已核实的共享定义，说明调用方式。需要原生选择器时重启 Codex。

Codex CLI 0.177.4 隔离测试中，模拟模型响应下刷新后下一轮可见 Skill，新增角色仅新线程可见。以当前会话为准。
