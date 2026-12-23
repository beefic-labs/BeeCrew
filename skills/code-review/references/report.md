# 正式输出

从工作空间根将 UTF-8 JSON 经标准输入交给 `python3 -I BeeCrew/skills/code-review/scripts/report.py validate`。将动作换成 render 输出 Markdown，save 才保存两份文件到已初始化工作空间的 .beecrew/reviews/ 独立目录。先核实私有目录保护和仓库边界，repo 填采集的真实绝对根路径。目录落在业务仓库内、未初始化或保存失败时只在对话交付并说明。先脱敏，JSON 保留纯文本，由渲染器统一处理换行与 Markdown 转义。两份文件一起发布，只认正式目录，异常中断可能留下隐藏的 .pending- 草稿。

按顺序原样复制同一比较层所有摘要的 page 对象到 pages（空范围也保留一页），脚本校验快照、连续性和汇总。核对文件数和可统计的增删行，不把不同层相加。未覆盖的文件计入 skipped，包括仅采集或只读部分差异的文件。任何遗漏都设 complete 为 false，在 limits 列位置和原因。风险统计由脚本派生。示例为格式示意。

```json
{
  "schemaVersion":"1.0","task":"取消订单审查","project":"shop","repo":"/workspace/shop",
  "base":"abc123","target":"WORKTREE","scope":"订单模块，最终差异","complete":true,
  "pages":[{"snapshot":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","offset":0,"records":1,"size":1,"files":1,"added":1,"deleted":1,"skipped":0,"limited":false}],
  "stats":{"files":1,"added":1,"deleted":1,"skipped":0},
  "summary":"取消操作移除了状态条件","impact":["支付回调与取消竞争"],
  "issues":[{
    "id":"R1","title":"取消可覆盖支付","group":"confirmed","risk":"P1","evidence":"E2",
    "project":"shop","module":"orders","category":"并发","file":"orders/store.sql",
    "side":"target","line":7,"symbol":"cancel","description":"预读后无条件覆盖",
    "trigger":"预读待付后支付先提交","proof":"更新仅按 id 匹配，入口未锁行",
    "impact":"已付被取消","fix":"条件更新并检查行数","verify":"交错提交","unknown":"无"
  }],
  "tests":[{
    "id":"T1","title":"支付先提交","priority":"P1","change":"取消更新","issueIds":["R1"],
    "given":"待支付订单","steps":"取消预读后暂停，完成支付，再恢复取消",
    "expected":"保留已支付并拒绝取消","coverage":"未找到断言，未执行"
  }],
  "pending":[],"limits":["仅静态分析"],"knowledge":[]
}
```

所有示例键必填，空清单用 []，文本非空。编号为 R 或 T 后接无前导零的正整数。side 为 target 或 base。group 取 confirmed、history（E1/E2）、conditional（E3）、pending（E4）、suggestion（Suggestion 配 E2/E3）。其他风险及用例优先级取 P0 至 P3。issueIds 只引用本报告问题，无关联用空数组。无法精确定位时写顶层 pending。limits、impact、pending 和 knowledge 均为字符串数组。

E1 另填 source（可定位的报告、日志或运行记录）和 version（对应的实际版本），核对与审查目标的一致性。非零变更无测试建议时填写 noTestsReason。scope 写明范围及按模块的覆盖情况，区分完整差异、部分差异、仅摘要和已追踪依赖。impact 记录变化对象、直接调用方、受影响的未修改代码、行为变化和证据。脚本只校验统计一致性，无法证明输入的来源真实性。
