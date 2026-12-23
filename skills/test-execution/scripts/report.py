"""Summaries and Markdown share the same effective results."""
from collections import Counter
import html
import re

from records import RESULTS, MEASURED


def rate(n, total):
    return f"{n/total:.1%}" if total else "不适用"


def outcome(rows):
    return rows[-1].get("effective", rows[-1]["result"]) if rows else "PENDING"


def stats(history, cases, group=None):
    latest = {k: outcome(rows) for k, rows in history.items()}
    counts = Counter(latest.values())
    total = len(history)
    tested = counts["PASS"] + counts["FAIL"]
    p0 = [latest[c["id"]] for c in cases if c["priority"] == "P0"]
    covered = sum(x in MEASURED for x in p0)
    changes, unstable, uncertain = {}, {}, {}
    for key, rows in history.items():
        measured = [a for a in rows if a["result"] in MEASURED]
        for before, after in zip(measured, measured[1:]):
            if before["result"] == after["result"]:
                continue
            changes[key] = None
            comparison = after.get("comparison", "unknown")
            valid = all(a.get("effective", a["result"]) in MEASURED for a in (before, after))
            if comparison == "same" and valid:
                unstable[key] = None
            elif not valid or comparison == "unknown":
                uncertain[key] = None
    original = group["original"] if group else list(history)
    changed = group["changed"] if group else []
    changed_ids = set(group.get("originalChanged", changed) if group else changed)
    missing = [k for k in original if k in changed_ids or latest.get(k) not in MEASURED]
    return dict(计划=total, 实测=tested, **{k: counts[k] for k in (*RESULTS, "PENDING", "RUNNING", "STALE")},
                实测覆盖率=rate(tested, total), 实测通过率=rate(counts["PASS"], tested),
                P0=f"{covered}/{len(p0)} {rate(covered, len(p0))}", 结果变化=list(changes), 不稳定=list(unstable),
                原始范围=len(original), 原范围未重验=missing, 原范围覆盖率=rate(len(original)-len(missing), len(original)),
                本轮未纳入=group["omitted"] if group else [], 定义变化=changed, 变化待核实=list(uncertain),
                预期变化=group["expectationsChanged"] if group else [], 首次新增=group["added"] if group else [],
                明确移除=group["removed"] if group else [], 转为正式=group["promoted"] if group else [],
                探索补充=list(group["additions"]) if group else [])


def warnings_for(group):
    for key, rows in group["history"].items():
        for a in rows:
            row = a.get("record", {})
            if row.get("cleanupStatus") in ("partial", "failed", "unknown"):
                yield "cleanupRisks", dict(case=key, attempt=a["attempt"], status=row["cleanupStatus"],
                                           detail=row["cleanup"])
            for uid, counts in a.get("framework", {}).items():
                if not counts["discovered"] or counts["skipped"] or counts["unexplained"]:
                    yield "frameworkGaps", dict(case=key, attempt=a["attempt"], evidence=uid,
                                                latest=a["latestInRound"], **counts)


def framework_text(counts):
    return " · ".join(f"{label} {counts[k] if counts[k] is not None else '未声明'}"
                      for k, label in zip(("discovered", "target", "executed", "skipped", "filtered",
                                           "unexplained", "uncovered"),
                                          ("发现", "目标", "实际运行", "跳过", "筛除", "未解释", "目标未运行")))


def references(check):
    return ("联合 " if check.get("mode") == "all" else "") + "、".join(check["refs"])


def escape(value):
    return re.sub(r'([\\`*_{}\[\]|~])', r'\\\1', html.escape(str(value), quote=False))


def render(summary, run, events):
    lines = ["# 测试报告", ""]
    cleanup = {}

    def add(label, value):
        lines.append(f"- {label}　{escape(value)}")

    for key, label in zip(("goal", "scope", "status", "id", "revision", "updated"),
                          ("目标", "原始范围", "任务状态", "任务", "记录版本", "更新于")):
        add(label, summary[key])
    for name in summary["projects"]:
        add("计划项目", name)
    if not run.rounds:
        add("结论", "尚未制定计划，无实测结果")
    for i, group in reversed(list(enumerate(run.rounds, 1))):
        plan = group["plan"]
        history = group["history"]
        counts = stats(history, plan["cases"], group)
        current = i == len(run.rounds)
        lines.append(f"\n## {'当前' if current else '历史参考'}第 {i} 轮\n")
        for label, key in zip(("版本", "构建", "环境", "风险与验收"), ("version", "build", "environment", "risks")):
            add(label, plan[key])
        if "reason" in plan:
            add("局部复测" if plan.get("scopeMode") == "partial" else "计划调整", plan["reason"])
        warnings = list(warnings_for(group))
        for kind, item in warnings:
            if kind == "cleanupRisks":
                add("清理风险", f'{item["case"]} · {item["attempt"]} · {item["status"]} · {item["detail"]}')
        if any(kind == "frameworkGaps" for kind, _ in warnings):
            add("框架范围限制", "存在零发现、跳过或未解释项，逐项核对下方尝试。业务用例通过不代表框架测试全部通过。")
        if counts["变化待核实"]:
            add("变化待核实原因", "历史结果失效或未确认比较条件，请核对各次证据、前置尝试及重试原因。")
        if counts["STALE"]:
            add("验证限制", "存在失效结果，原评估需复核，失效项不计实测")
        if not counts["实测"]:
            add("验证限制", "尚无有效实测结论")
        reviews = group.get("reviews", [])
        for j in reversed(range(len(reviews))):
            historical = j != len(reviews) - 1 or counts["STALE"] or (current and run.status != "COMPLETED")
            lines.append("\n### 历史评估\n" if historical else "\n### 本轮评估\n")
            review = reviews[j]
            for key, label in zip(("assessment", "defects", "questions", "risks", "advice"),
                                  ("结论", "已确认缺陷与复现", "待确认", "剩余风险", "建议")):
                if key in review:
                    add(label, review[key])
        lines.append("\n### 执行统计\n")
        add("本轮", " · ".join(f"{k} {counts[k]}" for k in ("计划", "实测", *RESULTS, "PENDING", "RUNNING", "STALE")))
        add("本轮比例", " · ".join(f"{k} {counts[k]}" for k in ("实测覆盖率", "实测通过率", "P0")))
        add("首轮原始用例", f'{counts["原始范围"]} 项，原范围覆盖率 {counts["原范围覆盖率"]}')
        add("正式范围", f'上轮 {len(group["previousScope"])} 项 · 本轮 {len(group["formalScope"])} 项')
        for key in ("首次新增", "明确移除", "转为正式", "本轮未纳入", "定义变化", "预期变化",
                    "原范围未重验", "结果变化", "变化待核实", "不稳定"):
            if counts[key]:
                add("疑似不稳定" if key == "不稳定" else key, "、".join(counts[key]))
        lines.append("\n按业务用例统计，不累加框架内部测试项。逐项取最新尝试并核对有效性，失效时不回退到旧结果。覆盖率为实测（PASS + FAIL）占计划比例，通过率为 PASS 占实测比例。"
                     "原范围仅计本轮定义未变且有实测结论的首轮用例。比例不代表需求或代码覆盖率。")
        cases = sorted(plan["cases"], key=lambda c: (outcome(history[c["id"]]) == "PASS", c["priority"]))
        alerts = []
        for c in cases:
            k = c["id"]
            rows = history[k]
            if c.get("question"):
                alerts.append(("预期待确认", f'{k} · {c["question"]}'))
            if k in group["additions"]:
                alerts.append(("探索补充", f'{k} · {c["source"]} · {group["additions"][k]}'))
            if rows and rows[-1].get("invalidDependencies"):
                alerts.append(("依赖失效或未满足", k + " ← " + "、".join(rows[-1]["invalidDependencies"])))
            for a in rows:
                if "record" in a:
                    cleanup.setdefault(a["record"]["cleanup"], []).append(f'{i}/{k}/{a["attempt"].rsplit(".", 2)[-2]}')
                for uid, problem in a.get("issues", {}).items():
                    alerts.append(("证据异常", f'{k} · {uid} · {problem}'))
                if a.get("unsupported"):
                    alerts.append(("缺少有效证据", f'{k} · {a["attempt"]} · ' + "、".join(a["unsupported"])))
            if len(rows) > 1:
                alerts.append(("重试", k + " · " + " → ".join(a["result"] for a in rows)))
        if alerts:
            lines.append("\n### 验证缺口与执行变化\n")
            for label, value in alerts:
                add(label, value)
        lines.extend(["\n### 用例汇总\n", "| 编号 | 优先级 | 名称 | 当前结果 | 尝试次数 |",
                      "| --- | --- | --- | --- | ---: |"])
        for c in cases:
            rows = history[c["id"]]
            values = (c["id"], c["priority"], c["name"], outcome(rows), len(rows))
            lines.append("| " + " | ".join(map(escape, values)) + " |")
        lines.append("\n### 断言与取证\n")
        for c in cases:
            k = c["id"]
            rows = history[k]
            if outcome(rows) == "PASS" and len(rows) == 1 and not rows[0]["issues"]:
                row = rows[0]["record"]
                for dep, ref in rows[0]["dependencies"].items():
                    add("前置尝试", f"{k} ← {dep} · {ref}")
                checks = "、".join(f'{n} {c["assertions"][n]} → {v["actual"]} ({references(v)})'
                                   for n, v in row["checks"].items())
                add("通过", f'{k} · {rows[0]["attempt"]} · {checks} · 清理 {row["cleanup"]}')
            else:
                lines.append(f'\n#### {escape(k)} · {escape(c["name"])}\n')
                add("项目与来源", c["project"] + " / " + c["source"])
                add("前置与步骤", " · ".join([c["pre"], c["setup"], c["steps"]]))
                for a in rows or [{}]:
                    if a:
                        add("原始尝试", " · ".join(a[x] for x in ("attempt", "started", "conditions", "reason",
                            "comparison", "safety", "result", "ended") if a.get(x)))
                        add("当前复核", f'证据 {a["evidenceResult"]} · 有效结果 {a["effective"]} · '
                            + ("本轮最新" if a["latestInRound"] else "已重试"))
                        for dep, ref in a["dependencies"].items():
                            add("前置尝试", f'{dep} · {ref or "无"} · {a["dependencyIssues"].get(dep, "有效")}')
                    row = a.get("record", {})
                    for name, expected in c["assertions"].items():
                        check = row.get("checks", {}).get(name)
                        actual = "未验证" if not check else " ".join([check["result"], check["actual"], references(check)])
                        add("断言", f"{name} 预期 {expected} → {actual}")
                    for key in ("reason", "cleanup"):
                        if key in row:
                            add("原因" if key == "reason" else "清理", row[key])
            for a in rows:
                for e in a.get("record", {}).get("evidence", []):
                    role = a["roles"][e["id"]]
                    parts = [e["id"], e["kind"], e.get("collectedAt", a["ended"]), e["source"], e["observed"]]
                    if e["id"] in a["framework"]:
                        parts.append(framework_text(a["framework"][e["id"]]))
                    elif "executed" in e:
                        parts.append(f'实际运行 {e["executed"]}')
                    if e["id"] in a["issues"]:
                        add("异常证据（排除）", " · ".join(parts))
                        continue
                    if "file" in e:
                        parts.append("evidence/" + e["file"])
                    add({"current": "本次证据", "baseline": "历史基线", "initial": "初始状态",
                         "reference": "参考材料", "auxiliary": "辅助证据"}[role], " · ".join(parts))
    if cleanup:
        lines.append("\n## 清理与残留核对\n")
        for summary_text, attempts in cleanup.items():
            if len(attempts) <= 5:
                add("轮次/用例/启动事件", "、".join(attempts) + " · " + summary_text)
            else:
                add("清理记录", f"{len(attempts)} 次 · {summary_text}")
    lifecycle = [e for e in events if e["op"] in ("pause", "resume", "cancel")]
    if lifecycle:
        lines.append("\n## 任务事件\n")
        for event in lifecycle:
            add(event["op"], event["time"] + " " + event["data"]["reason"])
    return ("\n".join(lines) + "\n").encode()
