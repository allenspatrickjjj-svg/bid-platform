# TASK-M1C-FINAL — 智能项目创建（智能立项）

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-03 ~ 12-04 |
| 关联迁移 | `144028`（`import_fields.raw_excerpt`、`import_sources.blocks_json`） |

## 交付
- `docparse.extract_blocks()`：docx 段落+表格单元格（table/row/col 真实值）、xlsx（sheet + cell_range）、pdf（page_no）、txt（位置全 NULL）
- 字段级追溯：位置列 + `raw_excerpt`，拿不到位置标"未定位"
- 六类抽取：基本信息 / 商务·技术·价格评分 / 建设内容 / 技术要求（按章节聚合，遇下一字段即停）
- 七段核验界面 + `?session=` 会话恢复 + 冲突处理 + 缺失提醒 + 总分核验
- 建项复用 `commit_session()`：Project→BizProject→Tender→TenderDocument→ScoreCard→Requirement→BizScoreItem

## 验收证据
- 后端 15 项（docx/xlsx/txt/pdf 解析、追溯、章节、冲突、幂等、重复码、空码、租户隔离、SHA256）
- Chromium 19/19：多文件上传 → 10/40/50 分值 → 查看原文 → 冲突选择 → 改字段刷新保留 → 建项 → 3 张评分卡联动 → 409 拦截

## 遗留
- 评分表类别按整表判定（沿用既有契约），一张表混装三类会被整体归一类
- 144027 仍依赖 144026，上生产前需发布架构决策

---

## 入库说明（2026-12-26）

- 本链带入的 MODULE_01A/01C 能力：`docparse.py` 结构化 blocks + `import_intel_service.py` 章节/位置抽取，
  以及 `ImportWorkspace.tsx` 七段核验与原文出处展示；测试 `test_m1c_onboarding.py`（16 例）随 `import_intel_service.py`
  / `docparse.py` 一起入库。
