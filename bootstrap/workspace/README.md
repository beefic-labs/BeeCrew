# 通用工作空间

## 预检与初始化

确认当前目录是工作空间根，直属 `BeeCrew/` 包含[初始化入口](../initialize.md)、`README.md` 和 `LICENSE`。在共享仓库内或用户主目录时停止，不自行切换目录。工作空间、共享源、主指令及目标目录不得有符号链接或类型冲突。已有 `AGENTS.md` 须为可读且可安全增补的普通文件。用户规则冲突时先报告。

- 从根运行 `python3 BeeCrew/bootstrap/workspace/workspace.py init` 或已确认的平台等效命令。仅补齐 `.beecrew/`、`BeeCrew/custom/` 并返回清单。Python 3.9+ 不可用时按相同检查手动补齐并发现能力。
- 写前复核主指令未变。缺失时以「工作空间 Agent」为标题创建。保留用户内容和顺序，只补缺失规则。仅替换确认未经用户修改的旧版加载、委派和按需规则，保留已安装文件。共享只读限制须排除 `custom/`。
- 当前会话遵循新规则。工具不自动加载时，提示用户在后续会话要求读取根 `AGENTS.md`。

~~~markdown
## BeeCrew 管理边界

仅在用户明确要求时修改 BeeCrew 共享源，不写入私有资料。更新时保留用户管理的 `AGENTS.md`、`.beecrew/` 和 `BeeCrew/custom/`。用户可维护 `custom/`。

## BeeCrew 按需使用

复用已有清单和证据，仅加载匹配项。原生能力见 `BeeCrew/bootstrap/platforms/README.md`。未知或不可用时按 `BeeCrew/bootstrap/workspace/README.md` 直接执行。委派只传目标、范围、验收条件和必要证据，复核结果。

## BeeCrew 持续学习

遇到用户纠正、明确长期偏好或验证过的可复用研发经验时，主动按需使用 continuous-learning，排除敏感和临时信息。仅在用户明确确认具体方案后增强已有角色。存在 `.beecrew/learning.json` 时，新任务按主题和项目检索相关经验作为参考。使用角色前按 `BeeCrew/bootstrap/workspace/README.md` 查询当前范围已确认的增强，委派时明确项目路径。
~~~

## 按需使用

清单缺失或共享源变化时用 `list` 替换 `init` 只读查询。已知目标可直接定位。无 Python 时枚举下列目录的直接子目录，只读同名定义头的 `name` 和 `description`。名称须与目录一致，异常项和符号链接跳过并报告。

- `BeeCrew/agents/<name>/<name>.md` 由当前 Agent 按角色执行并说明，不能声称独立委派。用户限定独立委派时说明限制。
- `BeeCrew/skills/<name>/SKILL.md` 直接按定义使用资源，无需注册。仅按用户要求扫描或集成项目。

## 读取角色增强

有学习库时从工作空间根运行 `python3 BeeCrew/skills/continuous-learning/scripts/learn.py rules <name>`，已知项目追加 `--project 项目索引路径`，跨项目分别查询。直接执行角色、使用旧会话入口或原生调用不可见时，将结果与公共定义一起使用。委派时确保角色能读取当前结果，否则传递必要规则。仅采用符合上级指令和项目规范的相关项。无 Python 或查询失败时报告限制，继续按公共定义执行。复核与撤销见[持续学习](../../skills/continuous-learning/SKILL.md)。
