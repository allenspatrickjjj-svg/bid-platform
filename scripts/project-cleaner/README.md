# PROJECT_CLEANER_01 — 项目垃圾文件扫描器

面向长期迭代的开发仓库：**只扫描、只报告，不删除**。用于解释「磁盘到底被什么占满了」，
并为后续的人工审核隔离（02）、恢复与永久清理（03）提供可复核的证据链。

## 1. 设计约束

| 约束 | 实现方式 |
| --- | --- |
| 不硬编码任何路径 / IP / 盘符 | 根目录必须由 `--root` 传入，所有规则只写「相对路径片段」 |
| 只扫描、不删除 | 本轮代码路径中不存在 `os.remove` / `shutil.rmtree` / `docker prune` / `git clean` |
| 不跟随符号链接 / Junction | 目录重解析点、symlink、junction 一律跳过并单独记录 |
| 根目录边界 | 每个目录入栈前、每级父子关系都做 `commonpath` 校验，越界即记录并跳过 |
| 权限异常不静默 | `PermissionError` / `OSError` 全部写入 `errors`，报告单列章节 |
| 体积不重复累计 | 体积只以**文件**为计量单元；目录体积仅用于 TOP 目录展示 |
| 不改 Git 状态 | 只用 `git rev-parse` / `git status --porcelain` / `git ls-files` 只读命令 |
| 不碰 Docker 卷 | 扫描与隔离目录都拒绝位于 `volumes` / `docker` / `uploads` 之类路径 |
| 纯标准库 | 无第三方依赖，Windows / Linux / NAS 容器通用 |

## 2. 用法

```bash
# 仅扫描并打印摘要
python scripts/project-cleaner/scanner.py --root <项目根目录>

# 扫描 + 输出 Markdown / JSON / CSV 报告
python scripts/project-cleaner/scanner.py --root <项目根目录> --report

# 指定报告目录（默认 <root>/reports/project-cleaner）
python scripts/project-cleaner/scanner.py --root <项目根目录> --report --out <输出目录>

# 查看候选清理计划（不执行）
python scripts/project-cleaner/scanner.py --root <项目根目录> --plan

# 仅输出 JSON 摘要（便于管道处理）
python scripts/project-cleaner/scanner.py --root <项目根目录> --json-only
```

常用可选参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--dup-min-bytes` | 1 MiB | 参与重复检测的最小文件体积（先按大小分组，再算 SHA256） |
| `--max-hash-groups` | 20000 | 重复分组上限 |
| `--no-git` | 关 | 跳过 Git 探测（NAS / 非 Git 环境） |

## 3. 四级分类

| 级别 | 含义 | 典型对象 | 本轮动作 |
| --- | --- | --- | --- |
| `SAFE_CANDIDATE` | 可确定性重建的缓存 | `__pycache__`、`*.pyc`、`.pytest_cache`、`.mypy_cache`、`.ruff_cache`、`.coverage*`、`node_modules/.cache`、`.vite` | 只标记 |
| `REVIEW` | 需确认引用关系 | `dist`、`build`、`.next`、`node_modules`、`test-results`、`playwright-report`、`htmlcov`、日志、`*.bak`、`*.old`、历史压缩包、重复业务文件 | 只标记 |
| `HOLD` | 归属不明 / 禁止自动处理 | `.tmp*`、`.tmp_c57_*`、`WORK_HANDOFF.md`、其它会话 WIP、未识别文件 | 只标记 |
| `PROTECTED` | 绝对保护 | Git 元数据与跟踪文件、`.env` 与密钥、`*.db/*.sqlite3/*.sql`、迁移、`deploy/`、`docs/`、`uploads/`、`fixtures/`、依赖锁文件、DOCX/XLSX/PPTX/PDF 业务文档 | 不参与清理 |

继承规则：文件名本身没有特征时，按**最近的同级别祖先目录**继承结论
（例如 `dist/assets/index-abc.js` 继承 `dist/` 的 `REVIEW`）。

## 4. 报告产物

| 文件 | 内容 |
| --- | --- |
| `scan_summary.md` | 人读报告：基线、总量、分类占用、四级统计、TOP 目录/文件、重复、清理建议、异常 |
| `scan_summary.json` | 机读摘要，同上数据的结构化版本 |
| `large_files.csv` | ≥100 MiB 文件明细 |
| `duplicate_candidates.csv` | 重复组明细（SHA256 / 大小 / 份数 / 冗余体积） |
| `protected_files.csv` | 受保护文件及保护原因 |
| `review_files.csv` | 待人工确认文件及原因 |

## 4.1 PROJECT_CLEANER_02 — 全盘归因与复核（`audit.py`）

`scanner.py` 回答「项目里有什么垃圾」，`audit.py` 回答「**这些空间到底分布在哪些位置、
每个候选能不能动、动了怎么恢复**」。同样**只读**，代码里不存在删除 / 移动 / prune 路径。

```bash
python scripts/project-cleaner/audit.py --root <项目根目录> --out <输出目录>
# 可选：--workspace-budget 90（单个同级目录测量预算，超时标记为下限）
#       --no-hardlink-dedupe（更快，但同一 inode 可能被重复计一次）
```

产物：

| 文件 | 内容 |
| --- | --- |
| `disk_usage_report.md` | 卷级用量、项目树/同级工作区/缓存/WSL/Docker 数据盘实测、Docker 明细与 bind 挂载、四级复核、两个 `.tmp` 专项、空间归因结论 |
| `cleanup_candidates.csv` | SAFE + REVIEW + HOLD 逐文件：完整路径、大小、mtime、SHA256、分类、理由、建议动作、占用探测、bind 命中、脚本引用 |
| `cleanup_protected.csv` | PROTECTED 逐文件 + 保护原因 |
| `cleanup_plan.json` | 三阶段计划（P1 缓存隔离 / P2 残留确认 / P3 归属确认）、恢复方案、`no_delete_assertion` |
| `cleanup_risk_report.md` | 分级风险、绝对不清理清单、引用检查结果、备份与恢复建议、已知局限 |

引用检查口径：

- **Git**：`git ls-files` 判跟踪状态（`scanner.collect_git_info`）。
- **Docker**：`docker inspect` 的 bind 挂载源路径，命中即视为容器实时读取。
- **脚本**：仓库内文本文件（`.py/.sh/.yml/.json/...`，≤2 MiB）子串检索候选名，最多 8 处。
- **进程**：以「共享读打开是否失败」做弱证据探测（无 `psutil` / `handle.exe`，结论标注为弱证据）。
- **硬链接**：Windows `DirEntry.stat` 的 `st_ino/st_nlink` 常为 0，需 `os.stat` 补测；
  项目树开去重（准确），大范围工作区关闭去重（速度优先，可能轻微高估），报告中逐项标注。


体积口径：`levels.*.bytes` 之和等于 `totals.bytes`，循环校验见
`backend/tests/test_project_cleaner.py::test_report_estimates_are_non_overlapping`。

## 5. 下一阶段（本仓库预留，尚未启用）

```bash
PROJECT_CLEANER_ALLOW_APPLY=1 python scripts/project-cleaner/scanner.py \
    --root <项目根目录> --apply --manifest <审核清单.csv> \
    --quarantine-dir <隔离目录> [--dry-run]
```

`--apply` 的三重门禁：

1. 环境变量 `PROJECT_CLEANER_ALLOW_APPLY=1`（缺失直接 `exit 3`）。
2. 人工审核清单 CSV（`path,sha256,size`），逐条重算 SHA256 校验。
3. 隔离目录必须位于项目根目录之外，且不在 Docker 卷 / 业务上传目录内。

执行方式是 `shutil.move` **移动到隔离区**并生成 `RESTORE.csv`，永不直接永久删除。

## 6. 测试

```bash
cd backend && python -m pytest tests/test_project_cleaner.py -q
```

覆盖：正常扫描、四级分类、受保护目录、HOLD、大文件、SHA256 重复、符号链接防护、
根边界防护、权限异常、报告 JSON 完整性、体积不重复累计、只读性（扫描前后文件快照一致）、
`--apply` 拒绝执行。

## 5. 每轮开发的空间治理清单（`preflight.py`）

不新建系统，复用本目录三个脚本即可闭环：

```bash
# 开发前 / 收尾：一次只读体检（D 盘可用、basetemp 数量与体积、Git、生产与 NAS 健康）
python scripts/project-cleaner/preflight.py --root D:/bid-platform \
  --prod-url http://127.0.0.1:18080/api/health --nas-url http://<nas-host>:<port>/
```

| 时机 | 动作 |
| --- | --- |
| 任务开始 | 跑 `preflight.py`，D 盘可用 < 15 GB 先清一轮再开发 |
| 测试结束 | `preflight.py` 看 basetemp：> 5 个目录或 > 200 MB 就清 |
| 构建结束 | 检查 `frontend/dist`、`.next`、`*.egg-info`，只标记不盲删 |
| 清理执行 | `clean.py --apply`，默认 40/轮，触发 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 立即停 |
| 清理收尾 | 重跑 `clean.py --dry-run`，剩余 SAFE = 0 才算完成 |
| 每轮提交前 | 核对 HEAD / tracked / 被删跟踪文件 / 生产与 NAS 健康 |

阈值写在 `preflight.py` 的 `THRESHOLDS`；退出码 0 = 通过，1 = 需要处理。

**归属纪律**：临时目录按 `项目/会话/时间` 三段命名（如 `.tmp/c518-...`），
跨会话的 `.tmp*` 一律 HOLD；`_task*`、`_next_bak_*` 等历史副本只盘点不删除。
