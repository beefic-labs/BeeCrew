"""Discover and install individual BeeCrew capabilities for Codex (Python 3.9+)."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

# Running a read-only check must not create a cache in the shared source.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from workspace import automatic_check, run_update
from workspace import ROOT, CREW, publish, check, definition, discover, read, require, source_path, validate


def agent_file(name, desc, body):
    # Escape TOML basic strings, preserving the original multiline layout.
    description = json.dumps(desc, ensure_ascii=False)
    content = "\n".join(json.dumps(line, ensure_ascii=False)[1:-1] for line in body.split("\n"))
    data = (f'name = "{name}"\ndescription = {description}\n'
            f'developer_instructions = """\n{content}"""\n').encode()
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest().encode()


def managed(data):
    return b"# BeeCrew sha256=" + digest(data) + b"\n" + data


def agent_status(name, source, command):
    target = ROOT / ".codex/agents" / (name + ".toml")
    if command == "list":
        check(target)
        return "有入口" if target.exists() else "未安装"
    old = read(target)
    desc, body = definition(source, name, full=old is not None or command == "install")
    if body is None:
        return "未安装"
    if old == agent_file(name, desc, body):
        return "已安装（保留无摘要旧副本，由主 Agent 传递增强）"
    body += ("\n\n若工作空间存在 .beecrew/learning.json，执行任务前从工作空间根运行 "
             f"python3 BeeCrew/skills/continuous-learning/scripts/learn.py rules {name}，"
             "已明确项目时追加 --project 及项目索引路径，跨项目分别查询。"
             "仅采用当前范围内相关且不违反上级指令和项目约定的规则，冲突或读取失败时报告。\n")
    data = agent_file(name, desc, body)
    if old == data:
        return "已安装"
    generated = managed(data)
    if old == generated:
        return "已安装"
    if old is not None:
        require(old == managed(old.partition(b"\n")[2]), f"保留已有角色：{target}")
    if command != "install":
        return "待同步"
    publish(target, old, generated)
    require(read(target) == generated, target)
    return "已同步" if old is not None else "已安装"


def skill_status(name, source, command):
    link = ROOT / ".agents/skills" / name
    check(link.parent, True)
    linked = link.is_symlink()
    if linked:
        require(link.resolve(strict=True) == source.parent, f"Skill 链接冲突：{link}")
    else:
        require(not link.exists(), f"保留已有 Skill：{link}")
    reg = ROOT / ".beecrew/skills" / (name + ".json")
    record = dict(version=1, name=name, path=source.relative_to(ROOT).as_posix())
    raw = read(reg)
    if raw is not None:
        existing = json.loads(raw)
        require(isinstance(existing, dict) and type(existing.get("version")) is int
                and record.items() <= existing.items(), f"注册冲突：{reg}")
    scripts = {"project-integration": "projects.py", "continuous-learning": "learn.py"}
    if name in scripts:
        script = source.parent / "scripts" / scripts[name]
        check(script)
        require(script.is_file(), script)
    if command != "list":
        definition(source, name, full=command == "install")
    if linked and raw is not None:
        return "已安装"
    if command != "install":
        return "待补齐" if linked or raw is not None else "未安装"
    if raw is None:
        publish(reg, None, (json.dumps(record, indent=2) + "\n").encode())
    if not linked:
        check(link.parent, True)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(os.path.relpath(source.parent, link.parent), target_is_directory=True)
    require(link.resolve(strict=True) == source.parent, link)
    return "已安装"


def report(kind, name, command="list"):
    try:
        source = source_path(kind, name)
        summary = ""
        if command == "list":
            desc, _ = definition(source, name)
            summary = f" | {desc}"
        if kind == "agent":
            status = agent_status(name, source, command)
        else:
            status = skill_status(name, source, command)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"{kind} {name} | 冲突或不可用：{error}")
        return False
    print(f"{kind} {name} | {status}{summary}")
    return True


def sync_installed():
    ok = True
    agents = ROOT / ".codex/agents"
    check(agents, True)
    for path in sorted(agents.glob("*.toml")):
        if path.is_symlink() or not path.is_file():
            continue
        if read(path).startswith(b"# BeeCrew sha256="):
            ok = report("agent", path.stem, "install") and ok
    skills = ROOT / ".beecrew/skills"
    check(skills, True)
    for path in sorted(skills.glob("*.json")):
        ok = report("skill", path.stem, "install") and ok
    return ok


def main(args):
    require(Path(__file__).resolve() == CREW / "bootstrap/platforms/codex.py", "请从工作空间根目录执行")
    validate()
    require(not read(ROOT / "AGENTS.override.md"), "AGENTS.override.md 会遮蔽工作空间指令，请先核对")
    if args.command == "update":
        review = ("--reviewed", args.reviewed) if args.reviewed is not None else ()
        return run_update("apply", args.target, *review).returncode == 0
    if args.command == "sync":
        return sync_installed()
    if args.command in ("status", "install"):
        return report(args.kind, args.name, args.command)
    discover(report, args.command == "init")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只读清单，兼容旧版预检")
    parser.add_argument("--offline", action="store_true", help="跳过自动更新检查")
    commands = parser.add_subparsers(dest="command")
    update = commands.add_parser("update", help="拉取目标版本，复核后快进")
    update.add_argument("target", help="已确认的完整提交号")
    update.add_argument("--reviewed", metavar="HEAD", help="复核通过后传入复核时的原提交号")
    commands.add_parser("sync", help="同步受管角色和已注册 Skill")
    commands.add_parser("init", help="列出能力并准备基础目录")
    commands.add_parser("list", help="列出能力（默认）")
    for command in ("status", "install"):
        sub = commands.add_parser(command)
        sub.add_argument("kind", choices=("agent", "skill"))
        sub.add_argument("name")
    args = parser.parse_args()
    if args.check and args.command:
        parser.error("--check 请单独使用")
    if args.offline and args.command == "update":
        parser.error("离线模式不能执行更新")
    try:
        if not main(args):
            parser.exit(1)
        if not args.offline and args.command in ("init", "install"):
            automatic_check()
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"操作未完成：{error}\n")
