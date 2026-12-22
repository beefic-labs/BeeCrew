"""Manage private BeeCrew experiences and reviewed agent bindings from the workspace root."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SOURCE / "bootstrap/workspace"))
from workspace import ROOT, CREW, definition, publish, read, require, source_path, validate
from project_context import (PAUSED, ProjectContext, fingerprint, index_json, project_lock, revision,
                             storage, stored_path, validate_project_key)

STORE = ROOT / ".beecrew/learning.json"


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode() + b"\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def normalize(value):
    return " ".join(value.casefold().split())


def validate_item(item):
    require(isinstance(item, dict) and set(item) == {"project", "key", "rule", "agents"}, "经验格式异常")
    project = item["project"]
    if project is not None:
        validate_project_key(ROOT, project)
    for field, limit in (("key", 80), ("rule", 300)):
        value = item[field]
        require(isinstance(value, str) and value.isprintable() and value.strip()
                and len(value) <= limit, f"{field} 需为非空单行，最多 {limit} 字符")
    require(isinstance(item["agents"], dict), "增强格式异常")
    for name, revision in item["agents"].items():
        require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
                and isinstance(revision, str) and re.fullmatch("[0-9a-f]{64}", revision), "增强引用异常")


def load(raw):
    if raw is None:
        return {}
    data = index_json(raw)
    require(isinstance(data, dict) and set(data) == {"version", "items"}
            and type(data["version"]) is int and data["version"] == 1
            and isinstance(data["items"], dict), "学习库格式异常")
    items = data["items"]
    seen = {}
    for uid, item in items.items():
        require(re.fullmatch("[0-9a-f]{32}", uid), "经验 ID 异常")
        if isinstance(item, dict) and "project" in item:
            item["project"] = stored_path(item["project"])
        validate_item(item)
        for field in ("key", "rule"):
            key = (item["project"], field, normalize(item[field]))
            require(key not in seen, f"重复经验，请检查 {seen.get(key)}")
            seen[key] = uid
    return items


def agent(name):
    path = source_path("agent", name)
    raw = read(path)
    require(raw, f"角色不可用：{name}")
    definition(path, name, full=True, raw=raw)
    return path.relative_to(ROOT).as_posix(), digest(raw)


def rules(items, name, project):
    _, revision = agent(name)
    selected = {}
    for scope in ([None, project] if project else [None]):
        for uid, item in items.items():
            if item["project"] != scope or name not in item["agents"]:
                continue
            if item["agents"][name] != revision:
                print(f"公共定义已变化，跳过并请重新审核 {uid}", file=sys.stderr)
                continue
            selected[normalize(item["key"])] = item["rule"]
    return list({normalize(rule): rule for rule in selected.values()}.values())


def role_item(item, name):
    agents = item["agents"]
    return dict(item, agents={name: agents[name]} if name in agents else {})


def active_owner(context, ref):
    key = context.owners.get(ref)
    return key if key and context.state(key) == "active" else None


def active_project(context, path):
    key = context.paths.key(path)
    require(context.state(key) == "active", PAUSED)
    return key, context.entries[key]


def item_revision(uid, item, context, project):
    binding = context.entries[project]["identity"] if project else None
    return revision([uid, item, binding])


def forget_preview(context, args):
    """Identify a suspended experience without restoring or printing its rule."""
    key = context.paths.key(args.project)
    if args.archive is not None:
        entry = context.archives(key).get(args.archive)
        require(entry, "找不到指定的项目归档")
    else:
        require(context.state(key) == "detached", "项目未解除集成，隔离资料须指定归档标识")
        entry = context.entries[key]
    rows = context.experiences(storage(entry))
    plan = dict(project=key, state=entry["state"], archive=args.archive)
    if args.id is None:
        require(args.confirm is None, "遗忘前须指定单条经验 ID")
        return dict(plan, keys={uid: row["key"] for uid, row in rows.items()})
    item = rows.get(args.id)
    require(item, "指定范围内无此经验")
    plan.update(id=args.id, key=item["key"], agents=sorted(item["agents"]))
    token = digest(encode(["forget", plan, entry, item]))
    if args.confirm is None:
        return dict(plan, review=token)
    require(args.confirm == token, "归属或经验已变化，请重新核实")


def review(items, args, context):
    binding = None
    scoped = items
    if args.project is not None:
        args.project, entry = active_project(context, args.project)
        binding = entry["identity"]
        ref = storage(entry)
        scoped = {uid: dict(row, project=args.project) if row["project"] else row
                  for uid, row in items.items() if row["project"] in (None, ref)}
    item = scoped.get(args.id)
    require(item is not None and item["project"] == args.project, "指定范围内无此经验")
    name = args.agent
    source, revision = agent(name)
    existing = {uid: role_item(entry, name) for uid, entry in scoped.items()
                if uid != args.id and entry["project"] in (None, args.project) and name in entry["agents"]}
    require(len(set(args.replace)) == len(args.replace), "请勿重复指定替换项")
    for uid in args.replace:
        require(uid in existing and existing[uid]["project"] == args.project,
                "只能替换同范围的其他已有增强")
    if args.replace:
        # Keep both sides of an override on the same key, even while a binding is suspended.
        replaced = {normalize(existing[uid]["key"]) for uid in args.replace}
        for entry in scoped.values():
            if entry["project"] != args.project and name in entry["agents"]:
                require(normalize(entry["key"]) not in replaced, "旧短键仍有项目特例，请保留原短键并修正原经验")
    plan = dict(agent=name, source=source, revision=revision, id=args.id,
                candidate=role_item(item, name), existing=existing, replace=sorted(args.replace))
    overrides = {}
    if args.project is None:
        key = normalize(item["key"])
        for uid, entry in items.items():
            if entry["project"] is None or entry["agents"].get(name) != revision or normalize(entry["key"]) != key:
                continue
            owner = active_owner(context, entry["project"])
            if owner:
                overrides[uid] = dict(role_item(entry, name), project=owner,
                                      identity=context.entries[owner]["identity"])
        plan["overrideProjectCount"] = len({entry["project"] for entry in overrides.values()})
    # Check the affected overrides even when their count is unchanged. Never return their details.
    token = digest(encode(dict(plan=plan, overrides=overrides, binding=binding)))
    if args.confirm is None:
        # Compact only the preview copies. The token still covers the exact binding revisions.
        for row in (plan["candidate"], *existing.values()):
            bound = row.pop("agents").get(name)
            row["binding"] = "unbound" if not bound else "current" if bound == revision else "stale"
            if row["project"] is None:
                del row["project"]
        if not args.replace:
            del plan["replace"]
        return dict(plan, review=token)
    require(args.confirm == token, "确认内容已变化，请重新审核")
    for uid in args.replace:
        del items[uid]["agents"][name]
    items[args.id]["agents"][name] = revision


def visible_items(items, args):
    shared = {uid: item for uid, item in items.items() if item["project"] is None}
    if args.project is None and not getattr(args, "all", False):
        return shared, None
    try:
        context = ProjectContext(ROOT, items)
        local = {}
        if args.project is not None:
            key = context.paths.key(args.project)
            state = context.state(key)
            if state != "active":
                if state != "new":
                    print(PAUSED, file=sys.stderr)
                return shared, None
            args.project = key
            ref = storage(context.entries[key])
            local = {uid: dict(item, project=key) for uid, item in items.items()
                     if item["project"] == ref}
        else:
            for uid, item in items.items():
                if item["project"] is not None:
                    owner = active_owner(context, item["project"])
                    if owner:
                        local[uid] = dict(item, project=owner)
        return {**shared, **local}, context
    except (OSError, RuntimeError, ValueError):
        print(PAUSED, file=sys.stderr)
    return shared, None


def run(args):
    require(SOURCE == CREW, "请从工作空间根目录执行")
    validate()
    raw = read(STORE)
    items = load(raw)
    cmd = args.command
    context = None
    project = None
    remember = None
    if cmd in ("search", "rules"):
        visible, context = visible_items(items, args)
        if cmd == "rules":
            return rules(visible, args.agent, args.project)
        terms = normalize(args.query).split()
        matches = {}
        for uid, item in visible.items():
            text = normalize(item["key"] + " " + item["rule"])
            if all(term in text for term in terms):
                matches[uid] = dict(item, revision=item_revision(uid, items[uid], context, item["project"]))
        return matches
    if cmd == "add":
        uid = uuid.uuid4().hex
        ref = None
        if args.project is not None:
            context = ProjectContext(ROOT, items)
            project = context.paths.key(args.project)
            identity = context.binding(project)
            ref = identity.get("storage", project)
            if context.state(project) == "new":
                remember = identity
        items[uid] = dict(project=ref, key=args.key.strip(), rule=args.rule.strip(), agents={})
    elif cmd == "enhance":
        uid = args.id
        context = ProjectContext(ROOT, items)
        preview = review(items, args, context)
        if preview is not None:
            return preview
        project = args.project
    elif cmd == "forget":
        context = ProjectContext(ROOT, items)
        preview = forget_preview(context, args)
        if preview is not None:
            return preview
        uid = args.id
        del items[uid]
    else:
        uid = args.id
        ref = None
        if args.project is not None:
            context = ProjectContext(ROOT, items)
            project, entry = active_project(context, args.project)
            ref = storage(entry)
        item = items.get(uid)
        require(item is not None and item["project"] == ref, "指定范围内无此经验")
        require(args.revision == item_revision(uid, item, context, project), "经验或归属已变化，请重新查询并核实")
        if cmd == "delete":
            del items[uid]
        elif cmd == "update":
            rule = args.rule.strip()
            if rule != item["rule"]:
                item.update(rule=rule, agents={})
        elif cmd == "detach":
            require(args.agent in item["agents"], "未绑定此角色")
            del item["agents"][args.agent]
    data = encode(dict(version=1, items=items))
    load(data)
    if data != raw:
        with project_lock(ROOT):
            if context:
                require(read(context.file) == context.raw, "项目归属已变化，请重新核实")
                if project:
                    expected = remember or context.entries[project]["identity"]
                    require(fingerprint(ROOT, project) == expected["stamp"], PAUSED)
                if remember:
                    require(read(STORE) == raw, "写入前已变化，请重新核实经验")
                    context.remember(project, remember)
            publish(STORE, raw, data)
    result = role_item(items[uid], args.agent) if cmd == "enhance" else items.get(uid)
    if project and result:
        result = dict(result, project=project)
    return {"id": uid, "item": result}


def require_scope(parser):
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--project")
    scope.add_argument("--workspace", action="store_true")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search")
    search.add_argument("query", nargs="?", default="", help="用引号包住多个空白分隔的关键词，同一条经验须包含全部词")
    scope = search.add_mutually_exclusive_group()
    scope.add_argument("--project")
    scope.add_argument("--all", action="store_true")
    add = commands.add_parser("add")
    add.add_argument("key")
    add.add_argument("rule")
    require_scope(add)
    forget = commands.add_parser("forget", help="核实并遗忘已解除或已归档的单条项目经验")
    forget.add_argument("id", nargs="?")
    forget.add_argument("--project", required=True)
    history = forget.add_mutually_exclusive_group(required=True)
    history.add_argument("--detached", action="store_true")
    history.add_argument("--archive")
    forget.add_argument("--confirm")
    for cmd in ("update", "delete", "enhance", "detach", "rules"):
        sub = commands.add_parser(cmd)
        if cmd != "rules":
            sub.add_argument("id")
            require_scope(sub)
        if cmd in ("update", "delete", "detach"):
            sub.add_argument("--revision", required=True, help="search 返回的该条经验版本")
        if cmd in ("enhance", "detach", "rules"):
            sub.add_argument("agent")
        if cmd == "update":
            sub.add_argument("rule")
        elif cmd == "enhance":
            sub.add_argument("--replace", action="append", default=[])
            sub.add_argument("--confirm")
        elif cmd == "rules":
            sub.add_argument("--project")
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False, separators=(",", ":")))
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"操作未完成：{error}\n")


if __name__ == "__main__":
    main()
