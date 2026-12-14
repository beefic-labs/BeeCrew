# BeeCrew

## 项目介绍

BeeCrew 是一个开源、模块化、面向多种 AI 工具设计的研发协作体系。它帮助开发者和团队搭建自己的 AI 研发团队与工作空间，把分散在会话里的研发规范、工作流程和项目经验逐步沉淀为可复用的能力。

BeeCrew 将社区维护的共享能力与用户资产分开。个人可以逐步扩展自己的工作空间，团队也可以在同一套共享能力上保留自己的项目和研发规范。

BeeCrew 的长期愿景是让多个专业 Agent 按职责协作，在多个项目间复用 Skills，执行一致的软件工程流程，并持续积累项目知识和研发经验。未来也计划支持不同 AI 工具间的能力共享与适配、共享能力的安装与更新同步，以及面向个人和企业的私有能力扩展。当前可用功能见下方的能力清单。

## 快速开始

工作空间是你自己的工作目录，也是 AI 管理项目和开展研发工作的范围。把 BeeCrew 共享能力仓库放在工作空间根目录下，其余研发项目按自己的习惯组织。`apps/` 和 `projects/` 只是示例。

```text
workspace/
├── BeeCrew/
├── apps/
├── projects/
└── ...
```

在工作空间根目录打开 AI 工具，发送：

> 初始化 BeeCrew

初始化会列出可用的 Agent、Skill 和使用方式。之后直接描述任务，例如「扫描当前工作空间，集成所有项目」。主 Agent 按需读取匹配的定义，支持原生安装时按需安装。[Bootstrap 初始化入口](bootstrap/initialize.md)

## 当前能力

- [x] [工作空间初始化](bootstrap/initialize.md)
- [x] [项目集成](skills/project-integration/SKILL.md)（项目发现、登记、源码理解及知识库维护）
- [x] [Java 研发工程师](agents/README.md)

## 工作空间

```text
workspace/
├── AGENTS.md
├── .beecrew/
├── BeeCrew/
│   ├── agents/
│   ├── bootstrap/
│   ├── skills/
│   ├── custom/
│   └── .gitignore
└── ...
```

- 根目录的 `AGENTS.md` 是用户的主 Agent 配置。`.beecrew/` 是用户私有空间，存放工作空间配置、注册信息、项目索引和知识等数据。
- `BeeCrew/` 中的共享资产由开源项目统一维护。[Skills 索引](skills/README.md) 列出可复用能力，[Agents 目录](agents/README.md) 维护共享角色定义。日常研发应遵守共享资产的只读边界。
- `BeeCrew/custom/` 是用户自行维护的扩展空间，可保存 Agent、Skills 和研发规范，由仓库的 `.gitignore` 忽略。

用户可以按用途选择私有资产的存放位置，已有数据可留在原处。未来更新或替换 BeeCrew 共享资产时，必须保留 `AGENTS.md`、`.beecrew/` 和 `BeeCrew/custom/`。项目集成维护私有索引和项目知识库中的源码导览，保留研发项目中的文件。

## AI 工具支持

BeeCrew 以 `agents/` 和 `skills/` 为共享源。平台识别、原生入口及配置同步集中在 [Bootstrap 平台说明](bootstrap/platforms/README.md)。具备文件读写和任务执行能力的工具均可按通用模式初始化、发现项目和使用共享定义。平台未知或尚未适配时直接使用通用模式。

Codex 另支持工作空间内的原生安装。新增角色可能需要开启新会话才能独立委派。

## 参与贡献

欢迎贡献 Agent 和 Skills，改进研发规范与工作流程，参与 AI 工具适配或完善文档。也欢迎反馈 Bug、提出功能建议，或分享你在实际研发工作中的使用场景。

## 开源协议

BeeCrew 采用 [MIT License](LICENSE)。

Copyright (c) 2026 Beefic

[Beefic 官方网站](https://beefic.com)
