# PHASE 36.9 — FINAL ARTIFACT PERSISTENCE + SEAL VERIFICATION REPORT

权威代码：`D:\bid-platform\bid-platform` ｜ 分支：master

## 0. SEAL 元数据（governance）
| 项 | 值 |
|---|---|
| PHASE 36 | **SEALED / ACCEPTED** |
| FROZEN SPEC | **1f1ea41** |
| IMPLEMENTATION HEAD | **87f7a7e** |
| MIGRATION HEAD | **137001** |
| ARTIFACT VOLUME | `bid-platform-local-prod-appdata` |
| CONTAINER MOUNT | `/data` |
| BID_ARTIFACT_ROOT | `/data/bid-artifacts` |
| RESTART PERSISTENCE | **PASS** |
| RECREATE PERSISTENCE | **PASS** |
| REAL DOCX ARTIFACT | **PASS** |
| ARTIFACT SIZE | 36770 bytes |
| ARTIFACT SHA256 | `411b7eaa…f7db0b` |
| BACKEND | 1376 passed / 0 failed |
| FRONTEND | 182 passed |
| FULL BROWSER E2E | 89 passed / 0 failed |
| MIGRATION TESTS | 14 passed |
| BLOCKING CI | **GREEN** |
| v1.1.0 | **IMMUTABLE** |
| PRODUCTION / CLOUD | **UNTOUCHED** |

---

## 1. DOCKER BUILD
- 镜像 `bid-platform:local-prod` 构建：**成功**（compose build, context repo root, Dockerfile）。
- CI `docker-build` job @ 87f7a7e：**completed / success**（run 36217314636）。
- 三容器 `postgres / api / web`：**healthy**。

## 2. ARTIFACT PERSISTENCE（与 Docker Build 分开报告）
### 2.1 配置证据（非 .gitignore 推断）
- `deploy/local-prod/docker-compose.yml`：
  - named volume `local_prod_appdata`（物理卷名 `bid-platform-local-prod-appdata`）→ api 容器 `/data`。
  - `BID_ARTIFACT_ROOT: /data/bid-artifacts`。
  - postgres 数据卷 `local_prod_pgdata` 与 appdata 卷**相互独立**。
- `docker inspect bid-platform-local-prod-api-1`：`volume bid-platform-local-prod-appdata -> /data`（运行期确认）。
- 容器内 `BID_ARTIFACT_ROOT=/data/bid-artifacts`（运行期确认）。
- env 文件在仓库外 `D:\bid-platform-local-prod\.env`（未提交）。

### 2.2 Runtime Persistence Test（restart + recreate 双重）
真实 DOCX 生成 → 记录 → 重启 → 再下载校验 → **删除容器（销毁可写层）→ 重建 → 再下载校验**：

| 阶段 | 操作 | artifact_id | sha256 | bytes | 结果 |
|---|---|---|---|---|---|
| 生成 | ensure→manifest→bind SCORECARD→validate(PASS)→submit-review→freeze | 1 | `411b7eaa…f7db0b` | 36770 | OK |
| 下载 | 认证下载 | 1 | `411b7eaa…f7db0b` | 36770 | zip=True |
| restart | `docker restart api-1` 后再下载 | 1 | `411b7eaa…f7db0b` | 36770 | **PASS** |
| recreate | `docker rm -f api-1`（可写层销毁）→ compose 重建 → 再下载 | 1 | `411b7eaa…f7db0b` | 36770 | **PASS** |

- 落盘证据：容器内 `/data/bid-artifacts/tenant-2/assembly-1/v1/4080aca7453741c5acd400f88af68bef.docx` 在 recreate 后仍存在。
- DB 行（PG 卷）：`bid_artifacts.id=1, tenant_id=2, file_name=bid-package-v1.docx, sha256=411b7eaa…, size_bytes=36770, storage_key=assembly-1/v1/….docx`。
- **结论**：artifact 持久化由 named volume 保证，非“restart 未删可写层碰巧存在”。recreate（全新可写层）后 bytes/digest 逐位一致，证明配置本身走 persistent volume。

## 3. ARTIFACTSTORE 安全测试（A–J）
`backend/tests/test_phase36_source_authority.py`（10 例）+ `artifact_store.py` 修复，全绿：
- A. write→read digest 校验：PASS
- B. overwrite deny（`put_once` 已存在→拒绝）：PASS
- C. path traversal deny（`..`/绝对路径）：PASS
- D. cross-tenant deny（tenant 命名空间隔离）：PASS
- E. missing binary fail-closed（`read_verified` 对 FileNotFoundError → `ArtifactStoreError("artifact binary missing")`，本次修复）：PASS
- F. tamper detect（sha256 mismatch→deny）：PASS
- G. no ephemeral path（不落系统临时目录）：PASS
- H. download missing binary → 409：PASS（test_phase36_docx）
- I. client-supplied digest 被忽略（server-computed authoritative）：PASS
- J. 认证下载（未授权租户 404）：PASS

## 4. 真实 DOCX 测试（test_phase36_docx.py，3 例）
- `zipfile.is_zipfile` + 含 `word/document.xml`：PASS
- headings 含 `SCORECARD` / `LOCKED_QUOTE_VERSION`：PASS
- 报价证据 `123.45` / `正式评分卡`：PASS
- 产品快照 `核心交换机` / `Huawei` / `CE8850`：PASS
- `sha256(raw) == artifact.sha256` 且两次下载 bytes 相等：PASS

## 5. SOURCE AUTHORITY 回归（test_phase36_source_authority.py，10 例）
- CONFIRMED_ANALYSIS pass / DRAFT deny：PASS
- HUMAN_FINAL_SOLUTION pass / AI-only deny：PASS
- CONFIRMED selection snapshot pass / DRAFT-selection snapshot deny：PASS
- LOCKED_QUOTE_VERSION pass / DRAFT quote deny：PASS
- client-supplied digest 不权威（被 server 重算覆盖）：PASS
- cross-tenant binding deny：PASS
- absolute-path traversal / cross-tenant read / tamper digest / no-ephemeral-path：PASS

## 6. PACKAGE VERSION 回归（test_phase36_bid_assembly.py，7 例）
- v1 FROZEN + v2 DRAFT 并存：PASS
- v2 BLOCKER/artifact 生成失败 → freeze 不成功、**v1 仍 FROZEN**：PASS
- v2 成功 freeze → **v1 SUPERSEDED / v2 FROZEN**：PASS
- AUTHORITATIVE_PACKAGE_GAP=0（任意时刻恰一个权威 FROZEN）：PASS

## 7. 导航 / 迁移 seal 证据
- `tests/test_alembic_migration.py`（14 例）：136001→137001 up / down / re-upgrade 全绿。
- PG smoke：由 CI `test-postgres` job @ 87f7a7e **success** 佐证。
- 迁移后表计数 91→101（10 张 BidAssembly 新表）：PASS。

## 8. 全量回归（权威计数）
| 门禁 | 结果 |
|---|---|
| Backend pytest（`--basetemp` 工作区内 + terminal_summary hook） | **1376 passed / 0 failed / 0 error** |
| Frontend vitest | **182 passed (13 files)** |
| Frontend tsc --noEmit | **0 error** |
| Frontend vite build | **成功**（dist 产物） |
| FULL Browser E2E（28 spec） | **89 passed / 0 failed** |
| Alembic 迁移 focused | **14 passed** |

## 9. E2E 竞态修复（本轮新发现）
- `phase35-selection.spec.ts` 单跑/全量 intermittently 失败：`sel-build-req` disabled。
- 根因：点击「+ 新建版本」时 React `analysisVers` state 尚未 populated（`loadAnalysis` 未 resolve），`createVersion` 闭包捕获空数组 → `source_analysis_version_id=null`。
- 修复：点击前先 `expect.poll` 等后端 CONFIRMED 分析可见。修复后单跑 + FULL E2E 均 89/89。

## 10. GIT / CI
- 提交：`87f7a7e`（parent `09a8af9`），5 files，+405/-1。
  - `backend/artifact_store.py`（missing-binary fail-closed）
  - `backend/tests/test_phase36_bid_assembly.py`（+2）
  - `backend/tests/test_phase36_docx.py`（新，3 例）
  - `backend/tests/test_phase36_source_authority.py`（新，10 例）
  - `frontend/tests-e2e/phase35-selection.spec.ts`（竞态修复）
- 推送前核远程父 SHA=`09a8af9`==本地父，非 force push `HEAD:refs/heads/master`。
- 推送后远程 master=`87f7a7e`。
- CI run 36217314684（CI workflow）：test / test-postgres / browser-e2e / frontend-test 四 job 全 **completed/success**；run 36217314636（docker-build）：**success**。
- Working tree：clean（除本报告）。

---

# ✅ PHASE 36 = SEALED / ACCEPTED

（按指令停止，不进入 Phase 37。）
