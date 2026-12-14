#!/usr/bin/env python3
"""Discover projects or resolve a project overview path without changing the workspace."""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import xml.etree.ElementTree as ET


EXCLUDED = {
    ".git", ".hg", ".svn", ".venv", ".cache", "node_modules", "vendor", "target", "build", "dist", "out",
    "coverage", "Pods", "DerivedData", "__pycache__", "venv", "venvs",
}
CONFIGS = (
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
    "settings.gradle.kts", "package.json", "pnpm-workspace.yaml", "pyproject.toml",
    "requirements.txt", "setup.py", "go.mod", "go.work", "Cargo.toml", "pubspec.yaml",
    "Package.swift", "oh-package.json5", "build-profile.json5", "CMakeLists.txt",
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
GUIDELINES = ("AGENTS.md", "CONTRIBUTING.md", "AGENTS.override.md", "CLAUDE.md", "GEMINI.md", ".codex",
              ".agents", ".claude", ".cursor", ".github/copilot-instructions.md")
DOC_ENTRIES = ("README.md", "README.rst", "README", "docs/README.md", "docs")
MAX_MANIFEST = 1024 * 1024


def allowed_name(name):
    return name not in EXCLUDED


def present(path, parent):
    for part in path.relative_to(parent).parts:
        parent /= part
        if parent.is_symlink():
            return False
    return path.is_file() or path.is_dir()


def read_manifest(path):
    # Read only bounded, regular, allowlisted manifests. Never execute build scripts.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MANIFEST:
        return ""
    with path.open("rb") as stream:
        data = stream.read(MAX_MANIFEST + 1)
    return data.decode("utf-8", errors="replace") if len(data) <= MAX_MANIFEST else ""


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


def section_list(source, heading, key):
    match = re.search(rf"(?ms)^\[{heading}\]\s*\n(.*?)(?=^\[|\Z)", source)
    array = re.search(rf"(?s)^ *{key}\s*=\s*\[([^\]]*)\]", match[1], re.M) if match else None
    return re.findall(r"""["']([^"']+)["']""", array[1]) if array else []


def declared_modules(manifests, package, pom, solutions):
    patterns = []
    if pom is not None:
        patterns.extend(node.text.strip() for node in pom.findall("modules/module") if node.text)
    workspaces = package.get("workspaces", [])
    if isinstance(workspaces, dict):
        workspaces = workspaces.get("packages", [])
    if isinstance(workspaces, list):
        patterns.extend(value for value in workspaces if isinstance(value, str))
    pnpm = re.search(r"(?m)^packages:\s*\n((?:[ \t]*-.*\n?)+)",
                     manifests.get("pnpm-workspace.yaml", ""))
    if pnpm:
        for line in pnpm[1].splitlines():
            patterns.append(line.partition("-")[2].split(" #", 1)[0].strip().strip("'\042"))
    go_work = manifests.get("go.work", "")
    patterns.extend(re.findall(r"(?m)^\s*use[ \t]+(\.[^\s]+)", go_work))
    block = re.search(r"(?ms)^use\s*\(\s*(.*?)^\)", go_work)
    if block:
        patterns.extend(re.findall(r"(?m)^\s*(\.[^\s]+)", block[1]))
    for solution in solutions:
        for relative in re.findall(r'"([^"]+\.(?:csproj|fsproj))"', solution):
            patterns.append(Path(relative.replace("\\", "/")).parent.as_posix())
    cargo = manifests.get("Cargo.toml", "")
    patterns.extend(section_list(cargo, "workspace", "members"))
    patterns.extend("!" + pattern for pattern in section_list(cargo, "workspace", "exclude"))
    for name in ("settings.gradle", "settings.gradle.kts"):
        for line in manifests.get(name, "").splitlines():
            if re.match(r"^\s*include(?:\s|\()", line):
                patterns.extend(value.lstrip(":").replace(":", "/")
                                for value in re.findall(r"""["']([^"']+)["']""", line))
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
    try:
        package = json.loads(manifests.get("package.json", "{}"))
    except ValueError:
        package = {}
    if not isinstance(package, dict):
        package = {}
    pom = xml_root(manifests.get("pom.xml", ""))
    patterns = declared_modules(
        manifests, package, pom,
        [read_manifest(folder / name) for name in dotnet if name.endswith(".sln")],
    )
    go_module = re.search(r"(?m)^module[ \t]+(\S+)", manifests.get("go.mod", ""))
    names = [
        package.get("name"),
        pom.findtext("artifactId") if pom is not None else None,
        go_module[1].strip('"').rstrip("/").split("/")[-1] if go_module else None,
    ]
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
    strong = bool(
        package.get("name") or package.get("scripts") or package.get("dependencies") or patterns
        or (pom is not None and pom.tag == "project" and pom.findtext("artifactId"))
        or re.search(r"(?m)^\[(?:project|tool\.poetry)\]", manifests.get("pyproject.toml", ""))
        or re.search(r"(?m)^\[(?:package|workspace)\]", manifests.get("Cargo.toml", ""))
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
            "workspaces" in package or {"pnpm-workspace.yaml", "go.work"} & files
            or re.search(r"(?m)^\[workspace\]", manifests.get("Cargo.toml", ""))
        ) else "多模块项目"
    return {
        "name": name,
        "git": git,
        "type": kind,
        "languages": sorted(languages),
        "stack": sorted(stacks),
        "buildTools": sorted(tools),
        "modulePatterns": patterns,
        "guidelines": [entry for entry in GUIDELINES if present(folder / entry, folder)],
        "docs": [entry for entry in DOC_ENTRIES if present(folder / entry, folder)],
        "evidence": evidence,
        "needsReview": not strong,
    }


def matches_module(relative, patterns):
    def matches(pattern):
        parts = relative.parts
        components = Path(pattern).parts
        return len(parts) == len(components) and all(
            fnmatch.fnmatchcase(part, glob) for part, glob in zip(parts, components)
        )

    included = any(matches(pattern) for pattern in patterns if not pattern.startswith("!"))
    excluded = any(matches(pattern[1:]) for pattern in patterns if pattern.startswith("!"))
    return included and not excluded


def project_path(path, workspace):
    if path.is_relative_to(workspace):
        return path.relative_to(workspace).as_posix()
    return str(path)


def discover(workspace, scope, excluded, single):
    candidates = {}
    results = []
    issues = []

    def report(path, error):
        issues.append({"path": project_path(path, workspace), "reason": str(error)})

    def inspect_folder(folder, children):
        try:
            return inspect(folder, sorted(children), git_marker(folder))
        except OSError as error:
            report(folder, error)
            return None

    # Ancestors supply module evidence without widening the result scope.
    for folder in reversed(scope.parents):
        if folder == Path(folder.anchor):
            continue
        if scope.is_relative_to(workspace) and not folder.is_relative_to(workspace):
            continue
        try:
            facts = inspect_folder(folder, (item.name for item in folder.iterdir()
                                            if not item.is_symlink()))
        except OSError as error:
            report(folder, error)
            continue
        if facts:
            candidates[folder] = facts

    for name, dirs, files in os.walk(scope, onerror=lambda error: report(
            Path(error.filename or scope), error)):
        folder = Path(name)
        dirs[:] = sorted(name for name in dirs if allowed_name(name)
                         and folder / name not in excluded and not (folder / name).is_symlink())
        children = dirs + [name for name in files if allowed_name(name)
                           and not (folder / name).is_symlink()]
        facts = inspect_folder(folder, children)
        if facts:
            owner = None
            if not facts["git"]:
                for parent in folder.parents:
                    parent_facts = candidates.get(parent)
                    if not parent_facts:
                        continue
                    if matches_module(folder.relative_to(parent), parent_facts["modulePatterns"]):
                        owner = parent
                        break
                    if parent_facts["git"]:
                        break
            facts["path"] = project_path(folder, workspace)
            facts["moduleOwner"] = project_path(owner, workspace) if owner else None
            candidates[folder] = facts
            results.append(facts)
        if single:
            break
    return {"scope": project_path(scope, workspace), "candidates": results, "issues": issues}


def scope_path(workspace, value, excluded):
    path = Path(value)
    target = (workspace / path).resolve(strict=True)
    if any(target.is_relative_to(root) for root in excluded):
        raise ValueError(f"扫描目标与 BeeCrew 资产范围冲突: {target}")
    parts = target.relative_to(workspace).parts if target.is_relative_to(workspace) else target.parts
    if not target.is_dir() or target == Path(target.anchor) or any(not allowed_name(part) for part in parts):
        raise ValueError(f"扫描目标不是可扫描的项目目录: {target}")
    return target


def overview_path(workspace, identity):
    """Map the canonical project index path without requiring the source to exist."""
    path = Path(identity)
    if not identity or ".." in path.parts or path.as_posix() != identity:
        raise ValueError(f"项目路径未规范化: {identity}")
    if path.is_absolute():
        if path.is_relative_to(workspace):
            raise ValueError("工作空间内的项目请使用索引相对路径")
        parts = ["_external", hashlib.sha256(identity.encode("utf-8")).hexdigest()]
    else:
        parts = list(path.parts)
        # Escape the whole family so _external and __external cannot alias.
        if parts and re.fullmatch("_+external", parts[0], re.I):
            parts[0] = "_" + parts[0]
    overview = workspace.joinpath(".beecrew", "knowledge", "projects", *parts, "overview.md")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("mode", choices=("scan", "inspect", "knowledge"))
    parser.add_argument("target", nargs="?")
    args = parser.parse_args()

    workspace = args.workspace.resolve(strict=True)
    source = Path(__file__).resolve().parents[3]
    if not workspace.is_dir() or workspace.is_relative_to(source):
        raise ValueError("请指定用户工作空间根目录")
    if args.mode == "knowledge":
        if not args.target:
            parser.error("请指定索引中的项目路径")
        result = {"overview": overview_path(workspace, args.target)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    excluded = {source, workspace / "BeeCrew", workspace / ".beecrew"}
    excluded.update(path.resolve() for path in tuple(excluded))
    scope = scope_path(workspace, args.target if args.target is not None else ".", excluded)
    result = discover(workspace, scope, excluded, single=args.mode == "inspect")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
