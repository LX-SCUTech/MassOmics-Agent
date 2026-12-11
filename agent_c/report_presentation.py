"""Bilingual scientific presentation of audited facts for the reader report.

The module maps structured execution facts (method audits, validated statistic
tables, figure narratives) to reader-facing labels, display values, meanings and
boundaries. It never recomputes statistics, reselects features, reformats a
decision value or calls a model: every display item keeps its raw value and
source for the audit.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

READER = "reader"
AUDIT = "audit"

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# ---------------------------------------------------------------------------
# Value formatting (display only; decisions keep the raw value)
# ---------------------------------------------------------------------------


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _as_int(value: Any) -> int | None:
    number = _as_float(value)
    if number is None or not float(number).is_integer():
        return None
    return int(number)


def format_count(value: Any) -> str:
    """Counts, denominators and replicate numbers keep their exact integer value."""
    number = _as_int(value)
    return str(number) if number is not None else "unknown"


def format_ratio(value: Any) -> str:
    """R²X/R²Y/Q²-like dimensionless metrics: three decimals."""
    number = _as_float(value)
    return "unknown" if number is None else f"{number:.3f}"


def format_effect(value: Any) -> str:
    """Signed effect: three significant digits, sign preserved."""
    number = _as_float(value)
    if number is None:
        return "unknown"
    if number == 0:
        return "0"
    return f"{number:.3g}"


def format_pvalue(value: Any) -> str:
    """p/q: three significant digits; a non-zero value is never shown as zero."""
    number = _as_float(value)
    if number is None:
        return "unknown"
    if number == 0:
        # Producer-recorded 0 is a resolution statement, never p < 0.001.
        return "0"
    text = f"{number:.3g}"
    if _as_float(text) == 0:  # pragma: no cover - defensive guard
        return f"{number:.3e}"
    return text


_OPERATORS = {
    ">=": ">=",
    "≥": ">=",
    "=>": ">=",
    "<=": "<=",
    "≤": "<=",
    "=<": "<=",
    ">": ">",
    "<": "<",
    "==": "=",
    "=": "=",
}


def _operator(value: Any) -> str | None:
    return _OPERATORS.get(str(value or "").strip())


def format_threshold(value: Any, operator: Any = None) -> str:
    """Thresholds keep the audited comparison operator and decision precision."""
    number = _as_float(value)
    if number is None:
        return "unknown"
    text = str(value).strip() if isinstance(value, str) else repr(number)
    if number.is_integer() and number == float(text):
        text = str(int(number))
    op = _operator(operator)
    return f"{op} {text}" if op else text


def format_metric(value: Any, kind: str = "ratio") -> str:
    if kind == "count":
        return format_count(value)
    if kind in {"p", "q"}:
        return format_pvalue(value)
    if kind == "effect":
        return format_effect(value)
    if kind in {"ratio", "r2", "q2"}:
        return format_ratio(value)
    number = _as_float(value)
    return f"{number:g}" if number is not None else str(value)


# ---------------------------------------------------------------------------
# Bilingual terminology
# ---------------------------------------------------------------------------

_TEST_METHODS = {
    "welch_t": (
        "Welch t 检验（允许组间方差不相等）",
        "Welch t-test (allows unequal group variances)",
        "按单特征比较两组均值，允许两组方差不同。",
        "Per-feature comparison of group means, allowing unequal variances.",
    ),
    "student_t": (
        "Student t 检验（假设组间方差相等）",
        "Student t-test (assumes equal variances)",
        "按单特征比较两组均值，并假设两组方差相同。",
        "Per-feature mean comparison assuming equal group variances.",
    ),
    "one_way_anova": (
        "单因素方差分析（整体检验，不提供逐对方向）",
        "one-way ANOVA (omnibus test; no pairwise direction)",
        "检验多组整体差异，不提供逐对比较方向。",
        "Tests an overall multi-group difference; it provides no pairwise direction.",
    ),
    "wilcoxon": (
        "Wilcoxon 秩和检验",
        "Wilcoxon rank-sum test",
        "基于秩次的非参数两组比较。",
        "Rank-based nonparametric two-group comparison.",
    ),
    "wilcox.test (r stats)": (
        "Wilcoxon 秩和检验（R stats）",
        "Wilcoxon rank-sum test (R stats)",
        "基于秩次的两组比较。",
        "Rank-based two-group comparison.",
    ),
    "mann_whitney": (
        "Mann–Whitney U 检验",
        "Mann–Whitney U test",
        "基于秩次的非参数两组比较。",
        "Rank-based nonparametric two-group comparison.",
    ),
}

_ADJUSTMENT_METHODS = {
    "bh": ("BH（Benjamini–Hochberg）多重检验校正", "BH (Benjamini–Hochberg) multiple-testing correction"),
    "fdr": ("FDR 多重检验校正", "FDR multiple-testing correction"),
    "bonferroni": ("Bonferroni 多重检验校正", "Bonferroni multiple-testing correction"),
    "holm": ("Holm 多重检验校正", "Holm multiple-testing correction"),
    "none": ("未使用多重检验校正", "no multiple-testing correction"),
}

_TRANSFORM_TERMS = {
    "log2p1": ("log2(x+1) 变换", "log2(x+1) transform"),
    "log2": ("log2 变换", "log2 transform"),
    "log10": ("log10 变换", "log10 transform"),
    "log": ("对数变换", "log transform"),
    "none": ("未做数值变换", "no value transform"),
}

_SCALING_TERMS = {
    "autoscale": (
        "自动标准化（中心化并按标准差缩放）",
        "autoscaling (mean-centred and divided by the standard deviation)",
    ),
    "standard": (
        "标准化（中心化并按标准差缩放）",
        "standardisation (mean-centred and divided by the standard deviation)",
    ),
    "pareto": (
        "Pareto 缩放（中心化并按标准差平方根缩放）",
        "Pareto scaling (mean-centred and divided by the square root of the standard deviation)",
    ),
    "center": ("仅中心化", "mean-centring only"),
    "none": ("未做标准化", "no scaling"),
}

_METHOD_CONCEPTS: dict[str, dict[str, Any]] = {
    "presence_basis": {
        "aliases": {"presence_basis", "qc_measurement_basis", "detection_basis"},
        "label": ("检出依据", "Presence basis"),
        "meaning": (
            "按过滤或归一化子阶段记录存在性口径；有限数值和归一化声明均不证明实际检出。",
            "Presence settings apply to their filtering or normalization stage; finite values and "
            "normalization declarations do not prove detection.",
        ),
    },
    "transform": {
        "aliases": {"transform_method", "transform", "log_transform", "transformation", "data_transform"},
        "label": ("数据变换", "Data transform"),
        "meaning": (
            "在建模或检验前按审计记录对输入数值作变换。",
            "Input values are transformed before modelling or testing, as recorded in the audit.",
        ),
    },
    "scaling": {
        "aliases": {"scale_method", "scaling", "scale", "scalec", "scale_c"},
        "label": ("标准化方式", "Scaling"),
        "meaning": (
            "按实际实现的标准化方式处理特征尺度。",
            "Feature scales are handled with the implemented scaling method.",
        ),
    },
    "univariate_test": {
        "aliases": {"univariate_test", "effective_test_method", "test_method", "univariate_method"},
        "label": ("单变量检验方法", "Univariate test"),
        "meaning": ("逐特征比较组间的检验方法。", "Test applied per feature between groups."),
    },
    "multiple_testing": {
        "aliases": {"p_adjust", "adjust_method", "multiple_testing", "multiple_testing_method"},
        "label": ("多重检验校正", "Multiple-testing correction"),
        "meaning": ("对逐特征 p 值作多重检验校正。", "Per-feature p values are adjusted for multiple testing."),
    },
    "vip": {
        "aliases": {"vip_threshold", "vip_operator", "vip_cutoff"},
        "label": ("VIP 阈值", "VIP threshold"),
        "meaning": (
            "多变量重要性投影（VIP）的筛选阈值。",
            "Variable-importance-in-projection (VIP) selection threshold.",
        ),
    },
    "validation_scope": {
        "aliases": {"validation_scope", "validation_mode", "validation_protocol"},
        "label": ("验证范围", "Validation scope"),
        "meaning": ("模型预测能力的验证方式。", "How model prediction was validated."),
    },
    "cv_folds": {
        "aliases": {"cv_folds", "n_folds", "folds"},
        "label": ("交叉验证折数", "Cross-validation folds"),
        "meaning": ("内部交叉验证的折数。", "Number of internal cross-validation folds."),
    },
    "components": {
        "aliases": {
            "component_selection",
            "n_components",
            "components",
            "predictive_components",
            "predictive_components_used",
        },
        "label": ("成分数", "Components"),
        "meaning": ("模型中实际使用的预测成分。", "Predictive components actually used by the model."),
    },
    "orthogonal": {
        "aliases": {"ortho_components_used", "ortho_components_resolved", "auto_ortho", "ortho_selection"},
        "label": ("正交成分", "Orthogonal components"),
        "meaning": (
            "模型的正交（与响应无关）成分设置。",
            "Orthogonal (response-orthogonal) component setting of the model.",
        ),
    },
    "random_seed": {
        "aliases": {"random_seed", "seed", "r_seed"},
        "label": ("随机种子", "Random seed"),
        "meaning": ("复现所需的随机种子。", "Random seed required for reproduction."),
    },
}

_AUDIT_ONLY_CONCEPTS = {
    "random_seed",
}


def _concept_for(name: str) -> str | None:
    lowered = str(name or "").strip().casefold()
    if not lowered:
        return None
    for concept, spec in _METHOD_CONCEPTS.items():
        if lowered in {alias.casefold() for alias in spec["aliases"]}:
            return concept
    return None


def _term(table: dict[str, tuple[str, str]], value: Any, zh: bool) -> str | None:
    token = str(value or "").strip().casefold().replace("-", "_").replace(" ", "_")
    for key, texts in table.items():
        if token == key or token.startswith(key) or key in token:
            return texts[0] if zh else texts[1]
    return None


def _label(concept: str, zh: bool) -> str:
    texts = _METHOD_CONCEPTS.get(concept, {}).get("label") or (concept, concept)
    return texts[0] if zh else texts[1]


def _meaning(concept: str, zh: bool) -> str:
    texts = _METHOD_CONCEPTS.get(concept, {}).get("meaning") or ("", "")
    return texts[0] if zh else texts[1]


# ---------------------------------------------------------------------------
# Known limitation templates (stable, evidence-preserving translations)
# ---------------------------------------------------------------------------

_KNOWN_LIMITATIONS = {
    "工具/图表完成率仅证明执行或出图，不证明论文方法已落实或结果等价。": (
        "Tool/figure completion proves execution or rendering only; it does not "
        "prove that the intended methods were implemented or that results are "
        "equivalent."
    ),
    "计划参数不等于软件有效参数；需结合执行审计、模型验证与资源可得性判断。": (
        "Planned parameters are not the software's effective parameters; judge them "
        "together with the execution audit, model validation and available "
        "resources."
    ),
    "零差异可以是合法科学结果；应诊断分组、预处理、模型与谱库限制，不按命中数量调阈值。": (
        "A zero-difference result can be scientifically valid; diagnose grouping, "
        "preprocessing, model and library limits instead of tuning thresholds to "
        "reach a hit count."
    ),
    (
        "置换显著及较高R²/Q²不能证明不存在过拟合或外部预测可靠；"
        "若实际存在上游全样本QC校正，应核对其是否纳入训练折，独立样本验证仍必要。"
    ): (
        "Significant permutation results and higher R²/Q² do not prove the absence "
        "of overfitting or reliable external prediction; if an upstream full-sample "
        "QC correction was applied, check whether it was refitted inside the "
        "training folds, and independent-sample validation is still required."
    ),
    "实际方法阈值以执行审计为准；未获执行证据的计划值不视为已应用。": (
        "Actual method thresholds follow the execution audit; planned values without"
        " execution evidence are not treated as applied."
    ),
    "实际方法阈值来自执行审计；计划值仅表示意图，未获执行证据时不作为当前事实。": (
        "Actual method thresholds come from the execution audit; planned values "
        "express intent only and are not current facts without execution evidence."
    ),
    "多 producer 同一参数取值不同则为 ambiguous，不取首个审计作为全局事实。": (
        "A parameter that differs across producers is ambiguous; the first audit is not taken as a global fact."
    ),
    "谱库候选匹配，未经标准品确证；同一特征可有多个候选。": (
        "Library candidate matches only, without authentic-standard confirmation; "
        "one feature may have several candidates."
    ),
    "legacy 无 namespace 旧产物按旧行为联表，已标注限制；不得与 namespaced 新 producer 混用。": (
        "Legacy products without a namespace are joined under the old behaviour and "
        "are flagged; they must not be mixed with namespaced new producers."
    ),
    "存在 namespace 不匹配/缺失的候选联表，已阻断，未输出该对的身份与丰度表。": (
        "Candidate joins with mismatched or missing namespaces were blocked; "
        "identity and abundance tables were not exported for those pairs."
    ),
    "候选与丰度集合的命名空间不一致，不能跨集合推断身份或覆盖率。": (
        "Candidate and abundance namespaces differ; cross-set identity or coverage is not established."
    ),
    "类型声明不等于鉴定置信度；unknown称特征，protein/peptide不作小分子化学解释；化学结论另需实际证据。": (
        "A type declaration is not identification confidence; unknown entities are "
        "called features and protein/peptide entities are not interpreted as small "
        "molecules; chemical conclusions need separate evidence."
    ),
}

_PATTERN_TRANSLATIONS = (
    (
        re.compile(r"^本轮结果未提供(.*?)的相关分析结果，相关目标尚未完成。"),
        "This run provides no correlation result for {topics}; these objectives remain incomplete.",
    ),
    (
        re.compile(r"^需提供并按生物样本匹配活性、TPC/TFAA 和感官实测值"),
        (
            "Sample-matched activity, TPC/TFAA and sensory measurements are required to "
            "test these associations; QC and blank samples are not biological "
            "replicates."
        ),
    ),
    (
        re.compile(r"^文献结果不能替代本次样本的实测值。"),
        (
            "Literature results cannot replace measurements from this experiment. "
            "Differential features, candidate library matches and correlations between "
            "network features do not establish these associations."
        ),
    ),
)


def _latin_words(text: str) -> int:
    return len(_LATIN_WORD_RE.findall(text))


_EN_LIMITATIONS = {
    (
        "Sample-level label permutations assume exchangeable samples; sample exchangeability has not been verified. "
        "Repeated measures, pairing or other dependencies require an appropriate exchange design; "
        "permutation p-values are conditional on this unverified assumption."
    ): "样本级标签置换依赖样本可交换性假设，该假设尚未验证。重复测量、配对或其他依赖需要匹配的交换设计；置换 p 值仅在这一未验证假设下解释。",
    (
        "Complete selection is split across pages; each page follows the global overview "
        "row order and does not draw a truncated dendrogram."
    ): "完整选集分多页展示；各页沿用总览的全局行顺序，不绘制截断的聚类树。",
    "Input feature labels; identification not re-established": "沿用输入特征名称，本次未重新建立化合物鉴定证据。",
    "Association does not establish a microbial source or a causal mechanism.": "关联不能证明微生物来源或因果机制。",
    ("PCA uses base R prcomp with the same scaleC mapping; it is not a ropls PCA object."): (
        "主成分分析采用 R 的 prcomp，并使用相同尺度映射；并非 ropls 主成分对象。"
    ),
    (
        "PCA uses the full globally non-constant feature table in its own sample "
        "scope, so its feature set can be wider than the supervised PLS-DA/VIP "
        "feature set (constant-in-bio features); this intended difference is audited"
        " and disclosed."
    ): "主成分分析使用其样本范围内全局非恒定特征，因此可比监督模型及 VIP 的特征集更宽；两者分母不能互换。",
    (
        "R2X per component is a reconstruction-based definition and is cross-checked against ropls summaryDF R2X(cum)."
    ): "各成分 R²X 采用重建定义，并与 ropls 累计解释比例交叉核对；该指标不是准确率。",
    (
        "nativeQ2/pR2Y/pQ2 from ropls native permI are not used; all validation is the outer same-backend loop."
    ): "未使用 ropls 原生置换产生的验证指标；Q² 与置换检验来自外层同后端验证循环。",
    (
        "No S-plot / orthogonal-component diagnostics are produced because the model is multi-class PLS2 (orthoI=0)."
    ): "实际模型为无正交成分的多响应 PLS2，因此未生成正交成分诊断或 S 图。",
    (
        "Any upstream QC/normalization correction is applied to all samples before "
        "this backend and is not refit inside the cross-validation folds."
    ): "若存在上游质量控制或归一化校正，它在本后端之前应用于全体样本，未在交叉验证训练折内重新拟合。",
    (
        "Extra metadata samples not present in the feature table are ignored; this is recorded for audit."
    ): "样本表中不在特征矩阵内的额外样本已忽略，具体记录见审计。",
    (
        "component_selection='cv' chooses model capacity on the same internal folds "
        "used for the reported Q2; the chosen-capacity Q2 and its selection-aware "
        "permutation p-value are internal and NOT an independent/external predictive"
        " validation."
    ): "成分数选择与所报 Q² 使用相同内部折；选定容量的 Q² 及考虑选择过程的置换检验均为内部证据，不是独立外部预测验证。",
    (
        "Score contours and group ranges are descriptive; they are not tests of group significance."
    ): "得分轮廓与组范围仅为描述性展示，不是组间显著性检验。",
    (
        "upstream data preparation limitation: Rows are features from the generic heatmap source; "
        "no compound name or VIP was inferred."
    ): "上游数据准备限制：行来自通用热图来源的特征；未推断化合物名称或 VIP。",
}


# Default readability paging: the page size is a display choice, so the number is
# carried into the translation instead of being dropped or reinterpreted.
_PAGING_LIMITATION_RE = re.compile(
    r"^Default readability paging applied\s*\((?P<page_size>\d+)\s+rows/page,\s*"
    r"no rows dropped or reselected\);\s*set an explicit page_size/display_top_n,\s*"
    r"or auto_page=False,\s*to render the whole selection as one figure\.?$"
)


def localize_known_text(text: Any, *, zh: bool) -> tuple[str, bool]:
    """Return (display text, fully rendered) for one reader-facing fragment.

    Known audit limitation templates are translated from stable semantic rules.
    Unknown significant prose in the other language is kept verbatim and flagged
    so the report can be delivered as partial with the original text in the audit.
    """
    value = str(text or "").strip()
    if not value:
        return "", True
    if zh:
        missing_smiles = re.fullmatch(
            r"(\d+) representative node\(s\) had no SMILES; no structure was fabricated for them\.", value
        )
        if missing_smiles:
            return f"{missing_smiles.group(1)} 个代表节点没有 SMILES，因此未为其构造化学结构。", True
        paging = _PAGING_LIMITATION_RE.match(value)
        if paging:
            return (
                f"默认按可读性分页（每页 {paging.group('page_size')} 行，未丢弃或重选任何行）；"
                "如需将完整选集渲染为单张图，请显式设置 page_size/display_top_n，或设置 auto_page=False。",
                True,
            )
    has_cjk = bool(_CJK_RE.search(value))
    if zh:
        if value in _EN_LIMITATIONS:
            return _EN_LIMITATIONS[value], True
        for chinese, english in _KNOWN_LIMITATIONS.items():
            if value == english:
                return chinese, True
        if has_cjk or _latin_words(value) < 6:
            return value, True
        return value, False
    if not has_cjk:
        return value, True
    translated = _KNOWN_LIMITATIONS.get(value) or next(
        (english for english, chinese in _EN_LIMITATIONS.items() if value == chinese), None
    )
    if translated:
        return translated, True
    for pattern, template in _PATTERN_TRANSLATIONS:
        match = pattern.search(value)
        if match:
            topics = match.groupdict().get("topics") or (match.group(1) if match.groups() else "")
            return template.format(topics=topics.strip()), True
    return value, False


def objective_is_foreign(text: Any, *, zh: bool) -> bool:
    """True when the objective prose is not in the report language."""
    value = str(text or "").strip()
    if not value:
        return False
    cjk = len(_CJK_RE.findall(value))
    words = _latin_words(value)
    if zh:
        return cjk == 0 and words >= 6
    return cjk >= 4 and cjk > words


# ---------------------------------------------------------------------------
# Statistical tables (read saved producer tables; never recompute)
# ---------------------------------------------------------------------------

_MODEL_TABLE_KINDS = {
    "plsda_metrics.csv": "plsda",
    "statistical_analysis_simca_model_summary.csv": "unknown",
}

_MODEL_METRIC_ITEMS: dict[str, dict[str, Any]] = {
    "R2X": {
        "label": ("输入解释比例 R²X", "Explained input variance R²X"),
        "kind": "ratio",
        "meaning": (
            "当前重建口径下模型对 X 的解释比例。",
            "Share of X explained under the producer's current reconstruction definition.",
        ),
        "boundary": (
            "R²X 不是准确率，也不表示外部预测能力。",
            "R²X is not accuracy and does not establish external prediction.",
        ),
    },
    "R2Y": {
        "label": ("响应解释比例 R²Y", "Explained response variance R²Y"),
        "kind": "ratio",
        "meaning": (
            "模型对实际分组编码响应的拟合程度。",
            "How well the model fits the encoded group response.",
        ),
        "boundary": (
            "R²Y 随响应编码与成分数变化，不表示生物学效应大小。",
            "R²Y depends on response coding and component count; it is not a biological effect size.",
        ),
    },
    "Q2": {
        "label": ("内部验证 Q²", "Internal validation Q²"),
        "kind": "ratio",
        "meaning": (
            "在当前内部验证设计下对响应的预测能力。",
            "Predictive performance on the response under the current internal validation design.",
        ),
        "boundary": (
            "内部 Q² 不是独立外部样本证据，不能据此宣称外部预测可靠。",
            (
                "Internal Q² is not independent external-sample evidence and does not "
                "establish reliable external prediction."
            ),
        ),
    },
    "RMSEE": {
        "label": ("训练均方根误差 RMSEE", "Training RMSEE"),
        "kind": "ratio",
        "meaning": ("训练集的响应残差。", "Response residual on the training data."),
        "boundary": (
            "RMSEE 随响应尺度变化，不是分类准确率。",
            "RMSEE follows the response scale; it is not classification accuracy.",
        ),
    },
    "pR2Y": {
        "label": ("置换检验 p（R²Y）", "Permutation p (R²Y)"),
        "kind": "p",
        "meaning": (
            "置换分布中 R²Y 不低于实际模型的置换比例。",
            "Share of permutations reaching at least the observed R²Y.",
        ),
        "boundary": (
            "原始记录为 0 时表示本次置换未出现超越，保留 0，不改写为 p<0.001；置换显著不证明无过拟合。",
            (
                "A recorded 0 means no permutation exceeded the observed value; it stays 0 "
                "and is not rewritten as p<0.001; permutation significance does not prove "
                "the absence of overfitting."
            ),
        ),
    },
    "pQ2": {
        "label": ("置换检验 p（Q²）", "Permutation p (Q²)"),
        "kind": "p",
        "meaning": (
            "置换分布中 Q² 不低于实际模型的置换比例。",
            "Share of permutations reaching at least the observed Q².",
        ),
        "boundary": (
            "与 pR2Y 是分别检验的对象，不能合并为单一显著性；原始 0 表示无超越。",
            (
                "A separate test object from pR2Y and not merged into one significance; a "
                "recorded 0 means no exceedance."
            ),
        ),
    },
}

_METRIC_ALIASES = {
    "R2X": ("R2X(cum)", "R2X", "r2x", "r2x_cum", "r2x(cum)", "R2X_last"),
    "R2Y": ("R2Y(cum)", "R2Y", "r2y", "r2y_cum", "r2y(cum)", "R2Y_last"),
    "Q2": ("Q2(cum)", "Q2", "q2", "q2_cum", "q2(cum)", "Q2_outer_last"),
    "RMSEE": ("RMSEE", "rmsee"),
    "pR2Y": ("pR2Y", "pr2y", "p_r2y", "perm_p_r2y", "pR2Y_last"),
    "pQ2": ("pQ2", "pq2", "p_q2", "perm_p_q2", "pQ2_last"),
}

_COMPONENT_KEYS = ("predictive_components", "n_comp", "n_components", "components", "comp")
_ORTHO_KEYS = ("orthogonal_components", "ortho_components", "n_ortho", "n_ortho_used")


def _results_root(inventory: dict[str, Any], figures: list[dict[str, Any]]) -> Path | None:
    candidate = inventory.get("results_dir")
    if candidate:
        return Path(str(candidate))
    for figure in figures:
        if figure.get("data_dir"):
            return Path(str(figure["data_dir"]))
    return None


def _inventory_files(inventory: dict[str, Any]) -> dict[str, str]:
    """Only expose unique producer paths; ambiguous names are never first-wins."""
    found: dict[str, str] = {}
    ambiguous: set[str] = set()
    for item in inventory.get("files") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or Path(str(item.get("rel") or "")).name)
        rel = str(item.get("rel") or name)
        if name in found and found[name] != rel:
            ambiguous.add(name)
        elif name:
            found[name] = rel
    return {name: rel for name, rel in found.items() if name not in ambiguous}


def _read_frame(path: Path):
    try:
        import pandas as pd

        return pd.read_csv(path)
    except Exception:
        return None


def _lower_columns(frame) -> dict[str, str]:
    return {str(column).strip().casefold(): str(column) for column in frame.columns}


def _model_identity(kind: str) -> str:
    return {"plsda": "PLS-DA", "oplsda": "OPLS-DA"}.get(
        kind, "监督模型" if kind == "unknown_zh" else "Supervised model"
    )


def _metric_value(row: dict[str, Any], metric: str) -> float | None:
    lowered = {str(key).strip().casefold(): value for key, value in row.items()}
    for alias in _METRIC_ALIASES.get(metric, ()):
        if alias.casefold() in lowered:
            number = _as_float(lowered[alias.casefold()])
            if number is not None:
                return number
    return None


def _row_number(row: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    lowered = {str(key).strip().casefold(): value for key, value in row.items()}
    for key in keys:
        number = _as_int(lowered.get(key.casefold()))
        if number is not None:
            return number
    return None


def _model_metrics_table(files: dict[str, str], root: Path, zh: bool) -> dict[str, Any]:
    """Read the final-component model metrics from the saved producer table."""
    result: dict[str, Any] = {
        "items": [],
        "notes": [],
        "source": None,
        "kind": None,
        "components": None,
        "orthogonal": None,
    }
    for name, kind in _MODEL_TABLE_KINDS.items():
        rel = files.get(name)
        if not rel:
            continue
        path = root / rel
        frame = _read_frame(path) if path.is_file() else None
        if frame is None or len(frame) == 0:
            continue
        row: dict[str, Any] = {}
        component_index = None
        if "component" in {str(c).casefold() for c in frame.columns}:
            from agent_c.model_components import select_final_component_row

            try:
                row, component_index = select_final_component_row(frame)
            except ValueError as exc:
                result["notes"].append(
                    (f"最终成分行无法唯一确定（{exc}），不报告单一模型指标。")
                    if zh
                    else (f"Final component row is ambiguous ({exc}); no single model metric is reported.")
                )
                return result
        else:
            columns = _lower_columns(frame)
            if not {"metric", "value"} <= set(columns):
                continue
            metrics = {
                str(value).strip(): other for value, other in zip(frame[columns["metric"]], frame[columns["value"]])
            }
            if len(metrics) != len(frame):
                result["notes"].append(
                    "模型汇总表存在重复指标名，不能取单一最终成分指标。"
                    if zh
                    else "The model summary repeats metric names; no single final-component metric is reported."
                )
                return result
            row = metrics
        result["source"] = rel
        audit_path = path.parent / "method_audit.json"
        audit: dict[str, Any] = {}
        if audit_path.is_file():
            import json

            audit = json.loads(audit_path.read_text(encoding="utf-8"))
        model = str(audit.get("model") or "")
        declared = audit.get("model_type")
        orthogonal = audit.get("orthogonal_components_used", _row_number(row, _ORTHO_KEYS))
        if declared in {"plsda", "oplsda"}:
            kind = declared
        elif re.search(r"orthoI\s*=\s*0\b", model) or orthogonal == 0:
            kind = "plsda"
        elif isinstance(orthogonal, (int, float)) and orthogonal > 0:
            kind = "oplsda"
        # Native PLS score products provide identity; generic summaries do not.
        result["kind"] = kind
        values = {metric: _metric_value(row, metric) for metric in _MODEL_METRIC_ITEMS}
        result["values"] = {key: value for key, value in values.items() if value is not None}
        result["components"] = audit.get("predictive_components_used", component_index)
        if result["components"] is None:
            result["components"] = _row_number(row, _COMPONENT_KEYS)
        result["orthogonal"] = orthogonal
        result["n_samples"] = _row_number(row, ("n_bio_samples", "n_samples"))
        result["n_features"] = _row_number(row, ("n_features",))
        summary_rel = files.get("statistical_analysis_simca_model_summary.csv")
        if summary_rel and (root / summary_rel).parent == path.parent:
            summary = _read_frame(root / summary_rel)
            if (
                summary is not None
                and {"metric", "value"} <= set(summary.columns)
                and not summary.metric.duplicated().any()
            ):
                summary_values = dict(zip(summary.metric, summary.value))
                result["n_samples"] = _row_number(summary_values, ("n_bio_samples", "n_samples"))
                result["n_features"] = _row_number(summary_values, ("n_features",))
                if result["orthogonal"] is None:
                    result["orthogonal"] = _row_number(summary_values, _ORTHO_KEYS)
        result["audit"] = audit
        return result
    return result


def _permutation_facts(files: dict[str, str], root: Path) -> dict[str, Any] | None:
    for name in ("plsda_permutation.csv", "statistical_analysis_simca_permutation.csv"):
        rel = files.get(name)
        if not rel:
            continue
        path = root / rel
        frame = _read_frame(path) if path.is_file() else None
        if frame is None or len(frame) == 0:
            continue
        columns = _lower_columns(frame)
        original = False
        if "permutation" in columns:
            first = frame[columns["permutation"]].iloc[0]
            original = _as_float(first) == 0.0
        elif "perm_i" in columns:
            original = _as_float(frame[columns["perm_i"]].iloc[0]) == 1.0
        elif "sim" in columns:
            original = _as_float(frame[columns["sim"]].iloc[0]) == 1.0
        count = len(frame) - 1 if original else len(frame)
        return {"count": count, "source": rel}
    return None


def _item(
    *,
    item_id: str,
    label: str,
    value: Any,
    display_value: str,
    meaning: str,
    limitations: list[str] | None = None,
    source: str | None,
    source_path: str | None,
    placement: str = READER,
    ref: str | None = None,
    kind: str | None = None,
    evidence_gap: bool = False,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "ref": ref,
        "label": label,
        "value": value,
        "display_value": display_value,
        "meaning": meaning,
        "limitations": [text for text in (limitations or []) if text],
        "source": source,
        "source_path": source_path,
        "placement": placement,
        **({"kind": kind} if kind else {}),
        **({"evidence_gap": True} if evidence_gap else {}),
    }


def _model_validation_section(files: dict[str, str], root: Path, zh: bool) -> dict[str, Any]:
    table = _model_metrics_table(files, root, zh)
    items: list[dict[str, Any]] = []
    notes = list(table.get("notes") or [])
    values = table.get("values") or {}
    if values:
        identity = _model_identity("unknown_zh" if zh and table.get("kind") == "unknown" else str(table.get("kind")))
        component_bits = []
        if table.get("components") is not None:
            component_bits.append(
                f"{format_count(table['components'])} 个预测成分"
                if zh
                else f"{format_count(table['components'])} predictive components"
            )
        if table.get("orthogonal") is not None:
            if table["orthogonal"] == 0:
                component_bits.append("无正交成分" if zh else "no orthogonal components")
            else:
                component_bits.append(
                    f"{format_count(table['orthogonal'])} 个正交成分"
                    if zh
                    else f"{format_count(table['orthogonal'])} orthogonal components"
                )
        display = identity + ("；" if zh else "; ") + ("，".join(component_bits) if component_bits else "")
        items.append(
            _item(
                item_id="model_identity",
                label="实际模型" if zh else "Actual model",
                value=identity,
                display_value=display.strip("；; "),
                meaning=(
                    "模型身份与成分数来自实际指标产物，不从指标列名推断。"
                    if zh
                    else (
                        "Model identity and component count come from the saved metric product, not "
                        "from metric column names."
                    )
                ),
                limitations=[
                    "PLS-DA 的 PLS2 分类编码实现不称 OPLS-DA；预测成分与正交成分分列。"
                    if table.get("kind") == "plsda"
                    else "正交成分与预测成分分别记录，不能互换。"
                ]
                if zh
                else [
                    (
                        "The PLS2 classification-coded implementation is not called OPLS-DA; "
                        "predictive and orthogonal components stay separate."
                    )
                    if table.get("kind") == "plsda"
                    else "Orthogonal and predictive components are recorded separately and are not interchangeable."
                ],
                source=table.get("source"),
                source_path=f"$model_metrics.{table.get('source')}",
            )
        )
        for key, label_zh, label_en in (
            ("n_samples", "模型生物样本数", "Model biological samples"),
            ("n_features", "模型输入特征数", "Model input features"),
        ):
            if table.get(key) is not None:
                items.append(
                    _item(
                        item_id="model_" + key,
                        label=label_zh if zh else label_en,
                        value=table[key],
                        display_value=format_count(table[key]),
                        meaning="仅对应此模型输入，不作为其他分析分母。"
                        if zh
                        else "Applies only to this model input, not to other analysis denominators.",
                        source=table.get("source"),
                        source_path="$model_metrics." + key,
                        kind="count",
                    )
                )
        for metric, spec in _MODEL_METRIC_ITEMS.items():
            if metric not in values:
                continue
            label = spec["label"][0] if zh else spec["label"][1]
            items.append(
                _item(
                    item_id=f"model_{metric}",
                    label=label,
                    value=values[metric],
                    display_value=format_metric(values[metric], spec["kind"]),
                    meaning=spec["meaning"][0] if zh else spec["meaning"][1],
                    limitations=[spec["boundary"][0] if zh else spec["boundary"][1]],
                    source=table.get("source"),
                    source_path=f"$model_metrics.{metric}",
                    kind=spec["kind"],
                )
            )
    permutation = _permutation_facts(files, root)
    if permutation:
        items.append(
            _item(
                item_id="permutation_count",
                label="置换验证次数" if zh else "Permutation runs",
                value=permutation["count"],
                display_value=(
                    f"{format_count(permutation['count'])} 次"
                    if zh
                    else f"{format_count(permutation['count'])} permutations"
                ),
                meaning=(
                    "对响应标签置换后重新拟合模型，用于判断模型是否优于随机标签基线。"
                    if zh
                    else (
                        "The response labels are permuted and the model refitted to judge whether it"
                        " beats a random-label baseline."
                    )
                ),
                limitations=[
                    "置换显著不能证明不存在过拟合；未估计回归截距的结果不在此补充。"
                    if zh
                    else (
                        "Permutation significance does not prove the absence of overfitting; "
                        "regression intercepts are not estimated here."
                    )
                ],
                source=permutation["source"],
                source_path="$permutation.rows",
                kind="count",
            )
        )
    return {
        "id": "model_validation",
        "title": ("模型验证", "Model validation"),
        "items": items,
        "notes": notes,
    }


def _pcatest_section(files: dict[str, str], root: Path, zh: bool) -> dict[str, Any] | None:
    items: list[dict[str, Any]] = []
    probability_names = (
        "p_value",
        "pvalue",
        "p",
        "p.value",
        "permutation_p",
        "perm_p",
        "p_perm",
        "permutation_p_value",
    )
    for name, scope in (("pcatest_global.csv", "global"), ("pcatest_axes.csv", "axis")):
        rel = files.get(name)
        if not rel:
            continue
        path = root / rel
        frame = _read_frame(path) if path.is_file() else None
        if frame is None or len(frame) == 0:
            continue
        columns = _lower_columns(frame)
        p_column = next((columns[key] for key in probability_names if key in columns), None)
        if p_column is None:
            items.append(
                _item(
                    item_id=f"pcatest_{scope}_unavailable",
                    label=("PCAtest 结果" if zh else "PCAtest result"),
                    value=None,
                    display_value=(
                        "缺少 p 值列，不能报告结构检验结果"
                        if zh
                        else "no p-value column; the structure test is not reported"
                    ),
                    meaning=("缺少可报告统计量。" if zh else "No reportable statistic."),
                    limitations=["不以 other 列替代 p 值。" if zh else "Other columns are not substituted for p."],
                    source=rel,
                    source_path=f"${scope}.p_value",
                    evidence_gap=True,
                )
            )
            continue
        label_column = (
            columns.get("test")
            if scope == "global"
            else (columns.get("axis") or columns.get("component") or columns.get("pc"))
        )
        for _, row in frame.iterrows():
            raw = row[p_column]
            number = _as_float(raw)
            label_value = str(row[label_column]) if label_column and label_column in frame.columns else scope
            zero = number == 0
            items.append(
                _item(
                    item_id=f"pcatest_{scope}_{len(items)}",
                    label=(
                        f"PCAtest 全局统计量 {label_value}"
                        if scope == "global" and zh
                        else f"PCAtest global statistic {label_value}"
                        if scope == "global"
                        else f"PCAtest 轴 {label_value} 的 p 值"
                        if zh
                        else f"PCAtest axis {label_value} p value"
                    ),
                    value=number,
                    display_value=(
                        "p = 0（本次置换未出现超越；保留原始 0）"
                        if zero and zh
                        else "p = 0 (no permutation exceeded the observed value; kept as the raw 0)"
                        if zero
                        else f"p = {format_pvalue(number)}"
                    ),
                    meaning=(
                        "检验主成分结构是否强于随机结构。"
                        if zh
                        else "Tests whether the principal-component structure exceeds a random structure."
                    ),
                    limitations=[
                        (
                            "全局统计量与逐轴 p 值不能互换；PCAtest 不是组间差异检验，也不提供方向。"
                            if zh
                            else (
                                "Global statistics and per-axis p values are not interchangeable; PCAtest is"
                                " not a group-difference test and gives no direction."
                            )
                        )
                    ],
                    source=rel,
                    source_path=f"${scope}.{p_column}",
                    kind="p",
                )
            )
    if not items:
        return None
    return {
        "id": "multivariate_structure",
        "title": ("多变量结构检验", "Multivariate structure test"),
        "items": items,
        "notes": [],
    }


# ---------------------------------------------------------------------------
# Method facts
# ---------------------------------------------------------------------------


def _describe_method(name: str, value: Any, *, zh: bool) -> dict[str, Any] | None:
    concept = _concept_for(name)
    if concept is None:
        return None
    if concept in _AUDIT_ONLY_CONCEPTS:
        return {"placement": AUDIT, "concept": concept, "display": str(value)}
    text = str(value).strip()
    lowered = text.casefold()
    if concept == "transform":
        term = _term(_TRANSFORM_TERMS, text, zh)
        if term is None:
            return {
                "placement": AUDIT,
                "concept": concept,
                "display": text,
                "label": _label(concept, zh),
                "unmapped_value": text,
            }
        display = term
    elif concept == "scaling":
        term = _term(_SCALING_TERMS, text, zh)
        if term is None:
            return {
                "placement": AUDIT,
                "concept": concept,
                "display": text,
                "label": _label(concept, zh),
                "unmapped_value": text,
            }
        display = term
    elif concept == "univariate_test":
        method = _TEST_METHODS.get(lowered)
        if method:
            display = method[0] if zh else method[1]
        else:
            return {
                "placement": READER,
                "concept": concept,
                "display": text,
                "label": _label(concept, zh),
                "meaning": (
                    "检验方法未获语义映射，按审计原名保留。"
                    if zh
                    else "The test has no semantic mapping; the audited name is kept."
                ),
                "limitations": [
                    (
                        "未映射的检验名称不能推断其分布假设。"
                        if zh
                        else "An unmapped test name does not establish its distributional assumptions."
                    )
                ],
            }
    elif concept == "multiple_testing":
        adjustment = _term(_ADJUSTMENT_METHODS, text, zh)
        display = adjustment or text
    elif concept == "vip":
        display = format_threshold(value)
    elif concept == "validation_scope":
        if "fixed" in lowered:
            display = (
                "在既定输入矩阵上进行内部验证（若上游预处理曾在全样本上完成，则未纳入训练折）"
                if zh
                else (
                    "Internal validation on the fixed input matrix (if an upstream preprocessing"
                    " step was applied to all samples, it was not refitted inside the training "
                    "folds)"
                )
            )
        elif "fold" in lowered or "nested" in lowered:
            display = (
                "预处理在训练折内部重拟合的交叉验证"
                if zh
                else "Cross-validation with preprocessing refitted inside the training folds"
            )
        else:
            display = text
    elif concept == "cv_folds":
        count = _as_int(value)
        display = (
            f"{count} 折内部交叉验证"
            if count is not None and zh
            else f"{count}-fold internal cross-validation"
            if count is not None
            else text
        )
    elif concept == "components":
        count = _as_int(value)
        if lowered in {"fixed", "preset", "manual"}:
            display = (
                "成分数预先固定，不称自动最优"
                if zh
                else "Component count fixed in advance; not called automatically optimal"
            )
        elif lowered == "cv":
            display = (
                "使用内部交叉验证选择成分数（不是独立外部验证）"
                if zh
                else "Component count selected using internal cross-validation, not independent external validation"
            )
        elif count is not None:
            display = f"{count} 个预测成分" if zh else f"{count} predictive components"
        else:
            display = text
    elif concept == "orthogonal":
        count = _as_int(value)
        if lowered in {"auto", "true", "yes"}:
            display = "自动选择正交成分" if zh else "Orthogonal components selected automatically"
        elif count is not None:
            display = f"{count} 个正交成分" if zh else f"{count} orthogonal components"
        else:
            display = text
    else:
        display = str(value)
    limitations = []
    if concept == "multiple_testing":
        limitations.append(
            "以校正后 p 值判定，不能与原始 p 值互换；阈值与判定分离。"
            if zh
            else (
                "Decisions use the adjusted p value, which is not interchangeable with the "
                "raw p; display and decision stay separate."
            )
        )
    if concept == "validation_scope" and "fixed input matrix" in display:
        limitations.append(
            "内部验证不等于独立外部验证。" if zh else "Internal validation is not independent external validation."
        )
    return {
        "placement": READER,
        "concept": concept,
        "label": _label(concept, zh),
        "display": display,
        "meaning": _meaning(concept, zh),
        "limitations": limitations,
    }


def _same_scoped_value(left: Any, right: Any) -> bool:
    left_number, right_number = _as_float(left), _as_float(right)
    if left_number is not None and right_number is not None:
        return left_number == right_number
    return left == right


def _verified_scoped_sources(entry: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Independently verify a claimed per-producer fact from its own evidence.

    The ``scope``/``resolved`` flags are not trusted on their own. A fact is
    scoped only when it is ambiguous, resolved, has no unresolved reason, every
    entry carries a non-empty producer/source/source_path, each producer holds
    exactly one consistent value, no entry comes from a generic ``unscoped``
    container, and more than one producer is present. Anything else stays
    unresolved so the reader remains partial.
    """
    if not isinstance(entry, dict) or entry.get("status") != "ambiguous":
        return None
    if entry.get("scope") != "per_producer" or entry.get("resolved") is not True:
        return None
    if entry.get("unresolved_reasons"):
        return None
    by_producer: dict[str, dict[str, Any]] = {}
    for item in entry.get("by_source") or []:
        if not isinstance(item, dict):
            return None
        producer = str(item.get("producer") or "").strip()
        if (not producer or not str(item.get("source") or "").strip()
                or not str(item.get("source_path") or "").strip()):
            return None
        if str(item.get("producer_status") or "") == "unscoped":
            return None
        kept = by_producer.get(producer)
        if kept is None:
            by_producer[producer] = item
        elif not _same_scoped_value(kept.get("value"), item.get("value")):
            return None
    if len(by_producer) < 2:
        return None
    return list(by_producer.values())


def _producer_scoped_items(
    name: str,
    entry: dict[str, Any],
    *,
    zh: bool,
) -> dict[str, Any] | None:
    """Reader/audit items for a verified producer-scoped parameter.

    Two identified producers (e.g. a global PLS model and OPLS models) may each
    execute a different, documented value. The reader gets one item per exact
    producer instead of a global value or a first-wins collapse. Unverified
    producer identity/source or a same-producer conflict stays unresolved (``None``).
    """
    sources = _verified_scoped_sources(entry)
    if not sources:
        return None
    described: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for item in sources:
        description = _describe_method(name, item.get("value"), zh=zh)
        if description is None:
            return None
        described.append((item, description))
    reader: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    label = name
    for position, (item, description) in enumerate(described, 1):
        producer = str(item.get("producer") or "")
        concept = description["concept"]
        label = description.get("label") or _label(concept, zh)
        scoped_label = f"{label}（{producer}）" if zh else f"{label} ({producer})"
        if description["placement"] == AUDIT:
            audit.append(
                _item(
                    item_id=f"method_{concept}_{position}",
                    label=scoped_label,
                    value=item.get("value"),
                    display_value=str(description.get("display") or item.get("value")),
                    meaning=(
                        "完整复现参数，置于审计；按执行来源分别记录。"
                        if zh
                        else "Full reproduction parameter kept in the audit; recorded per execution source."
                    ),
                    source=item.get("source"),
                    source_path=item.get("source_path"),
                    placement=AUDIT,
                )
            )
            continue
        reader.append(
            _item(
                item_id=f"method_{concept}_{position}",
                label=scoped_label,
                value=item.get("value"),
                display_value=str(description.get("display")),
                meaning=str(description.get("meaning") or ""),
                limitations=list(description.get("limitations") or []),
                source=item.get("source"),
                source_path=item.get("source_path"),
            )
        )
    if not reader and not audit:
        return None
    return {"name": name, "label": label, "items": reader, "audit_items": audit}


def _build_method_items(
    method_facts: dict[str, Any],
    *,
    zh: bool,
) -> dict[str, Any]:
    actual = (method_facts or {}).get("actual") or {}
    ambiguous = (method_facts or {}).get("ambiguous") or []
    reader: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    unmapped: list[str] = []
    limitations: list[str] = []
    producer_scoped: list[str] = []
    scoped_names: set[str] = set()
    seen: set[str] = set()
    for name, entry in actual.items():
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        if status == "ambiguous":
            scoped_items = _producer_scoped_items(
                str(entry.get("concept_name") or name), entry, zh=zh
            )
            if scoped_items is None:
                continue
            reader.extend(scoped_items["items"])
            audit.extend(scoped_items["audit_items"])
            producer_scoped.append(str(name))
            scoped_names.add(str(name))
            limitations.append(
                (
                    f"「{scoped_items['label']}」按执行来源分别适用，各来源取值分列，不合并为单一全局值。"
                    if zh
                    else f'"{scoped_items["label"]}" applies per execution source; values are listed '
                    "per source and are not merged into one global value."
                )
            )
            continue
        if status != "observed":
            continue
        described = _describe_method(str(entry.get("concept_name") or name), entry.get("value"), zh=zh)
        if described is None:
            unmapped.append(str(name))
            audit.append(
                _item(
                    item_id=f"method_{name}",
                    label=str(name),
                    value=entry.get("raw_value", entry.get("value")),
                    display_value=str(entry.get("raw_value", entry.get("value"))),
                    meaning=(
                        "未映射的方法字段，仅保留在审计。"
                        if zh
                        else "Unmapped method field retained in the audit only."
                    ),
                    source=entry.get("source"),
                    source_path=entry.get("source_path"),
                    placement=AUDIT,
                )
            )
            continue
        concept = described["concept"]
        if described["placement"] == AUDIT:
            audit.append(
                _item(
                    item_id=f"method_{concept}",
                    label=described.get("label") or _label(concept, zh),
                    value=entry.get("value"),
                    display_value=str(described.get("display") or entry.get("value")),
                    meaning=("完整复现参数，置于审计。" if zh else "Full reproduction parameter kept in the audit."),
                    source=entry.get("source"),
                    source_path=entry.get("source_path"),
                    placement=AUDIT,
                )
            )
            continue
        scope_key = concept + ":" + str(entry.get("source") or "")
        if scope_key in seen and described.get("unmapped_value") is None:
            continue
        seen.add(scope_key)
        reader.append(
            _item(
                item_id=f"method_{concept}",
                label=described.get("label") or _label(concept, zh),
                value=entry.get("value"),
                display_value=str(described.get("display")),
                meaning=str(described.get("meaning") or ""),
                limitations=list(described.get("limitations") or []),
                source=entry.get("source"),
                source_path=entry.get("source_path"),
            )
        )
    unresolved: list[str] = []
    for item in ambiguous:
        if not isinstance(item, dict):
            continue
        name = str(item.get("fact"))
        if name in scoped_names:
            # Fully sourced per-producer values are already presented/itemised above.
            continue
        unresolved.append(name)
        values = "；".join(
            f"{entry.get('producer')}={entry.get('value')}"
            for entry in item.get("values") or []
            if isinstance(entry, dict)
        )
        reader.append(
            _item(
                item_id=f"method_ambiguous_{name}",
                label=_label(_concept_for(name) or "unknown", zh) if _concept_for(name) else name,
                value=None,
                display_value=(
                    f"多个执行来源取值不一致（{values}），不能作为全局参数"
                    if zh
                    else f"Values differ across producers ({values}); not a global parameter"
                ),
                meaning=(
                    "冲突保留在正文，具体来源见审计。"
                    if zh
                    else "The conflict stays visible; sources are in the audit."
                ),
                limitations=[
                    (
                        "不同 producer 的同一参数不能取首个审计当作全局事实。"
                        if zh
                        else "The first audit is not taken as a global fact for a parameter that differs across "
                        "producers."
                    )
                ],
                source=None,
                source_path="$execution_method_facts.ambiguous",
            )
        )
        limitations.append(
            (
                "方法参数在不同执行来源之间不一致，不能作为全局参数："
                if zh
                else "A method parameter differs across execution sources and is not a global parameter: "
            )
            + name
        )
    return {
        "items": reader,
        "audit_items": audit,
        "unmapped": unmapped,
        "ambiguous": sorted(set(unresolved)),
        "producer_scoped": sorted(set(producer_scoped)),
        "limitations": limitations,
    }


def _build_univariate_section(statistics: list[dict[str, Any]], *, zh: bool) -> dict[str, Any] | None:
    items: list[dict[str, Any]] = []
    notes: list[str] = []
    limitations: list[str] = []
    multiple = len(statistics) > 1
    for index, stats in enumerate(statistics, 1):
        if not isinstance(stats, dict) or not stats:
            continue
        suffix = (f"（比较 {index}）" if zh else f" (comparison {index})") if multiple else ""
        source = stats.get("source")
        method_raw = stats.get("effective_test_method") or stats.get("test_method")
        method = _TEST_METHODS.get(str(method_raw or "").strip().casefold())
        method_evidenced = method is not None
        if method:
            display = method[0] if zh else method[1]
            meaning = method[2] if zh else method[3]
        else:
            display = (
                str(method_raw)
                if method_raw
                else ("检验方法未获唯一证据" if zh else "test method not uniquely evidenced")
            )
            meaning = (
                "检验方法未获语义映射时，不推断其假设。"
                if zh
                else "Without a semantic mapping, the test's assumptions are not inferred."
            )
            limitations.append(
                "单变量检验方法未获唯一证据，显著性解释不完整。"
                if zh
                else "The univariate test is not uniquely evidenced; significance interpretation is incomplete."
            )
        items.append(
            _item(
                item_id=f"univariate_test_{index}",
                label=("单变量检验方法" if zh else "Univariate test") + suffix,
                value=method_raw,
                display_value=display,
                meaning=meaning,
                source=source,
                source_path="$.differential_statistics.effective_test_method",
                evidence_gap=not method_evidenced,
            )
        )
        group1, group2 = stats.get("group1"), stats.get("group2")
        if group1 is not None or group2 is not None:
            effect_formula = str(stats.get("effect_size_method") or "").strip().casefold()
            effect_label = str(stats.get("effect_label") or "").strip()
            if effect_formula == "log2_mean_ratio" and group1 is not None and group2 is not None:
                direction = (
                    f"比较组 {group2} 与参照组 {group1}；效应量为 log2(mean({group2})/mean({group1}))，"
                    f"正值表示 {group2} 高于 {group1}"
                    if zh
                    else f"Comparison group {group2} against reference group {group1}; the effect is "
                    f"log2(mean({group2})/mean({group1})), so a positive value means {group2} exceeds {group1}"
                )
                limitations_dir = []
            else:
                label = effect_label or ("未获唯一证据" if zh else "not uniquely evidenced")
                direction = (
                    f"比较组 {group2} 与参照组 {group1}；效应量定义为「{label}」，方向按该定义解释，不按列顺序推断"
                    if zh
                    else f"Comparison group {group2} against reference group {group1}; the effect is defined as "
                    f'"{label}", and direction follows that definition rather than column order'
                )
                limitations_dir = [
                    (
                        "效应量公式未获 log2 均值比证据时，不把尺度均值差称 log2 倍数变化。"
                        if zh
                        else "Without log2 mean-ratio evidence, a scale mean difference is not called a log2 "
                        "fold change."
                    )
                ]
            items.append(
                _item(
                    item_id=f"univariate_contrast_{index}",
                    label=("比较方向" if zh else "Contrast direction") + suffix,
                    value={"group1": group1, "group2": group2},
                    display_value=direction,
                    meaning=(
                        "组对与效应方向来自实际统计审计。"
                        if zh
                        else "Groups and effect direction come from the statistical audit."
                    ),
                    limitations=limitations_dir,
                    source=source,
                    source_path="$.differential_statistics.group1/group2",
                )
            )
        use_fdr = stats.get("use_fdr")
        padj = stats.get("padj_threshold")
        pvalue = stats.get("pvalue_threshold")
        adjust_raw = stats.get("p_adjust") or stats.get("adjust_method") or stats.get("multiple_testing")
        if not adjust_raw and stats.get("bh_family_size") is not None:
            adjust_raw = "BH"
        adjust = _term(_ADJUSTMENT_METHODS, adjust_raw, zh) if adjust_raw else None
        if use_fdr is True:
            significance_gap = padj is None or adjust is None
            if padj is None:
                display = (
                    "启用了多重检验校正，但校正后 p 值阈值缺失（unknown）"
                    if zh
                    else "Multiple-testing correction enabled but the adjusted p threshold is missing (unknown)"
                )
                limitations.append(
                    "多重检验校正已启用但阈值缺失，不能写成一个具体判定门槛。"
                    if zh
                    else "Correction is enabled but its threshold is missing; no concrete decision gate is reported."
                )
            elif adjust:
                display = (
                    f"{adjust}；以校正后 p 值 {format_threshold(padj, '<')} 判定"
                    if zh
                    else f"{adjust}; decisions use adjusted p {format_threshold(padj, '<')}"
                )
            else:
                display = (
                    f"以校正后 p 值 {format_threshold(padj, '<')} 判定（校正方法未获唯一证据，不以具体校正方法命名）"
                    if zh
                    else f"Decisions use adjusted p {format_threshold(padj, '<')} (the adjustment method is not "
                    f"uniquely evidenced and no specific correction is named)"
                )
                limitations.append(
                    "只有多重检验开关事实、缺少校正方法证据时，不以 BH 命名。"
                    if zh
                    else "With only an on/off fact and no adjustment-method evidence, the correction is not called BH."
                )
            items.append(
                _item(
                    item_id=f"univariate_significance_{index}",
                    label=("显著性判定" if zh else "Significance rule") + suffix,
                    value={"use_fdr": use_fdr, "padj_threshold": padj},
                    display_value=display,
                    meaning=(
                        "校正后 p 值用于判定，与原始 p 值不互换。"
                        if zh
                        else "Adjusted p values drive the decision and are not interchangeable with raw p values."
                    ),
                    source=source,
                    source_path="$.differential_statistics.use_fdr/padj_threshold",
                    evidence_gap=significance_gap,
                )
            )
        elif use_fdr is False:
            if pvalue is not None:
                display = (
                    f"未使用多重检验校正；以原始 p 值 {format_threshold(pvalue, '<')} 判定"
                    if zh
                    else f"No multiple-testing correction; decisions use raw p {format_threshold(pvalue, '<')}"
                )
            else:
                display = (
                    "未使用多重检验校正，但原始 p 阈值缺失（unknown）"
                    if zh
                    else "No multiple-testing correction, but the raw p threshold is missing (unknown)"
                )
                limitations.append(
                    "显著性判定声明未校正，却没有原始 p 阈值证据，判定门槛不完整。"
                    if zh
                    else "The decision claims no correction yet provides no raw p threshold; the gate is incomplete."
                )
            items.append(
                _item(
                    item_id=f"univariate_significance_{index}",
                    label=("显著性判定" if zh else "Significance rule") + suffix,
                    value={"use_fdr": use_fdr, "pvalue_threshold": pvalue},
                    display_value=display,
                    meaning=(
                        "原始 p 值判定不控制多重检验错误率。"
                        if zh
                        else "Raw-p decisions do not control the multiple-testing error rate."
                    ),
                    source=source,
                    source_path="$.differential_statistics.use_fdr/pvalue_threshold",
                    evidence_gap=pvalue is None,
                )
            )
        else:
            display = (
                "显著性判定方式（是否校正、阈值）未获唯一证据"
                if zh
                else "The significance rule (correction and threshold) is not uniquely evidenced"
            )
            items.append(
                _item(
                    item_id=f"univariate_significance_{index}",
                    label=("显著性判定" if zh else "Significance rule") + suffix,
                    value={"use_fdr": use_fdr, "pvalue_threshold": pvalue, "padj_threshold": padj},
                    display_value=display,
                    meaning=(
                        "判定门槛不明时，不把计划阈值写成实际判定条件。"
                        if zh
                        else "Without a known gate, planned thresholds are not stated as applied decisions."
                    ),
                    source=source,
                    source_path="$.differential_statistics.use_fdr",
                    evidence_gap=True,
                )
            )
            limitations.append(
                "显著性判定方式（是否校正、阈值）未获唯一证据。"
                if zh
                else "The significance rule (correction and threshold) is not uniquely evidenced."
            )
        gate = stats.get("use_fc_threshold")
        threshold = stats.get("log2fc_threshold")
        effect_label = str(stats.get("effect_label") or "").strip()
        formula = str(stats.get("effect_size_method") or "").strip().casefold()
        effect_name = (
            "log2 倍数变化"
            if formula == "log2_mean_ratio" and zh
            else "log2 fold change"
            if formula == "log2_mean_ratio"
            else (effect_label or ("效应量" if zh else "effect size"))
        )
        if gate is True and threshold is not None:
            display = (
                f"同时要求绝对 {effect_name} {format_threshold(threshold, '>=')}"
                if zh
                else f"An absolute {effect_name} of {format_threshold(threshold, '>=')} is also required"
            )
        elif gate is True:
            display = (
                "启用了效应量阈值，但阈值缺失（unknown），不能视为已带具体门槛"
                if zh
                else "An effect-size gate is enabled but its threshold is missing (unknown); no concrete"
                " gate is claimed"
            )
            limitations.append(
                "效应量阈值已启用但执行审计未给出阈值，不能只写“已启用”。"
                if zh
                else 'The effect gate is enabled but the audit gives no threshold; "enabled" alone is not reported.'
            )
        elif gate is False:
            display = (
                "本次未使用倍数变化/效应量筛选阈值"
                if zh
                else "No fold-change or effect-size selection threshold was applied in this run"
            )
        else:
            display = "效应量阈值是否启用未获证据" if zh else "Whether an effect-size gate was applied is not evidenced"
        items.append(
            _item(
                item_id=f"univariate_effect_gate_{index}",
                label=("效应量筛选阈值" if zh else "Effect-size gate") + suffix,
                value={"use_fc_threshold": gate, "log2fc_threshold": threshold},
                display_value=display,
                meaning=(
                    "阈值保留实际比较符与判定精度，展示舍入不参与判定。"
                    if zh
                    else "The audited operator and decision precision are kept; display rounding never "
                    "drives the decision."
                ),
                limitations=[
                    (
                        "判定只用原值；把 >= 写成 > 会改变入选集合。"
                        if zh
                        else "Decisions use raw values; turning >= into > would change the selected set."
                    )
                ],
                source=source,
                source_path="$.differential_statistics.use_fc_threshold/log2fc_threshold",
                evidence_gap=gate is True and threshold is None,
            )
        )
        scale = stats.get("test_scale")
        if scale:
            items.append(
                _item(
                    item_id=f"univariate_scale_{index}",
                    label=("检验尺度" if zh else "Test scale") + suffix,
                    value=scale,
                    display_value=(
                        {
                            "transformed, unscaled input": "变换后、未缩放的输入值",
                            "original source values (untransformed)": "原始观测值（未变换）",
                        }.get(str(scale), str(scale))
                        if zh
                        else str(scale)
                    ),
                    meaning=(
                        "显著性在该尺度上计算；不同尺度的均值差不可互换。"
                        if zh
                        else (
                            "Significance is computed on this scale; mean differences from another scale"
                            " are not interchangeable."
                        )
                    ),
                    source=source,
                    source_path="$.differential_statistics.test_scale",
                )
            )
        family = stats.get("univariate_family_size") or stats.get("bh_family_size")
        if family is not None:
            items.append(
                _item(
                    item_id=f"univariate_family_{index}",
                    label=("单变量检验家族（分母）" if zh else "Univariate family (denominator)") + suffix,
                    value=family,
                    display_value=format_count(family),
                    meaning=(
                        "多重检验校正与筛选比例所用的特征分母。"
                        if zh
                        else "Feature denominator used for correction and selection fractions."
                    ),
                    source=source,
                    source_path="$.differential_statistics.univariate_family_size",
                    kind="count",
                )
            )
    if not items:
        return None
    return {
        "id": "univariate",
        "title": ("单特征差异检验", "Univariate difference tests"),
        "items": items,
        "notes": notes,
        "limitations": limitations,
    }


def _context_items(figures: list[dict[str, Any]], *, zh: bool) -> dict[str, Any]:
    """Observed model-input size from actual score rows; never a transferred denominator."""
    samples: dict[int, list[str]] = {}
    for figure in figures:
        if str(figure.get("plot_type") or "") not in {"pca", "plsda", "oplsda"}:
            continue
        stats = ((figure.get("data_narrative") or {}).get("stats") or {}) if isinstance(figure, dict) else {}
        count = _as_int(stats.get("n_samples"))
        if count is None:
            continue
        samples.setdefault(count, []).append(str(figure.get("figure_id") or "figure"))
    if not samples:
        return {"items": [], "notes": []}
    if len(samples) > 1:
        detail = "；".join(f"{count}: {', '.join(ids)}" for count, ids in sorted(samples.items()))
        return {
            "items": [],
            "notes": [
                (f"不同得分图的样本数不一致（{detail}），正文不报告单一模型样本数。")
                if zh
                else (f"Score figures disagree on sample counts ({detail}); no single model sample size is reported.")
            ],
        }
    count, ids = next(iter(samples.items()))
    return {
        "items": [
            _item(
                item_id="model_samples",
                label=("模型输入样本数" if zh else "Model input samples"),
                value=count,
                display_value=format_count(count),
                meaning=(
                    "来自实际得分表的样本数，不自动作为其他分析的分母。"
                    if zh
                    else "Samples in the actual score table; not automatically a denominator for other analyses."
                ),
                source=ids[0],
                source_path="$figure.data_narrative.stats.n_samples",
                kind="count",
            )
        ],
        "notes": [],
    }


def build_presentation(
    *,
    inventory: dict[str, Any] | None = None,
    figures: list[dict[str, Any]] | None = None,
    assessment: dict[str, Any] | None = None,
    zh: bool = True,
) -> dict[str, Any]:
    """Map audited facts to reader/methods/statistics display items."""
    inventory = inventory or {}
    figures = figures or []
    assessment = assessment or {}
    method_facts = dict(assessment.get("execution_method_facts") or {})
    method_facts["actual"] = dict(method_facts.get("actual") or {})
    # Producer-local values stay separate; do not infer one global transform.
    for record in assessment.get("execution_audits") or []:
        facts = record.get("facts") or {}
        for key in ("transform_method", "scale_method", "component_selection", "predictive_components_used"):
            if facts.get(key) is not None:
                method_facts["actual"][str(record.get("path")) + ":" + key] = {
                    "status": "observed",
                    "value": facts[key],
                    "source": record.get("path"),
                    "source_path": "$." + key,
                    "concept_name": key,
                }
    method = _build_method_items(method_facts, zh=zh)
    limitations: list[str] = list(method["limitations"])
    reasons: list[dict[str, Any]] = []

    root = _results_root(inventory, figures)
    files = _inventory_files(inventory) if root is not None else {}

    sections: list[dict[str, Any]] = []
    if root is not None and files:
        model_section = _model_validation_section(files, root, zh)
        context = _context_items(figures, zh=zh)
        model_section["items"] = context["items"] + model_section["items"]
        model_section["notes"] = context["notes"] + model_section["notes"]
        if model_section["items"]:
            sections.append(model_section)
        pcatest = _pcatest_section(files, root, zh)
        if pcatest:
            sections.append(pcatest)
    univariate = _build_univariate_section(assessment.get("differential_statistics") or [], zh=zh)
    if univariate:
        sections.append(univariate)
        limitations.extend(univariate.get("limitations") or [])

    # Significant evidence gaps are reader-visible and downgrade the delivery.
    for section in sections:
        for item in section.get("items") or []:
            if item.get("evidence_gap"):
                reasons.append({"code": "method_evidence_gap", "detail": f"{section['id']}:{item['id']}"})
    if method["ambiguous"]:
        reasons.append({"code": "method_parameter_conflict", "detail": ", ".join(method["ambiguous"])})
    # Per-producer scoped values are disclosed, not treated as an unresolved conflict.
    producer_scoped = list(method.get("producer_scoped") or [])
    # Language gaps recorded by the figure narrative templates.
    language_gaps: list[str] = []
    for figure in figures:
        narrative = figure.get("data_narrative") or {}
        if not isinstance(narrative, dict):
            continue
        if narrative.get("template_language") and narrative["template_language"] != ("zh" if zh else "en"):
            language_gaps.append(str(figure.get("plot_type") or figure.get("figure_id") or "figure"))
        for gap in narrative.get("language_gaps") or []:
            language_gaps.append(str(gap))
    language_gaps = list(dict.fromkeys(gap for gap in language_gaps if gap))
    if language_gaps:
        reasons.append({"code": "figure_narrative_language_gap", "detail": ", ".join(language_gaps)})
        limitations.append(
            (
                "以下图型的数据支撑模板尚未完成语言转换，图注数据句保留原文并列入审计："
                if zh
                else (
                    "The data-support templates for these plot types are not yet language-"
                    "converted; their sentences remain in the source language and are listed in "
                    "the audit: "
                )
            )
            + ", ".join(language_gaps)
        )

    refs: dict[str, str] = {}

    def _assign(section: dict[str, Any], prefix: str) -> None:
        for position, item in enumerate(section.get("items") or [], 1):
            ref = f"{prefix}{position}"
            item["ref"] = ref
            refs[ref] = str(item.get("source") or "")

    for index, section in enumerate(sections, 1):
        _assign(section, f"S{index}.")
    for index, item in enumerate(method["items"], 1):
        item["ref"] = f"M{index}"
        item["placement"] = READER
    for item in method["audit_items"]:
        item["placement"] = AUDIT

    status = "partial" if reasons else "ok"
    return {
        "status": status,
        "reasons": reasons,
        "method_items": method["items"],
        "method_audit_items": method["audit_items"],
        "unmapped_method_facts": method["unmapped"],
        "producer_scoped_method_facts": producer_scoped,
        "statistics": sections,
        "refs": refs,
        "limitations": list(dict.fromkeys(text for text in limitations if text)),
    }


__all__ = [
    "build_presentation",
    "format_count",
    "format_effect",
    "format_metric",
    "format_pvalue",
    "format_ratio",
    "format_threshold",
    "localize_known_text",
    "objective_is_foreign",
]
