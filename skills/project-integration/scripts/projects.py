#!/usr/bin/env python3
"""Discover projects and maintain their workspace index and overviews."""
import argparse
from contextlib import nullcontext
import fnmatch
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SOURCE / "bootstrap/workspace"))
from workspace import ROOT, WriteConflict, publish, read, require, validate
from project_context import (
    LIST_FIELDS, NAME_MANIFESTS, PRIVATE_SCOPE, PROJECT_FIELDS, ProjectContext, allowed_name, checked_directory,
    fingerprint, index_json, project_lock, project_path, read_manifest, revision, same_directory,
    scope_path, static_name, storage, stored_path, strip_gradle_comments, toml_section, under, validate_fields,
    validate_project_key, xml_root,
)


MODULE_CONFIGS = (
    "pom.xml", "settings.gradle", "settings.gradle.kts", "package.json",
    "pnpm-workspace.yaml", "go.work", "Cargo.toml",
)
CONFIGS = (
    *MODULE_CONFIGS, "build.gradle", "build.gradle.kts", "pyproject.toml",
    "requirements.txt", "setup.py", "go.mod", "pubspec.yaml", "Package.swift",
    "oh-package.json5", "build-profile.json5", "CMakeLists.txt",
)
TOOLS = {
    "pom.xml": "Maven", "build.gradle": "Gradle", "build.gradle.kts": "Gradle",
    "settings.gradle": "Gradle", "settings.gradle.kts": "Gradle",
    "package.json": "npm 兼容清单", "pnpm-workspace.yaml": "pnpm",
    "pyproject.toml": "Python 项目清单", "requirements.txt": "pip", "setup.py": "setuptools",
    "go.mod": "Go modules", "go.work": "Go workspace", "Cargo.toml": "Cargo", "pubspec.yaml": "Dart pub",
    "Package.swift": "Swift Package Manager", "oh-package.json5": "ohpm",
    "build-profile.json5": "Hvigor", "CMakeLists.txt": "CMake",
}
GUIDELINES = ("AGENTS.md", "CONTRIBUTING.md")
DOC_ENTRIES = ("README.md", "README.rst", "README", "docs/README.md", "docs")


def present(path, parent):
    for part in path.relative_to(parent).parts:
        parent /= part
        if parent.is_symlink():
            return False
    return path.is_file() or path.is_dir()


def cargo_modules(source):
    table = toml_section(source, "workspace")
    indirect = r"""(?m)^[ \t]*(?:workspace|"workspace"|'workspace')[ \t]*(?:\.|=[ \t]*\{)"""
    # An escaped table name can hide a nearer workspace.
    if table is None or re.search(indirect, source) or re.search(r'(?m)^[ \t]*\[[ \t]*"[^"\r\n]*\\', source):
        return None
    # Match complete literal arrays. Brackets and # inside a string belong to the path.
    literal = r"""(?:"[^"\\\r\n]+"|'[^'\r\n]+')"""
    array = re.compile(rf"\[\s*(?:{literal}\s*,\s*)*(?:{literal}\s*)?\][ \t]*\r?$", re.M)
    patterns = []
    for key, prefix in (("members", ""), ("exclude", "!")):
        entries = list(re.finditer(rf"""(?m)^[ \t]*(?:{key}|"{key}"|'{key}')[ \t]*=[ \t]*""", table))
        if not entries:
            continue
        values = array.match(table, entries[0].end())
        if len(entries) != 1 or not values:
            return None
        patterns.extend(prefix + value[1:-1] for value in re.findall(literal, values[0]))
    return patterns


def go_modules(source):
    patterns = []
    block = False
    for line in source.splitlines():
        text = line.partition("//")[0].strip()
        if not text:
            continue
        if not block:
            if not re.match(r"use\b", text):
                continue
            text = text[3:].strip()
            if text == "(":
                block = True
                continue
        elif text == ")":
            block = False
            continue
        if not re.fullmatch(r'\.(?:/[^\s"\\`*?\[\]()]+)?', text) or ".." in Path(text).parts:
            return None
        patterns.append(text)
    return None if block else patterns


def pnpm_modules(source):
    # Only literal block lists. Never use an incomplete list of exclusions.
    patterns = []
    active = seen = False
    for line in source.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if re.match(r"""^(?:packages|"packages"|'packages')\s*:""", line):
            if seen or not re.fullmatch(r"packages\s*:\s*(?:#.*)?", line):
                return None
            active = seen = True
        elif active:
            if not line[0].isspace() and not text.startswith("-"):
                active = False
                continue
            item = re.fullmatch(r"""-\s+(?:'([^']+)'|"([^"\\]+)"|([^"'&*|>\[\s]\S*))(?:\s+#.*)?""", text)
            if not item:
                return None
            patterns.append(next(value for value in item.groups() if value is not None))
    return patterns if not seen or patterns else None


def gradle_modules(source):
    source = strip_gradle_comments(source)
    if re.search(r"\bincludeFlat\b|\.projectDir\s*=|/\*", source):
        return None
    patterns = []
    source = re.sub(r",[ \t]*\r?\n\s*", ",", source)
    for match in re.finditer(r"(?m)\binclude\b[ \t]*(?:\(([^)]*)\)|([^\n;]*))", source):
        prefix = source[source.rfind("\n", 0, match.start()) + 1:match.start()].rstrip()
        if prefix and not prefix.endswith(";"):
            return None
        args = match[1] if match[1] is not None else match[2]
        if match[1] is None and args.rstrip().endswith(","):
            return None
        for value in args.strip().removesuffix(",").split(","):
            literal = re.fullmatch(r"""(["'])([^"'$\\()\n]+)\1""", value.strip())
            if not literal:
                return None
            patterns.append(literal[2].lstrip(":").replace(":", "/"))
    return patterns


def declared_modules(manifests, package, pom, solutions, incomplete):
    patterns = []
    if pom is not None:
        patterns.extend(node.text.strip() for node in pom.findall("modules/module") if node.text)
    workspaces = package.get("workspaces", [])
    if isinstance(workspaces, dict):
        workspaces = workspaces.get("packages", [])
    if isinstance(workspaces, list) and all(isinstance(v, str) for v in workspaces):
        patterns.extend(workspaces)
    else:
        incomplete.add("package.json")
    for name, parser in (("Cargo.toml", cargo_modules), ("go.work", go_modules),
                         ("pnpm-workspace.yaml", pnpm_modules),
                         ("settings.gradle", gradle_modules), ("settings.gradle.kts", gradle_modules)):
        if name in manifests:
            members = parser(manifests[name])
            if members is None:
                incomplete.add(name)
            else:
                patterns.extend(members)
    for solution in solutions:
        for relative in re.findall(r'"([^"]+\.(?:csproj|fsproj))"', solution):
            patterns.append(Path(relative.replace("\\", "/")).parent.as_posix())
    safe_patterns = set()
    for pattern in patterns:
        value = pattern.removeprefix("!").removeprefix("./").rstrip("/")
        if value and value != "." and not Path(value).is_absolute() and ".." not in Path(value).parts:
            safe_patterns.add(("!" if pattern.startswith("!") else "") + value)
    return sorted(safe_patterns)


def git_marker(folder):
    marker = folder / ".git"
    if marker.is_symlink():
        return False
    if marker.is_dir():
        return present(marker / "HEAD", marker) and (marker / "HEAD").is_file()
    return marker.is_file() and read_manifest(marker).startswith("gitdir: ")


def module_info(folder, manifests, files):
    incomplete = {name for name in MODULE_CONFIGS if name in manifests and not (manifests[name] or "").strip()}
    try:
        package = json.loads(manifests.get("package.json", "{}"))
    except ValueError:
        package = None
    if not isinstance(package, dict):
        incomplete.add("package.json")
        package = {}
    pom = xml_root(manifests.get("pom.xml", ""))
    if "pom.xml" in manifests and pom is None:
        incomplete.add("pom.xml")
    solutions = (read_manifest(folder / name) for name in files if name.endswith(".sln"))
    patterns = declared_modules(manifests, package, pom, solutions, incomplete)
    return package, pom, patterns, sorted(incomplete)


def inspect_parent(folder):
    # Outside the requested subtree, only module declarations and Git boundaries matter.
    with os.scandir(folder) as entries:
        names = [entry.name for entry in entries
                 if (entry.name in MODULE_CONFIGS or entry.name.endswith(".sln"))
                 and entry.is_file(follow_symlinks=False)]
    manifests = {name: read_manifest(folder / name) for name in names if name in MODULE_CONFIGS}
    _, _, patterns, incomplete = module_info(folder, manifests, names)
    return {"git": git_marker(folder), "modulePatterns": patterns, "incomplete": incomplete}


def inspect(folder, children, git):
    files = set(children)
    manifests = {name: read_manifest(folder / name) for name in CONFIGS if name in files
                 and stat.S_ISREG((folder / name).lstat().st_mode)}
    ios = [name for name in children if name.endswith((".xcodeproj", ".xcworkspace"))
           and (folder / name).is_dir()]
    dotnet = [name for name in children if name.endswith((".sln", ".csproj", ".fsproj"))
              and (folder / name).is_file()]
    if not (git or manifests or ios or dotnet):
        return None
    package, pom, patterns, incomplete = module_info(folder, manifests, dotnet)
    go_module = re.search(r"(?m)^module[ \t]+(\S+)", manifests.get("go.mod", ""))
    names = [
        package.get("name"),
        pom.findtext("artifactId") if pom is not None else None,
        go_module[1].strip('"').rstrip("/").split("/")[-1] if go_module else None,
    ]
    uncertain_name = False
    for key in NAME_MANIFESTS:
        if key in manifests:
            try:
                names.append(static_name(key, manifests[key]))
            except ValueError:
                uncertain_name = True
    name = next((v.strip() for v in names if isinstance(v, str) and v.strip()), folder.name)
    stacks = set()
    languages = set()
    tools = {TOOLS[key] for key in manifests}
    if "package.json" in manifests or "pnpm-workspace.yaml" in manifests:
        stacks.add("Node.js")
        dependencies = set()
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            if isinstance(package.get(key), dict):
                dependencies.update(package[key])
        web = dependencies.intersection({"react", "vue", "next", "nuxt", "@angular/core",
                                         "svelte", "vite", "astro", "@sveltejs/kit"})
        stacks.update(web)
        if "typescript" in dependencies or "tsconfig.json" in files:
            languages.add("TypeScript")
        elif any(file.endswith((".js", ".mjs", ".cjs", ".jsx")) for file in children):
            languages.add("JavaScript")
        if "react-native" in dependencies:
            stacks.add("React Native")
        for lock, tool in (("package-lock.json", "npm"), ("yarn.lock", "Yarn"),
                           ("pnpm-lock.yaml", "pnpm"), ("bun.lock", "Bun"), ("bun.lockb", "Bun")):
            if lock in files:
                tools.add(tool)
    gradle = "\n".join(value for key, value in manifests.items() if "gradle" in key)
    if "pom.xml" in manifests or re.search(r'["\x27](?:java(?:-library)?|org\.springframework\.boot|application)["\x27]|\bid\s*\(\s*"org\.jetbrains\.kotlin\.jvm"', gradle):
        stacks.add("JVM")
    if re.search(r"org\.jetbrains\.kotlin|kotlin\(", gradle):
        languages.add("Kotlin")
    if re.search(r"spring-boot|org\.springframework\.boot", manifests.get("pom.xml", "") + gradle):
        stacks.add("Spring Boot")
    if re.search(r"com\.android\.(?:application|library)(?![\w.])", gradle):
        stacks.add("Android")
    if ios or "Package.swift" in manifests:
        stacks.add("Apple / Swift 工具链")
        if ios:
            tools.add("Xcode")
    if "Package.swift" in manifests:
        languages.add("Swift")
    if {"oh-package.json5", "build-profile.json5"} & files:
        stacks.add("HarmonyOS / OpenHarmony 工具链")
    for markers, stack in (({"pyproject.toml", "requirements.txt", "setup.py"}, "Python"),
                           ({"go.mod", "go.work"}, "Go"), ({"Cargo.toml"}, "Rust"), ({"pubspec.yaml"}, "Dart")):
        if markers & files:
            languages.add(stack)
    if "pubspec.yaml" in manifests and re.search(r"(?m)^\s+sdk:\s*flutter\s*$", manifests["pubspec.yaml"]):
        stacks.add("Flutter")
    if dotnet:
        stacks.add(".NET")
        tools.add(".NET CLI")
        for suffix, language in ((".csproj", "C#"), (".fsproj", "F#")):
            if any(name.endswith(suffix) for name in dotnet):
                languages.add(language)
    evidence = sorted(set(manifests) | set(ios) | set(dotnet) | ({".git"} if git else set()))
    cargo = manifests.get("Cargo.toml")
    pyproject = manifests.get("pyproject.toml")
    cargo_workspace = toml_section(cargo, "workspace")
    strong = bool(
        package.get("name") or package.get("scripts") or package.get("dependencies") or patterns
        or (pom is not None and pom.tag == "project" and pom.findtext("artifactId"))
        or toml_section(pyproject, "project") or toml_section(pyproject, "tool.poetry")
        or toml_section(cargo, "package") or cargo_workspace
        or go_module
        or any(manifests.get(key, "").strip() for key in (
            "build.gradle", "build.gradle.kts", "setup.py", "pubspec.yaml", "Package.swift",
            "oh-package.json5", "build-profile.json5", "CMakeLists.txt",
        ))
        or ios or dotnet
    )
    kind = None
    if patterns:
        kind = "Monorepo / 工作区" if (
            "workspaces" in package or {"pnpm-workspace.yaml", "go.work"} & files or cargo_workspace
        ) else "多模块项目"
    return {
        "name": name,
        "git": git,
        "type": kind,
        "languages": sorted(languages),
        "stack": sorted(stacks),
        "buildTools": sorted(tools),
        "modulePatterns": patterns,
        "incomplete": incomplete,
        "guidelines": [entry for entry in GUIDELINES if present(folder / entry, folder)],
        "docs": [entry for entry in DOC_ENTRIES if present(folder / entry, folder)],
        "evidence": evidence,
        "needsReview": not strong or uncertain_name,
    }


def split_pattern(pattern):
    # A leading !(...) is an extended glob, not an ordinary exclusion.
    negative = pattern.startswith("!") and not pattern.startswith(("!(", "!!"))
    return negative, (pattern[1:] if negative else pattern).split("/")


def complex_segment(segment):
    # Keep extended globs, brace expansions and ambiguous globstars for manual review.
    return (("**" in segment and segment != "**") or segment.startswith("!!")
            or re.search(r"[{}\\]|[?*+@!]\(|\[\[:", segment) is not None
            or segment.count("[") != segment.count("]"))


def match_pattern(parts, segments):
    # Each reachable position is the number of path segments consumed so far.
    # A globstar can reach every position from the earliest one through the end.
    reachable = {0}
    for segment in segments:
        if not reachable:
            return False
        if complex_segment(segment):
            return None
        if segment == "**":
            reachable = range(min(reachable), len(parts) + 1)
        else:
            reachable = {i + 1 for i in reachable
                         if i < len(parts) and fnmatch.fnmatchcase(parts[i], segment)}
    return len(parts) in reachable


def matches_module(relative, patterns, uncertain=None):
    included = False
    pending_include, pending_exclude = [], []
    for pattern in patterns:
        negative, segments = split_pattern(pattern)
        result = match_pattern(relative.parts, segments)
        if result is None:
            (pending_exclude if negative else pending_include).append(pattern)
        elif result and negative:
            return False
        elif result:
            included = True
    if not included and not pending_include:
        return False
    pending = pending_exclude if included else pending_include + pending_exclude
    if pending:
        if uncertain is not None:
            uncertain.extend(pending)
        return None
    return True


def scan_entries(folder, excluded):
    children = []
    directories = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if not allowed_name(entry.name) or entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                child = folder / entry.name
                if any(same_directory(child, root) for root in excluded):
                    continue
                directories.append(child)
            children.append(entry.name)
    return sorted(children), sorted(directories, reverse=True)


def discover(workspace, scope, excluded, single):
    internal = scope.is_relative_to(workspace)
    boundary = workspace if internal else scope
    candidates = {}
    results = []
    issues = []

    def report(path, error):
        issues.append({"path": project_path(path, workspace), "reason": str(error)})

    def review_patterns(facts, parent, patterns):
        facts["needsReview"] = True
        facts.setdefault("moduleReview", []).append({
            "path": project_path(parent, workspace), "patterns": patterns,
            "reason": "模块模式超出支持范围，请核实成员及排除声明",
        })

    def review_manifest(facts, parent, evidence):
        if not evidence["incomplete"]:
            return False
        facts["needsReview"] = True
        facts.setdefault("moduleReview", []).append({
            "path": project_path(parent, workspace), "files": evidence["incomplete"],
            "reason": "无法完整解析模块声明，请核实成员及排除规则",
        })
        return True

    def module_owner(folder, facts):
        if facts["git"]:
            return None
        if not internal and folder == scope:
            facts["needsReview"] = True
            return None
        for parent in folder.parents:
            if not parent.is_relative_to(boundary) or parent == Path(parent.anchor):
                break
            if parent not in candidates:
                if parent.is_relative_to(scope):
                    continue  # Already visited, without project evidence.
                try:
                    candidates[parent] = inspect_parent(parent)
                except OSError as error:
                    report(parent, error)
                    candidates[parent] = None
            evidence = candidates[parent]
            if evidence is None:
                facts["needsReview"] = True
                break  # An unreadable parent may itself be a repository boundary.
            if review_manifest(facts, parent, evidence):
                break
            uncertain = []
            matched = matches_module(folder.relative_to(parent), evidence["modulePatterns"], uncertain)
            if matched is None:
                review_patterns(facts, parent, uncertain)
                break  # An outer aggregate must not override an uncertain nearer owner.
            if matched:
                return parent
            if evidence["git"]:
                break
        return None

    pending = [scope]
    while pending:
        folder = pending.pop()
        try:
            if folder.is_symlink():
                continue
            children, directories = scan_entries(folder, excluded)
            if not single:
                pending.extend(directories)
            facts = inspect(folder, children, git_marker(folder))
        except OSError as error:
            report(folder, error)
            candidates[folder] = None
            continue
        if not facts:
            continue
        review_manifest(facts, folder, facts)
        unsupported = [pattern for pattern in facts["modulePatterns"]
                       if any(complex_segment(segment) for segment in split_pattern(pattern)[1])]
        if unsupported:
            review_patterns(facts, folder, unsupported)
        owner = module_owner(folder, facts)
        candidates[folder] = facts
        # Keep complete parent evidence internally, including empty module declarations.
        row = {k: v for k, v in facts.items() if k != "incomplete" and v not in (None, [])}
        row["path"] = project_path(folder, workspace)
        row["moduleOwner"] = project_path(owner, workspace) if owner else None
        results.append(row)
    return {"scope": project_path(scope, workspace), "candidates": results, "issues": issues}


def query_index(paths, records, targets):
    result = {"version": 1, "total": len(records), "projects": []}
    if not targets:
        result["projects"] = [{"path": key, "name": item.get("name")} for key, item in records.items()]
        return result
    result["missing"] = []
    for key in dict.fromkeys(paths.key(path) for path in targets):
        if key not in records:
            result["missing"].append(key)
            continue
        item = records[key]
        fields = {k: item[k] for k in PROJECT_FIELDS if k in item}
        result["projects"].append(dict(fields, revision=revision(item)))
    return result


def changes(paths, mode, payload):
    items = payload if isinstance(payload, list) else [payload]
    require(items, "请提供至少一条项目记录")
    allowed = set(PROJECT_FIELDS)
    if mode == "rescan":
        allowed.add("revision")
    requests = {}
    for item in items:
        require(isinstance(item, dict) and item.keys() <= allowed, "请仅提交已核实的项目字段")
        key = paths.key(item.get("path"))
        require(key not in requests, f"同一批次包含重复路径：{key}")
        validate_fields(item)
        fields = {k: v for k, v in item.items() if k not in ("path", "revision")}
        for field in LIST_FIELDS:
            if field in fields:
                values = fields[field]
                if field in ("modules", "guidelines"):
                    values = [Path(value).as_posix() for value in values]
                fields[field] = sorted(set(values))
        requests[key] = (item.get("revision"), fields)
    return requests


def check_project(workspace, key, fields, excluded):
    folder = scope_path(workspace, key, excluded)
    require(project_path(folder, workspace) == key, f"项目路径已变化：{key}")
    for field in ("modules", "guidelines"):
        for value in fields.get(field, []):
            path = folder / value
            require(not any(under(path, root) for root in excluded)
                    and all(allowed_name(part) for part in Path(value).parts)
                    and present(path, folder) and (field != "modules" or path.is_dir()),
                    f"{field} 路径不存在、不可用或包含符号链接：{value}")
    return folder


def merge_index(context, mode, requests, excluded):
    workspace, records = context.workspace, context.records
    results = []
    changed = False
    for key, (expected, fields) in requests.items():
        item = records.get(key)
        if mode == "register":
            identity = context.binding(key)
            if item is None:
                folder = check_project(workspace, key, fields, excluded)
                if key in context.entries:
                    context.history.remove(context.entries[key])
                item = dict(path=key, name=folder.name, type=None, identity=identity)
                item.update({field: [] for field in LIST_FIELDS})
                item.update(fields)
                records[key] = item
                status = "registered"
            elif "identity" not in item:
                item["identity"] = identity
                status = "updated"
            else:
                status = "existing"
        elif mode == "remove" and item is None:
            status = "missing"
        else:
            require(item is not None, f"项目未登记：{key}")
            require(expected == revision(item), f"请重新查询并核实项目版本：{key}")
            if mode == "remove":
                del records[key]
                detached = {"path": key, "state": "detached"}
                if "identity" in item:
                    detached["identity"] = item["identity"]
                context.history.append(detached)
                status = "removed"
            else:
                updated = {**item, **fields, "identity": context.binding(key)}
                check_project(workspace, key, fields, excluded)
                status = "unchanged" if updated == item else "updated"
                records[key] = updated
        changed = changed or status in ("registered", "updated", "removed")
        results.append({"path": key, "status": status})
    return {"total": len(records), "changed": changed, "results": results}


def save_index(context):
    data = context.encoded()
    with project_lock(context.workspace):
        publish(context.file, context.raw, data, root=context.workspace)


def maintain_index(workspace, args, excluded):
    if args.mode in ("register", "rescan"):
        payload = index_json(sys.stdin.read())
    for attempt in range(3):
        context = ProjectContext(workspace)
        paths = context.paths
        if args.mode == "index":
            return query_index(paths, context.records, args.paths)
        if args.mode == "remove":
            requests = {paths.key(args.paths[0]): (args.revision, {})}
        else:
            requests = changes(paths, args.mode, payload)
        result = merge_index(context, args.mode, requests, excluded)
        if not result["changed"]:
            return result
        try:
            save_index(context)
            return result
        except WriteConflict:
            if attempt == 2:
                raise
            time.sleep(0.05)


def history_action(workspace, args):
    context = ProjectContext(workspace)
    key = context.paths.key(args.paths[0])
    action = "migrate" if args.mode == "migrate" else args.action
    entry = context.entries.get(key)
    archives = context.archives(key)
    if args.archive is not None:
        require(args.archive in archives, "找不到指定的项目历史")
        entry = archives[args.archive]
    state = "archived" if args.archive else context.state(key)
    ref = storage(entry) if entry else key
    files, items = ([], {}) if state == "moved" else context.materials(ref)
    registered = not args.archive and key in context.records
    plan = dict(path=key, state=state, registered=registered, hasKnowledge=bool(files),
                experiences=len(items), bindings=sum(len(row["agents"]) for row in items.values()))
    if not action:
        return dict(plan, archives=list(archives))
    target = key
    if action == "migrate":
        target = context.paths.key(args.paths[1])
        require(key != target, "迁移路径相同")
        require(target not in context.entries and not any(row["path"] == target for row in context.history),
                "目标已有项目或历史，请先核实，不能自动合并")
        if target != ref:
            require(target not in context.owners and not any(context.materials(target)),
                    "目标已有历史资料，不能自动合并")
        plan["target"] = target
    if action != "fresh":
        require(state != "moved" and (entry or files or items), "没有可沿用的项目历史")
    stamp = fingerprint(workspace, target)
    plan["action"] = action
    plan["registeredAfter"] = registered and action != "fresh"
    token = revision([plan, entry, files, items, stamp, context.owners.get(key)])
    if args.confirm is None:
        return dict(plan, review=token)
    require(args.confirm == token, "项目或历史资料已变化，请重新核实")
    if entry and not registered:
        context.history.remove(entry)
    if action == "fresh":
        if state != "moved" and (entry or files or items):
            archived = dict(entry or {"path": key}, state="archived")
            context.history.append(archived)
        ref = PRIVATE_SCOPE + token
        require(not any(context.materials(ref)), "新知识入口已被占用")
    identity = {"stamp": stamp, "binding": token}
    if ref != target:
        identity["storage"] = ref
    if registered:
        del context.records[key]
    if plan["registeredAfter"]:
        context.records[target] = dict(entry, path=target, identity=identity)
    else:
        context.independent(target, identity)
    context.save()
    return dict(path=target, action=action, registered=target in context.records, changed=True)


def project_overview(workspace, args):
    key = stored_path(args.paths[0])
    validate_project_key(workspace, key)
    saving = args.mode == "save-overview"
    if saving:
        data = sys.stdin.buffer.read()
        require(data.decode("utf-8").strip(), "导览正文不能为空")

    # Read stdin before locking. Resolve ownership again inside the same lock as migration.
    with project_lock(workspace) if saving else nullcontext():
        context = ProjectContext(workspace)
        key = context.paths.key(key)
        overview = context.guide(key)
        if not saving and not args.for_update:
            return {"overview": overview}
        require(key in context.records, f"项目未登记：{key}")
        path = workspace / overview
        old = read(path, root=workspace)
        version = revision([key, context.records[key]["identity"], overview,
                            old.decode("utf-8") if old is not None else None])
        if not saving:
            return dict(overview=overview, exists=old is not None, revision=version)
        require(args.revision == version, "导览版本已变化，请先核实归属。仅正文变化时读取最新原文再合并。"
                                          "归属变化或不明时停用旧草稿。")
        if old != data:
            publish(path, old, data, root=workspace)
        return dict(overview=overview, changed=old != data)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="register 和 rescan 从标准输入读取 JSON，save-overview 读取 UTF-8 正文。")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("mode", choices=("scan", "inspect", "knowledge", "save-overview", "index", "register",
                                         "rescan", "remove", "history", "migrate"))
    parser.add_argument("paths", nargs="*", metavar="PATH", help="项目路径，index 可指定多个")
    parser.add_argument("--for-update", action="store_true", help="knowledge 同时返回导览版本")
    parser.add_argument("--revision", help="remove 使用项目版本，save-overview 使用导览版本")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--reuse", dest="action", action="store_const", const="reuse")
    choice.add_argument("--fresh", dest="action", action="store_const", const="fresh")
    parser.add_argument("--archive", help="迁移指定的历史资料")
    parser.add_argument("--confirm", help="历史操作预览返回的 review 值")
    args = parser.parse_intermixed_args()
    if (args.action and args.mode != "history") or (args.archive is not None and args.mode != "migrate"):
        parser.error("请核对历史操作参数")
    if args.confirm is not None and not (args.action or args.mode == "migrate"):
        parser.error("--confirm 仅用于沿用、隔离或迁移历史资料")
    if args.mode == "migrate" and len(args.paths) != 2:
        parser.error("请指定原项目路径和新路径")
    if args.for_update and args.mode != "knowledge":
        parser.error("--for-update 仅用于 knowledge")
    if args.revision is not None and args.mode not in ("remove", "save-overview"):
        parser.error("--revision 仅用于 remove 或 save-overview")
    if args.mode == "save-overview" and not args.revision:
        parser.error("请指定 knowledge --for-update 返回的 --revision")
    if args.mode in ("register", "rescan") and args.paths:
        parser.error("请通过标准输入提交项目数据")
    if args.mode in ("remove", "knowledge", "save-overview", "history") and not args.paths:
        parser.error("请指定索引中的项目路径")
    if args.mode not in ("index", "migrate") and len(args.paths) > 1:
        parser.error("此命令只接受一个目标路径")

    workspace = checked_directory(args.workspace)
    if under(workspace, SOURCE):
        raise ValueError("请指定用户工作空间根目录")
    if args.mode in ("register", "rescan", "remove", "save-overview") or args.confirm is not None:
        require(workspace == ROOT and SOURCE == workspace / "BeeCrew",
                "请从当前 BeeCrew 所属工作空间根目录执行写入，使用 --workspace .")
        validate()
    excluded = {SOURCE, workspace / "BeeCrew", workspace / ".beecrew"}
    if args.mode in ("knowledge", "save-overview"):
        result = project_overview(workspace, args)
    elif args.mode in ("scan", "inspect"):
        scope = scope_path(workspace, args.paths[0] if args.paths else ".", excluded)
        result = discover(workspace, scope, excluded, single=args.mode == "inspect")
    else:
        require(workspace.parent != workspace and not same_directory(workspace, Path.home().resolve()),
                "请使用独立工作空间维护项目索引")
        if args.mode in ("history", "migrate"):
            with project_lock(workspace) if args.confirm is not None else nullcontext():
                result = history_action(workspace, args)
        else:
            result = maintain_index(workspace, args, excluded)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
