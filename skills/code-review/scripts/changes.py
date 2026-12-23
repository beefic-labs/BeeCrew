"""Read Git metadata first. Compare bounded, regular files outside the target repo."""
import argparse
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from sensitive import SOURCE, sensitive_content
except ImportError as exc:
    sys.exit(f"缺少或无法加载模块 {exc.name}，请检查 BeeCrew 安装")

LIMIT = 2 * 1024 * 1024
PRIVATE = re.compile(
    r"(^|[./_-])(id_(rsa|dsa|ecdsa|ed25519)|keystore|passwd)([./_-]|$)|"
    r"(^|/)(service[._-]?account|application[._-]prod(uction)?)([./_-]|$)|"
    r"(^|/)\.(env|envrc|yarnrc|htpasswd|git|beecrew|ssh|aws|gnupg|netrc|npmrc|pypirc|docker|kube|auth|vault|config/gcloud)([./_-]|$)|"
    r"\.(pem|key|p12|pfx|jks|kdbx|gpg|pgpass|der|pkcs12)$", re.I)
SECRET_NAME = re.compile(r"(^|[./_-])(credentials?|secrets?|passwords?|tokens?|private[._-]?key|api[._-]?key)([./_-]|$)", re.I)
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0",
           GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1",
           GIT_TERMINAL_PROMPT="0", LC_ALL="C")


def git(*args, cwd=None, codes=(0,), output=subprocess.PIPE):
    command = ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c",
               "core.hooksPath=" + os.devnull, "-c", "core.untrackedCache=false",
               "-c", "core.attributesFile=" + os.devnull, *args]
    try:
        result = subprocess.run(command, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.PIPE, timeout=60)
    except subprocess.TimeoutExpired:
        raise ValueError(f"Git {args[0]} 超时") from None
    if result.returncode not in codes:
        # Only emit known categories. Git diagnostics may contain paths or credentials.
        reasons = [(b"permission denied", "缺少权限"), (b"dubious ownership", "仓库所有权异常"),
                   (b"not a git repository", "不是 Git 仓库"), (b"unknown option", "Git 参数不兼容"),
                   (b"needed a single revision", "版本不存在或不唯一"),
                   (b"bad object", "对象缺失或损坏"), (b"corrupt", "仓库数据损坏"),
                   (b"could not get object info", "对象信息不可用")]
        reason = next((msg for marker, msg in reasons if marker in result.stderr.lower()),
                      "请核实共同基线和祖先关系" if args[0] == "merge-base" else "请检查本地仓库和配置")
        raise ValueError(f"Git {args[0]} 失败 ({result.returncode})，{reason}")
    return result.stdout


def resolve(ref):
    if not ref or ref.startswith("-") or ":" in ref or ".." in ref or "@{" in ref:
        raise ValueError("请指定单一提交或引用")
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def ancestor(target, count):
    if count < 1:
        raise ValueError("提交数必须为正")
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ValueError("浅克隆无法保证首父历史完整")
    history = git("rev-list", "--first-parent", f"--max-count={count+1}", target).splitlines()
    if len(history) < count:
        raise ValueError("提交数超过历史长度")
    return history[count].decode() if len(history) > count else None


def head(branch):
    if branch:
        refs = git("for-each-ref", "--format=%(refname)", branch).splitlines()
        if branch.encode() not in refs:
            return None
    return resolve("HEAD")


def branch_ref(name):
    if not name or name.startswith("-"):
        raise ValueError("请指定分支")
    refs = {}
    for line in git("for-each-ref", "--format=%(refname) %(objectname) %(symref)",
                    "refs/heads/", "refs/remotes/").decode().splitlines():
        ref, oid, link = line.split(" ", 2)
        if not link:
            refs[ref] = oid
    if name.startswith("refs/"):
        candidates = [name] if name in refs else []
    else:
        candidates = [prefix + name for prefix in ("refs/heads/", "refs/remotes/") if prefix + name in refs]
        if not candidates:
            candidates = [r for r in refs if r.startswith("refs/remotes/") and r.split("/", 3)[-1] == name]
    if not candidates:
        raise ValueError("本地或远程跟踪分支不存在")
    if len(candidates) != 1:
        raise ValueError("分支有歧义，请指定完整 refs/heads/ 或 refs/remotes/ 引用")
    ref = candidates[0]
    return ref, refs[ref]


def scope(args, branch):
    if args.commit is not None:
        target = resolve(args.commit)
        return ancestor(target, 1), target
    if args.interval:
        base, target = map(resolve, args.interval)
        git("merge-base", "--is-ancestor", base, target)
        return base, target
    if args.last is not None:
        target = resolve("HEAD")
        return ancestor(target, args.last), target
    if args.branch is not None:
        args.base_ref, args.base_tip = branch_ref(args.branch)
        if args.target_branch is not None:
            args.target_ref, target = branch_ref(args.target_branch)
        else:
            args.target_ref, target = branch or "HEAD", resolve("HEAD")
        bases = git("merge-base", "--all", args.base_tip, target, codes=(0, 1)).splitlines()
        if not bases:
            raise ValueError("分支没有共同基线，请核实本地历史是否完整")
        if len(bases) != 1:
            raise ValueError("共同基线不唯一")
        return bases[0].decode(), target
    return head(branch), "WORKTREE"


def safe(path):
    if (not path or PureWindowsPath(path).drive or path.startswith(("/", "\\")) or
            any(p in ("", ".", "..") for p in re.split(r"[/\\]", path))):
        raise ValueError("仅接受仓库内相对路径")


def selected(path, paths):
    return any(path == p or path.startswith(p + "/") for p in paths) or not paths


def raw(*args):
    records = git(*args, "--raw", "-z", "--no-abbrev", "--no-renames", "--no-ext-diff",
                  "--no-textconv", "--ignore-submodules=dirty", "--").split(b"\0")[:-1]
    if len(records) % 2:
        raise ValueError("Git 记录不完整")
    result = {}
    for meta, name in zip(records[::2], records[1::2]):
        a, b, old, new, status = meta[1:].decode().split()
        path = os.fsdecode(name)
        safe(path)
        if status == "U" or path in result:
            raise ValueError("存在未解决的索引冲突")
        result[path] = (None if a == "000000" else (a, old),
                        None if b == "000000" else (b, new))
    return result


def local(base):
    if git("config", "--name-only", "--get-regexp", r"^filter\..*\.(clean|process)$", codes=(0, 1)):
        raise ValueError("仓库配置了外部转换程序，停止采集")
    staged = raw("diff", "--cached", *([base] if base else []), "--ita-invisible-in-index")
    dirty = raw("diff-files", "--ita-invisible-in-index")
    for name in git("ls-files", "-z", "--others", "--exclude-standard").split(b"\0")[:-1]:
        path = os.fsdecode(name).rstrip("/")
        safe(path)
        dirty[path] = (None, ("work", ""))
    combined = dict(staged)
    for path, (before, after) in dirty.items():
        combined[path] = (staged[path][0] if path in staged else before, after)
    return staged, dirty, combined


def blind_spots(paths):
    counts = {"特殊索引标记": 0, "子模块内部未审查": 0}
    for record in git("ls-files", "-v", "--stage", "-z").split(b"\0")[:-1]:
        meta, name = record.split(b"\t", 1)
        if selected(os.fsdecode(name), paths):
            if meta[:1].islower() or meta.startswith(b"S "):
                counts["特殊索引标记"] += 1
            if meta[2:8] == b"160000":
                counts["子模块内部未审查"] += 1
    warnings = [f"{key} {n} 项" for key, n in counts.items() if n]
    if git("config", "--bool", "core.sparseCheckout", codes=(0, 1)).strip() == b"true":
        warnings.append("稀疏检出，工作树可能不完整")
    return warnings


def private(path, excludes):
    if PRIVATE.search(path) or (excludes and selected(path, excludes)):
        return True
    # A source file such as Token.java can be ordinary business logic.
    check_name = path.rpartition("/")[0] if SOURCE.search(path) else path
    return bool(SECRET_NAME.search(check_name))


def identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def working_file(path, expected=None):
    """Pin parent directories and verify identity before and after a bounded read."""
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        return None, "当前系统缺少安全打开能力"
    with ExitStack() as stack:
        parent = None
        for part in Path(path).parts[:-1]:
            info = os.stat(part, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                return None, "链接或特殊目录"
            parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
            if not os.path.samestat(info, os.fstat(parent)):
                raise ValueError("目录在采集期间变化")
        name = Path(path).name
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        stamp = identity(info)
        if expected is None:
            return stamp, None
        if stamp != expected:
            raise ValueError("工作树快照已变化")
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return None, "链接或特殊文件"
        if info.st_size > LIMIT:
            return None, "超过 2 MiB"
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if identity(os.fstat(fd)) != stamp:
                raise ValueError("打开时文件身份变化")
            data = stream.read(LIMIT + 1)
            if len(data) != info.st_size or identity(os.fstat(fd)) != stamp:
                raise ValueError("读取期间文件变化")
        return data, None


def read_side(path, entry, excludes, stamps):
    if private(path, excludes):
        return None, "敏感或排除路径"
    if not entry:
        return b"", None
    mode, oid = entry
    if mode == "160000":
        return None, "子模块引用"
    if mode not in ("100644", "100755", "work"):
        return None, "链接或特殊对象"
    if not oid.strip("0"):
        stamp, reason = stamps[path]
        if reason:
            return None, reason
        data, reason = working_file(path, stamp)
        if reason:
            return None, reason
    else:
        if int(git("cat-file", "-s", oid)) > LIMIT:
            return None, "超过 2 MiB"
        data = git("cat-file", "blob", oid)
    if b"\0" in data:
        return None, "二进制"
    if sensitive_content(data, "source" if SOURCE.search(path) else "config"):
        return None, "疑似凭证，已隐藏整个文件"
    return data, None


def compare(before, after, args):
    if before == after:
        return {"patch": "", "next": None} if args.file else {"added": 0, "deleted": 0}
    if not args.file and (not before or not after):
        def lines(data):
            return data.count(b"\n") + int(bool(data) and not data.endswith(b"\n"))
        return {"added": lines(after), "deleted": lines(before)}
    with tempfile.TemporaryDirectory() as folder:
        for name, data in (("old", before), ("new", after)):
            Path(folder, name).write_bytes(data)
        command = ("diff", "--no-index", "--no-ext-diff", "--no-textconv")
        if not args.file:
            output = git(*command, "--numstat", "--", "old", "new", codes=(0, 1), cwd=folder)
            added, deleted, _ = output.split(b"\t", 2)
            return {"added": int(added), "deleted": int(deleted)}
        with tempfile.TemporaryFile(dir=folder) as stream:
            git(*command, "-U3", "--", "old", "new", codes=(0, 1), cwd=folder, output=stream)
            stream.seek(0)
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
            stream.seek(0)
            with io.TextIOWrapper(stream, encoding="utf-8", newline="") as text:
                try:
                    left = args.offset
                    while left:
                        chunk = text.read(min(left, 65536))
                        if not chunk:
                            raise ValueError("补丁偏移超出范围")
                        left -= len(chunk)
                    patch = text.read(args.chars)
                    more = bool(text.read(1))
                except UnicodeDecodeError:
                    return {"skip": "非 UTF-8"}
            return {"patch": patch, "patchId": digest.hexdigest(),
                    "next": args.offset + len(patch) if more else None}


def moves(changes, indexed, excludes):
    """Match unique object IDs before path filtering, without opening unrelated files."""
    removed, added = {}, {}
    for path, (a, b) in changes.items():
        if private(path, excludes) or bool(a) == bool(b):
            continue
        mode, oid = a or indexed.get(path, (None, b))[1] or b
        if mode.startswith("100") and oid.strip("0"):
            (removed if a else added).setdefault(oid, []).append(path)
    result = {}
    for oid in removed.keys() & added.keys():
        if len(removed[oid]) == len(added[oid]) == 1:
            old, new = removed[oid][0], added[oid][0]
            result[new] = old
            changes[new] = (changes.pop(old)[0], changes[new][1])
    # For an unstaged move the new object has no Git ID. Match only when its
    # contents are requested, leaving pagination and path counts unchanged.
    unmatched = {oid: names[0] for oid, names in removed.items()
                 if len(names) == 1 and oid not in added}
    return result, unmatched


def similar_moves(changes, renamed, args, stamps, result):
    """Compare authorized candidates. Detail needs only the two incident sets."""
    deleted, added = [], []
    outside = False
    for path, (a, b) in changes.items():
        if bool(a) == bool(b) or private(path, args.exclude):
            continue
        if (a or b)[0] not in ("100644", "100755", "work"):
            continue
        if not selected(path, args.path):
            outside = True
            continue
        (deleted if a else added).append(path)
    paths = deleted + added
    if outside and paths:
        result["moveNote"] = "仅在授权范围内判断移动，范围外的另一端可能未匹配"
    if not deleted or not added:
        return {}
    if len(paths) > 12 or len(deleted) * len(added) > 16:
        result["moveNote"] = "候选过多，未做相似度比较，未配对项按增删统计"
        return {}
    if args.file and args.file not in paths:
        return {}

    with tempfile.TemporaryDirectory() as folder:
        candidates = {}

        def candidate(path):
            if path not in candidates:
                a, b = changes[path]
                data, reason = read_side(path, a or b, args.exclude, stamps)
                name = str(len(candidates))
                if not reason and data:
                    sub = Path(folder, name)
                    sub.mkdir()
                    (sub / name).write_bytes(data)
                    candidates[path] = name
                else:
                    candidates[path] = None
            return candidates[path]

        matches = []

        def compare_pair(old, new):
            left, right = candidate(old), candidate(new)
            if left is None or right is None:
                return
            status = git("diff", "--no-index", "--name-status", "--no-ext-diff",
                         "--no-textconv", "-M70%", "--", left, right, cwd=folder, codes=(0, 1))
            if status.startswith(b"R"):
                matches.append((old, new, int(status[1:4])))

        for old in deleted:
            for new in added:
                if not args.file or args.file in (old, new):
                    compare_pair(old, new)
        # Check uniqueness on the opposite endpoint only when a single match exists.
        if args.file and len(matches) == 1:
            old, new, _ = matches[0]
            if args.file == old:
                for other in deleted:
                    if other != old:
                        compare_pair(other, new)
            else:
                for other in added:
                    if other != new:
                        compare_pair(old, other)

    scores = {}
    for old, new, score in matches:
        if sum(x == old or y == new for x, y, _ in matches) != 1:
            continue
        renamed[new] = old
        scores[new] = score
        changes[new] = (changes.pop(old)[0], changes[new][1])
    if len(scores) < (1 if args.file else min(len(deleted), len(added))):
        result["moveNote"] = "范围内有多候选、不可读取或相似度不足的移动，未配对项按增删统计"
    return scores


def snapshot_inputs(changes, indexed, renamed, args, result):
    """Keep exact cross-boundary pairs, before any content-based matching."""
    stamps = {}
    inputs = []
    for path, (a, b) in sorted(changes.items()):
        old = renamed.get(path)
        inside = selected(path, args.path)
        if not inside and not (old and selected(old, args.path)):
            continue
        inputs.append((path, old, a, b, indexed.get(path), indexed.get(old)))
        if not inside:
            continue
        if b and not b[1].strip("0") and b[0] != "160000" and not private(path, args.exclude):
            stamps[path] = working_file(path)
    state = [result["repo"], result["comparison"], args.path, args.exclude,
             inputs, stamps, result["warnings"]]
    snapshot = hashlib.sha256(json.dumps(state).encode()).hexdigest()
    if args.snapshot is not None and args.snapshot != snapshot:
        raise ValueError("范围或快照已变化，请从第一页重新采集")
    result["snapshot"] = snapshot
    return stamps


def collect(args):
    root = Path(args.repo).absolute()
    if any(p.is_symlink() for p in (root, *root.parents)) or (root / ".git").is_symlink():
        raise ValueError("请指定真实仓库目录")
    os.chdir(root)
    if Path(tempfile.gettempdir()).resolve().is_relative_to(Path.cwd()):
        raise ValueError("临时目录不能位于目标仓库中")
    if git("rev-parse", "--show-prefix") != b"\n" or not Path(".git").exists():
        raise ValueError("请指定工作树根目录")
    branch = git("symbolic-ref", "-q", "HEAD", codes=(0, 1)).decode().strip()
    base, target = scope(args, branch)
    work = target == "WORKTREE"
    result = dict(repo=str(Path.cwd()), project=Path.cwd().name, branch=branch or "detached",
                  base=base or "EMPTY", target=target, layer=args.layer, paths=args.path,
                  exclude=args.exclude, warnings=[])
    if args.branch is not None:
        result.update(baseRef=args.base_ref, baseTip=args.base_tip, targetRef=args.target_ref)
    if work:
        if args.layer == "staged":
            result["target"] = "INDEX"
        elif args.layer == "unstaged":
            result["base"] = "INDEX"
        result["head"] = base or "EMPTY"
        staged, dirty, final = local(base)
        changes = {"staged": staged, "unstaged": dirty, "final": final}[args.layer].copy()
        if args.layer != "staged":
            result["warnings"] = blind_spots(args.path)
    else:
        if args.layer != "final":
            raise ValueError("提交比较不支持暂存层")
        changes = raw("diff-tree", "-r", "--no-commit-id", *([base] if base else ["--root"]), target)
        try:
            result["excludedLocalPaths"] = len(local(head(branch))[2])
        except (OSError, ValueError, subprocess.SubprocessError):
            result.update(excludedLocalPaths=None, localWarning="额外工作树状态不可用，未计入提交")
    if not work:
        result["layer"] = "branch" if args.branch is not None else "commits"
    fields = ("base", "target", "layer", "baseRef", "baseTip", "targetRef", "head", "excludedLocalPaths")
    comparison = {key: result[key] for key in fields if key in result}
    result["comparison"] = comparison
    renamed, unmatched = moves(changes, staged if work and args.layer == "final" else {}, args.exclude)
    stamps = snapshot_inputs(changes, staged if work else {}, renamed, args, result)
    rows = []
    scores = similar_moves(changes, renamed, args, stamps, result)
    for path, (a, b) in sorted(changes.items()):
        old = renamed.get(path)
        if not selected(path, args.path) and not (old and selected(old, args.path)):
            continue
        row = dict(path=path, directory=str(Path(path).parent),
                   status="R" if old else "A" if not a else "D" if not b else "M",
                   modes=[a and a[0], b and b[0]])
        if old:
            row["from"] = old
            if path in scores:
                row["similarity"] = scores[path]
        if work:
            row.update(staged=path in staged or bool(old and old in staged),
                       unstaged=path in dirty or bool(old and old in dirty),
                       untracked=path in dirty and dirty[path][1] == ("work", ""))
        if private(path, args.exclude):
            row["skip"] = "敏感或排除路径"
        if any(side and side[0] == "160000" for side in (a, b)):
            row["gitlink"] = [side and side[1] for side in (a, b)]
        rows.append((row, a, b))
    count = len(rows)
    result["files"] = []
    if args.file:
        rows = [item for item in rows if args.file in (item[0]["path"], item[0].get("from"))]
        if not rows:
            raise ValueError("文件不在当前变更范围")
    else:
        result["records"] = count
        if args.offset > count:
            raise ValueError("摘要偏移超出范围")
        rows = rows[args.offset:args.offset + args.limit]
        end = args.offset + len(rows)
        result["next"] = end if end < count else None
    for row, a, b in rows:
        result["files"].append(row)
        if "skip" in row:
            continue
        path = row["path"]
        if "from" in row and not (selected(row["from"], args.path) and selected(path, args.path)):
            # Only metadata is authorized for the other endpoint.
            if a[1] == b[1]:
                row["contentChanged"] = False
                row.update(compare(b"", b"", args))
            else:
                row["skip"] = "移动一端在范围外，无法核实内容"
            continue
        before, why = read_side(row.get("from", path), a, args.exclude, stamps)
        if not why:
            after, why = read_side(path, b, args.exclude, stamps)
        if why:
            row["skip"] = why
            continue
        if row.get("from"):
            row["contentChanged"] = before != after
        if unmatched and not a and b and not b[1].strip("0"):
            algorithm = "sha256" if len(next(iter(unmatched))) == 64 else "sha1"
            oid = hashlib.new(algorithm, f"blob {len(after)}\0".encode() + after).hexdigest()
            if oid in unmatched:
                row["sameAsDeleted"] = unmatched[oid]
        if b and b[0] == "work" and path in stamps:
            row["modes"][1] = "100755" if stamps[path][0][2] & stat.S_IXUSR else "100644"
        if (not a and not b) or (a and b and not row.get("from")
                                 and row["modes"][0] == row["modes"][1] and before == after):
            row["status"] = "cancelled"
        row.update(compare(before, after, args))
    if not args.file:
        net = [r for r in result["files"] if r["status"] != "cancelled"]
        skipped = sum("skip" in r for r in net)
        result["total"] = len(net) if len(rows) == count else None
        result["page"] = dict(snapshot=result["snapshot"], comparison=comparison, offset=args.offset, records=count, size=len(rows),
                              files=len(net), skipped=skipped, added=sum(r.get("added", 0) for r in net),
                              deleted=sum(r.get("deleted", 0) for r in net),
                              limited=bool(result["warnings"] or skipped))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--branch")
    parser.add_argument("--target-branch")
    group.add_argument("--commit")
    group.add_argument("--range", dest="interval", nargs=2)
    group.add_argument("--last", type=int)
    parser.add_argument("--layer", choices=["final", "staged", "unstaged"], default="final")
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--snapshot")
    parser.add_argument("--file")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--chars", type=int, default=12000)
    args = parser.parse_args()
    if args.target_branch is not None and args.branch is None:
        parser.error("--target-branch 需要 --branch")
    if args.offset and not args.snapshot:
        parser.error("续页需要 --snapshot")
    if args.offset < 0 or not 1 <= args.limit <= 100 or not 1 <= args.chars <= 32000:
        parser.error("检查分页参数")
    for path in args.path + args.exclude + ([args.file] if args.file is not None else []):
        safe(path)
    print(json.dumps(collect(args), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
