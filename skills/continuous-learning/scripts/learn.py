"""Manage private BeeCrew experiences and reviewed agent bindings from the workspace root."""
import argparse
import json
from pathlib import Path
import re
import sys
import time
import uuid

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SOURCE / "bootstrap/workspace"))
from workspace import ROOT, CREW, CONFIG, read, require, source_path, validate
from project_context import (PAUSED, ProjectContext, fingerprint, index_json, project_lock, revision,
                             storage, stored_path, validate_project_key)

from private_rules import STORE, RuleFiles, compact, digest, migrated, recover, role_version


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode() + b"\n"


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


def load(raw, pending=None):
    if raw is None:
        return {}
    data = index_json(raw)
    require(isinstance(data, dict) and set(data) == {"version", "items"}
            and type(data["version"]) is int and data["version"] in (1, 2)
            and isinstance(data["items"], dict), "学习库格式异常")
    items = data["items"]
    for uid, item in items.items():
        require(isinstance(item, dict), "经验格式异常")
        if data["version"] == 2:
            require("agents" not in item, "普通经验不能包含绑定")
            since = item.pop("since", None)
            require(since is None or type(since) is int and since >= 0, "整理时间异常")
            if pending is not None:
                pending[uid] = since
            item["agents"] = {}
        if "project" in item:
            item["project"] = stored_path(item["project"])
    validate_items(items)
    return items


def validate_items(items):
    seen = {}
    for uid, item in items.items():
        require(re.fullmatch("[0-9a-f]{32}", uid), "经验 ID 异常")
        validate_item(item)
        for field in ("key", "rule"):
            key = (item["project"], field, normalize(item[field]))
            require(key not in seen, f"重复经验，请检查 {seen.get(key)}")
            seen[key] = uid


def ordinary(items, pending):
    rows = {}
    now = int(time.time())
    for uid, item in items.items():
        if not item["agents"]:
            row = {k: item[k] for k in ("key", "rule", "project")}
            since = pending.get(uid, now)
            if since is not None:
                row["since"] = since
            rows[uid] = row
    return compact(dict(version=2, items=rows))


def agent(name):
    return source_path("agent", name).relative_to(ROOT).as_posix(), role_version(name)[0]


def rules(args):
    name = args.agent
    files = RuleFiles()
    source_path("agent", name)
    current = files.version(name)[0]
    require(current, f"角色不可用：{name}")
    scopes = [None]
    if args.project:
        try:
            context = ProjectContext(ROOT, {})
            key = context.paths.key(args.project)
            if context.state(key) == "active":
                scopes.append(storage(context.entries[key]))
            elif context.state(key) != "new":
                print(PAUSED, file=sys.stderr)
        except (OSError, RuntimeError, ValueError):
            print(PAUSED, file=sys.stderr)
    items = {}
    files.load(items, name=name, scopes=scopes)
    validate_items(items)
    selected = {}
    for scope in scopes:
        for uid, item in items.items():
            if item["project"] != scope or name not in item["agents"]:
                continue
            if item["agents"][name] != current:
                print(f"公共正文已变化，需核对单条增强 {uid}", file=sys.stderr)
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


def reminders(pending):
    config = index_json(read(CONFIG) or b"{}")
    opts = config.get("learning", {}) if isinstance(config, dict) else None
    require(isinstance(opts, dict), "学习提醒配置异常")
    count, days = opts.get("threshold", 20), opts.get("intervalDays", 7)
    require(all(type(v) is int and v >= 0 for v in (count, days)), "整理阈值须为非负整数")
    times = [stamp for stamp in pending.values() if stamp is not None]
    due = bool(times and ((count and len(times) >= count) or
                          (days and time.time() - min(times) >= days * 86400)))
    return dict(pending=len(times), due=due)


def optional_reminders(pending):
    try:
        return reminders(pending)
    except (ValueError, OSError):
        print("无法核实整理提醒配置，已跳过本次提醒", file=sys.stderr)
        return dict(due=False)


def recheck(items, files, args, context):
    """Carry forward only previously approved, unchanged rules reviewed against a new body."""
    source, current = agent(args.agent)
    ref = binding = None
    if args.project:
        args.project, entry = active_project(context, args.project)
        ref = storage(entry)
        binding = entry["identity"]
    rows = {}
    for uid, row in items.items():
        bound = row["agents"].get(args.agent)
        if row["project"] == ref and bound and bound != current:
            rows[uid] = dict(key=row["key"], rule=row["rule"], previous=bound,
                             knownBody=(args.agent, uid) in files.bodies)
    token = revision([source, current, rows, binding, args.project])
    if not args.keep:
        require(args.reviewed is None, "请指定已核对无冲突的增强")
        return dict(source=source, items=rows, review=token)
    require(args.reviewed == token, "公共定义、归属或待核对增强已变化")
    for uid in args.keep:
        require(uid in rows and rows[uid]["knownBody"], "旧绑定来源不明，须经增强流程重新确认")
        items[uid]["agents"][args.agent] = current


def snapshot():
    files = RuleFiles()
    raw = read(STORE)
    pending = {}
    items = load(raw, pending)
    files.load(items)
    validate_items(items)
    for uid, item in items.items():
        if not item["agents"]:
            pending.setdefault(uid, int(time.time()))
    return files, raw, pending, items


def migrate():
    with project_lock(ROOT):
        recover()
        files, raw, pending, items = snapshot()
        count = sum(len(row["agents"]) for row in items.values())
        waiting = 0
        for row in items.values():
            for name, version in row["agents"].items():
                current, _, legacy = files.version(name)
                if version not in (current, legacy):
                    waiting += 1
        changed = files.commit(items, raw, ordinary(items, pending)) if raw is not None or items else 0
    return dict(changed=changed, bindings=count, needsReview=waiting, **optional_reminders(pending))


def run(args):
    require(SOURCE == CREW, "请从工作空间根目录执行")
    validate()
    cmd = args.command
    if cmd == "migrate":
        return migrate()
    # A manual source update can bypass workspace sync. Upgrade on first use.
    if not migrated() and STORE.exists():
        migrate()
    if cmd == "rules":
        return rules(args)
    if cmd == "status":
        pending = {}
        load(read(STORE), pending)
        return reminders(pending)
    files, raw, pending, items = snapshot()
    context = None
    project = None
    remember = None
    if cmd in ("search", "organize"):
        visible, context = visible_items(items, args)
        if cmd == "organize":
            candidates = {uid: dict(key=row["key"], rule=row["rule"], project=row["project"])
                          for uid, row in visible.items() if pending.get(uid) is not None
                          and row["project"] == args.project}
            token = revision({uid: item_revision(uid, items[uid], context, row["project"])
                              for uid, row in candidates.items()})
            if args.done is None:
                return dict(items=candidates, review=token)
            require(args.done == token, "待整理经验已变化，请重新核对")
            pending.update(dict.fromkeys(candidates))
            with project_lock(ROOT):
                if context:
                    require(read(context.file) == context.raw, "项目归属已变化，请重新核实")
                files.commit(items, raw, ordinary(items, pending))
            return dict(processed=len(candidates))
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
    elif cmd == "recheck":
        context = ProjectContext(ROOT, items)
        preview = recheck(items, files, args, context)
        if preview is not None:
            return preview
        project = args.project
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
                pending.pop(uid, None)
        elif cmd == "detach":
            require(args.agent in item["agents"], "未绑定此角色")
            del item["agents"][args.agent]
    validate_items(items)
    data = ordinary(items, pending)
    with project_lock(ROOT):
        if context:
            require(read(context.file) == context.raw, "项目归属已变化，请重新核实")
            if project:
                expected = remember or context.entries[project]["identity"]
                require(fingerprint(ROOT, project) == expected["stamp"], PAUSED)
            if remember:
                require(read(STORE) == raw, "写入前已变化，请重新核实经验")
                context.remember(project, remember)
        files.commit(items, raw, data)
    if cmd == "recheck":
        return dict(kept=len(set(args.keep)))
    if cmd in ("add", "update", "detach"):
        unbound = {u: row.get("since") for u, row in index_json(data)["items"].items()}
        if optional_reminders(unbound)["due"]:
            print("有待整理经验，请按持续学习流程提醒用户", file=sys.stderr)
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
    commands.add_parser("migrate")
    commands.add_parser("status")
    audit = commands.add_parser("recheck")
    audit.add_argument("agent")
    require_scope(audit)
    audit.add_argument("--keep", action="append", default=[])
    audit.add_argument("--reviewed")
    organize = commands.add_parser("organize")
    require_scope(organize)
    organize.add_argument("--done")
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
