# 初始化 BeeCrew

收到「初始化 BeeCrew」后，在用户打开的工作空间中按以下规则执行。

## 确认工作空间

1. 确认用户打开的是工作空间根目录，且根目录下的直属目录 `BeeCrew/` 包含 `README.md`、`LICENSE` 和本文件。用实际路径核对位置。若当前位于 `BeeCrew/` 内、无法确认根目录，或项目布局不符，停止并说明原因。
2. 写入前检查 `BeeCrew/` 是实际目录。已有的 `.beecrew/` 和 `BeeCrew/custom/` 必须是实际目录，已有的 `AGENTS.md` 必须是可读的普通文件。这些路径不得是符号链接，包括悬空链接。发现类型冲突、无法读取或无法安全写入时，停止并说明原因，保留现有资产。
3. 初始化的写入范围限于根目录的 `AGENTS.md`、缺失的私有目录、缺失的 `BeeCrew/custom/` 及下述 Skill 注册文件。共享资产和其他项目保持原状。`/custom/` 是 BeeCrew 仓库固定维护的忽略规则，初始化不得修改 `.gitignore`。

## 写入管理边界

不存在根目录 `AGENTS.md` 时，以「# 工作空间 Agent」为标题创建并写入以下规则。已存在时保留原有内容及顺序，只补充缺失的规则。已有等效规则直接复用。

如果旧版 Bootstrap 写入的规则对整个 `BeeCrew/` 限制修改或禁止存放私有资产，补充一条明确的例外，说明这些限制仅适用于共享资产，`BeeCrew/custom/` 由用户自行维护。同时补充更新保护范围。已经存在等效例外时不重复补充。对于用户另行制定的冲突规则，写入前停止并说明冲突。

工作空间的 `AGENTS.md` 应覆盖以下规则：

~~~markdown
## BeeCrew 管理边界

- `BeeCrew/` 中的共享资产由 BeeCrew 项目统一维护。仅当用户明确要求维护 BeeCrew 本身时，AI 才可修改共享资产。共享资产中不得存放用户私有资产或硬编码用户本地绝对路径和个人信息。
- `.beecrew/` 是用户私有工作空间，用于存放工作空间配置、注册信息、项目索引和知识等数据。
- `BeeCrew/custom/` 是用户自定义扩展空间，用于存放用户自行维护的 Agent、Skills、研发规范及其他扩展能力。此目录不受共享资产只读规则限制，按用户指令维护。用户可按需选择私有资产的存放位置，已有数据可留在原处。
- 工作空间根目录的 `AGENTS.md` 是用户的主 Agent 指令文件，属于用户私有资产。未来更新、替换或重新安装 BeeCrew 共享资产时，必须保留此文件以及 `.beecrew/` 和 `BeeCrew/custom/` 的内容。

## BeeCrew Skill 加载

收到扫描目录、集成项目、重新扫描或解除集成的请求时，读取工作空间根目录下的 `.beecrew/skills/project-integration.json`。确认 `name` 为 `project-integration`、`version` 为 `1`，并从工作空间根目录解析其中的 `path`。仅加载 `BeeCrew/bootstrap/skills/project-integration/SKILL.md`，确认实际路径位于共享空间内，然后读取该 Skill 并按其规则执行。注册缺失、路径不匹配或定义不可读时，报告原因并提示重新初始化。
~~~

## 注册项目集成 Skill

1. 写入前检查 [项目集成 Skill](skills/project-integration/SKILL.md) 可读、实际路径位于当前 `BeeCrew/` 中，且声明的名称为 `project-integration`。检查 `.beecrew/skills/` 和下述注册文件，已有目录须为实际目录、已有注册须为可读的普通文件，均不得是符号链接。已有注册须包含下述字段和值，可以包含其他字段。若结构或引用冲突，保留现有内容并在写入前报告。
2. 完成全部检查后，创建缺失的 `.beecrew/`、`.beecrew/skills/`、`BeeCrew/custom/` 和注册文件。已有的目录和匹配的注册直接复用。保留 `BeeCrew/custom/` 的全部内容，创建时只建空目录。初始化不迁移私有数据，也不注册或加载自定义能力。然后创建或补充根目录的 `AGENTS.md`，使主 Agent 按需读取注册及共享 Skill。写入前若发现目标已变化，重新检查。若只完成部分操作，汇报实际状态，重复初始化可补齐缺项。
3. 将缺失的注册写入 `.beecrew/skills/project-integration.json`。路径相对于工作空间根目录，Skill 正文保留在共享空间。

~~~json
{
  "version": 1,
  "name": "project-integration",
  "path": "BeeCrew/bootstrap/skills/project-integration/SKILL.md"
}
~~~

## 核对并汇报

确认 `.beecrew/` 与 `BeeCrew/` 位于工作空间根目录下，`BeeCrew/custom/` 可用，且 `AGENTS.md` 涵盖三类资产的管理边界和现有 Skill 的按需加载规则。核对注册能定位共享 Skill。简要说明新建、补充或复用的文件与目录。

提示用户在当前工作空间开启新的 AI 会话，使主 Agent 的配置生效。提供以下可复制指令：

> 扫描当前工作空间，集成所有项目。
>
> 扫描指定目录，集成其中的所有项目：目录路径。

初始化阶段只准备工作空间并注册项目集成 Skill。项目扫描和索引写入由后续用户指令触发。
