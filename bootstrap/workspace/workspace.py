"""Discover BeeCrew definitions and prepare workspace directories (Python 3.9+)."""
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import re
from pathlib import Path, PureWindowsPath

ROOT = Path.cwd()
CREW = ROOT / "BeeCrew"
CONFIG = ROOT / ".beecrew/config.json"
DEFAULT_UPDATE_DAYS = 7


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(path, directory=False, *, root=ROOT):
    relative = path.relative_to(root)
    require(".." not in relative.parts, path)
    for parent in reversed(relative.parents):
        folder = root / parent
        require(not folder.is_symlink() and (not folder.exists() or folder.is_dir()), folder)
    require(not path.is_symlink() and (not path.exists() or
            (path.is_dir() if directory else path.is_file())), path)


def read(path, *, root=ROOT):
    check(path, root=root)
    return path.read_bytes() if path.exists() else None


class WriteConflict(ValueError):
    """The file changed after it was read."""


def publish(path, old, data, *, root=ROOT, mode=None):
    def verify():
        if read(path, root=root) != old:
            raise WriteConflict(f"写入前已变化：{path}")

    verify()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp as out:
            out.write(data)
        if mode is not None:
            os.chmod(tmp.name, mode)
        verify()
        if old is None:
            # Publish complete contents without replacing a file created by another writer.
            try:
                os.link(tmp.name, path)
            except FileExistsError as error:
                raise WriteConflict(f"写入前已变化：{path}") from error
        else:
            os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def source_path(kind, name):
    require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name), f"无效名称：{name}")
    path = CREW / (kind + "s") / name / (name + ".md" if kind == "agent" else "SKILL.md")
    check(path)
    return path


def agent_instructions(name, body):
    path = CREW / "bootstrap/workspace/agent-runtime.md"
    raw = read(path)
    require(raw, f"缺少角色执行模板：{path}")
    template = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    require("{{name}}" in template and "\0" not in template, f"角色执行模板无效：{path}")
    rendered = template.replace("{{name}}", name)
    require("{{" not in rendered and "}}" not in rendered, f"角色执行模板占位符异常：{path}")
    return body + "\n\n" + rendered


def validate_resources(folder):
    manifest = folder / "resources.json"
    raw = read(manifest)
    if raw is None:
        return

    def unique_fields(pairs):
        data = dict(pairs)
        require(len(data) == len(pairs), f"资源声明字段重复：{manifest}")
        return data

    data = json.loads(raw, object_pairs_hook=unique_fields)
    require(isinstance(data, dict) and {"required"} <= set(data) <= {"required", "workspace"}
            and isinstance(data["required"], list), f"资源声明格式异常：{manifest}")
    shared = data.get("workspace", [])
    require(isinstance(shared, list), "workspace 资源应为列表")
    for name in shared:
        require(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]*\.py", name),
                "共享模块须为工作空间模块文件名")
        module = CREW / "bootstrap/workspace" / name
        check(module)
        require(module.is_file(), f"缺少共享模块：{module}")
    for value in data["required"]:
        require(isinstance(value, str) and value.isprintable() and value.strip()
                and "\\" not in value and not PureWindowsPath(value).anchor
                and all(part not in ("", ".", "..") for part in value.split("/")),
                f"资源须使用 Skill 目录内的相对路径：{manifest}")
        resource = folder / value
        check(resource)
        require(resource.is_file(), f"缺少必需资源：{resource}")


def definition(path, name, full=False, *, raw=None):
    # Only agent headers can declare delegation. Discovery never needs the body.
    skill = path.name == "SKILL.md"
    allowed = ("name", "description") if skill else ("name", "description", "delegation")
    with (io.BytesIO(raw) if raw is not None else path.open("rb", buffering=256)) as stream:
        require(stream.readline().strip() == b"---", path)
        fields = {}
        for entry in stream:
            line = entry.decode("utf-8")
            if line.strip() == "---":
                break
            key, sep, value = line.partition(":")
            require(sep and key in allowed and key not in fields, path)
            fields[key] = value.strip()
        else:
            raise ValueError(path)
        require(fields.get("name") == name and fields.get("description"), path)
        if not skill:
            rule = fields.get("delegation", fields["description"])
            require(rule and rule.isprintable() and "<!--" not in rule, f"委派规则无效：{path}")
        body = None
        if full:
            body = stream.read().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            require(body.strip(), path)
    if skill:
        validate_resources(path.parent)
    return fields, body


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


def workspace_git(*args, codes=(0,)):
    # Discover the workspace repository independently of the BeeCrew clone or a caller's index.
    env = dict(os.environ, LC_ALL="C", GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_PREFIX", "GIT_CEILING_DIRECTORIES"):
        env.pop(key, None)
    try:
        result = subprocess.run(["git", "-c", "core.fsmonitor=false", *args], cwd=ROOT,
                                env=env, capture_output=True, timeout=5)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Git 检查超时") from error
    if (args == ("rev-parse", "--show-toplevel") and result.returncode == 128
            and result.stderr.startswith(b"fatal: not a git repository (or ")):
        return None
    require(result.returncode in codes and not result.stderr, f"git {args[0]} 检查异常")
    return result


def directory_ignored():
    result = workspace_git("check-ignore", "--no-index", "-q", "--", ".beecrew", codes=(0, 1))
    if result.returncode == 0 or CONFIG.parent.is_dir():
        return result.returncode == 0
    # Before init Git cannot infer the directory type. A slash alone also matches .beecrew/*.
    match = workspace_git("check-ignore", "--no-index", "-v", "--", ".beecrew/", codes=(0, 1))
    return match.returncode == 0 and match.stdout.endswith(b"/\t.beecrew/\n")


def exclude_private(top):
    relative = CONFIG.parent.relative_to(top).as_posix()
    require(relative.isprintable(), "工作空间路径含特殊控制字符，无法安全写入规则")
    literal = "".join(("\\" if char in "\\*?[]" else "") + char for char in relative)
    rule = os.fsencode(f"/{literal}/")
    # Git resolves the shared info directory for linked worktrees.
    raw = workspace_git("rev-parse", "--git-path", "info/exclude").stdout
    path = Path(os.path.abspath(ROOT / os.fsdecode(raw.removesuffix(b"\n"))))
    require(path.parts[-2:] == ("info", "exclude") and path.parent.parent.is_dir(),
            "无法定位 Git 本地排除文件")
    root = Path(path.anchor)
    old = read(path, root=root)
    content = old or b""
    if rule not in content.splitlines():
        newline = b"\r\n" if content.endswith(b"\r\n") else b"\n"
        if content and not content.endswith(b"\n"):
            content += newline
        publish(path, old, content + rule + newline, root=root)
    require(directory_ignored(), "本地排除规则未生效，请核对优先级更高的忽略规则")


def privacy(configure=False, initializing=False):
    repo = workspace_git("rev-parse", "--show-toplevel")
    if repo is None:
        if not initializing:
            print("工作空间不在 Git 工作树内，跳过私有目录检查")
        return
    top = Path(os.fsdecode(repo.stdout.removesuffix(b"\n")))
    tracked = workspace_git("ls-files", "--cached", "-z", "--", ".beecrew").stdout
    count = len(set(tracked.split(b"\0")) - {b""})
    if count:
        print(f"警告：.beecrew/ 中已有 {count} 个路径被 Git 跟踪或暂存。"
              "忽略规则对这些路径无效，请单独检查暂存区和提交历史。", file=sys.stderr)
    if directory_ignored():
        if not initializing:
            print("Git 已忽略 .beecrew/ 目录中的未跟踪文件")
    elif configure:
        exclude_private(top)
        print("已验证 .beecrew/ 的 Git 本地排除规则生效，仅保护未跟踪文件")
    else:
        print("警告：Git 未忽略整个 .beecrew/，私有资料可能被提交。"
              "可在用户确认后运行 python3 BeeCrew/bootstrap/workspace/workspace.py exclude-private"
              "，同一仓库的工作树共享此本地规则。", file=sys.stderr)


def catalog(kind):
    folder = CREW / (kind + "s")
    check(folder, True)
    for child in sorted(folder.iterdir()):
        if child.name.startswith(".") or not (child.is_symlink() or child.is_dir()):
            continue
        try:
            fields, _ = definition(source_path(kind, child.name), child.name)
        except (OSError, ValueError) as error:
            print(f"{kind} {child.name} | 定义不可用：{error}")
            continue
        yield fields


def merge_delegations(text, body):
    """Replace only a single, intact generated section, retaining surrounding user text."""
    require("\0" not in text, "请核对 AGENTS.md 编码")
    newline = "\r\n" if "\r\n" in text else "\n"
    marker = "<!-- beecrew:agents:"
    start = "<!-- beecrew:agents:start -->"
    end = "<!-- beecrew:agents:end -->"

    def checksum(content):
        return f"<!-- sha256={hashlib.sha256(content.encode()).hexdigest()} -->"

    if marker in text:
        conflict = "AGENTS.md 角色委派区已手改或标记异常，保留原文，请核对"
        prefix, first, rest = text.partition(start)
        middle, last, suffix = rest.partition(end)
        require(first and last and text.count(marker) == 2
                and (not prefix or prefix.endswith("\n")) and (not suffix or suffix.startswith(("\n", "\r\n"))),
                conflict)
        middle = middle.replace("\r\n", "\n")
        require(middle.startswith("\n") and middle.endswith("\n"), conflict)
        stamp, _, previous = middle[1:-1].partition("\n")
        require(stamp == checksum(previous), conflict)
    else:
        prefix = text or "# 工作空间 Agent"
        prefix += newline * (2 if not prefix.endswith("\n") else 1)
        suffix = newline
    block = "\n".join((start, checksum(body), body, end))
    return prefix + block.replace("\n", newline) + suffix


def sync_delegations(agents=None):
    if agents is None:
        agents = catalog("agent")
    rules = []
    for fields in agents:
        rule = fields.get("delegation") or "按职责匹配：" + fields["description"]
        rules.append(f"- `{fields['name']}`：{rule}")
    template = (read(CREW / "bootstrap/workspace/delegation.md") or b"").decode()
    require(template.count("{{rules}}") == 1 and "<!--" not in template, "角色委派模板缺失或无效")
    body = template.replace("\r\n", "\n").strip().replace("{{rules}}", "\n".join(rules) or "暂无可用角色。")
    path = ROOT / "AGENTS.md"
    old = read(path)
    data = merge_delegations((old or b"").decode(), body).encode()
    if data != old:
        mode = path.stat().st_mode & 0o777 if old is not None else None
        publish(path, old, data, mode=mode)
        print(f"已同步 AGENTS.md 角色委派规则（{len(rules)} 个角色）")


def discover(report, initialize=False):
    agents = list(catalog("agent"))
    for fields in agents:
        report("agent", fields["name"], fields["description"])
    for fields in catalog("skill"):
        report("skill", fields["name"], fields["description"])
    if initialize:
        (ROOT / ".beecrew").mkdir(exist_ok=True)
        try:
            privacy(initializing=True)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"警告：无法核实 .beecrew/ 的 Git 忽略状态，请在提交前检查。{error}", file=sys.stderr)
        (CREW / "custom").mkdir(exist_ok=True)
        if read(CONFIG) is None:
            defaults = {"update": {"intervalDays": DEFAULT_UPDATE_DAYS}}
            publish(CONFIG, None, (json.dumps(defaults, indent=2) + "\n").encode())
        sync_workspace(agents)


def sync_workspace(agents=None):
    """Refresh managed rules without repeating setup or checking for updates."""
    sync_delegations(agents)
    if not any((CONFIG.parent / name).exists() for name in ("learning.json", "rule-write.json", "agents")):
        return
    script = CREW / "skills/continuous-learning/scripts/learn.py"
    check(script)
    require(script.is_file(), "无法迁移私有增强，缺少持续学习脚本")
    result = subprocess.run([sys.executable, "-B", str(script), "migrate"], cwd=ROOT,
                            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    require(result.returncode == 0, "私有增强同步未完成，核对后重试同步")
    report = json.loads(result.stdout)
    if report["needsReview"]:
        print(f"私有增强有 {report['needsReview']} 条待复核")
    if report["due"]:
        print("有待整理经验，请按持续学习流程提醒用户")


def describe(kind, name, description):
    print(f"{kind} {name} | {description}")


def run_update(command, *args):
    # Keep optional update code out of the process that prepares the workspace.
    script = CREW / "bootstrap/update/update.py"
    check(script)
    require(script.is_file(), "缺少更新脚本，请核对 BeeCrew 安装")
    automatic = command == "automatic"
    return subprocess.run([sys.executable, "-B", str(script), command, *args], cwd=ROOT,
                          stdin=subprocess.DEVNULL, timeout=5 if automatic else None,
                          stderr=subprocess.DEVNULL if automatic else None)


def automatic_check():
    if not (CREW / ".git").exists() or not CONFIG.exists():
        return
    try:
        if run_update("automatic").returncode == 0:
            return
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    print("自动更新检查不可用，已跳过", file=sys.stderr)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("list", "init", "sync", "check-private", "exclude-private"),
                        nargs="?", default="list")
    parser.add_argument("--offline", action="store_true", help="跳过自动更新检查")
    args = parser.parse_args()
    try:
        validate()
        if args.command == "sync":
            sync_workspace()
        elif args.command in ("check-private", "exclude-private"):
            privacy(configure=args.command == "exclude-private")
        else:
            discover(describe, args.command == "init")
            if args.command == "init" and not args.offline:
                automatic_check()
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"操作未完成：{error}\n")
