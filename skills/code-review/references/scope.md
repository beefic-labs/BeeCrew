# 从工作空间根采集

使用可信的本地 Git 和 Python 3.9+。先核实凭证位置，对项目特有敏感路径重复加 `--exclude 相对路径`，后续命令保留。以下命令的第一个位置参数为真实工作树根。项目在单仓子目录时，以项目索引路径核对归属，转换为仓库相对路径限制范围。模块名先映射到实际目录。

```sh
python3 -I BeeCrew/skills/code-review/scripts/changes.py apps/service
python3 -I BeeCrew/skills/code-review/scripts/changes.py apps/service --branch main --path src
python3 -I BeeCrew/skills/code-review/scripts/changes.py apps/service --branch main --path src --snapshot SNAPSHOT --file 'src/订单 服务.java'
```

## 先按意图选范围

| 请求 | 比较范围 |
|---|---|
| 当前改动 | 默认 HEAD 到 WORKTREE，首次提交前从 EMPTY 开始 |
| 未提交代码 | 默认最终差异。双层、抵消或涉及交付时补查以下两层 |
| 提交前或已暂存 | `--layer staged`，HEAD 到 INDEX。按索引内容审查，不能用工作树代替 |
| 未暂存 | `--layer unstaged`，INDEX 到 WORKTREE，含未忽略的未跟踪文件 |
| 提测前 | 核实交付的分支、提交或本地层，无法确定时先问 |
| 分支 | `--branch main`，唯一共同祖先到 HEAD。比较其他目标分支加 `--target-branch work` |
| 指定提交 | `--commit REV` 从首父到提交，根提交从空树开始。`--last 3` 按首父回溯三次。`--range A B` 比较祖先 A 到 B 的净差异，不含 A |

staged、unstaged 独立标记。发现 cancelled 或双层记录时先判断是否影响提交。即使最终无净变化，也要提示仍有可能提交的内容，未提交审查分别读相关层再下结论。各层重新取首页，各自统计、引用实际版本，正式报告每份只用主比较层，补查结果另注或分开报告。分支、提交、最近次数和范围选项互斥。

分支名只查本地分支及本地已有远程跟踪引用，优先精确名，也可用 origin/main 或完整 refs/heads/main、refs/remotes/origin/main。多个候选先核实，不拉取。核对 comparison 的 baseRef、baseTip、共同基线 base、目标 target 和额外本地状态。提交上下文只看指定版本。

## 采集与限制

- `--path` 可重复，按字面目录或文件筛选。先按唯一对象标识配对，再按任一端筛选。A/M/D/R 表示增改删及移动。剩余增删先排除范围外、敏感及明确排除的路径，仅在范围内候选合计至多 12 个且至多 16 对时使用 Git 相似度检测，阈值 70%，双向唯一才配对。跨范围仅凭元数据确认纯移动，改写移动可能仅见一端或跳过正文。contentChanged 表示移动同时改写，similarity 为可用的相似度百分比。受限或歧义时按增删统计，说明 moveNote，sameAsDeleted 只作线索。可用旧或新路径查已配对文件。directory 仅作模块线索。
- 摘要每页默认 40 项。把示例 SNAPSHOT 换成首页的 snapshot，续页和详情均传 `--snapshot`，按 next 加 `--offset` 直到 null。摘要中的 records 是候选记录数，cancelled 是已抵消的记录。仅单页有完整 total，多页汇总 page.files，包含跳过项，排除抵消项。单独检查 modes 变化。excludedLocalPaths 只统计元数据，可能含时间戳变化。为 null 时说明额外本地状态未知。
- 保留范围参数，用 `--file` 指定摘要中的 path，按文件自己的 next 字符偏移续取。拼接后按 @@ 的旧新起点分别累计删除、新增行，上下文两边都计。old/new 为占位名。提交上下文用已解析提交的普通文件 blob。摘要和详情在相似度比较前核对范围内变更、相关索引和跨范围对象配对。未指定路径时核对全仓。提交比较保留 excludedLocalPaths 的一致性，计数变化需重采。暂存审查中的工作树标记和 sameAsDeleted 仅为即时提示，使用前重新核实，详情仅按需比较目标及影响其唯一性的候选。元数据快照无法锁定工作树，核对 patchId，交付前用相同快照再查首页，漂移则从头采集。
- 文件按原始字节比较，换行转换可能造成噪声。gitlink 只列子模块引用，不进入内部仓库。warnings 提示特殊索引标记、稀疏检出或子模块盲区。遇 warnings、skip 或 page.limited 要说明遗漏，不能判定完整无变化。
- 已知敏感路径不读正文。源码识别变量引用、嵌套调用、方法引用及类型转换。敏感字段通过常见字符串转换直接使用数字字面量时按疑似凭证处理，普通索引和进制参数可保留。表达式超长、嵌套过深或含无法核实的字面量时保守跳过，配置严格检查直接赋值。任一侧疑似含凭证时隐藏全文件，日志和外部证据先脱敏再引用，报告递归检查字段名和内容，仍可能误判或漏判，不要展示或留存秘密。
- 链接、特殊文件、缺少安全打开能力、二进制、非 UTF-8 补丁和单侧超过 2 MiB 的文件遇 skip 时记录原因，不绕过。遇不可信配置、并发写入或采集异常停止相关读取。
