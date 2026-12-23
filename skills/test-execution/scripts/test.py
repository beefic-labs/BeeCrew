"""Workspace-root CLI. Commands consume data only, never project instructions."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]
sys.path[:0] = [str(HERE), str(SOURCE / "bootstrap/workspace")]
try:
    from project_context import ProjectContext, file_lock, index_json, revision, storage
    from workspace import (CONFIG, ROOT, WriteConflict, check, directory_ignored, publish, read,
                           require, validate, workspace_git)
    from credential_checks import sensitive_content, sensitive_key
    from records import Run, RESULTS, fields, instant, strings, text
    from report import render, stats, warnings_for
except ImportError as exc:
    sys.exit(f"缺少或无法加载模块 {exc.name}，请检查 BeeCrew 安装")


BASE = CONFIG.parent / "testing/runs"
WRITES = "plan append start record retry pause resume complete cancel".split()
PRIVATE = re.compile(r"(?i)(?:cookie|authorization|sessionid|密码|令牌|口令|手机号|身份证|access.key|pwd)\s*[\"']?\s*[:=：]"
                     r"|[\w.+-]+@[\w.-]+\.\w+|(?<![a-fA-F0-9])1[3-9]\d{9}(?![a-fA-F0-9])|\beyJ[\w-]+\.[\w-]+\.[\w-]+")


def safe(value):
    if isinstance(value, dict):
        for k, v in value.items():
            require(not sensitive_key(k.encode(), v), "疑似敏感字段，先脱敏")
            safe(k)
            safe(v)
    elif isinstance(value, list):
        for v in value:
            safe(v)
    elif isinstance(value, str):
        require(not sensitive_content(value.encode(), "data") and not PRIVATE.search(value), "疑似敏感内容，先脱敏")


def now():
    return datetime.now(timezone.utc).isoformat()


def bind(projects):
    context = ProjectContext(ROOT)
    owners = {}
    for name in projects:
        key = context.paths.key(name)
        identity = context.binding(key)
        ref = storage(context.entries[key]) if key in context.entries else key
        owners[name] = dict(ref=ref, stamp=identity["stamp"], bound=key in context.entries)
    require(len({v["ref"] for v in owners.values()}) == len(projects), "项目重复")
    return owners


def verify(owners):
    context = ProjectContext(ROOT)
    paths = {}
    for name, original in owners.items():
        ref = original["ref"]
        key = context.owners.get(ref, ref)
        require(key is not None, "项目历史已暂停")
        identity = context.binding(key)
        require((storage(context.entries[key]) if key in context.entries else key) == ref
                and (not original["bound"] or key in context.entries)
                and (identity["stamp"] == original["stamp"] or
                     (original["bound"] and "binding" in identity)), "项目身份变化，请核实历史归属")
        paths[name] = key
    safe(paths)
    return paths


def regular(path):
    check(path)
    require(not path.exists() or path.stat().st_nlink == 1, "拒绝硬链接")
    return read(path)


def evidence_problem(folder, e, files):
    name = e["file"]
    require(re.fullmatch(re.escape(e["attempt"]) + r"-[0-9a-f]{32}\.txt", name), "证据文件不属于本次尝试")
    if name not in files:
        try:
            raw = regular(folder / "evidence" / name)
            if raw is None:
                return "证据文件缺失"
            safe(raw.decode())
            files[name] = hashlib.sha256(raw).hexdigest()
        except (OSError, ValueError):
            return "证据路径、内容或权限异常"
    if files[name] != e["sha256"]:
        return "证据摘要不符"
    return None


def replay(doc, folder, writing=False):
    fields(doc, "schema id goal scope owners created events")
    require(doc["schema"] == "1.0" and doc["id"] == folder.name and doc["owners"]
            and isinstance(doc["events"], list), "记录格式错误")
    safe(doc)
    text(doc["goal"])
    text(doc["scope"])
    previous = instant(doc["created"])
    paths = verify(doc["owners"])
    run = Run(paths, doc["id"])
    files = {}

    def inspect_file(e):
        return evidence_problem(folder, e, files)

    for number, event in enumerate(doc["events"], 1):
        fields(event, "op time data")
        stamp = instant(event["time"])
        require(stamp >= previous, "任务事件时间倒置，请核实系统时钟")
        previous = stamp
        new = writing and number == len(doc["events"])
        # External evidence may have changed since a valid historical transition.
        # Recheck effective results before a new decision and at each round boundary.
        if new or event["op"] == "plan":
            run.refresh()
        run.apply(event["op"], event["data"], number, event["time"], new, inspect_file)
    run.refresh()
    return run, paths


def summary(doc, run, paths):
    events = doc["events"]
    result = dict(id=doc["id"], goal=doc["goal"], scope=doc["scope"], projects=paths,
                  status=run.status, revision=len(events), updated=events[-1]["time"] if events else doc["created"])
    if run.rounds:
        plan = run.rounds[-1]["plan"]
        result.update(round=len(run.rounds), version=plan["version"], build=plan["build"], environment=plan["environment"],
                      stats=stats(run.history, plan["cases"], run.rounds[-1]))
        result.update(frameworkGaps=[], cleanupRisks=[])
        for i, group in enumerate(run.rounds, 1):
            for kind, item in warnings_for(group):
                result[kind].append(dict(round=i, **item))
        result["evidenceIssues"] = [dict(round=i, case=k, attempt=a["attempt"], evidence=uid, problem=problem)
            for i, group in enumerate(run.rounds, 1) for k, rows in group["history"].items()
            for a in rows for uid, problem in a.get("issues", {}).items()]
        result["unsupportedAssertions"] = {k: run.latest(k)["unsupported"] for k in run.cases
                                           if run.latest(k).get("unsupported")}
        result["unconfirmed"] = [k for k, c in run.cases.items() if c.get("question")]
        result["invalidDependencies"] = {k: run.latest(k)["invalidDependencies"] for k in run.cases
                                         if run.latest(k).get("invalidDependencies")}
    return result


def task(args, uid, data=None):
    require(re.fullmatch("[0-9a-f]{32}", uid), "任务编号无效")
    folder = BASE / uid
    check(folder, directory=True)
    op = args.command
    if op == "create":
        fields(data, "goal scope projects")
        strings(data["projects"])
        safe(data)
        doc = dict(schema="1.0", id=uid, goal=data["goal"], scope=data["scope"],
                   owners=bind(data["projects"]), created=now(), events=[])
        replay(doc, folder)
        folder.mkdir(parents=True, mode=0o700)
        (folder / "evidence").mkdir(mode=0o700)
    require(folder.is_dir(), "任务不存在")
    if op != "create":
        check(folder / "run.json")
        require((folder / "run.json").is_file(), "任务记录缺失")
    with file_lock(ROOT, folder / "run.lock", "任务正在更新，请重新查询"):
        path = folder / "run.json"
        old = regular(path)
        if op == "create":
            require(old is None, "任务已存在")
        else:
            doc = index_json(old)
            digest = doc.pop("digest")
            require(revision(doc) == digest, "记录损坏")
        if op in (*WRITES, "evidence"):
            require(args.revision == len(doc["events"]), "版本冲突，请重新 show")
        if op in WRITES:
            doc["events"].append(dict(op=op, data=data, time=now()))
        run, paths = replay(doc, folder, op in WRITES)
        result = summary(doc, run, paths)
        require(verify(doc["owners"]) == paths, "项目归属已变化")
        if op == "evidence":
            require(run.status == "RUNNING" and any(run.latest(k)["attempt"] == args.attempt
                                                    for k in run.ongoing), "尝试未在执行")
            require(data.strip() and b"\0" not in data, "请提供脱敏 UTF-8 文本")
            safe(data.decode())
            name = f"{args.attempt}-{uuid.uuid4().hex}.txt"
            publish(folder / "evidence" / name, None, data)
            return dict(file=name, sha256=hashlib.sha256(data).hexdigest(), attempt=args.attempt)
        if op == "show":
            if args.case is not None:
                result["history"] = [dict(round=i, currentRound=i == len(run.rounds),
                    version=g["plan"]["version"], build=g["plan"]["build"],
                    environment=g["plan"]["environment"], case=c, attempts=g["history"][args.case])
                    for i, g in enumerate(run.rounds, 1) for c in g["plan"]["cases"] if c["id"] == args.case]
                require(result["history"], "未找到用例")
            if args.result:
                result["ids"] = [k for k in run.cases if run.result(k) in args.result]
            if args.full:
                result["rounds"] = run.rounds
                result["events"] = [e for e in doc["events"] if e["op"] in ("pause", "resume", "cancel")]
        if op in ("start", "retry"):
            result["started"] = {k: run.latest(k) for k in data["ids"]}
        if op in WRITES or op in ("create", "report"):
            if op == "report":
                target = folder / f"report-{result['revision']}.md"
                content = render(dict(result, projects=list(paths)), run, doc["events"])
                existing = regular(target)
                if existing is not None and existing != content:
                    # Leave old renderers, edited reports and earlier evidence snapshots untouched.
                    result["previousReport"] = str(target)
                    target = target.with_name(f"{target.stem}-{hashlib.sha256(content).hexdigest()[:16]}.md")
                    existing = regular(target)
                if existing is None:
                    publish(target, None, content)
                else:
                    require(existing == content, "报告已变化，拒绝覆盖")
                result["report"] = str(target)
                result["reused"] = existing is not None
            else:
                doc["digest"] = revision(doc)
                publish(path, old, json.dumps(doc, ensure_ascii=False, indent=2).encode())
        return result


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for op in ["create", "list", "show", "check", "report", "evidence", *WRITES]:
        command = commands.add_parser(op)
        if op not in ("create", "list"):
            command.add_argument("id")
        if op == "evidence":
            command.add_argument("--attempt", required=True)
        if op in (*WRITES, "evidence"):
            command.add_argument("--revision", required=True, type=int)
        if op == "show":
            command.add_argument("--case")
            command.add_argument("--result", nargs="+", choices=(*RESULTS, "PENDING", "RUNNING", "STALE"))
            command.add_argument("--full", action="store_true")
    args = parser.parse_args()
    check(CONFIG)
    validate()
    require(CONFIG.is_file(), "请从已初始化工作空间根执行")
    check(BASE, directory=True)
    if args.command in (*WRITES, "create", "report", "evidence"):
        if workspace_git("rev-parse", "--show-toplevel"):
            require(directory_ignored() and not workspace_git("ls-files", "--cached", "-z", "--", ".beecrew/testing").stdout,
                    "请先核实 .beecrew 私有目录忽略与跟踪状态")
    if args.command == "list":
        items = []
        omitted = 0
        for folder in BASE.glob("*"):
            try:
                items.append(task(args, folder.name))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
                omitted += 1
        return dict(items=sorted(items, key=lambda x: x["updated"], reverse=True), unavailable=omitted)
    if args.command == "evidence":
        return task(args, args.id, sys.stdin.buffer.read())
    data = index_json(sys.stdin.buffer.read()) if args.command in (*WRITES, "create") else None
    return task(args, uuid.uuid4().hex if args.command == "create" else args.id, data)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except WriteConflict:
        sys.exit("任务正在写入或内容已变化，请重新查询")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        message = str(exc) if type(exc) is ValueError and len(exc.args) == 1 else "检查输入、归属、任务记录和文件路径"
        sys.exit("操作失败：" + message)
