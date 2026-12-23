# 共享 Skills

每个 Skill 使用独立目录，以 `SKILL.md` 为入口。脚本、参考资料和资源随定义一起维护，目录内优先使用相对链接。

| 名称 | 职责 | 适用范围 | 目录 |
| --- | --- | --- | --- |
| code-review | 从变更还原方案，审查应用链路、缺陷和测试缺口，生成交互式离线报告 | 本地、分支、提交、限定路径或跨项目 | [code-review/](code-review/SKILL.md) |
| test-execution | 组织实测与探索补充、核验证据、恢复任务、按依赖复测并分轮报告 | 需求、指定用例、变更、审查风险或缺陷，支持明确的跨项目范围 | [test-execution/](test-execution/SKILL.md) |
| continuous-learning | 维护原子经验、确认和撤销角色增强 | 工作空间或指定项目 | [continuous-learning/](continuous-learning/) |
| project-integration | 发现与登记项目、维护项目知识库导览、重扫和解除集成 | 已初始化的 BeeCrew 工作空间，跨项目通用 | [project-integration/](project-integration/) |

[初始化流程](../bootstrap/initialize.md) 只发现能力，使用时直接读取定义或按需安装原生入口。脚本使用 Python 3.9+ 标准库，命令从工作空间根目录执行。索引本身不会启用 Skill。

## 必需资源

有必需脚本或资料时，在 Skill 根目录的 `resources.json` 中列出全部必需文件。纯文档型 Skill 可省略此文件。下面的示例声明了一个脚本和一份参考资料。

```json
{"required": ["scripts/run.py", "references/format.md"]}
```

required 内路径相对当前 Skill 目录，用 `/` 分隔。仅允许普通文件，不允许绝对路径、上级目录或符号链接。通用模块在发现和安装时检查声明和文件，不执行脚本。移动或重命名文件时同步更新声明和使用说明，无需修改平台适配代码。

依赖通用工作空间模块时，可在同一清单加 `"workspace": ["credential_checks.py"]`。这里只接受 `bootstrap/workspace/` 下的 Python 模块文件名。发现与安装会一起检查，避免引用其他 Skill 的内部脚本。

## 维护原则

- 项目专属能力标明适用项目和前置条件。私有扩展留在 `custom/` 或用户私有空间。
- 职责相近的 Skill 分别记录差异，保留独立入口。移动目录时同步检查注册路径、命令示例、资源链接和脚本定位。
