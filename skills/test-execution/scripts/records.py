"""Replay a validated journal. Definitions and attempts belong to one target round."""
from datetime import datetime
from graphlib import CycleError, TopologicalSorter

from workspace import require

RESULTS = ("PASS", "FAIL", "ERROR", "BLOCKED", "INFERRED", "SKIPPED")
MEASURED = RESULTS[:2]
KINDS = "framework command http database screenshot page log trace message source user".split()


def fields(obj, required, optional=""):
    keys = set(required.split())
    require(isinstance(obj, dict) and keys <= obj.keys() <= keys.union(optional.split()),
            f"字段不符，必需 {required}，可选 {optional}")


def text(value):
    require(isinstance(value, str) and value.isprintable() and value.strip()
            and len(value) <= 2048, "需要简短非空单行文本")


def strings(values, empty=False):
    require(isinstance(values, list) and (empty or values), "需要列表")
    for value in values:
        text(value)
    require(len(set(values)) == len(values), "列表重复")


def plan(cases, projects):
    require(isinstance(cases, list) and cases, "计划为空")
    index = {}
    for case in cases:
        fields(case, "id name source project priority goal pre steps assertions depends setup cleanup", "question")
        for k, v in case.items():
            if k not in ("depends", "assertions"):
                text(v)
        key = case["id"]
        require(key not in index and len(key) <= 100, "编号重复或过长")
        require(case["project"] in projects and case["priority"] in ("P0", "P1", "P2"), "项目或优先级错误")
        strings(case["depends"], True)
        assertions = case["assertions"]
        require(isinstance(assertions, dict) and (assertions or case.get("question")), "缺少断言")
        unresolved = False
        for name, expected in assertions.items():
            text(name)
            text(expected)
            unresolved |= expected.strip().lower() in ("?", "tbd", "待定", "未知", "待确认")
        if unresolved and "question" not in case:
            case = dict(case, question="原用例必要预期待确认")
        index[key] = case
    graph = {k: v["depends"] for k, v in index.items()}
    require(all(set(deps) <= index.keys() for deps in graph.values()), "依赖不存在")
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("用例存在自依赖或循环依赖") from exc
    return index, order


def instant(value):
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None, "时间需包含时区")
    return stamp


def framework_counts(e):
    """Counts describe one framework selection, never the number of business cases."""
    executed = e["executed"]
    discovered = e["discovered"]
    skipped = e["skipped"]
    filtered = e.get("filtered", 0)
    target = e.get("target")
    require(all(type(n) is int and n >= 0 for n in (executed, discovered, skipped, filtered))
            and executed + skipped + filtered <= discovered, "发现、筛除、跳过与运行数量不一致")
    if "target" in e:
        require(type(target) is int and executed + skipped <= target <= discovered - filtered,
                "目标范围与框架计数不符")
    return dict(discovered=discovered, target=target, executed=executed, skipped=skipped,
                filtered=filtered, unexplained=discovered-filtered-executed-skipped,
                uncovered=None if target is None else target-executed)


def finish(attempt, row, case, used, time, new, inspect_file):
    """Retain raw facts. Re-evaluate external support separately on each read."""
    fields(row, "id attempt result checks evidence cleanup", "reason cleanupStatus")
    if "cleanupStatus" in row:
        require(row["cleanupStatus"] in ("none", "done", "partial", "failed", "unknown"), "清理状态无效")
    require(row["attempt"] == attempt["attempt"], "尝试不匹配")
    result = row["result"]
    require(result in RESULTS, "未知结果")
    text(row["cleanup"])
    if result not in MEASURED or "reason" in row:
        text(row.get("reason"))
    framework = {}
    evidence = {}
    supporting = set()
    issues = {}
    roles = {}
    require(isinstance(row["evidence"], list), "证据应为列表")
    for e in row["evidence"]:
        fields(e, "id kind source summary observed attempt",
               "file sha256 executed discovered skipped filtered target collectedAt role")
        for key, value in e.items():
            if key not in ("executed", "discovered", "skipped", "filtered", "target"):
                text(value)
        require(e["attempt"] == row["attempt"] and e["id"] not in used and e["kind"] in KINDS,
                "证据归属、编号或类型错误")
        require(("file" in e) == ("sha256" in e), "文件需要摘要")
        require(e["observed"].strip().casefold() not in ("pass", "fail", "成功", "通过", "失败", "ok", "正常"),
                "请提供具体观测值或工具输出定位")
        role = e.get("role", "reference" if e["kind"] in ("source", "user") else "current")
        require(role in ("current", "initial", "baseline", "reference", "auxiliary"), "未知证据用途")
        collected = instant(e.get("collectedAt", time))
        if collected > instant(time) or (role == "current" and collected < instant(attempt["started"])):
            require(not new, "采集时间与本次尝试不符，历史材料请明确标注")
            issues[e["id"]] = "采集时间不属于本次尝试"
        if "file" in e:
            problem = inspect_file(e)
            if problem:
                require(not new, problem)
                issues[e["id"]] = problem
        if e.keys() & {"discovered", "skipped", "filtered", "target"}:
            require(e["kind"] == "framework" and {"discovered", "skipped", "executed"} <= e.keys(),
                    "框架范围需要发现、跳过与实际运行数量")
            framework[e["id"]] = framework_counts(e)
        if e["kind"] == "framework" or "executed" in e:
            count = e.get("executed")
            require(type(count) is int and count >= 0,
                    "核实框架实际执行数，未发现或全部跳过不能计实测")
        if role == "current" and e["kind"] != "source" and e.get("executed", 1):
            supporting.add(e["id"])
        elif role == "current":
            role = "auxiliary"
        roles[e["id"]] = role
        used.add(e["id"])
        evidence[e["id"]] = e
    checks = row["checks"]
    require(isinstance(checks, dict) and checks.keys() <= case["assertions"].keys(), "断言不匹配")
    failed = False
    unsupported = []
    for name, check in checks.items():
        fields(check, "result actual refs", "mode")
        mode = check.get("mode", "any")
        require(mode in ("any", "all"), "证据组合方式无效")
        text(check["actual"])
        strings(check["refs"])
        refs = set(check["refs"])
        require(check["result"] in MEASURED and refs <= evidence.keys(), "断言引用无效")
        require(any(evidence[i]["kind"] != "source" and evidence[i].get("executed", 1) for i in refs),
                "断言需要实测证据")
        if mode == "all":
            require(all(roles[i] in ("current", "initial", "baseline") for i in refs),
                    "联合材料仅限本次实测、初态和基线")
        invalid = refs & issues.keys()
        if check["result"] == "PASS":
            # A partial suite can disprove a claim, but cannot establish full coverage.
            incomplete = {i for i in refs if i in framework and framework[i]["uncovered"]}
            if incomplete and (mode == "all" or not ((refs & supporting) - invalid - incomplete)):
                require(not new, "框架目标未全部执行，请保留观测并说明未验证项")
            invalid.update(incomplete)
        if not ((refs & supporting) - invalid) or (mode == "all" and invalid):
            require(not new, "断言缺少本次有效实测证据")
            unsupported.append(name)
        failed |= check["result"] == "FAIL"
    require((result == "FAIL") == failed, "失败断言与结果冲突")
    require(result != "PASS" or checks.keys() == case["assertions"].keys(), "断言未全部验证")
    require(result not in ("INFERRED", "SKIPPED") or not checks, "推断或跳过不能含实测断言")
    if case.get("question"):
        require(result == "BLOCKED" and not checks, "必要预期待确认，只可阻塞")
    elif result not in MEASURED:
        require(len(checks) < len(case["assertions"]), "全部断言已有结论，请单列清理或环境异常")
    attempt.update(issues=issues, unsupported=unsupported, roles=roles, framework=framework)
    if attempt["blocked"]:
        require(result == "BLOCKED" and not checks, "依赖未通过，仅可登记阻塞")


class Run:
    def __init__(self, projects, uid):
        self.uid = uid
        self.projects = projects
        self.rounds = []
        self.known = {}  # Most recent definition, independent of first-round coverage.
        self.scope = set()
        self.exploratory = set()
        self.used = set()
        self.ongoing = set()
        self.order = []
        self.status = "DRAFT"
        self.cases = {}
        self.history = {}

    def latest(self, key):
        return self.history[key][-1] if self.history[key] else {}

    def result(self, key):
        latest = self.latest(key)
        return latest.get("effective", latest.get("result", "PENDING"))

    def refresh(self):
        """Resolve dependencies in topological order without changing journal events."""
        for key in self.order:
            for a in self.history[key]:
                invalid = {}
                for dep, ref in a["dependencies"].items():
                    if not ref:
                        invalid[dep] = "启动时无前置尝试"
                    elif dep in a["blocked"]:
                        invalid[dep] = "启动时前置未通过"
                    elif self.latest(dep).get("attempt") != ref:
                        invalid[dep] = "前置已重试"
                    elif self.result(dep) != "PASS":
                        invalid[dep] = "前置当前为 " + self.result(dep)
                a["invalidDependencies"] = list(invalid)
                a["dependencyIssues"] = invalid
                result = a["result"]
                if result in MEASURED:
                    proven_failure = any(c["result"] == "FAIL" and k not in a["unsupported"]
                                         for k, c in a["record"]["checks"].items())
                    if a["unsupported"] and not proven_failure:
                        result = "STALE"
                a["evidenceResult"] = result
                a["effective"] = "STALE" if invalid and result in MEASURED else result
                a["latestInRound"] = a is self.latest(key)

    def compare_definitions(self, group, cases):
        for key, case in cases.items():
            previous = self.known.get(key)
            if previous is None:
                if len(self.rounds) > 1 or key in group["additions"]:
                    group["added"].append(key)
            elif case != previous:
                group["changed"].append(key)
                if (case["assertions"], case.get("question")) != (previous["assertions"], previous.get("question")):
                    group["expectationsChanged"].append(key)
            self.known[key] = case

    def set_plan(self, data, new):
        fields(data, "version build environment cases risks", "scopeMode reason")
        for key in ("version", "build", "environment", "risks"):
            text(data[key])
        cases, self.order = plan(data["cases"], self.projects)
        mode = data.get("scopeMode", "full")
        require(mode in ("full", "partial", "adjusted"), "范围类型错误")
        if mode != "full" or "reason" in data:
            text(data.get("reason"))
        prior = self.scope.copy()
        if not self.rounds:
            require(mode == "full", "首轮需明确完整范围")
            self.original = dict(cases)
            self.scope = set(cases)
        elif mode == "adjusted":
            self.scope = set(cases)
        elif mode == "full":
            require(not new or self.scope <= cases.keys(), "缺少原计划项，局部复测或调整范围须标明原因")
            self.scope.update(cases)
        self.cases = cases
        self.history = {k: [] for k in cases}
        # Never extend the original event when appending exploratory cases.
        group = dict(plan=dict(data, cases=list(cases.values())), history=self.history,
                     original=list(self.original), originalChanged=[k for k in cases
                         if k in self.original and self.original[k] != cases[k]],
                     previousScope=sorted(prior), formalScope=sorted(self.scope),
                     omitted=sorted(self.scope - cases.keys()), removed=sorted(prior - self.scope),
                     promoted=sorted(self.scope & self.exploratory),
                     added=[], changed=[], expectationsChanged=[], additions={})
        self.exploratory.difference_update(self.scope)
        self.rounds.append(group)
        self.compare_definitions(group, cases)
        self.status = "READY"

    def apply(self, op, data, number, time, new, inspect_file):
        ongoing = self.ongoing
        active = self.status in ("READY", "RUNNING")
        require(self.status != "CANCELLED", "任务已取消")
        if op in ("plan", "append"):
            if op == "plan":
                require(not ongoing and self.status in ("DRAFT", "READY", "COMPLETED"), "先完成当前轮次")
                self.set_plan(data, new)
            else:
                require(active, "仅可在当前计划执行前或执行中追加")
                fields(data, "cases reason")
                text(data["reason"])
                require(isinstance(data["cases"], list) and data["cases"], "缺少追加项")
                group = self.rounds[-1]
                combined = group["plan"]["cases"] + data["cases"]
                self.cases, self.order = plan(combined, self.projects)
                for case in data["cases"]:
                    key = case["id"]
                    require(key not in self.original and key not in group["omitted"], "原计划项请通过新轮次恢复")
                    self.history[key] = []
                    group["additions"][key] = data["reason"]
                    self.exploratory.add(key)
                self.compare_definitions(group, {c["id"]: self.cases[c["id"]] for c in data["cases"]})
                group["plan"]["cases"] = list(self.cases.values())
        elif op in ("start", "retry"):
            fields(data, "ids conditions" + (" reason safety" if op == "retry" else ""),
                   "comparison" if op == "retry" else "")
            strings(data["ids"])
            text(data["conditions"])
            if op == "retry":
                text(data["reason"])
                text(data["safety"])
                require(data.get("comparison", "unknown") in ("same", "changed", "unknown"), "条件比较无效")
            require(active or (op == "retry" and self.status == "COMPLETED"), "当前不能开始")
            requested = set(data["ids"])
            if new:
                affected = set(requested)
                for k in self.order:
                    if affected.intersection(self.cases[k]["depends"]):
                        require(k not in ongoing and not (op == "retry" and k in requested),
                                "先结束下游尝试，按依赖顺序分批重试")
                        affected.add(k)
            for i, key in enumerate(data["ids"]):
                require(key in self.cases and key not in ongoing and
                        bool(self.history[key]) == (op == "retry"), "检查编号、执行状态或改用 retry")
                deps = self.cases[key]["depends"]
                if new:
                    require(all(self.result(d) != "STALE" for d in deps), "前置已失效，请按顺序重验")
                blocked = [d for d in deps if d in requested or self.latest(d).get("result") != "PASS"]
                ongoing.add(key)
                self.history[key].append(dict(attempt=f"{self.uid}.{number}.{i+1}", started=time, blocked=blocked,
                    dependencies={d: self.latest(d).get("attempt") for d in deps},
                    question=self.cases[key].get("question"), conditions=data["conditions"], reason=data.get("reason"),
                    comparison=data.get("comparison", "unknown"), safety=data.get("safety"), result="RUNNING"))
            self.status = "RUNNING"
        elif op == "record":
            fields(data, "rows")
            require(self.status == "RUNNING" and isinstance(data["rows"], list) and data["rows"], "没有执行项")
            for row in data["rows"]:
                key = row["id"]
                require(key in ongoing, "用例未开始")
                ongoing.remove(key)
                attempt = self.latest(key)
                if new and row["result"] in MEASURED:
                    require(not attempt["invalidDependencies"], "前置已失效，请记录中断原因并重验")
                finish(attempt, row, self.cases[key], self.used, time, new, inspect_file)
                attempt.update(record=row, result=row["result"], ended=time)
        elif op == "complete":
            fields(data, "assessment", "defects questions risks advice")
            require(active and all(self.latest(k).get("result") in RESULTS for k in self.cases), "仍有未结束用例")
            require(not new or all(self.result(k) != "STALE" for k in self.cases), "存在失效结果，需重新验证")
            for value in data.values():
                text(value)
            self.rounds[-1].setdefault("reviews", []).append(dict(time=time, **data))
            self.status = "COMPLETED"
        else:
            fields(data, "reason")
            text(data["reason"])
            if op == "pause" and active:
                self.status = "PAUSED"
            elif op == "resume" and self.status == "PAUSED":
                self.status = "RUNNING"
            elif op == "cancel" and self.status != "COMPLETED" and not ongoing:
                self.status = "CANCELLED"
            else:
                raise ValueError("非法状态转换")
