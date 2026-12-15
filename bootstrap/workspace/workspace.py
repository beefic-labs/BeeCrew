"""Discover BeeCrew definitions and prepare workspace directories (Python 3.9+)."""
import argparse
import os
import tempfile
import re
from pathlib import Path

ROOT = Path.cwd()
CREW = ROOT / "BeeCrew"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(path, directory=False):
    for parent in path.relative_to(ROOT).parents:
        folder = ROOT / parent
        require(not folder.is_symlink() and (not folder.exists() or folder.is_dir()), folder)
    require(not path.is_symlink() and (not path.exists() or
            (path.is_dir() if directory else path.is_file())), path)


def read(path):
    check(path)
    return path.read_bytes() if path.exists() else None


def publish(path, old, data):
    require(read(path) == old, f"写入前已变化：{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if old is None:
        with path.open("xb") as out:
            out.write(data)
    else:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            out.write(data)
        try:
            require(read(path) == old, path)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def source_path(kind, name):
    require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name), f"无效名称：{name}")
    path = CREW / (kind + "s") / name / (name + ".md" if kind == "agent" else "SKILL.md")
    check(path)
    return path


def definition(path, name, full=False):
    # Shared definitions use plain, single-line name and description fields.
    with path.open("rb", buffering=256) as stream:
        require(stream.readline().strip() == b"---", path)
        fields = {}
        for raw in stream:
            line = raw.decode("utf-8")
            if line.strip() == "---":
                break
            key, sep, value = line.partition(":")
            require(sep and key in ("name", "description") and key not in fields, path)
            fields[key] = value.strip()
        else:
            raise ValueError(path)
        require(fields.get("name") == name and fields.get("description"), path)
        body = None
        if full:
            body = stream.read().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            require(body.strip(), path)
    return fields["description"], body


def validate():
    require(Path(__file__).resolve() == CREW / "bootstrap/workspace/workspace.py", "请从工作空间根目录执行")
    require(ROOT != Path.home().resolve(), "请使用独立工作空间，避免写入用户全局目录")
    for file in ["README.md", "LICENSE", "bootstrap/initialize.md"]:
        path = CREW / file
        check(path)
        with path.open("rb", buffering=0) as stream:
            require(stream.read(1), file)
    check(CREW / "custom", True)
    check(ROOT / ".beecrew", True)
    check(ROOT / "AGENTS.md")


def discover(report, initialize=False):
    for kind in ("agent", "skill"):
        folder = CREW / (kind + "s")
        check(folder, True)
        for child in sorted(folder.iterdir()):
            if not child.name.startswith(".") and (child.is_symlink() or child.is_dir()):
                report(kind, child.name)
    if initialize:
        (ROOT / ".beecrew").mkdir(exist_ok=True)
        (CREW / "custom").mkdir(exist_ok=True)


def describe(kind, name):
    try:
        description, _ = definition(source_path(kind, name), name)
        print(f"{kind} {name} | {description}")
    except (OSError, ValueError) as error:
        print(f"{kind} {name} | 定义不可用：{error}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("list", "init"), nargs="?", default="list")
    args = parser.parse_args()
    try:
        validate()
        discover(describe, args.command == "init")
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"操作未完成：{error}\n")
