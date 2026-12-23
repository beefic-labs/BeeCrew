# 从工作空间根采集

使用可信的本地 Git 和 Python 3.9+。先核实凭证位置，对项目特有敏感路径重复加 `--exclude 相对路径`，后续命令保留。以下命令的第一个位置参数为真实工作树根。项目在单仓子目录时，以项目索引路径核对归属，转换为仓库相对路径限制范围。模块名先映射到实际目录。

```sh
python3 -I BeeCrew/skills/code-review/scripts/changes.py apps/service
python3 -I BeeCrew/skills/code-review/scripts/changes.py apps/service --branch main --path src
python3 -I BeeCrew/skills/code-review/scripts/changes.py apps/service --branch main --path src --snapshot SNAPSHOT --file 'src/订单 服务.java'
```

- 默认 HEAD（首次提交前为空树）到工作树。staged、unstaged 独立标记，untracked 是未忽略的新文件。双层修改、抵消或提交前检查时用相同参数分别加 `--layer staged` 和 `--layer unstaged` 查看 HEAD 到索引、索引到工作树。最终范围只计一次，撤销的差异不算最终缺陷。
- 版本选项互斥。`--branch main` 比较唯一共同祖先到 HEAD。基准分支不明先问。`--commit REV` 比较首父到该提交，根提交从空树开始。`--last 3` 按首父回溯三次。`--range A B` 比较祖先 A 到 B 的净差异，不含 A。报告合并口径。excludedLocalPaths 表示另有本地变更路径，未并入提交。
- `--path` 可重复，按字面目录或文件筛选。先按元数据配对唯一同内容移动，再按任一端筛选。A/M/D/R 是增改删及移动。未暂存移动缺少新对象 ID，按增删路径统计，sameAsDeleted 只提示相同内容，结合符号验证移动。范围外的新文件、同内容多候选、改写后移动可能无法配对。directory 仅作模块线索。
- 摘要每页默认 40 项。把示例 SNAPSHOT 换成首页的 snapshot，续页和详情均传 `--snapshot`，按 next 加 `--offset` 直到 null。records 是候选记录数，cancelled 是已抵消的记录。仅单页有完整 total，多页汇总 page.files，包含跳过项，排除抵消项。单独检查 modes 变化。excludedLocalPaths 只统计元数据，可能含时间戳变化。为 null 时说明额外本地状态未知。
- 保留范围参数，用 `--file` 指定摘要中的 path，按文件自己的 next 字符偏移续取。拼接后按 @@ 的旧新起点分别累计删除、新增行，上下文两边都计。old/new 为占位名。提交上下文用已解析提交的普通文件 blob。元数据快照无法锁定工作树，核对 patchId，交付前用相同快照再查首页，漂移则从头采集。
- 文件按原始字节比较，换行转换可能造成噪声。gitlink 只列子模块引用，不进入内部仓库。warnings 提示特殊索引标记、稀疏检出或子模块盲区。遇 warnings、skip 或 page.limited 要说明遗漏，不能判定完整无变化。已知敏感路径不读正文。普通代码疑似含凭证时隐藏全文件，仍可能误判或漏判，不要展示或留存秘密。
- 链接、特殊文件、缺少安全打开能力、二进制、非 UTF-8 补丁和单侧超过 2 MiB 的文件遇 skip 时记录原因，不绕过。遇不可信配置、并发写入或采集异常停止相关读取。
