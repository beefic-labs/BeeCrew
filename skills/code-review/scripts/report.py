"""Validate a review from stdin and render or publish the same data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import tempfile
import uuid

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SOURCE / "bootstrap/workspace"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from sensitive import sensitive_content, sensitive_key
    from project_context import index_json
    from workspace import CONFIG, CREW, check, publish, require
except ImportError as exc:
    sys.exit(f"缺少或无法加载模块 {exc.name}，请检查 BeeCrew 安装")

RISKS = ("P0", "P1", "P2", "P3", "Suggestion")
GROUPS = {"confirmed": ("E1", "E2"), "conditional": ("E3",),
          "pending": ("E4",), "history": ("E1", "E2"), "suggestion": ("E2", "E3")}
ISSUE = dict(project="项目", module="模块", category="分类", file="文件", side="版本",
             symbol="符号", description="描述", trigger="触发条件", proof="证据",
             impact="影响", fix="修复建议", verify="验证建议", unknown="未确认条件")
CASE = dict(priority="优先级", change="关联变更", given="前置条件", steps="步骤",
            expected="预期", coverage="覆盖情况")


def nonempty(value):
    return isinstance(value, str) and value.strip()


def strings(data, fields):
    require(isinstance(data, dict), "object")
    for key in fields:
        require(nonempty(data.get(key)), key)


def records(data, key, fields, prefix):
    require(isinstance(data.get(key), list), key)
    seen = set()
    for item in data[key]:
        strings(item, ["id", *fields])
        code = item["id"]
        require(re.fullmatch(prefix + r"[1-9][0-9]*", code) and code not in seen, "编号无效或重复")
        seen.add(code)
    return seen


def check_pages(data, stats):
    pages = data.get("pages")
    require(isinstance(pages, list) and pages, "缺少采集页统计")
    offset = 0
    for page in pages:
        strings(page, ["snapshot"])
        require(re.fullmatch("[0-9a-f]{64}", page["snapshot"]) and
                page["snapshot"] == pages[0]["snapshot"], "快照不一致")
        for field in ("records", "offset", "size", "files", "added", "deleted", "skipped"):
            require(type(page.get(field)) is int and page[field] >= 0, field)
        require(page["records"] == pages[0]["records"] and page["offset"] == offset and
                page["skipped"] <= page["files"] <= page["size"] <= 100 and
                (page["size"] or (not page["records"] and len(pages) == 1)), "摘要页不连续")
        require(page["files"] > page["skipped"] or not (page["added"] or page["deleted"]),
                "没有可统计的文件")
        require(type(page.get("limited")) is bool and
                (not page["limited"] or not data["complete"]), "采集有遗漏")
        offset += page["size"]
    require(offset == pages[0]["records"], "摘要页缺失")
    for field in ("files", "added", "deleted"):
        require(stats[field] == sum(p[field] for p in pages), f"采集统计不符 {field}")
    require(stats["skipped"] >= sum(p["skipped"] for p in pages), "跳过数不符")


LEGACY = "历史格式 1.0，比较层、实测版本对应关系与测试状态未经结构化核验，仅供参考"
COVERAGE = {"not_found": "未找到", "found": "已找到测试", "assertion_found": "已核对断言", "unknown": "无法核实"}
EXECUTION = {"not_run": "未执行", "unknown": "无法核实", "executed": "已执行，结果未知",
             "passed": "通过", "failed": "失败"}
CONFIDENCE = {"code": "代码确认", "contract": "契约或配置确认", "inferred": "推断", "unknown": "待核实"}


def links(item, field, ids):
    values = item.get(field)
    require(isinstance(values, list) and all(nonempty(v) and v in ids for v in values), field)
    require(len(values) == len(set(values)), "重复关联")


def locations(item, required=True):
    evidence = item.get("evidence")
    require(isinstance(evidence, list) and (evidence or not required), "缺少位置证据")
    for entry in evidence:
        strings(entry, ["file"])
        require(entry.get("side") in ("base", "target") and type(entry.get("line")) is int
                and entry["line"] > 0, "位置或版本无效")


def check_comparison(data):
    comp = data["pages"][0].get("comparison")
    strings(comp, ["layer", "base", "target"])
    require(all(p.get("comparison") == comp for p in data["pages"]), "比较层不一致")
    base, target, layer = comp["base"], comp["target"], comp["layer"]
    require((base, target) == (data["base"], data["target"]), "采集版本不符")
    oid = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
    if layer in ("final", "staged", "unstaged"):
        strings(comp, ["head"])
        require(comp["head"] == "EMPTY" or re.fullmatch(oid, comp["head"]), "HEAD")
        require(base == ("INDEX" if layer == "unstaged" else comp["head"]) and
                target == ("INDEX" if layer == "staged" else "WORKTREE"), "本地比较层不符")
    else:
        require(layer in ("branch", "commits") and re.fullmatch(oid, target)
                and (re.fullmatch(oid, base) or (layer == "commits" and base == "EMPTY")), "提交版本")
        require("excludedLocalPaths" in comp and (comp["excludedLocalPaths"] is None or
                (type(comp["excludedLocalPaths"]) is int and comp["excludedLocalPaths"] >= 0)), "本地状态")
        if layer == "branch":
            strings(comp, ["baseRef", "baseTip", "targetRef"])
            require(comp["baseRef"].startswith(("refs/heads/", "refs/remotes/")) and
                    re.fullmatch(oid, comp["baseTip"]), "基准分支")
    if "targetDigest" in data or "digestSource" in data:
        strings(data, ["targetDigest", "digestSource"])
        require(target in ("INDEX", "WORKTREE") and re.fullmatch("[a-f0-9]{64}", data["targetDigest"])
                and data["targetDigest"] != data["pages"][0]["snapshot"], "需要实际构建输入摘要")


def check_runs(data):
    records(data, "runs", ["source", "environment", "action", "version", "kind", "status"], "V")
    verified = {}
    for run in data["runs"]:
        require(run["status"] in ("passed", "failed", "executed"), "执行状态")
        require(run["kind"] in ("commit", "INDEX", "WORKTREE", "unknown"), "执行版本类型")
        target = data["target"]
        local = target in ("INDEX", "WORKTREE")
        same = (run["kind"] == (target if local else "commit") and
                run["version"] == (data.get("targetDigest") if local else target))
        if not same or "limitation" in run:
            strings(run, ["limitation"])
        if "observation" in run:
            strings(run, ["observation"])
        if same:
            require(re.search(r"[/#:\d]", run["source"]), "缺少可定位的实测来源")
            verified[run["id"]] = run
    return verified


CHANGE_TYPES = {"domain": "领域模型", "contract": "接口契约", "behavior": "业务行为"}


def check_analysis(data, ids):
    check_comparison(data)
    verified = check_runs(data)
    scenarios = records(data, "scenarios", ["title", "entry", "module"], "B")
    for scenario in data["scenarios"]:
        changes = scenario.get("changes")
        require(isinstance(changes, list) and changes, "缺少行为对比")
        for change in changes:
            strings(change, ["aspect", "before", "after"])
            # Older reports only carried a free-text aspect. Normalize once for both views.
            if "category" not in change:
                aspect = change["aspect"].lstrip()
                change["category"] = ("domain" if aspect.startswith("领域") else
                                      "contract" if aspect.startswith("契约") else "behavior")
            strings(change, ["category"])
            require(change["category"] in CHANGE_TYPES, "无效的变更分类")
        locations(scenario)
    impacts = records(data, "impact", ["relationship", "effect", "confidence"], "I")
    for impact in data["impact"]:
        for role in ("source", "target"):
            strings(impact.get(role), ["project", "module", "file", "symbol"])
        strings(impact["source"], ["changeType"])
        require(type(impact["target"].get("changed")) is bool, "changed")
        require(impact["confidence"] in CONFIDENCE, "关系可信度")
        locations(impact, impact["confidence"] in ("code", "contract"))
        links(impact, "issueIds", ids)
        links(impact, "scenarioIds", scenarios)
    if not data["stats"]["files"]:
        require(not impacts and not scenarios and not data["tests"], "空变更不能声明变更行为或关联测试")
    for case in data["tests"]:
        links(case, "impactIds", impacts)
        coverage, execution = case.get("coverage"), case.get("execution")
        strings(coverage, ["status"])
        strings(execution, ["status"])
        require(coverage["status"] in COVERAGE and execution["status"] in EXECUTION, "测试状态")
        allowed = {
            "not_found": set(), "found": {"file", "symbol"},
            "assertion_found": {"file", "symbol", "assertion"},
            "unknown": {"file", "symbol", "reason"},
        }[coverage["status"]]
        require(set(coverage) <= allowed | {"status"},
                "coverage 请按状态移除多余字段，只有 assertion_found 可填写 assertion，not_found 不可填文件或方法")
        strings(coverage, sorted(allowed.intersection(coverage)))
        if coverage["status"] in ("found", "assertion_found"):
            strings(coverage, ["file"])
        if coverage["status"] == "assertion_found":
            strings(coverage, ["symbol", "assertion"])
        if execution["status"] in ("not_run", "unknown"):
            require(set(execution) <= {"status", "reason"}, "execution 未确认执行，请移除 runId 和结果字段")
            if "reason" in execution:
                strings(execution, ["reason"])
        else:
            require(set(execution) <= {"status", "runId"}, "execution 请仅用 status 和 runId 表示实际执行")
            strings(execution, ["runId"])
            run = verified.get(execution["runId"])
            require(run and run["status"] == execution["status"], "execution.runId 的结果或版本不符")
    tested = {code for case in data["tests"] for code in case["issueIds"]}
    for issue in data["issues"]:
        require("version" not in issue and "source" not in issue, "1.1 请只在 runs 记录来源和版本")
        if issue["evidence"] == "E1":
            strings(issue, ["runId"])
            run = verified.get(issue["runId"])
            require(run, "E1 的 runId 不存在或与审查目标不匹配")
            require(run["status"] in ("passed", "failed"), "E1 需要明确的执行结果")
            require(nonempty(run.get("observation")), "E1 需要 runs.observation 记录实际观察或断言依据")
        else:
            require("runId" not in issue, "非 E1 不能声明实测")
        if "noTestReason" in issue or (issue["risk"] in ("P0", "P1") and issue["id"] not in tested):
            strings(issue, ["noTestReason"])


def check_text(item, context="report"):
    if isinstance(item, dict):
        for key, value in item.items():
            require(not sensitive_key(key.encode(), value), "报告字段疑含凭证，请先脱敏")
            child = "log" if key in ("runs", "log", "logs", "source", "output") else context
            check_text(value, child)
    elif isinstance(item, list):
        for value in item:
            check_text(value, context)
    elif isinstance(item, str):
        require(not sensitive_content(item.encode(), context), "报告疑含凭证或无法确认的敏感赋值，请先脱敏")


def projects(data):
    return data["reviews"] if data.get("schemaVersion") == "1.2" else [data]


def validate_bundle(data):
    strings(data, ["task", "summary"])
    parts = data.get("reviews")
    require(isinstance(parts, list) and parts, "reviews")
    names = set()
    for part in parts:
        require(isinstance(part, dict) and part.get("schemaVersion") == "1.1", "项目报告须使用 1.1")
        validate(part)
        name = part["project"]
        require(name not in names, "应用名重复")
        names.add(name)
        strings(part, ["responsibility", "inference"])
        require(isinstance(part.get("symbols"), list), "symbols")
        risks = {r["id"] for r in part["issues"]}
        classes = {}
        for row in part["symbols"]:
            strings(row, ["module", "layer", "class", "method", "file", "detail", "status"])
            require(type(row.get("line")) is int and row["line"] > 0, "line")
            require(row["status"] in ("A", "M", "D", "U"), "class status")
            key = (row["file"], row["class"])
            require(classes.setdefault(key, row["status"]) == row["status"], "类变更状态冲突")
            require(row["status"] == "U" or part["stats"]["files"], "空比较不能声明类变更")
            links(row, "issueIds", risks)
        for edge in part["impact"]:
            require(edge["source"]["project"] == name, "影响源应用")
            require(edge.get("kind") in ("call", "event", "data"), "链路类型")
            require(type(edge.get("reverse", False)) is bool, "链路方向")
    return data


def validate(data):
    require(isinstance(data, dict), "object")
    if data.get("schemaVersion") == "1.2":
        check_text(data)
        return validate_bundle(data)
    check_text(data)
    strings(data, ["task", "project", "repo", "base", "target", "scope", "summary"])
    require(data.get("schemaVersion") in ("1.0", "1.1"), "schemaVersion")
    legacy = data["schemaVersion"] == "1.0"
    for key in ("issues", "tests", "impact", "pending", "limits", "knowledge"):
        require(isinstance(data.get(key), list), key)
        if key not in ("issues", "tests") and (legacy or key != "impact"):
            require(all(map(nonempty, data[key])), key)
    require(type(data.get("complete")) is bool and (data["complete"] or data["limits"]), "complete/limits")
    stats = data.get("stats")
    require(isinstance(stats, dict), "stats")
    for key in ("files", "added", "deleted", "skipped"):
        require(type(stats.get(key)) is int and stats[key] >= 0, key)
    require(stats["skipped"] <= stats["files"] and
            (not stats["skipped"] or not data["complete"]), "skipped")
    check_pages(data, stats)
    if not stats["files"]:
        require(not data["issues"], "无变更不能列变更问题")
    if "noTestsReason" in data or (stats["files"] and not data["tests"]):
        strings(data, ["noTestsReason"])
    ids = records(data, "issues", ["title", *ISSUE], "R")
    for issue in data["issues"]:
        strings(issue, ["risk", "evidence", "group"])
        require(issue["project"] == data["project"], "project")
        require(issue["side"] in ("base", "target"), "side")
        require(type(issue.get("line")) is int and issue["line"] > 0, "line")
        require(issue["risk"] in RISKS and (issue["risk"] == "Suggestion") ==
                (issue["group"] == "suggestion"), "risk")
        require(issue["evidence"] in GROUPS.get(issue["group"], ()), "group/evidence")
        if legacy and issue["evidence"] == "E1":
            strings(issue, ["source", "version"])
    records(data, "tests", ["title", *(k for k in CASE if legacy or k != "coverage")], "T")
    for case in data["tests"]:
        links(case, "issueIds", ids)
        require(case["priority"] in RISKS[:4], "priority")
    if not legacy:
        check_analysis(data, ids)
    return data


def escaped(value):
    """Escape only for Markdown. Keep the original JSON unchanged."""
    if isinstance(value, str):
        line = " ".join(value.splitlines())
        return re.sub(r"([\\`*{}\[\]()<>#!|~&]|(?<!\w)_|_(?!\w))", r"\\\1", line)
    if isinstance(value, list):
        return [escaped(v) for v in value]
    if isinstance(value, dict):
        return {key: escaped(v) for key, v in value.items()}
    return value


def conclusion(lines, data, issues):
    counts = Counter((item["group"], item["risk"]) for item in issues)
    totals = Counter(item["group"] for item in issues)
    lines.extend(["## 1. 审查结论", ""])
    if data["schemaVersion"] == "1.0":
        lines.append("- " + LEGACY)
    if not data["complete"]:
        lines.append("- 审查不完整，无法形成充分结论。" + "；".join(data["limits"]))
    elif not data["stats"]["files"]:
        lines.append("- 本次审查范围内没有变更")
    if any(counts["confirmed", r] for r in RISKS[:2]):
        lines.append("- 已确认重大风险，请优先处理")
    elif totals["confirmed"]:
        lines.append("- 已确认一般问题")
    elif data["complete"] and data["stats"]["files"] and not (totals["conditional"] or totals["pending"] or data["pending"]):
        lines.append("- 已审范围内未发现明确问题，仍需验证")
    for issue in issues:
        if issue["risk"] in RISKS[:2] and issue["group"] in ("conditional", "pending"):
            lines.append("- 优先验证 {risk} {id} {title}（{evidence}），{unknown}。{verify}".format(**issue))
    lines.append("- 已确认 {}，条件风险 {}，待核实 {}，历史问题 {}，建议 {}".format(
        totals["confirmed"], totals["conditional"], totals["pending"] + len(data["pending"]),
        totals["history"], totals["suggestion"]))
    lines.extend(["", "| 风险 | 已确认 | 条件风险 | 待核实 |", "|---|---:|---:|---:|"])
    for risk in RISKS[:4]:
        lines.append(f'| {risk} | {counts["confirmed", risk]} | {counts["conditional", risk]} | {counts["pending", risk]} |')
    if data["pending"]:
        lines.append(f'\n另有 {len(data["pending"])} 项未分级待核实事项。')
    lines.append("")


def positions(item):
    return "、".join("{file}:{line} ({side})".format(**e) for e in item["evidence"]) or "缺少定位证据"


def analysis_lines(lines, data, section):
    for scenario in data["scenarios"]:
        lines.extend(["### {id} {title}".format(**scenario), "",
                      "{module} · {entry}".format(**scenario), "",
                      "| 分类 | 分析项 | 变更前 | 变更后 |", "|---|---|---|---|"])
        for row in scenario["changes"]:
            lines.append("| " + CHANGE_TYPES[row["category"]] +
                         " | {aspect} | {before} | {after} |".format(**row))
        lines.extend(["", positions(scenario), ""])
    if data["impact"]:
        section("影响范围分析")
    for item in data["impact"]:
        endpoint = "{project}/{module} · {file} · {symbol}"
        source, target = item["source"], item["target"]
        lines.extend(["### {id} {relationship}".format(**item), "",
                      f'- {endpoint.format(**source)} ({source["changeType"]}) → '
                      f'{endpoint.format(**target)} ({"已修改" if target["changed"] else "未修改"})',
                      f'- {CONFIDENCE[item["confidence"]]}，{item["effect"]}',
                      "- " + positions(item),
                      "- 关联 " + (", ".join(item["scenarioIds"] + item["issueIds"]) or "无"), ""])


def render(data):
    if data["schemaVersion"] == "1.2":
        lines = ["# " + escaped(data["task"]), escaped(data["summary"])]
        for part in projects(data):
            item = escaped(part)
            lines.extend(["## " + item["project"], "职责 · " + item["responsibility"],
                          "目标推断 · " + item["inference"], "### 分层变更"])
            for row in item["symbols"]:
                lines.append("- {module} / {layer} / {class}.{method} [{status}] {file}:{line} · {detail} ".format(**row)
                             + " ".join(row["issueIds"]))
            for edge in item["impact"]:
                a, b = edge["source"]["project"], edge["target"]["project"]
                if edge.get("reverse"):
                    a, b = b, a
                lines.append("- " + edge["id"] + " " + a + " → " + b + " · " + edge["kind"])
            lines.append(render(part))
        return "\n\n".join(lines)
    legacy = data["schemaVersion"] == "1.0"
    verified = {} if legacy else check_runs(data)
    data = escaped(data)
    lines = ["# 代码审查报告", ""]

    number = 1

    def section(title, *items):
        nonlocal number
        number += 1
        lines.extend([f"## {number}. {title}", ""])
        lines.extend(f"- {item}" for item in items)
        lines.append("")

    def details(group):
        for issue in issues:
            if issue["group"] == group:
                lines.append("### {id} [{risk} / {evidence}] {title}".format(**issue))
                if issue["evidence"] == "E1":
                    lines.append(("- 历史来源 {source}，版本 {version}" if legacy else "- 实测记录 {runId}").format(**issue))
                if not legacy and "noTestReason" in issue:
                    lines.append("- 未列用例 {noTestReason}".format(**issue))
                lines.append("- {file}:{line} ({side})".format(**issue))
                lines.extend(f"- {label}：{issue[k]}" for k, label in ISSUE.items()
                             if k not in ("file", "side"))
                lines.append("")

    issues = sorted(data["issues"], key=lambda item: RISKS.index(item["risk"]))
    counts = Counter(i["risk"] for i in issues if i["group"] == "confirmed")
    conclusion(lines, data, issues)
    page = data["pages"][0]
    scope = [data["task"], "{project} ({repo})".format(**data), data["scope"]]
    if not legacy:
        comp = page["comparison"]
        scope.append("比较层 " + comp["layer"])
        if comp["layer"] == "branch":
            scope.append("基准 {baseRef} ({baseTip})，目标 {targetRef}".format(**comp))
        if "excludedLocalPaths" in comp:
            n = comp["excludedLocalPaths"]
            scope.append("未纳入的本地变更路径 " + ("数量未知" if n is None else str(n)))
        if "targetDigest" in data:
            scope.append("构建输入 {targetDigest}，来源 {digestSource}".format(**data))
    section("审查范围与基线", *scope, "{base} → {target}".format(**data), "采集快照 " + page["snapshot"])
    section("变更统计", "{files} 个文件，已统计 +{added} / -{deleted} 行，跳过 {skipped} 个".format(**data["stats"]))
    section("业务及实现概述", data["summary"])
    if legacy:
        section("影响范围分析", *(data["impact"] or ["暂无明确影响"]))
    else:
        analysis_lines(lines, data, section)
    if legacy:
        section("风险汇总", "已确认 " + "，".join(f"{r} {counts[r]}" for r in RISKS[:4]))
    if counts:
        section("详细审查问题")
        details("confirmed")
    if data["pending"] or any(i["group"] != "confirmed" for i in issues):
        section("条件风险与待核实事项、历史问题及建议", *data["pending"])
    for group, title in [("conditional", "条件风险"), ("pending", "待核实"),
                         ("history", "历史问题"), ("suggestion", "建议")]:
        if any(i["group"] == group for i in issues):
            lines.append(f"**{title}**\n")
            details(group)
    section("测试覆盖与回归建议")
    if not data["tests"]:
        lines.append("- " + data.get("noTestsReason", "无变更") + "\n")
    for case in data["tests"]:
        lines.append("### {id} {title}".format(**case))
        lines.append("- 关联问题：" + (", ".join(case["issueIds"]) or "无"))
        lines.extend(f"- {label}：{case[k]}" for k, label in CASE.items() if legacy or k != "coverage")
        if not legacy:
            cov, execution = case["coverage"], case["execution"]
            lines.append("- 关联影响 " + (", ".join(case["impactIds"]) or "无"))
            lines.append("- 静态覆盖 " + COVERAGE[cov["status"]] + " " +
                         ("待核实线索 " if cov["status"] == "unknown" else "") +
                         " ".join(cov[k] for k in ("file", "symbol", "assertion", "reason") if k in cov))
            lines.append("- 实际执行 " + EXECUTION[execution["status"]] + " " + execution.get("runId", execution.get("reason", "")))
        lines.append("")
    if not legacy and data["runs"]:
        lines.extend(["### 执行证据", ""])
        for run in data["runs"]:
            note = "与目标版本对应" if run["id"] in verified else "版本不符或未核实，仅供参考"
            lines.append("- {id} {source} · {environment} · {action} · {kind} {version} · ".format(**run)
                         + EXECUTION[run["status"]] + "，" + note)
            if "observation" in run:
                lines.append("  - 观察或断言依据 " + run["observation"])
            if "limitation" in run:
                lines.append("  - 验证限制 " + run["limitation"])
        lines.append("")
    if data["knowledge"]:
        section("知识更新建议", *data["knowledge"])
    if data["limits"]:
        section("审查限制", *data["limits"])
    return "\n".join(line.rstrip() for line in lines)


def save(data, markdown):
    check(CONFIG)
    require(CREW.resolve() == SOURCE and CONFIG.is_file(), "请从已初始化工作空间根执行")
    folder = CONFIG.parent / "reviews" / uuid.uuid4().hex
    check(folder, directory=True)
    for part in projects(data):
        repo = Path(part["repo"])
        require(repo.is_absolute() and repo.is_dir() and repo.resolve() not in folder.parents,
                "仓库路径或报告位置")
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".pending-") as staging:
        draft = Path(staging)
        publish(draft / "review.json", None, json.dumps(data, ensure_ascii=False, indent=2).encode())
        publish(draft / "review.md", None, markdown.encode())
        template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
        payload = json.dumps(data, allow_nan=False).replace("<", r"\u003c")
        publish(draft / "review.html", None, template.replace("@@DATA@@", payload).encode())
        check(folder, directory=True)
        draft.rename(folder)
    print(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["validate", "render", "save"])
    args = parser.parse_args()
    try:
        review = validate(index_json(sys.stdin.buffer.read().decode("utf-8")))
        if review["schemaVersion"] == "1.0":
            print(LEGACY, file=sys.stderr)
        json.dumps(review, allow_nan=False, ensure_ascii=False).encode("utf-8")
        if args.action == "validate":
            print("OK")
        elif args.action == "render":
            sys.stdout.write(render(review))
        else:
            save(review, render(review))
    except (ValueError, OSError, RecursionError) as error:
        sys.exit(str(error))
