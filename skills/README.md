# 共享 Skills

每个 Skill 使用独立目录，以 `SKILL.md` 为入口。脚本、参考资料和资源随定义一起维护，目录内优先使用相对链接。

| 名称 | 职责 | 适用范围 | 目录 |
| --- | --- | --- | --- |
| continuous-learning | 维护原子经验、确认和撤销角色增强 | 工作空间或指定项目 | [continuous-learning/](continuous-learning/) |
| project-integration | 发现与登记项目、维护项目知识库导览、重扫和解除集成 | 已初始化的 BeeCrew 工作空间，跨项目通用 | [project-integration/](project-integration/) |

[初始化流程](../bootstrap/initialize.md) 只发现能力，使用时直接读取定义或按需安装原生入口。脚本使用 Python 3.9+ 标准库，命令从工作空间根目录执行。索引本身不会启用 Skill。

## 维护原则

- 项目专属能力标明适用项目和前置条件。私有扩展留在 `custom/` 或用户私有空间。
- 职责相近的 Skill 分别记录差异，保留独立入口。移动目录时同步检查注册路径、命令示例、资源链接和脚本定位。
