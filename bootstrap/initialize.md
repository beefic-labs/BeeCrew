# 初始化 BeeCrew

在工作空间根目录执行。初始化负责准备目录、发现可用能力和合并根 `AGENTS.md`。不扫描项目、不加载能力正文，也不安装原生入口。

## 1. 预检工作空间

- 确认当前目录直属的 `BeeCrew/` 包含 `bootstrap/initialize.md`、`README.md` 和 `LICENSE`。当前位于共享仓库内或用户主目录时停止，不自行切换目录。
- 确认工作空间、共享源、主指令及目标目录没有符号链接或类型冲突。已有根 `AGENTS.md` 须为可读且可安全增补的普通文件。记录原文，遇到用户规则冲突先报告。

## 2. 选择入口并获取清单

按[平台说明](platforms/README.md)选择入口。宿主未知、未适配或原生检查不可用时使用通用模式。从工作空间根运行一次所选入口的 `init`。通用命令如下。

```sh
python3 BeeCrew/bootstrap/workspace/workspace.py init
```

限制联网时在子命令前加 `--offline`。入口补齐 `.beecrew/`、缺失的 `.beecrew/config.json` 和 `BeeCrew/custom/`，返回角色与 Skill 清单。若调用方已完成初始化并返回清单，复用结果，跳过本步。

初始化会只读检查工作空间所在 Git 仓库对 `.beecrew/` 的保护。向用户转达未完整忽略、已有跟踪或检查失败的警告，不展示私有文件名和内容。提醒不阻断初始化。仅在用户明确同意修改本地排除规则后，按[私有目录保护](workspace/README.md#私有目录保护)执行并核实结果。不得自动修改团队规则、暂存区或提交历史。

没有 Python 3.9+ 时，按相同预检要求手动补齐目录，缺失的配置文件可用空 JSON 对象 `{}`，按[通用工作空间说明](workspace/README.md)枚举能力。说明未自动核实私有目录的 Git 保护状态。

## 3. 合并工作空间主指令

将下方模板和[更新提醒模板](update/README.md#工作空间主指令)合并到工作空间根 `AGENTS.md`。更新模块缺失或损坏时，报告更新不可用，跳过更新模板并保留已有提醒规则，继续基础初始化。只取可用模板中的 Markdown 正文，不复制执行流程、清单或运行状态。

写前复核原文未变。缺失时以 `# 工作空间 Agent` 为标题创建。保留用户内容、顺序和已安装文件。只补缺失规则，旧版 BeeCrew 模板仅在确认未经用户修改时替换，不重复追加。

~~~markdown
## BeeCrew 管理边界

仅按用户明确要求修改 BeeCrew 共享源，私有资料不写入共享源。更新保留 `AGENTS.md`、`.beecrew/` 和用户维护的 `BeeCrew/custom/`。

## BeeCrew 按需使用

复用清单和证据，按需加载。原生调用见 `BeeCrew/bootstrap/platforms/README.md`。未知或不可用时按 `BeeCrew/bootstrap/workspace/README.md` 直接执行。委派只传目标、项目范围、验收条件和必要证据，复核结果。

## BeeCrew 持续学习

遇到用户纠正、明确长期偏好或验证过的可复用研发经验时，主动按需使用 continuous-learning，排除敏感和临时信息。仅在用户明确确认具体方案后增强已有角色。存在 `.beecrew/learning.json` 时，新任务按主题和项目检索相关经验作为参考。使用角色前按 `BeeCrew/bootstrap/workspace/README.md` 查询当前范围已确认的增强，委派时明确项目路径。
~~~

## 4. 核对并汇报

汇报工作空间、使用模式、实际变更和能力清单，告知用户可以直接描述任务。当前会话遵循合并后的规则。工具不自动加载时，提示用户在后续会话要求读取根 `AGENTS.md`。失败时说明已完成项和原因，修复后可重试。
