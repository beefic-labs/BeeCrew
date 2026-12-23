"""Local project identity, index validation and private history routing."""
from contextlib import contextmanager
import errno
import hashlib
import json
from pathlib import Path
import re
import stat
import unicodedata
import xml.etree.ElementTree as ET

from workspace import WriteConflict, check, publish, read, require

SOURCE = Path(__file__).resolve().parents[2]
EXCLUDED = {
    ".git", ".hg", ".svn", ".venv", ".cache", "node_modules", "vendor", "target", "build", "dist", "out",
    "coverage", "Pods", "DerivedData", "__pycache__", "venv", "venvs",
}
MAX_MANIFEST = 1024 * 1024
NAME_MANIFESTS = ("pyproject.toml", "Cargo.toml", "settings.gradle", "settings.gradle.kts", "pubspec.yaml")
LIST_FIELDS = ("languages", "stack", "buildTools", "modules", "guidelines")
PROJECT_FIELDS = ("path", "name", "type", *LIST_FIELDS)
PRIVATE_SCOPE = ".beecrew/project-history/"
PAUSED = "项目历史资料已暂停，请用 projects.py history 核实归属"


def allowed_name(name):
    return name not in EXCLUDED


def read_manifest(path):
    # Read only bounded, regular, allowlisted manifests. Never execute build scripts.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MANIFEST:
        return ""
    with path.open("rb") as stream:
        data = stream.read(MAX_MANIFEST + 1)
    source = data.decode("utf-8", errors="replace") if len(data) <= MAX_MANIFEST else ""
    return toml_text(source) if path.suffix == ".toml" else source


def xml_root(source):
    if "<!DOCTYPE" in source.upper() or "<!ENTITY" in source.upper():
        return None
    try:
        root = ET.fromstring(source)
    except ET.ParseError:
        return None
    for item in root.iter():
        item.tag = item.tag.split("}")[-1]
    return root


def toml_text(source):
    """Hide comments and multiline values without treating their contents as declarations."""
    # Skip ordinary strings intact. An opaque value must not look like an empty array or name.
    if "#" not in source and '"""' not in source and "'''" not in source:
        return source
    tokens = re.compile(r"""#[^\n]*|"{3}|'{3}|"(?:\\.|[^"\\\n])*"|'[^'\n]*'""")
    parts = []
    pos = 0
    while match := tokens.search(source, pos):
        parts.append(source[pos:match.start()])
        value = match[0]
        pos = match.end()
        if value in ('"""', "'''"):
            end = re.compile(r'\\[\s\S]|"{3,5}' if value == '"""' else r"'{3,5}")
            close = next((m for m in end.finditer(source, pos) if m[0].startswith(value)), None)
            if not close:
                return None
            pos = close.end()
            parts.append("?")
        elif not value.startswith("#"):
            parts.append(value)
    return "".join(parts) + source[pos:]


def toml_section(source, heading):
    """Include the header even for an empty table. Missing is '', ambiguous is None."""
    if not source:
        return source
    key = r"[ \t]*\.[ \t]*".join(rf"""(?:{part}|"{part}"|'{part}')""" for part in heading.split("."))
    header = rf"(?m)^[ \t]*\[[ \t]*{key}[ \t]*(?=\]|\r?$)(.*)$"
    tables = list(re.finditer(header, source))
    if not tables:
        return ""
    if len(tables) != 1 or tables[0][1].strip() != "]":
        return None
    following = re.compile(r"(?m)^[ \t]*\[").search(source, tables[0].end())
    return source[tables[0].start():following.start() if following else None]


def strip_gradle_comments(source):
    # Preserve comment markers inside strings.
    return re.sub(r'''(?s)"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\n]*|/\*.*?\*/''',
                  lambda m: " " if m[0].startswith("/") else m[0], source)


def static_name(name, source):
    """Use literal project names only, never versions or evaluated expressions."""
    if name in ("pyproject.toml", "Cargo.toml"):
        headings = ("project", "tool.poetry") if name == "pyproject.toml" else ("package",)
        for heading in headings:
            section = toml_section(source, heading)
            require(section is not None, f"无法核实 {name} 中的项目名称")
            names = re.findall(r'''(?m)^[ \t]*(?:name|"name"|'name')[ \t]*=[ \t]*(.*)$''', section)
            if names:
                match = re.fullmatch(r'''(["'])([^"'\\\r\n]+)\1[ \t]*\r?''', names[0])
                require(len(names) == 1 and match, f"无法核实 {name} 中的项目名称")
                return match[2]
        return None
    if name == "pubspec.yaml":
        match = re.search(r'''(?m)^name[ \t]*:[ \t]*(["']?)([a-zA-Z_]\w*)\1[ \t]*(?:#.*)?\r?$''', source)
    else:
        match = re.search(r'''(?m)^[ \t]*rootProject\.name[ \t]*=[ \t]*(["'])([^"'$\\\r\n]+)\1[ \t]*(?:;|\r?$)''',
                          strip_gradle_comments(source))
    return match[2] if match else None


def spelling(path):
    return unicodedata.normalize("NFC", path.as_posix()).casefold()


def same_directory(left, right):
    if left == right:
        return True
    if spelling(left) != spelling(right):
        return False
    try:
        return checked_directory(left).samefile(checked_directory(right))
    except FileNotFoundError:
        return False


def under(path, root):
    # resolve() can preserve different spellings of the same directory.
    if path.is_relative_to(root):
        return True
    depth = len(root.parts)
    return len(path.parts) >= depth and same_directory(Path(*path.parts[:depth]), root)


def project_path(path, workspace):
    if under(path, workspace):
        return Path(*path.parts[len(workspace.parts):]).as_posix()
    return path.as_posix()


def checked_directory(path):
    # Preserve '..' until every preceding component has been checked, including dangling links.
    path = Path.cwd() / path
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        mode = current.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise ValueError(f"扫描路径不允许包含符号链接: {current}")
        if not stat.S_ISDIR(mode):
            raise ValueError(f"扫描路径不是目录: {current}")
    return path.resolve(strict=True)


def scope_path(workspace, value, excluded):
    target = checked_directory(workspace / value)
    # Retain exclusions for real directories also reachable through a reserved alias.
    excluded.update(root.resolve() for root in tuple(excluded) if root.is_symlink())
    if any(under(target, root) for root in excluded):
        raise ValueError(f"扫描目标与 BeeCrew 资产范围冲突: {target}")
    target = workspace / project_path(target, workspace)
    parts = target.relative_to(workspace).parts if target.is_relative_to(workspace) else target.parts
    if target == Path(target.anchor) or any(not allowed_name(part) for part in parts):
        raise ValueError(f"扫描目标不是可扫描的项目目录: {target}")
    return target


def index_json(raw):
    def unique_object(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "JSON 对象包含重复字段")
        return obj

    def invalid_number(value):
        raise ValueError(f"无效 JSON 数值：{value}")

    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_number)


def text_value(value):
    return isinstance(value, str) and value.isprintable() and bool(value.strip())


def stored_path(value):
    """Accept old Windows separators only on Windows. POSIX backslashes are literal."""
    if isinstance(value, str) and "\\" in value:
        portable = value.replace("\\", "/")
        if Path(value).as_posix() == portable:
            return portable
    return value


class ProjectPaths:
    """Resolve alternate spellings against the stored paths without scanning project trees."""

    def __init__(self, workspace):
        self.workspace = workspace
        self.aliases = {}

    def key(self, value):
        require(text_value(value), "项目 path 应为非空路径")
        path = Path(value)
        require(".." not in path.parts and path.anchor != "//"
                and (not path.anchor or (path.is_absolute() and path.name)), "项目路径无效")
        key = project_path(self.workspace / path, self.workspace)
        require(not Path(key).parts or Path(key).parts[0].casefold() != ".beecrew", "项目路径无效")
        folder = self.workspace / key
        aliases = self.aliases.setdefault(spelling(folder), [])
        for known in aliases:
            if same_directory(folder, self.workspace / known):
                return known
        aliases.append(key)
        return key


def validate_fields(item):
    if "name" in item:
        require(text_value(item["name"]), "项目 name 应为非空字符串")
    if item.get("type") is not None:
        require(text_value(item["type"]), "项目 type 应为非空字符串或 null")
    for field in LIST_FIELDS:
        if field not in item:
            continue
        values = item[field]
        require(isinstance(values, list) and all(text_value(v) for v in values),
                f"{field} 应为非空字符串组成的数组")
        if field in ("modules", "guidelines"):
            for value in values:
                path = Path(value)
                require(not path.anchor and path.parts and ".." not in path.parts,
                        f"{field} 必须使用项目内的相对路径")


def validate_index(paths, data):
    require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1
            and isinstance(data.get("projects"), list), "项目索引格式或版本异常")
    records = {}
    for item in data["projects"]:
        require(isinstance(item, dict), "项目记录应为对象")
        item["path"] = stored_path(item.get("path"))
        key = paths.key(item["path"])
        require(key == item["path"], "索引中的项目路径未规范化")
        require(key not in records, "索引中存在重复项目路径")
        validate_fields(item)
        for field in ("modules", "guidelines"):
            if field in item:
                item[field] = [stored_path(value) for value in item[field]]
        records[key] = item
    return records


def revision(item):
    # Include private extensions in the conflict check without returning them to the caller.
    raw = json.dumps(item, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def validate_project_key(workspace, identity):
    """Validate the portable spelling shared by the index, knowledge and learning store."""
    require(isinstance(identity, str) and identity, "项目路径未规范化")
    path = Path(identity)
    if (".." in path.parts or path.as_posix() != identity or path.anchor == "//"
            or (path.anchor and not (path.is_absolute() and path.name))):
        raise ValueError("项目路径未规范化")
    if path.is_absolute() and path.is_relative_to(workspace):
        raise ValueError("工作空间内的项目请使用索引相对路径")


def knowledge_folder(workspace, identity):
    validate_project_key(workspace, identity)
    path = Path(identity)
    root = workspace / ".beecrew/knowledge"
    if identity.startswith(PRIVATE_SCOPE):
        return root / "isolated" / path.name
    if path.is_absolute():
        parts = ["_external", hashlib.sha256(identity.encode("utf-8")).hexdigest()]
    else:
        parts = list(path.parts)
        # Escape the whole family so _external and __external cannot alias.
        if parts and re.fullmatch("_+external", parts[0], re.I):
            parts[0] = "_" + parts[0]
    return root.joinpath("projects", *parts)


def overview_path(workspace, identity):
    """Map the canonical storage path without requiring the source to exist."""
    overview = knowledge_folder(workspace, identity) / "overview.md"
    current = workspace
    for part in overview.relative_to(workspace).parts:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            break
        if not (stat.S_ISREG(mode) if current == overview else stat.S_ISDIR(mode)):
            raise ValueError(f"路径类型冲突或符号链接: {current}")
    return project_path(overview, workspace)


def metadata(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    require(not stat.S_ISLNK(info.st_mode), "项目身份标记不能是符号链接")
    return (info.st_dev, info.st_ino, getattr(info, "st_birthtime", None))


def fingerprint(workspace, key):
    """Use only local, root-level evidence. Branches and manifest versions are irrelevant."""
    folder = scope_path(workspace, key, {SOURCE, workspace / "BeeCrew", workspace / ".beecrew"})
    marker = folder / ".git"
    evidence = {"root": metadata(folder), "git": metadata(marker)}
    require(evidence["root"], "项目根不可用")
    if evidence["git"] and marker.is_file():
        # A worktree can switch repositories by editing the marker in place.
        # Include its declaration in the digest without following the target.
        declaration = read_manifest(marker).strip()
        require(declaration.startswith("gitdir: "), "项目 Git 标记异常")
        evidence["gitdir"] = declaration
    for name in ("package.json", "pom.xml", "go.mod", *NAME_MANIFESTS):
        path = folder / name
        try:
            raw = read_manifest(path)
        except FileNotFoundError:
            continue
        if name == "package.json":
            try:
                package = json.loads(raw)
            except ValueError:
                package = None
            value = package.get("name") if isinstance(package, dict) else None
        elif name == "pom.xml":
            pom = xml_root(raw)
            value = pom.findtext("artifactId") if pom is not None else None
        elif name == "go.mod":
            module = re.search(r"(?m)^module[ \t]+(\S+)", raw)
            value = module[1] if module else None
        else:
            value = static_name(name, raw)
        if text_value(value):
            evidence[name] = value.strip()
    return revision(evidence)


@contextmanager
def project_lock(workspace):
    # Ownership transitions and learning writes must see the same binding.
    directory = workspace / ".beecrew"
    check(directory, directory=True, root=workspace)
    directory.mkdir(exist_ok=True)
    lock = directory / "projects.json.lock"
    if not lock.is_symlink() and lock.is_dir():
        raise ValueError(f"发现旧版锁目录 {lock}。确认没有写入进程后，仅移除空锁目录再重试")
    with file_lock(workspace, lock, "项目索引或学习库正在写入，请稍后重试"):
        yield


@contextmanager
def file_lock(workspace, lock, conflict):
    check(lock, root=workspace)
    require(not lock.exists() or lock.stat().st_nlink == 1, "锁文件存在硬链接")
    # Keep a stable inode across writers. File existence is not lock ownership.
    # Closing the handle (including process death) releases the OS lock.
    with lock.open("a+b") as handle:
        handle.seek(0)
        try:
            try:
                import fcntl
            except ImportError:
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            raise WriteConflict(conflict) from error
        yield


def storage(entry):
    # The original scope remains the key in learning.json and the base for knowledge files.
    return entry.get("identity", {}).get("storage", entry["path"])


def role_metadata(workspace, name=None):
    """Project history needs binding identities and hashes, never private rule text."""
    folder = workspace / ".beecrew/agents"
    check(folder, True, root=workspace)
    if not folder.exists():
        return
    pattern = r"[a-z0-9]+(?:-[a-z0-9]+)*"
    roles = [name] if name else sorted(p.name for p in folder.iterdir()
                                       if re.fullmatch(pattern, p.name) and (p.is_dir() or p.is_symlink()))
    for role in roles:
        require(re.fullmatch(pattern, role), "角色名称无效")
        raw = read(folder / role / "metadata.json", root=workspace)
        if raw is None:
            continue
        meta = index_json(raw)
        require(isinstance(meta, dict) and set(meta) == {"version", "items"}
                and type(meta["version"]) is int and meta["version"] == 1
                and isinstance(meta["items"], dict), "角色增强元数据异常")
        for uid, entry in meta["items"].items():
            required = {"project", "key", "revision", "hash"}
            require(re.fullmatch("[a-f0-9]{32}", uid) and isinstance(entry, dict)
                    and required <= entry.keys() <= required | {"body", "pending"}
                    and all(isinstance(entry[k], str) and re.fullmatch("[a-f0-9]{64}", entry[k])
                            for k in ("revision", "hash", "body") if k in entry)
                    and text_value(entry["key"]), "增强引用异常")
            if entry["project"] is not None:
                validate_project_key(workspace, entry["project"])
        yield role, raw, meta["items"]


class ProjectContext:
    """One snapshot routes both kinds of private data. No source or guide is moved."""

    def __init__(self, workspace, learning=None):
        self.workspace = workspace
        self.file = workspace / ".beecrew/projects.json"
        self.raw = read(self.file, root=workspace)
        self.data = index_json(self.raw) if self.raw is not None else {"version": 1, "projects": []}
        self.paths = ProjectPaths(workspace)
        self.records = validate_index(self.paths, self.data)
        self.history = self.data.get("projectHistory", [])
        self.learning = learning
        self.by_project = None
        self.verified = {}
        self.validate_bindings()

    def validate_bindings(self):
        # A path has at most one current entry. An archived scope has no active owner.
        self.entries = dict(self.records)
        self.owners = {}
        self.knowledge_roots = None
        require(isinstance(self.history, list), "项目归属记录异常")
        for entry in self.history:
            require(isinstance(entry, dict) and entry.get("state") in ("independent", "detached", "archived"),
                    "项目归属状态异常")
            require(entry["state"] != "independent" or "identity" in entry, "缺少项目归属信息")
            entry["path"] = stored_path(entry.get("path"))
            key = self.paths.key(entry["path"])
            require(key == entry["path"], "项目历史路径异常")
            if entry["state"] != "archived":
                require(key not in self.entries, "项目归属冲突")
                self.entries[key] = entry
        for entry in [*self.records.values(), *self.history]:
            key = entry["path"]
            if "identity" in entry:
                info = entry["identity"]
                require(isinstance(info, dict) and "stamp" in info, "项目身份格式异常")
                if "storage" in info:
                    info["storage"] = stored_path(info["storage"])
                for field in ("stamp", "binding"):
                    if field in info:
                        require(isinstance(info[field], str) and re.fullmatch("[0-9a-f]{64}", info[field]),
                                "项目身份格式异常")
            ref = storage(entry)
            require(text_value(ref) and (re.fullmatch(re.escape(PRIVATE_SCOPE) + "[0-9a-f]{64}", ref)
                    or self.paths.key(ref) == ref), "项目历史引用异常")
            require(ref not in self.owners, "同一份项目历史存在多个归属")
            self.owners[ref] = key if self.entries.get(key) is entry else None

    def encoded(self):
        self.data["projects"] = list(self.records.values())
        if self.history or "projectHistory" in self.data:
            self.data["projectHistory"] = self.history
        validate_index(ProjectPaths(self.workspace), self.data)
        self.validate_bindings()
        return (json.dumps(self.data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()

    def save(self):
        publish(self.file, self.raw, self.encoded(), root=self.workspace)

    def archives(self, key):
        return {revision(row): row for row in self.history
                if row["path"] == key and row["state"] == "archived"}

    def experiences(self, ref):
        if self.learning is None:
            raw = read(self.workspace / ".beecrew/learning.json", root=self.workspace)
            data = index_json(raw) if raw is not None else {"version": 1, "items": {}}
            require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] in (1, 2)
                    and isinstance(data.get("items"), dict), "学习库格式异常")
            self.learning = data["items"]
            if data["version"] == 2:
                for row in self.learning.values():
                    require(isinstance(row, dict) and "agents" not in row, "普通经验格式异常")
                    row["agents"] = {}
            require(read(self.workspace / ".beecrew/rule-write.json", root=self.workspace) is None,
                    "私有增强写入中断，请重试同步")
            for role, _, entries in role_metadata(self.workspace):
                for uid, entry in entries.items():
                    row = self.learning.setdefault(uid, dict(project=entry["project"], hash=entry["hash"],
                                                             key=entry["key"], agents={}))
                    require(row.get("hash") == entry["hash"] and row.get("project") == entry["project"]
                            and row.get("key") == entry["key"], "增强记录冲突")
                    row["agents"][role] = entry["revision"]
        if self.by_project is None:
            self.by_project = {}
            for uid, item in self.learning.items():
                require(isinstance(item, dict) and "project" in item and isinstance(item.get("agents"), dict)
                        and (item["project"] is None or text_value(item["project"])), "经验格式异常")
                if item["project"] is not None:
                    self.by_project.setdefault(stored_path(item["project"]), {})[uid] = item
        return self.by_project.get(ref, {})

    def materials(self, ref):
        # Snapshot file metadata only. Nested projects keep their own knowledge even if
        # a parent project moves, including when the workspace itself is a project.
        folder = (self.workspace / overview_path(self.workspace, ref)).parent
        files = []
        if folder.is_dir():
            if self.knowledge_roots is None:
                self.knowledge_roots = {knowledge_folder(self.workspace, key) for key in self.owners}
                self.knowledge_roots.add(self.workspace / ".beecrew/knowledge/projects/_external")
            pending = [folder]
            while pending:
                directory = pending.pop()
                if not stat.S_ISDIR(directory.lstat().st_mode):
                    raise ValueError("知识目录已变化，请重新核实")
                for path in sorted(directory.iterdir()):
                    if path in self.knowledge_roots:
                        continue
                    info = path.lstat()
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                    else:
                        files.append((path.relative_to(folder).as_posix(), info.st_ino,
                                      info.st_size, info.st_mtime_ns))
        return files, self.experiences(ref)

    def state(self, key):
        entry = self.entries.get(key)
        if entry is None and key in self.owners:
            return "moved"
        if key not in self.records and entry and entry["state"] == "detached":
            return "detached"
        if not entry or "identity" not in entry:
            return "legacy" if any(self.materials(key)) else "new"
        if key not in self.verified:
            try:
                current = fingerprint(self.workspace, key)
                self.verified[key] = "active" if current == entry["identity"]["stamp"] else "changed"
            except (OSError, ValueError, RuntimeError):
                self.verified[key] = "unavailable"
        return self.verified[key]

    def binding(self, key):
        state = self.state(key)
        require(state in ("active", "new"), PAUSED)
        if state == "active":
            return self.entries[key]["identity"]
        return {"stamp": fingerprint(self.workspace, key)}

    def independent(self, key, identity):
        self.history.append({"path": key, "state": "independent", "identity": identity})

    def remember(self, key, identity):
        if key in self.records:
            self.records[key]["identity"] = identity
        else:
            self.independent(key, identity)
        self.save()

    def guide(self, key):
        state = self.state(key)
        require(state in ("new", "active"), PAUSED)
        require(state != "new" or key not in self.records,
                "旧登记缺少身份且暂无历史资料，请核实项目根后用 register 补齐身份，再查询 knowledge")
        return overview_path(self.workspace, storage(self.entries[key]) if key in self.entries else key)
