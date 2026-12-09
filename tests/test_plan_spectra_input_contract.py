import pytest

from plan.validate_tools import validate_plan


# 当前真实谱图消费入口：identification_gnps 的 classical_network 操作。
# src/tool_catalog.json 中该 frontdoor 的 dispatch 路由（when.operation=classical_network）
# 声明 primary_input=input_mgf / mgf_file，required_parameters 含 input_mgf 与 output_dir；
# executor（agent_b.artifact_bridge）按同一 operation 解析路由后实际读取该 MGF。
# 退休的 extract_differential_features / mixOmics 夹具不再使用。
GNPS_SPECTRA_STAGE = "library_matching"
GNPS_SPECTRA_TOOL = "identification_gnps"
GNPS_SPECTRA_PARAMETERS = {"operation": "classical_network"}
# 真实 MGF 内容校验的拒绝理由（plan.validate_tools._external_mgf_input_error）。
MGF_CONTENT_ERROR = "metadata/特征表不能代替 MS2"
VALID_MGF = "BEGIN IONS\nFEATURE_ID=1\nPEPMASS=123.45\n55.05 100\nEND IONS\n"


def _gnps_step(step_number, input_mgf, output_filename):
    return {
        "step_number": step_number,
        "stage": GNPS_SPECTRA_STAGE,
        "tools": [GNPS_SPECTRA_TOOL],
        "tool_parameters": {
            # identification_gnps 的 public MCP 签名将这些作为顶层参数。
            GNPS_SPECTRA_TOOL: {
                **GNPS_SPECTRA_PARAMETERS,
                "input_mgf": input_mgf,
                "output_dir": output_filename,
            },
        },
        "input_filename": input_mgf,
        "output_filename": output_filename,
    }


def _mgf_content_failures(report, step_number=None):
    """只接受真实 input_mgf 内容拒绝，任何无关错误都不算通过。"""
    return [
        item for item in report
        if item.get("status") == "error"
        and item.get("tool") == GNPS_SPECTRA_TOOL
        and (step_number is None or item.get("step") == step_number)
        and "input_mgf" in item.get("note", "")
        and MGF_CONTENT_ERROR in item.get("note", "")
    ]


def _unrelated_spectra_tool_errors(report, step_number):
    return [
        item for item in report
        if item.get("status") == "error"
        and item.get("tool") == GNPS_SPECTRA_TOOL
        and item.get("step") == step_number
        and not ("input_mgf" in item.get("note", "") and MGF_CONTENT_ERROR in item.get("note", ""))
    ]


@pytest.mark.parametrize("content", ["Sample,Group\nS1,A\n", "not an mgf"])
def test_metadata_cannot_satisfy_mgf_endpoint(tmp_path, content):
    source = tmp_path / "metadata.csv"
    source.write_text(content)
    plan = {"goal": "molecular networking", "steps": [
        _gnps_step(1, str(source), str(tmp_path / "network")),
    ]}
    report = validate_plan(plan)
    failures = _mgf_content_failures(report)
    assert failures, report
    assert failures[0]["original"] == str(source)
    # 该步骤不应先被布局/参数类错误拦下：拒绝必须来自 MGF 内容校验本身。
    assert not _unrelated_spectra_tool_errors(report, 1), report


def test_mgf_extension_alone_does_not_prove_spectra(tmp_path):
    from plan.validate_tools import _external_mgf_input_error
    source = tmp_path / "fake.mgf"
    source.write_text("Sample,Group\nS1,A\n")
    assert _external_mgf_input_error(str(source))
    source.write_text(VALID_MGF)
    assert _external_mgf_input_error(str(source)) is None


def test_agent_b_rejects_metadata_as_spectra_before_execution(tmp_path):
    from agent_b.preflight import prepare_execution_plan
    source = tmp_path / "metadata.csv"
    source.write_text("Sample,Group\nS1,A\n")
    plan = {"goal": "molecular networking", "steps": [
        _gnps_step(1, str(source), str(tmp_path / "network")),
    ]}
    with pytest.raises(ValueError, match="input_mgf") as excinfo:
        prepare_execution_plan(plan)
    assert MGF_CONTENT_ERROR in str(excinfo.value)


def test_declared_mgf_input_is_content_validated(tmp_path):
    invalid = tmp_path / "declared.mgf"
    invalid.write_text("feature_id,mz,rt\nf1,100,1\n", encoding="utf-8")
    valid = tmp_path / "valid.mgf"
    valid.write_text(VALID_MGF, encoding="utf-8")
    plan = {"goal": "molecular networking on declared inputs", "steps": [
        _gnps_step(1, str(invalid), str(tmp_path / "network_invalid")),
        _gnps_step(2, str(valid), str(tmp_path / "network_valid")),
    ]}

    report = validate_plan(plan)
    # 已存在的声明 MGF 会被真实读盘校验：坏内容被拒，合法内容不被误拒。
    failures = _mgf_content_failures(report)
    assert [item["step"] for item in failures] == [1], report
    assert failures[0]["original"] == str(invalid)
    assert not [item for item in report
                if item.get("step") == 2 and item.get("status") == "error"
                and item.get("tool") == GNPS_SPECTRA_TOOL
                and "input_mgf" in item.get("note", "")]


def test_mgf_directory_requires_a_valid_mgf_file(tmp_path):
    from plan.validate_tools import _external_mgf_input_error

    (tmp_path / "spectra.mgf").write_text("feature_id,mz,rt\nf1,100,1\n", encoding="utf-8")

    assert _external_mgf_input_error(str(tmp_path)) == "目录没有可读取的 MS/MS MGF"
    # 目录内换成真实 MGF 内容后才通过，证明上面的拒绝来自内容而非目录形式。
    (tmp_path / "spectra.mgf").write_text(VALID_MGF, encoding="utf-8")
    assert _external_mgf_input_error(str(tmp_path)) is None
