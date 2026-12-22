"""Check BeeCrew's tracked branch and fast-forward a confirmed revision."""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from workspace import CREW, ROOT, DEFAULT_UPDATE_DAYS, CONFIG, publish, read, require, validate

STATE = ROOT / ".beecrew/update-state.json"


def run_git(*args, timeout=30):
    return subprocess.run(
        ["git", *args], cwd=CREW, capture_output=True, timeout=timeout,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https:file"),
    )


def git(*args, timeout=30):
    result = run_git(*args, timeout=timeout)
    # Remote errors may contain credentials.
    require(result.returncode == 0, f"git {args[0]} 失败，请核对分支、HTTPS 访问和本地仓库状态")
    return result.stdout.decode("utf-8", errors="replace").rstrip("\n")


def tracking():
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == CREW, "需要独立的 BeeCrew Git 克隆")
    branch = git("symbolic-ref", "--short", "HEAD")
    remote = git("config", "--get", f"branch.{branch}.remote")
    ref = git("config", "--get", f"branch.{branch}.merge")
    require(remote != "." and not remote.startswith("-") and ref.startswith("refs/heads/"),
            "需要跟踪远程分支")
    url = git("remote", "get-url", remote)
    if url.startswith("git@github.com:"):
        url = "https://github.com/" + url.split(":", 1)[1]
    require(url.startswith(("https://", "file://")) or Path(url).is_absolute(),
            "请使用 HTTPS 或本地仓库")
    return branch, ref, url, git("rev-parse", "HEAD")


def remote_head(url, ref, timeout=30):
    target, found = git("ls-remote", "--exit-code", "--refs", "--", url, ref, timeout=timeout).split("\t")
    require(found == ref and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", target), "远端版本异常")
    return target


def interval_days():
    raw = read(CONFIG)
    config = json.loads(raw) if raw is not None else {}
    require(isinstance(config, dict), "config.json 应为 JSON 对象")
    update = config.get("update", {})
    require(isinstance(update, dict), "update 应为 JSON 对象")
    days = update.get("intervalDays", DEFAULT_UPDATE_DAYS)
    require(type(days) is int and days >= 0, "update.intervalDays 须为非负整数")
    return days


def load_state():
    raw = read(STATE)
    state = json.loads(raw) if raw is not None else {}
    require(isinstance(state, dict) and type(state.get("checkedAt", 0)) is int
            and type(state.get("notifiedAt", 0)) is int
            and type(state.get("attemptedAt", 0)) is int, "检查记录异常")
    return raw, state


def save_state(old, state):
    publish(STATE, old, (json.dumps(state) + "\n").encode())


def notice(state):
    return (f"BeeCrew 远端版本不同，任务结束时询问是否更新："
            f"{state['branch']} → {state['ref']}  {state['head']} → {state['target']}")


def automatic_check():
    # Only a prepared workspace participates. Never delay the caller for network I/O.
    try:
        if not (CREW / ".git").exists() or not CONFIG.exists():
            return
        days = interval_days()
        if not days:
            return
        old, state = load_state()
        now = int(time.time())
        if state.pop("pending", False):
            message = notice(state)
            state["notifiedAt"] = now
            save_state(old, state)
            if git("rev-parse", "HEAD", timeout=2) == state["head"]:
                print(message)
            return
        if "checkedAt" in state and 0 <= now - state.get("notifiedAt", state["checkedAt"]) < days * 86400:
            return
        # Coalesce consecutive commands and back off for an hour after failure.
        if 0 <= now - state.get("attemptedAt", 0) < 3600:
            return
        state["attemptedAt"] = now
        save_state(old, state)
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "background", str(now)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
        pass


def check_update(force=False, attempt=None):
    days = interval_days()
    if not force and not days:
        print("已关闭自动检查")
        return
    if not (CREW / ".git").exists():
        print("非 Git 安装，跳过更新")
        return
    old, state = load_state()
    if attempt is not None and state.get("attemptedAt") != attempt:
        return
    now = int(time.time())
    if old is not None and not force:
        if "checkedAt" in state and 0 <= now - state["checkedAt"] < days * 86400:
            print("未到检查时间")
            return
    branch, ref, url, head = tracking()
    target = remote_head(url, ref, timeout=10 if attempt else 30)
    state = dict(checkedAt=now, branch=branch, ref=ref, head=head, target=target)
    if head == target:
        message = "已是最新版本"
    elif run_git("merge-base", "--is-ancestor", target, head).returncode == 0:
        message = "本地已包含远端版本"
    else:
        message = notice(state)
        if attempt is not None:
            state["pending"] = True
    save_state(old, state)
    print(message)


def apply_update(target, reviewed):
    state = json.loads(read(STATE) or b"{}")
    branch, ref, url, head = tracking()
    require(isinstance(state, dict) and head != target and
            dict(branch=branch, ref=ref, head=head, target=target).items() <= state.items(),
            "版本或分支与检查结果不符，请重新检查")
    require(not git("status", "--porcelain", "--untracked-files=normal"), "请先处理 BeeCrew 本地修改")
    if reviewed is None:
        git("fetch", "--no-tags", "--no-recurse-submodules", "--", url, ref, timeout=180)
        current = git("rev-parse", "FETCH_HEAD")
    else:
        require(reviewed == head and run_git("rev-parse", "--verify", "FETCH_HEAD").stdout.strip() == target.encode(),
                "请先拉取并复核当前版本到目标版本的变更")
        current = remote_head(url, ref)
    require(current == target, "远端已变化，请重新检查并确认")
    require(run_git("merge-base", "--is-ancestor", head, target).returncode == 0, "本地领先或分支分叉，无法快进")
    require(not git("ls-tree", "--name-only", target, "--", "custom", "AGENTS.md"),
            "目标版本占用私有路径")
    if reviewed is None:
        print(git("diff", "--stat", head, target))
        print(f"已拉取，尚未快进。请复核变更和迁移说明：\n"
              f"git -C BeeCrew diff {head} {target} -- bootstrap agents skills\n"
              f"复核通过后，原命令追加 --reviewed {head}")
        return
    require(git("rev-parse", "HEAD") == head and git("symbolic-ref", "--short", "HEAD") == branch
            and not git("status", "--porcelain"), "本地状态已变化")
    git("merge", "--ff-only", "--no-overwrite-ignore", target)
    require(git("rev-parse", "HEAD") == target, "请核对更新结果")
    print(f"已快进到 {target}，请按 bootstrap/update/README.md 继续初始化和同步。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("--force", action="store_true")
    commands.add_parser("automatic", help="按周期调度后台检查或显示已有提醒")
    commands.add_parser("background").add_argument("attempt", type=int)
    apply = commands.add_parser("apply", help="拉取目标版本，复核后快进")
    apply.add_argument("target", help="用户已确认的完整远端提交号")
    apply.add_argument("--reviewed", metavar="HEAD", help="复核通过后传入复核时的原提交号")
    args = parser.parse_args()
    try:
        validate()
        if args.command == "check":
            check_update(args.force)
        elif args.command == "automatic":
            automatic_check()
        elif args.command == "background":
            check_update(attempt=args.attempt)
        else:
            apply_update(args.target, args.reviewed)
    except subprocess.TimeoutExpired:
        parser.exit(1, "Git 操作超时，请核对本地状态后重试\n")
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"更新流程未完成：{error}\n")
