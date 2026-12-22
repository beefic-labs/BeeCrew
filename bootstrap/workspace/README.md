# 通用工作空间

首次使用或需要补齐工作空间时，按[初始化说明](../initialize.md)操作。日常使用时复用已有清单，已知目标可直接定位。

## 私有目录保护

初始化会检查工作空间根或其上级目录中的 Git 仓库，分别核实整个 `.beecrew/` 是否被忽略、是否已有文件被跟踪或暂存。工作空间外的独立项目和 `BeeCrew/` 自己的仓库不参与检查。已有工作空间可在根目录单独运行以下只读命令。

```sh
python3 BeeCrew/bootstrap/workspace/workspace.py check-private
```

若未完整忽略，向用户说明私有资料可能被提交。同一仓库的多个 Git 工作树共享本地排除文件，规则会对各工作树中的相同相对路径生效。**只有用户明确同意后**才执行以下命令。

```sh
python3 BeeCrew/bootstrap/workspace/workspace.py exclude-private
```

脚本通过 Git 定位本地 `info/exclude`，按仓库根目录限定路径，保留已有规则并验证效果。已有保护时不重复写入。若更高优先级的规则导致排除未生效，报告冲突，不自行修改共享 `.gitignore` 或全局配置。两个命令均无需联网，不触发更新检查。

已跟踪或暂存的文件仍可能被提交。即使排除验证通过，也须单独报告此类风险，由用户决定如何处理暂存区和历史记录。未安装 Git 或检查失败时提示在提交前核实。工作空间暂未纳入 Git 时跳过，后续建仓后可重新检查。

## 写入中断

脚本先在同目录写完临时文件，再创建或替换配置、更新状态、角色入口和注册记录。首次创建使用硬链接，其他进程抢先创建的文件会保留。文件系统不支持硬链接时创建失败，换用支持硬链接的工作空间后重试。

## 查询能力

清单缺失或共享源变化时，从工作空间根执行以下命令。无参数和 `list` 均只读，不加载更新模块，不联网或写入更新状态。初始化时可使用 `--offline init` 跳过自动检查。

```sh
python3 BeeCrew/bootstrap/workspace/workspace.py list
```

没有 Python 时，枚举 `BeeCrew/agents/` 和 `BeeCrew/skills/` 的直接子目录，仅读取下列定义文件头部的 `name` 和 `description`。名称须与目录一致，异常项和符号链接跳过并报告。

## 按需使用

- `BeeCrew/agents/<name>/<name>.md` 由当前 Agent 按角色执行并说明，不能声称独立委派。用户限定独立委派时说明限制。
- `BeeCrew/skills/<name>/SKILL.md` 直接按定义使用资源，无需注册。仅按用户要求扫描或集成项目。

## 读取角色增强

有学习库时从工作空间根运行 `python3 BeeCrew/skills/continuous-learning/scripts/learn.py rules <name>`，已知项目追加 `--project 项目索引路径`，跨项目分别查询。直接执行角色、使用旧会话入口或原生调用不可见时，将结果与公共定义一起使用。委派时确保角色能读取当前结果，否则传递必要规则。仅采用符合上级指令和项目规范的相关项。无 Python 或查询失败时报告限制，继续按公共定义执行。复核与撤销见[持续学习](../../skills/continuous-learning/SKILL.md)。
