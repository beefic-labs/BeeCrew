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
        require(isinstance(project, str) and project and Path(project).as_posix() == project
                and ".." not in Path(project).parts and not (Path(project).is_absolute()
                and Path(project).is_relative_to(ROOT)), "请使用规范的项目索引路径")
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
    data = json.loads(raw)
    require(isinstance(data, dict) and set(data) == {"version", "items"}
            and data["version"] == 1 and isinstance(data["items"], dict), "学习库格式异常")
    items = data["items"]
    seen = {}
    for uid, item in items.items():
        require(re.fullmatch("[0-9a-f]{32}", uid), "经验 ID 异常")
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
    _, body = definition(path, name, full=True)
    return digest(raw), body


def rules(items, name, project):
    revision, _ = agent(name)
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


def review(items, args, raw):
    item = items[args.id]
    name = args.agent
    revision, body = agent(name)
    existing = {uid: entry for uid, entry in items.items() if name in entry["agents"]}
    for uid in args.replace:
        require(uid != args.id and uid in existing and existing[uid]["project"] == item["project"],
                "只能替换同范围的其他已有增强")
    require(normalize(item["rule"]) not in normalize(body), "公共定义已覆盖该规则")
    plan = dict(agent=name, public=body, existing=existing, candidate=item,
                id=args.id, replace=sorted(args.replace), revision=revision, snapshot=digest(raw))
    token = digest(encode(plan))
    if not args.confirm:
        return dict(plan, review=token)
    require(args.confirm == token, "确认内容已变化，请重新审核")
    for uid in args.replace:
        del items[uid]["agents"][name]
    item["agents"][name] = revision


def run(args):
    require(SOURCE == CREW, "请从工作空间根目录执行")
    validate()
    raw = read(STORE)
    items = load(raw)
    cmd = args.command
    if cmd == "search":
        return {uid: item for uid, item in items.items()
                if (args.all or item["project"] in (None, args.project))
                and normalize(args.query) in normalize(item["key"] + " " + item["rule"])}
    if cmd == "rules":
        return rules(items, args.agent, args.project)
    if cmd == "add":
        uid = uuid.uuid4().hex
        items[uid] = dict(project=args.project, key=args.key.strip(), rule=args.rule.strip(), agents={})
    else:
        uid = args.id
        require(uid in items, "经验不存在")
        item = items[uid]
        if cmd == "delete":
            del items[uid]
        elif cmd == "update":
            rule = args.rule.strip()
            if rule != item["rule"]:
                item.update(rule=rule, agents={})
        elif cmd == "detach":
            require(args.agent in item["agents"], "未绑定此角色")
            del item["agents"][args.agent]
        else:
            preview = review(items, args, raw)
            if preview:
                return preview
    data = encode(dict(version=1, items=items))
    load(data)
    if data != raw:
        publish(STORE, raw, data)
    return {"id": uid, "item": items.get(uid)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search")
    search.add_argument("query", nargs="?", default="")
    scope = search.add_mutually_exclusive_group()
    scope.add_argument("--project")
    scope.add_argument("--all", action="store_true")
    add = commands.add_parser("add")
    add.add_argument("key")
    add.add_argument("rule")
    scope = add.add_mutually_exclusive_group(required=True)
    scope.add_argument("--project")
    scope.add_argument("--workspace", action="store_true")
    for cmd in ("update", "delete", "enhance", "detach", "rules"):
        sub = commands.add_parser(cmd)
        if cmd != "rules":
            sub.add_argument("id")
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
        print(encode(run(parser.parse_args())).decode(), end="")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"操作未完成：{error}\n")


if __name__ == "__main__":
    main()
