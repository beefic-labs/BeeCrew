# 正式报告

从工作空间根把脱敏后的 UTF-8 JSON 经标准输入交给 `python3 -I BeeCrew/skills/code-review/scripts/report.py validate`。换用 render 输出 Markdown，save 才在已初始化工作空间的 `.beecrew/reviews/` 原子发布 review.json、review.md 和独立离线 review.html。先核实私有目录保护，repo 用采集的绝对根路径。目录位于被审仓库内、未初始化或保存失败时只在对话交付。勿使用中断遗留的 .pending- 草稿。字段用纯文本，由程序转义。不要写入凭证或大段源码。

每个应用使用 schema 1.1。下例仅示意格式。原样复制同一比较的每个摘要 page 到 pages，空范围也保留首页。base、target 与 comparison 一致，按页汇总 files、added、deleted。skipped 包含跳过、仅摘要和未读完的文件。任何遗漏设 complete 为 false，在 limits 写明位置、原因与可能影响。scope 按模块说明已读差异和追踪深度。采集页不全先补采，无法补齐则仅在对话说明。旧版 1.0 沿用字符串 impact、coverage 及原实测字段，显示历史限制，不推断比较层或补造证据。

```json
{
  "schemaVersion":"1.1","task":"订单取消审查","project":"shop","repo":"/workspace/shop",
  "base":"1111111111111111111111111111111111111111","target":"INDEX",
  "scope":"orders 已读完整暂存差异，追踪支付回调","complete":true,
  "pages":[{"snapshot":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "comparison":{"base":"1111111111111111111111111111111111111111","target":"INDEX","layer":"staged","head":"1111111111111111111111111111111111111111"},
    "offset":0,"records":1,"size":1,"files":1,"added":1,"deleted":1,"skipped":0,"limited":false}],
  "stats":{"files":1,"added":1,"deleted":1,"skipped":0},
  "summary":"代码事实为取消更新移除了状态条件。需求目标未提供。",
  "scenarios":[{"id":"B1","title":"取消订单","entry":"Orders.cancel","module":"orders",
    "changes":[{"category":"behavior","aspect":"写入条件","before":"订单号和待支付状态","after":"仅按订单号"}],
    "evidence":[{"file":"orders/store.sql","line":7,"side":"target"}]}],
  "impact":[{"id":"I1","scenarioIds":["B1"],"issueIds":["R1"],"relationship":"shared-state",
    "source":{"project":"shop","module":"orders","file":"orders/store.sql","symbol":"cancel","changeType":"modified"},
    "target":{"project":"shop","module":"payment","file":"Pay.java","symbol":"Pay.complete","changed":false},
    "effect":"取消可覆盖支付回调写入的已付状态","confidence":"code",
    "evidence":[{"file":"Pay.java","line":21,"side":"target"}]}],
  "issues":[{"id":"R1","title":"取消可覆盖支付","group":"confirmed","risk":"P1","evidence":"E2",
    "project":"shop","module":"orders","category":"并发","file":"orders/store.sql",
    "side":"target","line":7,"symbol":"cancel","description":"预读后无条件覆盖",
    "trigger":"预读待付后支付先提交","proof":"更新仅按 id 匹配，入口未锁行",
    "impact":"已付被取消","fix":"条件更新并检查行数","verify":"交错提交","unknown":"无"}],
  "tests":[{"id":"T1","title":"支付先提交","priority":"P1","change":"取消更新","issueIds":["R1"],"impactIds":["I1"],
    "given":"待支付订单","steps":"取消预读后暂停，完成支付，再恢复取消",
    "expected":"保留已支付并拒绝取消","coverage":{"status":"not_found"},"execution":{"status":"not_run"}}],
  "runs":[],"pending":[],"limits":["仅静态分析"],"knowledge":[]
}
```

## 字段与引用

- 所示顶层键必填，空列表用 []，文本非空。编号由 B、I、R、T 或 V 加无前导零正整数组成，各类独立唯一。关联数组只用本报告的有效编号，不重复。pending、limits、knowledge 为字符串数组。未定位的非分级疑问放 pending，重大条件风险优先定位到具体变化，缺关键依据不伪造位置。
- B 表示本项目发生行为变化的业务场景。按需增加前置条件、状态、副作用及异常等 changes 行。I 从本次变更 source 指向受影响 target，方向表示影响传播，relationship 写明调用或依赖的实际方向。confidence 取 code、contract、inferred、unknown。前两者及 B 至少给一个可复查位置，位置 side 为 base 或 target，删除用 base。简单修改可省去分析内容，保留空数组。
- R 的 group 取 confirmed、history（E1/E2）、conditional（E3）、pending（E4）、suggestion（Suggestion 配 E2/E3）。其他风险及用例优先级取 P0 至 P3。每个 P0/P1 都要有关联的针对性用例，确实无法提供时在问题填 noTestReason。有变更但没有测试建议时另填顶层 noTestsReason。
- T 的 coverage 记录静态覆盖。not_found 只填状态。found 必填 file，可填 symbol。assertion_found 必填 file、symbol 和 assertion。unknown 可填 reason 和待核实的 file、symbol 线索。只有核实断言后才能填 assertion。
- execution 独立记录实际执行，项目内未找到测试也可能有外部执行。not_run、unknown 只可附 reason。executed（已执行但结果未知）、passed、failed 必填 runId，与目标版本及 V 的状态一致。不要另填 result 等字段。

## 实测证据

E1 在问题填 runId，引用的运行必须为 passed 或 failed，并在 observation 写明支持问题的实际观察或断言。任何版本的 limitation 都会展示。每条 runs 记录一个验证动作及结果，例如 `{"id":"V1","source":"CI#123/tests/7","environment":"集成环境","action":"订单取消交错提交","kind":"commit","version":"2222222222222222222222222222222222222222","status":"failed","observation":"预期拒绝取消，实际已支付订单被取消"}`。source 指向可复查的报告、日志或运行编号，action 说明执行内容，勿包含敏感参数。核对证据真实性、实际输入和断言是否支持结论。

- 提交审查仅接纳 kind 为 commit 且 version 等于目标完整提交号的实测。基线证据只能参考。
- 本地审查要求 kind 与目标 INDEX 或 WORKTREE 相同。只有已有可信构建记录和当前目标的完整输入清单，且两份清单按同一方法计算 SHA-256 时，才填顶层 targetDigest 和 digestSource（目标输入清单来源），version 填实际执行的输入摘要。不得用 snapshot、HEAD 或单文件摘要代替。
- 版本未知用 kind 为 unknown，version 写已知信息或“未知”。不匹配或无法核实的记录须写 limitation，程序单列为参考，不能引用为 E1 或目标测试执行结果。不要为了生成报告运行测试。

## 联合报告与应用视图

正式提测报告即使只有一个应用，也用以下外层结构。把 reviews 中的占位对象替换为上文完整的 1.1 对象并补齐本节字段。依次执行 validate、save，均从标准输入读取同一份 JSON。save 输出唯一目录，将该目录的 review.html 交给评审人。旧 1.0、1.1 输入仍可单独发布，缺失的结构不补造。

```json
{"schemaVersion":"1.2","task":"订单提测","summary":"跨应用结论及优先验证项","reviews":[{}]}
```

- 每个 project 是唯一应用名。单仓多应用分别用互不重叠的路径采集，保留实际 repo、pages 与各自版本。共享模块只计一次。先确认所有应用范围，最终逐一复查快照后再联合发布。受影响但未改的应用可用真实空变更页，未审查的外部端点只在 impact 出现。编号在各自应用内唯一，跨应用用 project 与编号一起定位。
- 每个应用追加 responsibility（职责）、inference（目标推断、依据及未知项）、symbols（逐方法列变更，未改但受影响的符号也可列）。summary 写有证据的实现事实、调用顺序与异常路径。每个 scenarios[].changes[] 都填写 category。domain 表示领域模型与状态约束，contract 表示接口或消息契约，behavior 表示其他业务行为。aspect 只描述分析项。前两类进入各自对比页，所有类别均进入技术方案和 Markdown 分类表。显式分类优先，非法值拒绝。旧数据缺字段时按 aspect 的“领域”“契约”前缀补齐，其余归入 behavior，重新保存时写入分类。
- symbols 示例为 `[{"module":"orders","layer":"应用层","class":"Orders","method":"cancel","status":"M","file":"Orders.java","line":27,"detail":"移除待付校验","issueIds":["R1"]}]`。status 是类级 A 新增、M 修改、D 删除、U 未改。同一文件内用限定类名去重，删除定位基线。无法确认类时留空数组并在 limits 说明。没有源码变化的关系节点不虚构类。
- impact 在发生变化的应用下填写，source.project 与当前应用一致，target.project 与受影响应用名一致。追加 kind（call 服务调用、event 消息、data 数据），relationship 写具体接口、主题或共享数据。默认图中箭头从 source 到 target，若实际调用或数据流相反再填 reverse 为 true。按符号和证据核对链路，推断关系须标记 confidence。跨应用的相同根因只在主责应用建问题，其他应用说明影响。
- 测试执行 Skill 接收 review.json。逐个 reviews 元素按 project、repo、pages、target 核对范围和版本，读取 tests 的前置、步骤、预期、优先级与静态覆盖，用 issueIds、impactIds 关联风险与链路。保留原编号与项目名，复核部署版本，按授权另行实测。

拓扑按实际方向分层，点击节点高亮直接上下游。拖动空白处平移，滚轮或加减按钮缩放，点击“适应画布”恢复全景。节点按应用分别显示已确认与条件风险的最高级别和数量，条件风险带虚线框。历史问题和建议不参与本次风险定级。
