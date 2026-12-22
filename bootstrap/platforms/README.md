# 平台识别

仅采用宿主明确身份或与之相符的用户指定。模型名称、环境变量、命令或配置目录不足以确认平台。未知、冲突或尚未适配（如 Claude Code、Qoder、Gemini CLI）时用[通用模式](../workspace/README.md)，不运行平台脚本或写专属配置。仅确需专属安装且身份不明时询问。已知未适配时说明限制并继续通用任务。

## Codex

在工作空间根运行 `python3 BeeCrew/bootstrap/platforms/codex.py`，使用 Python 3.9+。后接以下参数：

| 参数 | 用途 |
| --- | --- |
| `init` | 准备通用目录并返回清单，替代通用 init。 |
| `update <完整目标提交号>` | 按[更新流程](../update/README.md)确认后拉取。复核通过后原命令追加 `--reviewed <原提交号>` 快进。随后依次执行 `--offline init`、按初始化说明合并主指令、运行 `sync`。初始化失败时先处理失败项。 |
| `sync` | 同步带 BeeCrew 摘要的角色及已注册的 Skill，保留手改冲突和无摘要副本。已移除的定义需人工核对旧入口。 |
| `list` | 列出定义头和入口状态。无参数默认执行此操作。`--check` 仅做离线只读预检。角色「有入口」仅表示文件存在。 |
| `status agent java-developer` | 仅需精确诊断时校验单项，如 `status skill project-integration`。 |
| `install agent java-developer` | 检查并复用、安装或同步角色。 |
| `install skill project-integration` | 检查并复用或补齐 Skill 入口及注册。 |

仅 `init` 和 `install` 成功后尝试[自动检查](../update/README.md)，检查异常不影响基础操作。无参数、`list`、`--check` 和 `status` 均只读，不触发更新检查。`--offline` 跳过自动检查，不能与 `update` 同用。

只处理匹配项。已有有效校验结果且源和配置未变时直接复用。否则需要使用时执行一次 `install`，无需前后再跑 `list` 或 `status`。先核对同名能力和用户禁用项，不并发写同一目标。失败或冲突时报告并保留用户设置，允许时转通用模式。不绕过限制或更改模型、信任、权限和全局配置。

## 安装与调用

共享定义使用单行 `name` 和 `description`，名称为小写字母、数字及分隔用连字符。安装后另核对会话可见性，检查根目录、信任状态和[主指令覆盖](https://developers.openai.com/codex/guides/agents-md/)。

- [角色](https://developers.openai.com/codex/subagents/)生成 `.codex/agents/<name>.toml`。生成文件包含按任务查询私有增强的指令，规则变化无需重装。首次升级时按需同步旧入口。仅更新摘要匹配的未改动生成文件，相同旧副本复用。角色可见且允许委派时调用，否则由当前 Agent 执行。若要求独立委派，提示从同一根目录开启新会话。
- [Skill](https://developers.openai.com/codex/skills/)用 `.agents/skills/<name>` 相对链接指向共享目录，`.beecrew/skills/<name>.json` 保存源引用并保留额外字段。链接目标须匹配。可见时按名称调用，未显示时尝试刷新（App Server 的 `skills/list` 传 `forceReload: true`）。仍不可见时核对注册后直接读共享定义，说明调用方式。需要原生选择器时重启 Codex。

Codex CLI 0.177.4 隔离测试中，模拟模型响应下刷新后下一轮可见 Skill，新增角色仅新线程可见。以当前会话为准。
