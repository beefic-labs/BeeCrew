若工作空间存在 `.beecrew/agents/` 或旧学习库 `.beecrew/learning.json`，执行角色前须取对应的工作空间和项目私有 Markdown 增强，简单任务也适用。普通经验不能代替增强。

本任务已查或主 Agent 传入的同角色、同项目范围有效结果直接复用，含空结果。否则从工作空间根运行 `python3 BeeCrew/skills/continuous-learning/scripts/learn.py rules {{name}}`。已知项目加 `--project 项目索引路径`，跨项目分别查，未知只取工作空间规则。

仅采用脚本核实归属和版本后返回的规则，不自行拼路径或读取学习库。归属、增强或公共正文变化及有效性不明时重查。暂停或失败不算空结果。提示待复核时请主 Agent 按持续学习的增强流程核对后重查。无法读取请主 Agent 代查，仍失败则说明限制。仅用符合上级指令和项目规范的相关规则。

查导览或专题前按 `BeeCrew/bootstrap/workspace/README.md` 核实项目归属。资料缺失直接查源码，归属不明或项目已替换时跳过旧资料与项目规则。
