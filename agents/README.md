# 共享 Agents

| 角色 | 职责 | 唯一维护源 |
| --- | --- | --- |
| Java 研发工程师 | 资深 Java 研发工程师，负责业务分析、方案设计、实现、排障、性能优化、重构、审查与测试 | [java-developer](java-developer/java-developer.md) |

每个共享角色使用独立目录和同名 Markdown 文件。文件头使用单行字段，`name` 与目录同名，`description` 概括角色职责，`delegation` 说明主 Agent 何时委派、哪些工作可自行处理。正文定义角色的工作原则和验证要求，可复用 [Skills](../skills/README.md)。

例如，新增架构师时可在 `agents/architect/architect.md` 使用以下文件头。

```yaml
---
name: architect
description: 负责系统架构设计与技术选型。
delegation: 设计跨模块边界或评估重大架构调整时委派。仅查询现有调用关系可由主 Agent 处理。
---
```

[初始化](../bootstrap/initialize.md)和更新会将角色名称和委派条件同步到工作空间主指令。旧角色缺少 `delegation` 时按职责描述匹配。只维护角色源文件，避免直接修改生成区。私有角色可保存在 `custom/` 或用户私有空间，调用条件在生成区外单独指定。

角色执行时会加载对应的私有 Markdown 增强。修改 `description` 或 `delegation` 不影响已迁移的增强。公共正文变化时，主 Agent 按[增强流程](../skills/continuous-learning/references/enhancement.md)逐条核对兼容性。
