"""Validate a review from stdin and render or publish the same data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import tempfile
import uuid

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SOURCE / "bootstrap/workspace"))
from project_context import index_json
from workspace import CONFIG, CREW, check, publish, require

RISKS = ("P0", "P1", "P2", "P3", "Suggestion")
GROUPS = {"confirmed": ("E1", "E2"), "conditional": ("E3",),
          "pending": ("E4",), "history": ("E1", "E2"), "suggestion": ("E2", "E3")}
ISSUE = dict(project="项目", module="模块", category="分类", file="文件", side="版本",
             symbol="符号", description="描述", trigger="触发条件", proof="证据",
             impact="影响", fix="修复建议", verify="验证建议", unknown="未确认条件")
CASE = dict(priority="优先级", change="关联变更", given="前置条件", steps="步骤",
            expected="预期", coverage="覆盖情况")


def nonempty(value):
    return isinstance(value, str) and value.strip()


def strings(data, fields):
    require(isinstance(data, dict), "object")
    for key in fields:
        require(nonempty(data.get(key)), key)


def records(data, key, fields, prefix):
    seen = set()
    for item in data[key]:
        strings(item, ["id", "title", *fields])
        code = item["id"]
        require(re.fullmatch(prefix + r"[1-9]\d*", code) and code not in seen, code)
        seen.add(code)
    return seen


def check_pages(data, stats):
    pages = data.get("pages")
    require(isinstance(pages, list) and pages, "缺少采集页统计")
    offset = 0
    for page in pages:
        strings(page, ["snapshot"])
        require(re.fullmatch("[0-9a-f]{64}", page["snapshot"]) and
                page["snapshot"] == pages[0]["snapshot"], "快照不一致")
        for field in ("records", "offset", "size", "files", "added", "deleted", "skipped"):
            require(type(page.get(field)) is int and page[field] >= 0, field)
        require(page["records"] == pages[0]["records"] and page["offset"] == offset and
                page["skipped"] <= page["files"] <= page["size"] <= 100 and
                (page["size"] or (not page["records"] and len(pages) == 1)), "摘要页不连续")
        require(page["files"] > page["skipped"] or not (page["added"] or page["deleted"]),
                "没有可统计的文件")
        require(type(page.get("limited")) is bool and
                (not page["limited"] or not data["complete"]), "采集有遗漏")
        offset += page["size"]
    require(offset == pages[0]["records"], "摘要页缺失")
    for field in ("files", "added", "deleted"):
        require(stats[field] == sum(p[field] for p in pages), f"采集统计不符 {field}")
    require(stats["skipped"] >= sum(p["skipped"] for p in pages), "跳过数不符")


def validate(data):
    strings(data, ["task", "project", "repo", "base", "target", "scope", "summary"])
    require(data.get("schemaVersion") == "1.0", "schemaVersion")
    for key in ("issues", "tests", "impact", "pending", "limits", "knowledge"):
        require(isinstance(data.get(key), list), key)
        if key not in ("issues", "tests"):
            require(all(map(nonempty, data[key])), key)
    require(type(data.get("complete")) is bool and (data["complete"] or data["limits"]), "complete/limits")
    stats = data.get("stats")
    require(isinstance(stats, dict), "stats")
    for key in ("files", "added", "deleted", "skipped"):
        require(type(stats.get(key)) is int and stats[key] >= 0, key)
    require(stats["skipped"] <= stats["files"] and
            (not stats["skipped"] or not data["complete"]), "skipped")
    check_pages(data, stats)
    if not stats["files"]:
        require(not data["issues"], "无变更不能列变更问题")
    if "noTestsReason" in data or (stats["files"] and not data["tests"]):
        strings(data, ["noTestsReason"])
    ids = records(data, "issues", ISSUE, "R")
    for issue in data["issues"]:
        strings(issue, ["risk", "evidence", "group"])
        require(issue["project"] == data["project"], "project")
        require(issue["side"] in ("base", "target"), "side")
        require(type(issue.get("line")) is int and issue["line"] > 0, "line")
        require(issue["risk"] in RISKS and (issue["risk"] == "Suggestion") ==
                (issue["group"] == "suggestion"), "risk")
        require(issue["evidence"] in GROUPS.get(issue["group"], ()), "group/evidence")
        if issue["evidence"] == "E1":
            strings(issue, ["source", "version"])
    records(data, "tests", CASE, "T")
    for case in data["tests"]:
        links = case.get("issueIds")
        require(isinstance(links, list) and all(nonempty(i) and i in ids for i in links), "issueIds")
        require(len(links) == len(set(links)), "重复关联")
        require(case["priority"] in RISKS[:4], "priority")
    return data


def escaped(value):
    """Escape only for Markdown. Keep the original JSON unchanged."""
    if isinstance(value, str):
        line = " ".join(value.splitlines())
        return re.sub(r"([\\`*_{}\[\]()<>#!|~&])", r"\\\1", line)
    if isinstance(value, list):
        return [escaped(v) for v in value]
    if isinstance(value, dict):
        return {key: escaped(v) for key, v in value.items()}
    return value


def render(data):
    data = escaped(data)
    lines = ["# 代码审查报告", ""]

    def section(title, *items):
        lines.extend([f"## {title}", ""])
        lines.extend(f"- {item}" for item in items)
        lines.append("")

    def details(group):
        for issue in issues:
            if issue["group"] == group:
                lines.append("### {id} [{risk} / {evidence}] {title}".format(**issue))
                if issue["evidence"] == "E1":
                    lines.append("- 实测来源 {source}，版本 {version}".format(**issue))
                lines.append("- {file}:{line} ({side})".format(**issue))
                lines.extend(f"- {label}：{issue[k]}" for k, label in ISSUE.items()
                             if k not in ("file", "side"))
                lines.append("")

    issues = sorted(data["issues"], key=lambda item: RISKS.index(item["risk"]))
    counts = Counter(i["risk"] for i in issues if i["group"] == "confirmed")
    status = "已覆盖约定范围" if data["complete"] else "审查不完整，见限制"
    section("1. 审查结论", status, f"确认 {sum(counts.values())} 项" if counts else
            "已审范围内未发现明确问题，仍需验证")
    section("2. 审查范围与基线", data["task"], "{project} ({repo})".format(**data),
            "{base} → {target}".format(**data), data["scope"],
            "采集快照 " + data["pages"][0]["snapshot"])
    section("3. 变更统计", "{files} 个文件，已统计 +{added} / -{deleted} 行，跳过 {skipped} 个".format(**data["stats"]))
    section("4. 业务及实现概述", data["summary"])
    section("5. 影响范围分析", *(data["impact"] or ["暂无明确影响"]))
    section("6. 风险汇总", "已确认 " + "，".join(f"{r} {counts[r]}" for r in RISKS[:4]))
    section("7. 详细审查问题")
    details("confirmed")
    section("8. 条件风险与待核实事项", *data["pending"])
    for group, title in [("conditional", "条件风险"), ("pending", "待核实"),
                         ("history", "历史问题"), ("suggestion", "建议")]:
        if any(i["group"] == group for i in issues):
            lines.append(f"**{title}**\n")
            details(group)
    section("9. 测试覆盖与回归建议")
    if not data["tests"]:
        lines.append("- " + data.get("noTestsReason", "无变更") + "\n")
    for case in data["tests"]:
        lines.append("### {id} {title}".format(**case))
        lines.append("- 关联问题：" + (", ".join(case["issueIds"]) or "无"))
        lines.extend(f"- {label}：{case[k]}" for k, label in CASE.items())
        lines.append("")
    section("10. 知识更新建议", *(data["knowledge"] or ["无"]))
    section("11. 审查限制", *(data["limits"] or ["未额外声明"]))
    return "\n".join(lines)


def save(data, markdown):
    check(CONFIG)
    require(CREW.resolve() == SOURCE and CONFIG.is_file(), "请从已初始化工作空间根执行")
    folder = CONFIG.parent / "reviews" / uuid.uuid4().hex
    check(folder, directory=True)
    repo = Path(data["repo"])
    require(repo.is_absolute() and repo.is_dir() and repo.resolve() not in folder.parents,
            "仓库路径或报告位置")
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".pending-") as staging:
        draft = Path(staging)
        publish(draft / "review.json", None, json.dumps(data, ensure_ascii=False, indent=2).encode())
        publish(draft / "review.md", None, markdown.encode())
        check(folder, directory=True)
        draft.rename(folder)
    print(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["validate", "render", "save"])
    args = parser.parse_args()
    try:
        review = validate(index_json(sys.stdin.buffer.read().decode("utf-8")))
        json.dumps(review, allow_nan=False, ensure_ascii=False).encode("utf-8")
        if args.action == "validate":
            print("OK")
        elif args.action == "render":
            sys.stdout.write(render(review))
        else:
            save(review, render(review))
    except (ValueError, OSError, RecursionError) as error:
        sys.exit(str(error))
