# 查询、复核与交付

从工作空间根执行，后续命令替换 list，ID 为任务编号。

```sh
python3 -I BeeCrew/skills/test-execution/scripts/test.py list
```

- list 按更新时间倒序列可用摘要。跨项目任一归属不可核实则整项隐藏，unavailable 也可能表示繁忙或损坏。按[归属流程](../../../bootstrap/workspace/README.md#核实项目归属)处理，禁止直接读取旧报告、证据或任务绕过限制。
- `show ID` 看当前轮和 revision。按需加 `--result FAIL BLOCKED ERROR STALE`、`--result PENDING RUNNING` 查编号，`--case C1` 查各轮定义与尝试；仅需全量时用 `--full` 获取结构化轮次、评估与历史。查询和重出报告均不重测。
- `check ID` 复核记录结构、归属、依赖、执行历史与本地证据。结合原清单复查覆盖缺口、未验证断言、残留、同条件矛盾以及缺陷证据。检查 evidenceIssues、unsupportedAssertions、invalidDependencies 和 unconfirmed。所有项有结果且无 STALE 后用 `complete ID --revision N` 输入评估 JSON，如 `{"assessment":"库存释放已实测，通知仍阻塞","risks":"通知未验","advice":"补齐消息权限后复测"}`。可选 defects 写确认缺陷、严重性、复现条件步骤、预期实际和影响，questions 写待确认问题。完成只表示本轮结束。
- 正式交付执行 `report ID`，给出返回的绝对路径、状态和记录版本。每个 revision 单独生成 Markdown，已有相同文件复用。旧版、手工编辑或证据状态变化导致内容不同时，保留原件并返回 previousReport，新文件名附内容摘要。与上次报告版本比对，说明是否新增尝试或结果。未完成时说明当前进度。结构化来源是私有 run.json，其他 Skill 按 show 读取。
- 每轮逐项取最新尝试，STALE 保留原始事实且不计实测，PENDING 未执行，RUNNING 进行中。实测覆盖率为 (PASS + FAIL) / 计划，实测通过率为 PASS / (PASS + FAIL)，P0 覆盖同理，零分母不适用。历史轮仅供参考，不合并不同版本。区分需求与代码覆盖。无实测不得宣称全部通过，不据比例自动判定可上线或提测。

简短交付优先说明影响决策的发现、版本与范围、实测事实、未验项和后续建议。按职责区分已确认缺陷、工具或数据问题、推断和阻塞。


## 历史兼容与复核

沿用 schema 1.0，无需迁移。按事件先后还原前置尝试，原 result 留存，每次尝试的 dependencies 指向启动时的前置尝试，issues 和 unsupported 解释证据问题，evidenceResult 表示仅按证据复核的结果，dependencyIssues 解释前置变化。effective 再考虑依赖，仅当前轮各用例最新尝试计入当前统计。旧尝试即使仍可复核也不回填。旧记录未填 collectedAt 时只知登记时刻，不能推断精确采集时间。明确时间不符或仅有参考材料时排除支撑。任务历史 COMPLETED 不保证证据今天仍有效。先核对当前缺口，再引用旧评估。

本轮计划、首轮原始范围分别统计。原范围未重验包括未列入、定义改变和无有效实测结论的原项。旧轮次未注明缩减原因时按实际差集列示，不能推定用户授权。同轮原始 PASS 与 FAIL 变化均提示。只有明确同条件且两次结果仍有效才标疑似不稳定。条件未知或证据、前置失效时列变化待核实。结合重试原因区分数据纠正、偶发结果和新版本修复，最终由测试工程师判断。

show 和 check 的 frameworkGaps 按轮次及尝试列出框架零发现、跳过或未解释的范围，cleanupRisks 列出需复查的清理记录。历史提示不等于当前仍有残留。完整回归先核对目标清单，再看业务用例统计。show --full 中 previousScope、formalScope 与 plan.cases 分别对应调整前、调整后正式范围及本轮实际计划。
