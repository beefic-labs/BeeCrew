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

按照 AI 的指引完成后续操作。[Bootstrap 初始化入口](bootstrap/initialize.md)

## 当前能力

- [x] 工作空间初始化
- [x] 项目发现与集成

## 工作空间

```text
workspace/
├── AGENTS.md
├── .beecrew/
├── BeeCrew/
│   ├── bootstrap/
│   ├── custom/
│   └── .gitignore
└── ...
```

- 根目录的 `AGENTS.md` 是用户的主 Agent 配置。`.beecrew/` 是用户私有空间，存放工作空间配置、注册信息、项目索引和知识等数据。
- `BeeCrew/` 中的共享资产由开源项目统一维护。日常研发应遵守共享资产的只读边界。
- `BeeCrew/custom/` 是用户自行维护的扩展空间，可保存 Agent、Skills 和研发规范，由仓库的 `.gitignore` 忽略。

用户可以按用途选择私有资产的存放位置，已有数据可留在原处。未来更新或替换 BeeCrew 共享资产时，必须保留 `AGENTS.md`、`.beecrew/` 和 `BeeCrew/custom/`。项目集成只维护私有索引，保留研发项目中的文件。

## AI 工具支持

BeeCrew 以 Markdown 和 Agent Skills 定义共享能力，采用工作空间级配置，设计上独立于特定 AI 工具。

- **已验证支持**：目前没有经过独立 AI 会话端到端验证的工具。现有验证覆盖临时工作空间中的初始化、Skill 引用加载和项目集成流程演练。
- **计划支持**：逐步验证和适配不同 AI 工具的工作空间指令加载与 Skill 调用，并记录各工具的验证结果。

## 参与贡献

欢迎贡献 Agent 和 Skills，改进研发规范与工作流程，参与 AI 工具适配或完善文档。也欢迎反馈 Bug、提出功能建议，或分享你在实际研发工作中的使用场景。

## 开源协议

BeeCrew 采用 [MIT License](LICENSE)。

Copyright (c) 2026 Beefic

[Beefic 官方网站](https://beefic.com)
