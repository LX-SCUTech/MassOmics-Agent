"""M5 QC 规则引擎单元测试（T5.3~T5.11 / T5.14）。"""

import pytest

from agent_b.artifact_bridge import scan_output_as_tool_result
from src.quality_engine import (
    apply_retry_fix,
    parse_quality_thresholds,
    run_quality_checks,
)


def _sr(**overrides):
    """构造结构化结果 fixture。"""
    base = {
        "tool": "x",
        "success": True,
        "files_created": [],
        "total_files": 0,
        "total_size_bytes": 0,
        "csv_summaries": {},
        "summary_contents": {},
        "metrics": {},
        "warnings": [],
        "errors": [],
    }
    base.update(overrides)
    return base


def _mkfile(tmp_path, name, content="a,b,c\n1,2,3\n"):
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return str(p)


# ---------- 阈值解析 ----------


class TestThresholdParsing:
    @pytest.mark.parametrize("name,prefix", [
        ("statistical_analysis_simca_result.csv", "检查输出目录中是否存在"),
        ("fbmn_nodes.csv", "检查输出目录中是否存在"),
        ("library_match_cosine_result.csv", "检查输出"),
    ])
    def test_chinese_instruction_is_not_part_of_artifact_name(self, tmp_path, name, prefix):
        _mkfile(tmp_path, name)
        sr = scan_output_as_tool_result("test_tool", str(tmp_path))
        qc = run_quality_checks(sr, prefix + name + "，文件非空。")
        assert qc["passed"], qc["issues"]
        assert qc["metrics"]["target_csv"] == name
        assert not run_quality_checks(sr, prefix + "missing.csv")["passed"]

    def test_explicit_quoted_unicode_filename_is_preserved(self, tmp_path):
        _mkfile(tmp_path, "统计结果.csv")
        sr = scan_output_as_tool_result("test_tool", str(tmp_path))
        # Standard quotes/backticks and Chinese double quotes mark artifact boundaries.
        qc = run_quality_checks(sr, '检查输出“统计结果.csv”')
        assert qc["passed"], qc["issues"]
        assert qc["metrics"]["target_csv"] == "统计结果.csv"

    def test_cosine_legacy_match_name_uses_actual_producer_output(self, tmp_path):
        (tmp_path / "library_match_cosine_result.csv").write_text("feature_id,score\n001,0.9\n")
        sr = scan_output_as_tool_result("library_match_cosine", str(tmp_path))
        qc = run_quality_checks(sr, "检查 output_dir 下是否包含 matched_library.csv")
        assert qc["passed"], qc["issues"]
        assert qc["metrics"]["target_csv"] == "library_match_cosine_result.csv"
        assert not run_quality_checks(sr, "matched_library.csv >= 2 rows")["passed"]
        sr["tool"] = "other_tool"
        assert not run_quality_checks(sr, "matched_library.csv exists")["passed"]

    def test_min_rows_variants(self):
        for text in ["≥100 行", "at least 50 rows", ">=20 rows", "80 行以上", "含 10 rows"]:
            out = parse_quality_thresholds(text)
            assert out["min_rows"] is not None, text

    def test_required_columns(self):
        out = parse_quality_thresholds("contains column 'feature_id' and 'mz' columns")
        assert "feature_id" in out["required_columns"]
        assert "mz" in out["required_columns"]

    def test_target_csv(self):
        out = parse_quality_thresholds("feature_table.csv exists and has ≥100 rows")
        assert out["target_csv"] == "feature_table.csv"
        assert out["min_rows"] == 100

    def test_key_summary_line(self):
        out = parse_quality_thresholds("summary.txt contains 'Total differential metabolites:'")
        assert out["key_summary_line"] == "Total differential metabolites:"

    def test_empty_text_defaults(self):
        out = parse_quality_thresholds("")
        assert out["min_rows"] is None
        assert out["required_columns"] == []

    def test_allow_empty_result(self):
        out = parse_quality_thresholds("library result CSV exists; no-match result may be empty")
        assert out["allow_empty"] is True


# ---------- 规则 R1-R7 ----------


class TestR1:
    def test_no_errors_pass(self):
        qc = run_quality_checks(_sr(), mcp_is_error=False)
        assert qc["rule_hits"]["R1"] is True

    def test_errors_fail(self):
        qc = run_quality_checks(_sr(errors=["boom"]))
        assert qc["rule_hits"]["R1"] is False
        assert not qc["passed"]

    def test_mcp_is_error_fail(self):
        qc = run_quality_checks(_sr(), mcp_is_error=True)
        assert qc["rule_hits"]["R1"] is False


class TestR2R3:
    def test_files_exist_and_nonempty(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        (d / "feature_table.csv").write_text("a\n1\n", encoding="utf-8")
        files = [{"path": "feature_table.csv", "size_bytes": 4, "is_empty": False, "directory": str(d)}]
        qc = run_quality_checks(_sr(files_created=files))
        assert qc["rule_hits"]["R2"] is True
        assert qc["rule_hits"]["R3"] is True

    def test_missing_file_on_disk_fails_r2(self, tmp_path):
        files = [{"path": "ghost.csv", "size_bytes": 4, "is_empty": False, "directory": str(tmp_path)}]
        qc = run_quality_checks(_sr(files_created=files))
        assert qc["rule_hits"]["R2"] is False

    def test_empty_file_fails_r3(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        (d / "x.csv").write_text("", encoding="utf-8")
        files = [{"path": "x.csv", "size_bytes": 0, "is_empty": True, "directory": str(d)}]
        qc = run_quality_checks(_sr(files_created=files))
        assert qc["rule_hits"]["R3"] is False

    def test_no_files_fails_r2(self):
        qc = run_quality_checks(_sr())
        assert qc["rule_hits"]["R2"] is False


class TestR4R5R6:
    def test_explicit_empty_result_passes_r4(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        p = d / "matches.csv"
        p.write_text("feature_id,score\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "matches.csv", "size_bytes": p.stat().st_size, "directory": str(d)}],
            csv_summaries={"matches.csv": {"columns": ["feature_id", "score"], "row_count": 0}},
        )

        qc = run_quality_checks(
            sr, quality_check_text="library result CSV exists; no-match result may be empty"
        )

        assert qc["rule_hits"]["R4"] is True
        assert qc["passed"] is True

    def test_row_count_ok(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        p = d / "feature_table.csv"
        p.write_text("feature_id,mz\nf1,100\nf2,101\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "feature_table.csv", "size_bytes": 30, "is_empty": False, "directory": str(d)}],
            csv_summaries={"feature_table.csv": {"columns": ["feature_id", "mz"], "column_count": 2, "row_count": 2}},
        )
        qc = run_quality_checks(sr, quality_check_text="feature_table.csv ≥100 行 含 feature_id 列")
        assert qc["rule_hits"]["R4"] is False  # 2 < 100
        qc2 = run_quality_checks(sr, quality_check_text="feature_table.csv ≥1 行 含 feature_id 列")
        assert qc2["rule_hits"]["R4"] is True
        assert qc2["rule_hits"]["R5"] is True

    def test_missing_column_fails_r5(self):
        sr = _sr(csv_summaries={"f.csv": {"columns": ["mz"], "column_count": 1, "row_count": 5}})
        qc = run_quality_checks(sr, quality_check_text="contains column 'feature_id'")
        assert qc["rule_hits"]["R5"] is False

    def test_column_alias_satisfies_r5(self):
        # 管道 Stage5+ 用 'Feature' 作特征标识列，Stage7 QC 要求 'feature_id' → 别名满足
        sr = _sr(csv_summaries={"f.csv": {"columns": ["Feature", "compound_name"], "column_count": 2, "row_count": 5}})
        qc = run_quality_checks(sr, quality_check_text="contains 'feature_id', 'compound_name' columns")
        assert qc["rule_hits"]["R5"] is True

    def test_na_detection_fails_r6_when_plan_requires(self, tmp_path):
        # R6 无缺失仅在方案文本明确要求时严格（如插补阶段 "zero NA/NaN values"）
        d = tmp_path / "out"
        d.mkdir()
        p = d / "f.csv"
        p.write_text("a,b\n1,NA\n2,3\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "f.csv", "size_bytes": 10, "is_empty": False, "directory": str(d)}],
            csv_summaries={"f.csv": {"columns": ["a", "b"], "column_count": 2, "row_count": 2}},
        )
        qc = run_quality_checks(sr, quality_check_text="f.csv contains zero NA/NaN values")
        assert qc["rule_hits"]["R6"] is False

    def test_missing_tolerated_when_text_silent(self, tmp_path):
        # 方案文本未提缺失 → 容忍 NA（XCMS 特征表天然含缺失，回归需与基线一致）
        d = tmp_path / "out"
        d.mkdir()
        p = d / "f.csv"
        p.write_text("a,b\n1,NA\n2,3\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "f.csv", "size_bytes": 10, "is_empty": False, "directory": str(d)}],
            csv_summaries={"f.csv": {"columns": ["a", "b"], "column_count": 2, "row_count": 2}},
        )
        qc = run_quality_checks(sr, quality_check_text="f.csv ≥1 行")
        assert qc["rule_hits"]["R6"] is True

    def test_allow_missing_text_bypasses_r6(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        p = d / "f.csv"
        p.write_text("a,b\n1,NA\n2,3\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "f.csv", "size_bytes": 10, "is_empty": False, "directory": str(d)}],
            csv_summaries={"f.csv": {"columns": ["a", "b"], "column_count": 2, "row_count": 2}},
        )
        qc = run_quality_checks(sr, quality_check_text="允许缺失")
        assert qc["rule_hits"]["R6"] is True

    def test_target_csv_missing_fails_r4(self):
        sr = _sr(csv_summaries={"other.csv": {"columns": ["a"], "column_count": 1, "row_count": 9}})
        qc = run_quality_checks(sr, quality_check_text="feature_table.csv ≥1 行")
        assert qc["rule_hits"]["R4"] is False


class TestR7:
    def test_key_line_found(self):
        sr = _sr(summary_contents={"summary.txt": "Total differential metabolites: 42"})
        qc = run_quality_checks(sr, quality_check_text="contains 'Total differential metabolites:'")
        assert qc["rule_hits"]["R7"] is True

    def test_key_line_missing(self):
        sr = _sr(summary_contents={"summary.txt": "nothing here"})
        qc = run_quality_checks(sr, quality_check_text="contains 'Total differential metabolites:'")
        assert qc["rule_hits"]["R7"] is False

    def test_r7_advisory_not_fatal(self, tmp_path):
        # R7 为告警级：摘要关键行文案差异不判失败（回归与基线一致）
        d = tmp_path / "out"
        d.mkdir()
        p = d / "f.csv"
        p.write_text("a\n1\n2\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "f.csv", "size_bytes": 6, "is_empty": False, "directory": str(d)}],
            csv_summaries={"f.csv": {"columns": ["a"], "column_count": 1, "row_count": 2}},
            summary_contents={"summary.txt": "Differential metabolites: 473"},
        )
        qc = run_quality_checks(sr, quality_check_text="f.csv ≥1 行; contains 'Total differential metabolites:'")
        assert qc["rule_hits"]["R7"] is False
        assert qc["passed"] is True

    def test_no_summary_and_no_mention_pass(self):
        qc = run_quality_checks(_sr())
        assert qc["rule_hits"]["R7"] is True


# ---------- 综合 + 重试 ----------


class TestRunQualityChecks:
    def test_passed_flag(self):
        qc = run_quality_checks(_sr())
        assert "passed" in qc
        assert "rule_hits" in qc
        assert "metrics" in qc
        assert "retry" in qc

    def test_all_pass(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        p = d / "feature_table.csv"
        p.write_text("feature_id,mz\nf1,100\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "feature_table.csv", "size_bytes": 22, "is_empty": False, "directory": str(d)}],
            csv_summaries={"feature_table.csv": {"columns": ["feature_id", "mz"], "column_count": 2, "row_count": 1}},
        )
        qc = run_quality_checks(sr)
        assert qc["passed"] is True
        assert qc["retry"]["action"] == "none"


class TestApplyRetryFix:
    def test_no_fix_when_tool_error(self):
        qc = run_quality_checks(_sr(errors=["x"]))
        fix = apply_retry_fix(qc, {})
        assert fix["action"] in ("no_fix",)

    def test_clean_output_on_bad_rows(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        p = d / "f.csv"
        p.write_text("a\n1\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "f.csv", "size_bytes": 4, "is_empty": False, "directory": str(d)}],
            csv_summaries={"f.csv": {"columns": ["a"], "column_count": 1, "row_count": 1}},
        )
        qc = run_quality_checks(sr, quality_check_text="f.csv ≥100 行")
        fix = apply_retry_fix(qc, {"output_dir": str(d)})
        assert fix["action"] == "clean_output"

    def test_param_clamp(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        p = d / "f.csv"
        p.write_text("a\n1\n", encoding="utf-8")
        sr = _sr(
            files_created=[{"path": "f.csv", "size_bytes": 4, "is_empty": False, "directory": str(d)}],
            csv_summaries={"f.csv": {"columns": ["a"], "column_count": 1, "row_count": 1}},
        )
        qc = run_quality_checks(sr, quality_check_text="f.csv ≥100 行")
        # tool_name 通过 _tool_name 传入，触发 validate_params_against_template 参数回退
        qc["tool_name"] = "statistical_analysis_mixomics"
        fix = apply_retry_fix(qc, {"output_dir": str(d), "pvalue_threshold": 1.5})
        assert fix["params"]["pvalue_threshold"] == 0.05  # 回退模板建议值

    def test_relocate_input(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        (d / "feature_table.csv").write_text("a\n1\n", encoding="utf-8")
        stage_dirs = [{"stage": "S2", "tool": "t", "output_dir": str(d)}]
        qc = run_quality_checks(_sr(), quality_check_text="")  # passed
        fix = apply_retry_fix(qc, {"input_dir": str(tmp_path / "missing")}, stage_output_dirs=stage_dirs)
        assert fix["params"]["input_dir"] == str(d)


# ---------- 真实结构化结果（_format_tool_result 形状） ----------


def test_with_real_format_result(tmp_path):
    d = tmp_path / "run" / "data_preprocessing" / "tool"
    d.mkdir(parents=True)
    (d / "feature_table.csv").write_text("feature_id,mz,rt_med\nf1,100,1.0\nf2,101,2.0\n", encoding="utf-8")
    (d / "summary.txt").write_text("Features after filtering: 2\n", encoding="utf-8")
    files = [
        {"path": "feature_table.csv", "size_bytes": 45, "is_empty": False, "directory": str(d)},
        {"path": "summary.txt", "size_bytes": 30, "is_empty": False, "directory": str(d)},
    ]
    sr = _sr(
        files_created=files,
        total_files=2,
        total_size_bytes=75,
        csv_summaries={
            "feature_table.csv": {"columns": ["feature_id", "mz", "rt_med"], "column_count": 3, "row_count": 2}
        },
        summary_contents={"summary.txt": "Features after filtering: 2\n"},
    )
    qc = run_quality_checks(sr, quality_check_text="feature_table.csv ≥1 行，含 feature_id/mz/rt_med 列")
    assert qc["passed"] is True


_MZMINE_CHECK = (
    "检查 output_dir 下是否存在 feature_table.csv 和 spectra.mgf。"
    "检查特征数量是否在合理范围（通常数千至数万）。"
)


def _native_mzmine_table(directory, name="feature_table_mzmine_Aligned gapfilled_quant_full.csv",
                         content="id,mz,rt,datafile:sample.mzML:area\n17,123.45,1,1000\n"):
    (directory / name).write_text(content, encoding="utf-8")
    return name


@pytest.mark.parametrize("tool", [
    "data_preprocessing_mzmine", "peak_detection_mzmine_adap",
    "peak_detection_mzmine_gridmass", "align_features_mzmine_joint_aligner",
])
def test_mzmine_native_table_satisfies_planner_filename(tmp_path, tool):
    name = _native_mzmine_table(tmp_path)
    sr = scan_output_as_tool_result(tool, str(tmp_path))
    qc = run_quality_checks(sr, _MZMINE_CHECK)
    assert qc["passed"], qc["issues"]
    assert qc["metrics"]["target_csv"] == name
    assert qc["metrics"]["target_csv_rows"] == 1


@pytest.mark.parametrize("content", [
    "id,mz,rt\n",  # Header-only exports must still fail R4.
    "id,score\n17,0.9\n",  # A filename alone does not make a feature table.
])
def test_mzmine_invalid_native_table_still_fails(tmp_path, content):
    _native_mzmine_table(tmp_path, content=content)
    qc = run_quality_checks(
        scan_output_as_tool_result("data_preprocessing_mzmine", str(tmp_path)), _MZMINE_CHECK,
    )
    assert not qc["passed"]
    assert not qc["rule_hits"]["R4"]


def test_mzmine_ambiguous_native_tables_fail_explicitly(tmp_path):
    _native_mzmine_table(tmp_path)
    _native_mzmine_table(tmp_path, "feature_table_mzmine_other_quant_full.csv")
    qc = run_quality_checks(
        scan_output_as_tool_result("data_preprocessing_mzmine", str(tmp_path)), _MZMINE_CHECK,
    )
    assert not qc["passed"]
    assert any("歧义" in issue for issue in qc["issues"])


@pytest.mark.parametrize("tool,check", [
    ("data_preprocessing_xcms", "feature_table.csv ≥1 行"),
    ("data_preprocessing_mzmine", "required_custom.csv ≥1 行"),
])
def test_native_alias_does_not_override_other_contracts(tmp_path, tool, check):
    _native_mzmine_table(tmp_path)
    qc = run_quality_checks(scan_output_as_tool_result(tool, str(tmp_path)), check)
    assert not qc["passed"]


def test_mzmine_exact_csv_requirement_has_priority(tmp_path):
    _native_mzmine_table(tmp_path)
    _native_mzmine_table(tmp_path, "feature_table.csv", "id,mz,rt\n")
    qc = run_quality_checks(
        scan_output_as_tool_result("data_preprocessing_mzmine", str(tmp_path)), _MZMINE_CHECK,
    )
    assert not qc["passed"]
    assert qc["metrics"]["target_csv"] == "feature_table.csv"


def test_mzmine_native_table_keeps_explicit_row_threshold(tmp_path):
    _native_mzmine_table(tmp_path)
    qc = run_quality_checks(
        scan_output_as_tool_result("data_preprocessing_mzmine", str(tmp_path)),
        "feature_table.csv ≥100 行",
    )
    assert not qc["passed"]
    assert qc["metrics"]["min_rows"] == 100


def test_mzmine_full_ms1_and_paired_views_choose_full_for_generic_matrix(tmp_path):
    _native_mzmine_table(tmp_path, "feature_table_mzmine_full.csv")
    _native_mzmine_table(tmp_path, "feature_table_mzmine_full_quant_full.csv")
    sr = scan_output_as_tool_result("data_preprocessing_mzmine", str(tmp_path))
    qc = run_quality_checks(sr, _MZMINE_CHECK)
    assert qc["passed"], qc["issues"]
    assert qc["metrics"]["target_csv"] == "feature_table_mzmine_full.csv"


# ---------- D2：mixOmics 统计产物角色 / mummichog 富集结果角色 ----------

_STATS_HEADER = ["feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj",
                 "log2fc", "significant"]
_ENRICH_HEADER = ["pathway", "pvalue", "overlap", "enrichment_factor", "significant"]


def _write_table(directory, name, header, rows=()):
    content = ",".join(header) + "\n" + "".join(
        ",".join(str(cell) for cell in row) + "\n" for row in rows
    )
    path = directory / name
    path.write_text(content, encoding="utf-8")
    files = [{"path": name, "size_bytes": path.stat().st_size, "directory": str(directory)}]
    summaries = {name: {"columns": list(header), "column_count": len(header), "row_count": len(rows)}}
    return files, summaries


def _stat_row(fid="F1"):
    return [fid, 100.0, 1.0, 1.5, 3.0, 0.01, 0.02, 1.0, "True"]


def _results_dir(tmp_path, name="mixomics"):
    directory = tmp_path / name
    directory.mkdir()
    return directory


def _statistics_result(directory, tables, *, tool="statistical_analysis_mixomics",
                       summary=True, summary_name="summary.txt", summary_content="done\n"):
    files, summaries = [], {}
    for name, (header, rows) in tables.items():
        table_files, table_summaries = _write_table(directory, name, header, rows)
        files.extend(table_files)
        summaries.update(table_summaries)
    return _sr(
        tool=tool,
        files_created=files,
        csv_summaries=summaries,
        summary_contents={summary_name: summary_content} if summary else {},
    )


class TestMixomicsSelectedSubsetRole:
    def test_alias_resolves_to_multi_subset_not_full(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1"), _stat_row("F2")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, [_stat_row("F1")]),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert qc["metrics"]["target_csv"] == "statistical_analysis_mixomics_differential.csv"
        assert qc["passed"], qc["issues"]

    def test_exact_binary_subset_is_used_when_present(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "differential_metabolites.csv": (_STATS_HEADER, [_stat_row("F1")]),
        })
        qc = run_quality_checks(sr, "differential_metabolites.csv exists")
        assert qc["metrics"]["target_csv"] == "differential_metabolites.csv"
        assert qc["passed"], qc["issues"]

    def test_alias_does_not_borrow_full_table(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["target_csv"] == "diff_metabolites.csv"

    def test_ambiguous_subsets_fail(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_metabolites.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, [_stat_row("F1")]),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert not qc["passed"]
        assert any("歧义" in issue for issue in qc["issues"])

    def test_unknown_custom_name_still_fails(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
        })
        qc = run_quality_checks(sr, "custom_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["target_csv"] == "custom_result.csv"

    def test_exact_bad_subset_wins_and_fails(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "differential_metabolites.csv": (["foo", "bar"], [["x", "y"]]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, [_stat_row("F2")]),
        })
        qc = run_quality_checks(sr, "differential_metabolites.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["target_csv"] == "differential_metabolites.csv"
        assert any("筛选子集" in issue for issue in qc["issues"])

    def test_zero_byte_subset_fails_r3(self, tmp_path):
        directory = _results_dir(tmp_path)
        empty = directory / "differential_metabolites.csv"
        empty.write_text("", encoding="utf-8")
        sr = _sr(
            tool="statistical_analysis_mixomics",
            files_created=[{"path": empty.name, "size_bytes": 0, "directory": str(directory)}],
            csv_summaries={empty.name: {"columns": list(_STATS_HEADER), "row_count": 0}},
        )
        qc = run_quality_checks(sr, "differential_metabolites.csv exists")
        assert not qc["passed"]
        assert qc["rule_hits"]["R3"] is False

    def test_other_producer_selected_name_is_not_role_bounded(self, tmp_path):
        directory = _results_dir(tmp_path)
        sr = _statistics_result(directory, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "differential_metabolites.csv": (_STATS_HEADER, []),
        }, tool="other_tool")
        qc = run_quality_checks(sr, "differential_metabolites.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1


class TestSelectedSubsetEmptyPolicy:
    def _sr(self, tmp_path, tables, **kwargs):
        directory = _results_dir(tmp_path)
        return _statistics_result(directory, tables, **kwargs)

    def test_empty_subset_allowed_with_valid_full_background(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1"), _stat_row("F2")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert qc["metrics"]["target_csv_rows"] == 0
        assert qc["passed"], qc["issues"]

    def test_empty_subset_explicit_allow_empty_passes(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv may be empty")
        assert qc["passed"], qc["issues"]

    def test_empty_subset_requires_valid_full_background(self, tmp_path):
        sr = self._sr(tmp_path, {
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert not qc["passed"]
        assert any("全量统计背景" in issue for issue in qc["issues"])

    def test_explicit_allow_empty_still_requires_full_background(self, tmp_path):
        sr = self._sr(tmp_path, {
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv may be empty")
        assert not qc["passed"]
        assert any("全量统计背景" in issue for issue in qc["issues"])

    def test_empty_subset_requires_real_full_file(self, tmp_path):
        directory = _results_dir(tmp_path)
        files, summaries = _write_table(
            directory, "statistical_analysis_mixomics_differential.csv", _STATS_HEADER, [])
        # Full table exists only as csv_summaries metadata (phantom): no real file.
        summaries["differential_feature_table.csv"] = {
            "columns": list(_STATS_HEADER), "column_count": len(_STATS_HEADER), "row_count": 5}
        sr = _sr(tool="statistical_analysis_mixomics", files_created=files, csv_summaries=summaries)
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert not qc["passed"]
        assert any("全量统计背景" in issue for issue in qc["issues"])

    def test_header_only_full_background_is_not_valid(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, []),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert not qc["passed"]
        assert any("全量统计背景" in issue for issue in qc["issues"])

    def test_explicit_zero_bound_does_not_bypass_role_evidence(self, tmp_path):
        sr = self._sr(tmp_path, {
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv ≥0 行")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1
        assert any("全量统计背景" in issue for issue in qc["issues"])

    def test_explicit_zero_bound_with_valid_evidence_passes(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv ≥0 行")
        assert qc["passed"], qc["issues"]
        assert qc["metrics"]["min_rows"] == 0

    def test_max_explicit_and_nonempty_wins(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv ≥0 行 且必须 non-empty")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1

    def test_empty_subset_requires_selected_schema(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (["a", "b"], []),
        })
        qc = run_quality_checks(sr, "diff_metabolites.csv exists")
        assert not qc["passed"]
        assert any("筛选子集" in issue for issue in qc["issues"])

    def test_explicit_nonempty_beats_default_empty(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        text = "diff_metabolites.csv must be non-empty"
        parsed = parse_quality_thresholds(text)
        assert parsed["require_nonempty"] is True
        assert parsed["allow_empty"] is False
        qc = run_quality_checks(sr, text)
        assert not qc["passed"]

    def test_explicit_lower_bound_beats_default_empty(self, tmp_path):
        sr = self._sr(tmp_path, {
            "differential_feature_table.csv": (_STATS_HEADER, [_stat_row("F1")]),
            "statistical_analysis_mixomics_differential.csv": (_STATS_HEADER, []),
        })
        for text in ("diff_metabolites.csv ≥1 行", "diff_metabolites.csv ≥100 行"):
            qc = run_quality_checks(sr, text)
            assert not qc["passed"], text
            assert qc["metrics"]["min_rows"] >= 1, text

    def test_non_empty_phrase_is_not_allow_empty(self):
        assert parse_quality_thresholds("result CSV must be non-empty")["allow_empty"] is False
        assert parse_quality_thresholds("result must not be empty")["allow_empty"] is False
        assert parse_quality_thresholds("结果不能为空")["allow_empty"] is False
        assert parse_quality_thresholds("结果非空")["allow_empty"] is False
        assert parse_quality_thresholds("允许为空")["allow_empty"] is True

    def test_numeric_row_thresholds_are_not_allow_empty(self):
        # `0 rows` must not be matched inside `10 rows`/`20 rows`.
        for text in ("at least 50 rows", ">=20 rows", "含 10 rows", "≥100 行"):
            parsed = parse_quality_thresholds(text)
            assert parsed["allow_empty"] is False, text
            assert parsed["min_rows"] is not None, text


class TestMummichogResultRole:
    def _sr(self, tmp_path, header, rows, *, summary=True,
            summary_name="enrichment_analysis_mummichog_summary.txt",
            summary_content="mummichog enrichment completed; result_rows: 0\n",
            tool="enrichment_analysis_mummichog"):
        directory = _results_dir(tmp_path, "enrichment")
        return _statistics_result(
            directory,
            {"enrichment_analysis_mummichog_result.csv": (header, rows)},
            tool=tool,
            summary=summary,
            summary_name=summary_name,
            summary_content=summary_content,
        )

    def test_legacy_name_resolves_to_real_result(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [["Glycolysis", 0.01, 3, 2.5, "True"]])
        qc = run_quality_checks(sr, "pathway_enrichment.csv ≥1 行")
        assert qc["metrics"]["target_csv"] == "enrichment_analysis_mummichog_result.csv"
        assert qc["passed"], qc["issues"]

    def test_zero_result_with_schema_and_summary_passes(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [])
        qc = run_quality_checks(sr, "pathway_enrichment.csv exists")
        assert qc["metrics"]["target_csv_rows"] == 0
        assert qc["passed"], qc["issues"]

    def test_zero_result_without_summary_fails(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [], summary=False)
        qc = run_quality_checks(sr, "pathway_enrichment.csv exists")
        assert not qc["passed"]
        assert any("摘要" in issue for issue in qc["issues"])

    def test_explicit_allow_empty_still_requires_summary(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [], summary=False)
        qc = run_quality_checks(sr, "pathway_enrichment.csv may be empty")
        assert not qc["passed"]
        assert any("摘要" in issue for issue in qc["issues"])

    def test_zero_result_with_arbitrary_summary_fails(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [], summary_name="summary.txt",
                      summary_content="done\n")
        qc = run_quality_checks(sr, "pathway_enrichment.csv exists")
        assert not qc["passed"]
        assert any("摘要" in issue for issue in qc["issues"])

    def test_zero_result_with_explicit_zero_summary_passes(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [], summary_name="summary.txt",
                      summary_content="Enrichment analysis completed; pathways: 0\n")
        qc = run_quality_checks(sr, "pathway_enrichment.csv exists")
        assert qc["passed"], qc["issues"]

    def test_zero_result_without_canonical_schema_fails(self, tmp_path):
        sr = self._sr(tmp_path, ["a", "b"], [])
        qc = run_quality_checks(sr, "pathway_enrichment.csv exists")
        assert not qc["passed"]
        assert any("富集结果" in issue for issue in qc["issues"])

    def test_explicit_min_rows_on_zero_result_fails(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [])
        qc = run_quality_checks(sr, "pathway_enrichment.csv ≥1 行")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1

    def test_legacy_alias_only_applies_to_mummichog(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [["Glycolysis", 0.01, 3, 2.5, "True"]],
                      tool="some_other_enrichment_tool")
        qc = run_quality_checks(sr, "pathway_enrichment.csv ≥1 行")
        assert not qc["passed"]
        assert qc["metrics"]["target_csv"] == "pathway_enrichment.csv"

    def test_other_producer_enrichment_name_is_not_role_bounded(self, tmp_path):
        sr = self._sr(tmp_path, _ENRICH_HEADER, [], tool="some_other_enrichment_tool")
        qc = run_quality_checks(sr, "enrichment_analysis_mummichog_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1


# ---------- library_match_cosine 真实零命中（生产结果 CSV + mode.txt 证据） ----------

# 生产 _RESULT_COLUMNS 的核心列（_write_result_csv 空结果时仍写完整表头）。
_COSINE_RESULT_HEADER = [
    "feature_id", "query_precursor_mz", "match", "ref_id", "ref_precursor_mz",
    "score", "n_matched_peaks", "mode",
]
# _write_mode_txt 的实际落盘格式（见 src/tools/step10_library_matching.py）。
_COSINE_MODE_TEXT = (
    "tool=library_match_cosine\n"
    "actual_mode=cosine\n"
    "reference_source=/libs/reference_library.msp\n"
)


def _cosine_result(tmp_path, header=None, rows=(), *, mode_text=_COSINE_MODE_TEXT,
                   mode=True, name="library_match_cosine_result.csv",
                   tool="library_match_cosine"):
    """构造库匹配结构化结果（真实 CSV + 可选 mode.txt）。"""
    directory = _results_dir(tmp_path, "cosine")
    files, summaries = _write_table(
        directory, name, header if header is not None else _COSINE_RESULT_HEADER, rows,
    )
    if mode:
        mode_path = directory / (name[: -len("_result.csv")] + "_mode.txt")
        mode_path.write_text(mode_text, encoding="utf-8")
        files.append({"path": mode_path.name, "size_bytes": mode_path.stat().st_size,
                      "directory": str(directory)})
    return _sr(tool=tool, files_created=files, csv_summaries=summaries)


class TestLibraryMatchCosineZeroMatch:
    def test_zero_match_with_mode_evidence_passes(self, tmp_path):
        sr = _cosine_result(tmp_path)
        qc = run_quality_checks(sr, "检查 output_dir 下是否存在 library_match_cosine_result.csv")
        assert qc["metrics"]["target_csv"] == "library_match_cosine_result.csv"
        assert qc["metrics"]["target_csv_rows"] == 0
        assert qc["metrics"]["min_rows"] == 0
        assert qc["passed"], qc["issues"]

    def test_zero_match_legacy_alias_resolves_and_passes(self, tmp_path):
        sr = _cosine_result(tmp_path)
        qc = run_quality_checks(sr, "检查 output_dir 下是否包含 matched_library.csv")
        assert qc["metrics"]["target_csv"] == "library_match_cosine_result.csv"
        assert qc["passed"], qc["issues"]

    def test_zero_match_without_mode_record_fails(self, tmp_path):
        sr = _cosine_result(tmp_path, mode=False)
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1
        assert any("模式记录" in issue for issue in qc["issues"])

    def test_zero_match_with_empty_mode_file_fails(self, tmp_path):
        sr = _cosine_result(tmp_path, mode_text="")
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1

    def test_zero_match_with_wrong_mode_record_fails(self, tmp_path):
        sr = _cosine_result(
            tmp_path, mode_text="tool=library_match_cosine\nactual_mode=jaccard\n"
        )
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1

    def test_zero_match_with_bad_header_fails(self, tmp_path):
        sr = _cosine_result(tmp_path, header=["a", "b"])
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1
        assert any("核心列" in issue for issue in qc["issues"])

    def test_zero_match_summary_mode_without_disk_file_fails(self, tmp_path):
        # summary_contents 里的 mode 文本不算证据：磁盘没有真实 mode.txt 必须失败。
        sr = _cosine_result(tmp_path, mode=False)
        sr["summary_contents"] = {"library_match_cosine_mode.txt": _COSINE_MODE_TEXT}
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1
        assert any("模式记录" in issue for issue in qc["issues"])

    def test_zero_match_fake_summary_columns_with_bad_real_header_fails(self, tmp_path):
        # csv_summaries 伪造合规列/0 行，但磁盘真实 CSV 表头不合规 → 必须失败。
        directory = _results_dir(tmp_path, "cosine")
        result_path = directory / "library_match_cosine_result.csv"
        result_path.write_text("a,b\n", encoding="utf-8")
        mode_path = directory / "library_match_cosine_mode.txt"
        mode_path.write_text(_COSINE_MODE_TEXT, encoding="utf-8")
        sr = _sr(
            tool="library_match_cosine",
            files_created=[
                {"path": result_path.name, "size_bytes": result_path.stat().st_size,
                 "directory": str(directory)},
                {"path": mode_path.name, "size_bytes": mode_path.stat().st_size,
                 "directory": str(directory)},
            ],
            csv_summaries={
                result_path.name: {"columns": list(_COSINE_RESULT_HEADER),
                                   "column_count": len(_COSINE_RESULT_HEADER), "row_count": 0}
            },
        )
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1
        assert any("实际 CSV 表头" in issue for issue in qc["issues"])

    def test_zero_match_with_tool_errors_fails(self, tmp_path):
        sr = _cosine_result(tmp_path)
        sr["errors"] = ["boom"]
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["rule_hits"]["R1"] is False

    def test_zero_byte_result_fails(self, tmp_path):
        directory = _results_dir(tmp_path, "cosine")
        result_path = directory / "library_match_cosine_result.csv"
        result_path.write_text("", encoding="utf-8")
        mode_path = directory / "library_match_cosine_mode.txt"
        mode_path.write_text(_COSINE_MODE_TEXT, encoding="utf-8")
        sr = _sr(
            tool="library_match_cosine",
            files_created=[
                {"path": result_path.name, "size_bytes": 0, "directory": str(directory)},
                {"path": mode_path.name, "size_bytes": mode_path.stat().st_size,
                 "directory": str(directory)},
            ],
            csv_summaries={
                result_path.name: {"columns": list(_COSINE_RESULT_HEADER),
                                   "column_count": len(_COSINE_RESULT_HEADER), "row_count": 0}
            },
        )
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["rule_hits"]["R3"] is False

    def test_explicit_nonempty_still_fails(self, tmp_path):
        sr = _cosine_result(tmp_path)
        text = "library_match_cosine_result.csv must be non-empty"
        assert parse_quality_thresholds(text)["require_nonempty"] is True
        qc = run_quality_checks(sr, text)
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1

    def test_explicit_min_rows_still_fails(self, tmp_path):
        sr = _cosine_result(tmp_path)
        for text in ("library_match_cosine_result.csv ≥1 行",
                     "library_match_cosine_result.csv at least 5 rows"):
            qc = run_quality_checks(sr, text)
            assert not qc["passed"], text
            assert qc["metrics"]["min_rows"] >= 1, text

    def test_other_tool_with_cosine_filename_not_role_bounded(self, tmp_path):
        sr = _cosine_result(tmp_path, tool="other_tool")
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1

    def test_missing_result_csv_fails(self, tmp_path):
        directory = _results_dir(tmp_path, "cosine")
        mode_path = directory / "library_match_cosine_mode.txt"
        mode_path.write_text(_COSINE_MODE_TEXT, encoding="utf-8")
        sr = _sr(
            tool="library_match_cosine",
            files_created=[{"path": mode_path.name, "size_bytes": mode_path.stat().st_size,
                            "directory": str(directory)}],
            csv_summaries={},
        )
        qc = run_quality_checks(sr, "library_match_cosine_result.csv exists")
        assert not qc["passed"]
        assert qc["rule_hits"]["R4"] is False

    def test_jaccard_zero_match_remains_strict(self, tmp_path):
        directory = _results_dir(tmp_path, "jaccard")
        files, summaries = _write_table(
            directory, "library_match_jaccard_result.csv", _COSINE_RESULT_HEADER, [],
        )
        mode_path = directory / "library_match_jaccard_mode.txt"
        mode_path.write_text("tool=library_match_jaccard\nactual_mode=jaccard\n", encoding="utf-8")
        files.append({"path": mode_path.name, "size_bytes": mode_path.stat().st_size,
                      "directory": str(directory)})
        sr = _sr(tool="library_match_jaccard", files_created=files, csv_summaries=summaries)
        qc = run_quality_checks(sr, "library_match_jaccard_result.csv exists")
        assert not qc["passed"]
        assert qc["metrics"]["min_rows"] == 1


@pytest.mark.parametrize('name,columns', [
    ('statistical_analysis_simca_differential.csv', _STATS_HEADER),
    ('vip_selected_features.csv', ['feature_id', 'mz', 'rt_med', 'vip']),
])
def test_ropls_empty_selection_requires_real_statistics(tmp_path, name, columns):
    directory = _results_dir(tmp_path)
    files, summaries = _write_table(directory, name, columns, [])
    sr = _sr(tool='statistical_analysis_simca', files_created=files, csv_summaries=summaries)
    assert not run_quality_checks(sr, name + ' exists')['passed']
    full_files, full_summaries = _write_table(directory, 'differential_feature_table.csv',
                                              _STATS_HEADER, [_stat_row('F1')])
    files.extend(full_files)
    summaries.update(full_summaries)
    qc = run_quality_checks(sr, name + ' exists')
    assert qc['passed'], qc['issues']


def test_mzmine_wide_matrix_satisfies_named_coordinate_intensity_roles(tmp_path):
    _native_mzmine_table(tmp_path)
    sr = scan_output_as_tool_result('data_preprocessing_mzmine',str(tmp_path))
    check = "feature_table.csv 包含列 'FeatureID', 'RT', 'MZ', 'Intensity'"
    result = run_quality_checks(sr,check)
    assert result['passed'],result['issues']
    assert not run_quality_checks(sr, "feature_table.csv contains column 'invented_column'")['passed']


def test_mzmine_intensity_role_requires_actual_sample_quantities(tmp_path):
    _native_mzmine_table(tmp_path,content='id,mz,rt\n17,123.45,1\n')
    sr = scan_output_as_tool_result('data_preprocessing_mzmine',str(tmp_path))
    result=run_quality_checks(sr,"feature_table.csv contains column 'Intensity'")
    assert not result['passed']


@pytest.mark.parametrize("missing_intensity", [False, True])
def test_unnamed_imputation_qc_checks_matrix_not_decision_audit(tmp_path, missing_intensity):
    directory = _results_dir(tmp_path, "imputation")
    files, summaries = _write_table(
        directory, "feature_table_filtered_imputed.csv",
        ["feature_id", "mz", "rt_med", "S1", "S2"],
        [["F1", 100.1, 30, "" if missing_intensity else 12, 13]],
    )
    audit_files, audit_summaries = _write_table(
        directory, "feature_filtering_and_missing_value_imputation_feature_decisions.csv",
        ["feature_id", "drop_reason"], [["F1", ""]],
    )
    files.extend(audit_files)
    summaries.update(audit_summaries)
    sr = _sr(tool="feature_filtering_and_missing_value_imputation_knn",
             files_created=files, csv_summaries=summaries)
    qc = run_quality_checks(sr, "检查输出矩阵无 NA 值")
    assert qc["metrics"]["target_csv"] == "feature_table_filtered_imputed.csv"
    assert qc["passed"] is (not missing_intensity), qc["issues"]


@pytest.mark.parametrize("intensity", [12, "", float("inf")])
@pytest.mark.parametrize("tool,filename", [
    ("feature_filtering_and_missing_value_imputation_knn", "feature_table_filtered_imputed.csv"),
    ("preprocess_feature_matrix", "feature_table.csv"),
])
def test_imputation_finiteness_excludes_unobserved_mzmine_metadata(tmp_path, intensity, tool, filename):
    directory = _results_dir(tmp_path, "imputation")
    files, summaries = _write_table(directory, filename,
        ["feature_id", "mz", "rt_med", "charge", "datafile:S1.mzML:fwhm", "S1", "S2"],
        [["F1", 100.1, 30, "", "", intensity, 13]])
    sr = _sr(tool=tool, files_created=files, csv_summaries=summaries)
    qc = run_quality_checks(sr, "检查输出矩阵无 NA 值")
    assert qc["rule_hits"]["R6"] is (intensity == 12)
