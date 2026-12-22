若工作空间存在 `.beecrew/learning.json`，执行角色前须取已确认的增强，简单任务也适用。普通经验不能代替增强。

本任务已查或主 Agent 传入的同角色、同项目范围有效结果直接复用，含空结果。否则从工作空间根运行 `python3 BeeCrew/skills/continuous-learning/scripts/learn.py rules {{name}}`。已知项目加 `--project 项目索引路径`，跨项目分别查，未知只取工作空间规则。

归属、经验、绑定或公共定义变化及有效性不明时重查。暂停或失败不算空结果。无法读取请主 Agent 代查，仍失败则说明限制。仅用符合上级指令和项目规范的相关规则。

查导览或专题前按 `BeeCrew/bootstrap/workspace/README.md` 核实项目归属。资料缺失直接查源码，归属不明或项目已替换时跳过旧资料与项目规则。
