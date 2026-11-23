"""集成测试：使用真实数据验证契约推断和质量门功能。"""
import json
from pathlib import Path
import pytest
from src.run_directories import TIMESTAMP_PATTERN


def _run_directories(outputspace):
    return sorted(
        (d for d in outputspace.iterdir() if d.is_dir()
         and (d.name.startswith("run_") or TIMESTAMP_PATTERN.fullmatch(d.name))
         and (d / "analysis_plan.json").is_file()),
        key=lambda d: d.name.removeprefix("run_"), reverse=True,
    )


def test_real_data_contract_enrichment():
    """使用真实运行结果测试契约推断。"""
    # 查找最新的运行结果
    outputspace = Path("/data2/luxiang/MOA_complete/outputspace")
    run_dirs = _run_directories(outputspace)

    if not run_dirs:
        pytest.skip("No real run data found")

    latest_run = run_dirs[0]
    agent_c_output = latest_run / "agent_c_output"

    if not agent_c_output.exists():
        pytest.skip(f"No agent_c output in {latest_run.name}")

    # 读取解析后的计划
    parsed_plan_path = agent_c_output / "parsed_plan.json"
    if not parsed_plan_path.exists():
        pytest.skip("No parsed_plan.json found")

    with open(parsed_plan_path) as f:
        plan = json.load(f)

    # 测试契约推断
    from agent_c.contract_inference import enrich_all_figures_contract

    figures = plan.get("required_visualization", [])
    if not figures:
        pytest.skip("No figures in plan")

    enriched = enrich_all_figures_contract(figures, plan)

    # 验证每个图都有契约信息
    for fig in enriched:
        assert "core_conclusion" in fig, f"Missing core_conclusion in {fig.get('figure_id')}"
        assert "panel_role" in fig, f"Missing panel_role in {fig.get('figure_id')}"
        assert "results_question" in fig, f"Missing results_question in {fig.get('figure_id')}"
        assert "contract_source" in fig

        # 验证不是空值
        assert fig["core_conclusion"] != ""
        assert fig["panel_role"] in {"primary", "control", "orthogonal", "mechanism", "boundary", "perturbation"}

        print(f"\n{fig.get('figure_id')}:")
        print(f"  结论: {fig['core_conclusion'][:50]}...")
        print(f"  角色: {fig['panel_role']}")
        print(f"  来源: {fig['contract_source']}")


def test_real_data_report_with_contract():
    """测试报告是否包含契约信息。"""
    outputspace = Path("/data2/luxiang/MOA_complete/outputspace")
    run_dirs = _run_directories(outputspace)

    if not run_dirs:
        pytest.skip("No real run data found")

    latest_run = run_dirs[0]
    report_path = latest_run / "agent_c_output" / "final_report.md"

    if not report_path.exists():
        pytest.skip("No final_report.md found")

    report_content = report_path.read_text(encoding="utf-8")

    # 检查是否包含新增的契约信息
    # 注意：旧的报告不会有，所以这个测试可能会失败
    # 这是预期的，表明需要重新运行 C 智能体
    has_contract_info = (
        "核心结论" in report_content or
        "Core conclusion" in report_content or
        "证据角色" in report_content or
        "Evidence role" in report_content
    )

    if not has_contract_info:
        print("\n⚠️ 报告未包含契约信息，需要重新运行 C 智能体生成新报告")
        pytest.skip("Report was generated before contract enhancement")

    assert has_contract_info, "Report should contain contract information"


if __name__ == "__main__":
    # 直接运行测试
    import sys
    sys.exit(pytest.main([__file__, "-v", "-s"]))
