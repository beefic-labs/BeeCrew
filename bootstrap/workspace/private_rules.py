"""Private, reviewed role rules. Markdown holds the text, metadata tracks provenance."""
import hashlib
import json
import re

from workspace import ROOT, definition, publish, read, require, source_path
from project_context import index_json, role_metadata

BASE = ROOT / ".beecrew"
STORE = BASE / "learning.json"
ROLES = BASE / "agents"
FORMAT = ROLES / ".version"
JOURNAL = BASE / "rule-write.json"
NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
HASH = r"[a-f0-9]{64}"
TARGET = re.compile(rf"learning\.json|agents/{NAME}/(?:rules\.md|metadata\.json)|projects/{HASH}/agents/{NAME}\.md")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def compact(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def role_version(name):
    path = source_path("agent", name)
    raw = read(path)
    require(raw, f"角色不可用：{name}")
    fields, body = definition(path, name, full=True, raw=raw)
    # Version 1 bound the entire file. Accept the exact pre-delegation source too.
    legacy = raw
    if "delegation" in fields:
        legacy = re.sub(rb"(?m)^delegation:[^\n]*\n", b"", raw, count=1)
    return digest(raw), digest(body.encode()), digest(legacy)


def document(name, ref):
    if ref is None:
        return ROLES / name / "rules.md"
    return BASE / "projects" / digest(ref.encode()) / "agents" / (name + ".md")


def markdown(name, rows):
    return (f"# {name} 私有增强\n\n" + "".join(f"- {rule}\n" for rule in rows)).encode()


def check_ready():
    require(read(JOURNAL) is None, "上次规则写入未完成，请重试同步")


def migrated():
    check_ready()
    marker = read(FORMAT)
    require(marker in (None, b"2\n"), "私有增强版本异常，请核对")
    return marker is not None


def finish_write(raw):
    # Replay only known private targets, and only from the exact recorded preimage.
    writes = index_json(raw)
    require(isinstance(writes, dict) and writes, "规则写入记录异常")
    # The migration source remains intact until every generated file is in place.
    for rel in sorted(writes, key=lambda target: target == "learning.json"):
        change = writes[rel]
        require(TARGET.fullmatch(rel) and isinstance(change, list) and len(change) == 2, "规则写入目标异常")
        before, after = change
        require((before is None or isinstance(before, str) and re.fullmatch(HASH, before))
                and (isinstance(after, str) or after is None and rel.endswith(".md")), "规则写入记录异常")
        path = BASE / rel
        old = read(path)
        data = after.encode() if after is not None else None
        if old == data:
            continue
        require((digest(old) if old is not None else None) == before, f"写入前已变化：{path}")
        if data is None:
            path.unlink()
        else:
            publish(path, old, data)
    require(read(JOURNAL) == raw, "规则写入记录已变化")
    JOURNAL.unlink()


def recover():
    raw = read(JOURNAL)
    if raw is not None:
        finish_write(raw)


class RuleFiles:
    """Snapshot for a single operation. Writers commit under the project lock."""

    def __init__(self):
        check_ready()
        self.files = {}
        self.versions = {}
        self.bodies = {}

    def version(self, name):
        if name not in self.versions:
            try:
                self.versions[name] = role_version(name)
            except (OSError, ValueError):
                self.versions[name] = (None, None, None)
        return self.versions[name]

    def read(self, path):
        if path not in self.files:
            self.files[path] = read(path)
        return self.files[path]

    def load(self, items, *, name=None, scopes=None):
        for role, raw, entries in role_metadata(ROOT, name):
            self.files[ROLES / role / "metadata.json"] = raw
            current, body, legacy = self.version(role)
            groups = {}
            for uid, entry in sorted(entries.items()):
                ref = entry["project"]
                if scopes is None or ref in scopes:
                    groups.setdefault(ref, []).append((uid, entry))
            for ref, group in groups.items():
                active = [entry for uid, entry in group if "pending" not in entry]
                lines = []
                if active:
                    data = self.read(document(role, ref))
                    require(data, "私有增强文件缺失")
                    lines = [line[2:] for line in data.decode().splitlines()[2:]]
                    require(len(lines) == len(active) and data == markdown(role, lines), "私有增强文件格式已变化")
                texts = iter(lines)
                for uid, entry in group:
                    text = entry["pending"] if "pending" in entry else next(texts)
                    require(isinstance(text, str) and text.isprintable() and digest(text.encode()) == entry["hash"],
                            "私有增强已手改，请核对并通过学习流程维护")
                    rev = entry["revision"]
                    if entry.get("body"):
                        self.bodies[role, uid] = entry["body"]
                    if current and (entry.get("body") == body or rev in (current, legacy)):
                        rev = current
                    if uid in items:
                        row = items[uid]
                        require(row["agents"] and role not in row["agents"]
                                and (row["project"], row["key"], row["rule"]) == (ref, entry["key"], text),
                                "经验与私有增强冲突")
                    else:
                        row = items[uid] = dict(project=ref, key=entry["key"], rule=text, agents={})
                    row["agents"][role] = rev
        check_ready()

    def render(self, items):
        roles, docs = {}, {}
        for uid, item in sorted(items.items()):
            for name, rev in item["agents"].items():
                current, body, legacy = self.version(name)
                text = item["rule"]
                ref = item["project"]
                entry = dict(key=item["key"], project=ref, hash=digest(text.encode()), revision=rev)
                if rev in (current, legacy):
                    entry.update(body=body, revision=current)
                    docs.setdefault((name, ref), []).append(text)
                else:
                    if (name, uid) in self.bodies:
                        entry["body"] = self.bodies[name, uid]
                    entry["pending"] = text
                roles.setdefault(name, {})[uid] = entry
        result = {document(name, ref): markdown(name, lines) for (name, ref), lines in docs.items()}
        for path in self.files:
            if path.name == "metadata.json":
                roles.setdefault(path.parent.name, {})
        for name, entries in roles.items():
            result[ROLES / name / "metadata.json"] = compact(dict(version=1, items=entries))
        return result

    def commit(self, items, old_store, new_store):
        initialized = migrated()
        # Binding an existing rule to a new role can leave every old file unchanged.
        # Check the set of metadata files under the lock as well as their contents.
        require(all(ROLES / role / "metadata.json" in self.files for role, _, _ in role_metadata(ROOT)),
                "角色绑定已变化，请重新核实")
        targets = self.render(items)
        for path in self.files:
            if path.suffix == ".md":
                targets.setdefault(path, None)
        self.files[STORE] = old_store
        targets[STORE] = new_store
        writes = {}
        for path, data in targets.items():
            old = self.files.get(path)
            require(read(path) == old, f"写入前已变化或存在未托管文件：{path}")
            if old != data:
                writes[path.relative_to(BASE).as_posix()] = [
                    digest(old) if old is not None else None, data.decode() if data is not None else None]
        if writes:
            if len(writes) == 1 and "learning.json" in writes:
                publish(STORE, old_store, new_store)
            else:
                raw = compact(writes)
                publish(JOURNAL, None, raw)
                finish_write(raw)
        if not initialized:
            publish(FORMAT, None, b"2\n")
        return len(writes)
