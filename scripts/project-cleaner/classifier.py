"""PROJECT_CLEANER_01 - 四级安全分类器。

分类原则（保守优先）：

1. PROTECTED 判定只看路径与「是否被 Git 跟踪」，与文件大小、修改时间无关。
2. HOLD 优先于 REVIEW / SAFE，避免把其它会话的 WIP 误判成缓存。
3. 任何匹配不到的条目一律 HOLD，不默认判垃圾。
4. 分类器是纯函数式判定（无 IO），便于单元测试；是否被 Git 跟踪由调用方注入。
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass

import protected_rules as rules


@dataclass(frozen=True)
class Verdict:
    """单条目分类结果。"""

    category: str
    level: str
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {"category": self.category, "level": self.level, "reason": self.reason}


#: 分类名到报告章节的映射。
CATEGORY_LABELS = {
    "python_cache": "Python 缓存",
    "node_cache": "Node 缓存",
    "test_residue": "测试残留",
    "build_artifact": "构建产物",
    "temp_file": "临时文件",
    "log_file": "日志文件",
    "business_doc": "业务文档",
    "source": "源码 / 配置",
    "data": "数据 / 备份",
    "dependency": "依赖目录",
    "archive": "压缩包",
    "other": "其它",
}


class Classifier:
    """四级分类器。

    :param tracked_paths: 已归一化为 posix 相对路径的小写集合（Git 跟踪文件）。
    """

    def __init__(self, tracked_paths: set[str] | None = None) -> None:
        self._tracked = {rules.normalize_rel(p).lower() for p in (tracked_paths or set())}

    def is_tracked(self, rel: str) -> bool:
        return rules.normalize_rel(rel).lower() in self._tracked

    def classify(self, rel: str, is_dir: bool) -> Verdict:
        rel = rules.normalize_rel(rel)
        name = posixpath.basename(rel)
        ext = posixpath.splitext(name)[1].lower()
        tracked = self.is_tracked(rel)

        # ---- PROTECTED -------------------------------------------------
        protected_reason = rules.match_protected(rel, is_dir)
        if protected_reason:
            category = "source" if ext in {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".yml", ".yaml"} else "other"
            return Verdict(category, rules.LEVEL_PROTECTED, protected_reason)

        if rules.match_business_doc(rel):
            if rules.in_test_artifact_context(rel):
                return Verdict("test_residue", rules.LEVEL_REVIEW, "测试过程生成的业务格式文档")
            return Verdict("business_doc", rules.LEVEL_PROTECTED, "真实业务文档（DOCX/XLSX/PPTX/PDF）")

        # ---- HOLD ------------------------------------------------------
        hold_reason = rules.match_hold(rel, is_dir)
        if hold_reason:
            return Verdict("temp_file", rules.LEVEL_HOLD, hold_reason)

        # ---- SAFE_CANDIDATE -------------------------------------------
        safe_reason = rules.match_safe_cache(rel, is_dir)
        if safe_reason:
            category = "node_cache" if "node_modules" in rel.lower() else "python_cache"
            return Verdict(category, rules.LEVEL_SAFE, safe_reason)

        # ---- REVIEW ----------------------------------------------------
        review_reason = rules.match_review(rel, is_dir)
        if review_reason:
            category = _review_category(rel, is_dir)
            return Verdict(category, rules.LEVEL_REVIEW, review_reason)

        # 祖先目录继承：`dist/assets/x.js` 的文件名本身没有特征，
        # 但它的祖先 `dist/` 已判定为构建产物 / 测试残留 / 缓存，必须继承。
        inherited = self._inherited(rel)
        if inherited is not None:
            return inherited

        if not is_dir and ext in {".zip", ".7z", ".rar", ".gz"}:
            return Verdict("archive", rules.LEVEL_REVIEW, "历史压缩包，需确认内容来源")

        # Git 跟踪的源码 / 配置：受保护（放在缓存与产物判定之后，
        # 因为 dist/ 等目录可能被误提交，仍需人工判断）。
        if tracked:
            return Verdict(_source_category(ext), rules.LEVEL_PROTECTED, "Git 跟踪文件")

        # 数据类扩展名（未跟踪）：可能是业务导出，也可能是临时 dump。
        if not is_dir and ext in {".csv", ".jsonl", ".parquet", ".xlsm"}:
            return Verdict("data", rules.LEVEL_REVIEW, "数据文件，需确认是否为业务导出")

        if is_dir:
            return Verdict("other", rules.LEVEL_HOLD, "未识别目录，归属不明")

        return Verdict("other", rules.LEVEL_HOLD, "未识别文件，归属不明")


    def _inherited(self, rel: str) -> Verdict | None:
        """按「由近到远」检查祖先目录，返回可继承的分类结论。"""

        parts = rel.split("/")
        for index in range(len(parts) - 1, 0, -1):
            ancestor = "/".join(parts[:index])
            hold = rules.match_hold(ancestor, True)
            if hold:
                return Verdict("temp_file", rules.LEVEL_HOLD, f"继承自祖先目录 {ancestor}：{hold}")
            safe = rules.match_safe_cache(ancestor, True)
            if safe:
                category = "node_cache" if "node_modules" in ancestor.lower() else "python_cache"
                return Verdict(category, rules.LEVEL_SAFE, f"继承自祖先目录 {ancestor}：{safe}")
            review = rules.match_review(ancestor, True)
            if review:
                return Verdict(_review_category(ancestor, True), rules.LEVEL_REVIEW, f"继承自祖先目录 {ancestor}：{review}")
        return None


def _review_category(rel: str, is_dir: bool) -> str:
    lower = rel.lower()
    name = posixpath.basename(lower)
    if is_dir:
        if name in rules.TEST_RESIDUE_TOKENS:
            return "test_residue"
        if rules.is_pytest_scratch_dir(name) or name.startswith("pytest-"):
            return "test_residue"
        if name == "node_modules":
            return "dependency"
        if name in rules.BUILD_DIR_TOKENS:
            return "build_artifact"
        if name.endswith(".egg-info"):
            return "build_artifact"
    if name.endswith((".log", ".log.1", ".out", ".err")):
        return "log_file"
    return "temp_file"


def _source_category(ext: str) -> str:
    if ext in {".py", ".js", ".jsx", ".ts", ".tsx", ".vue", ".css", ".html", ".sql"}:
        return "source"
    return "other"
