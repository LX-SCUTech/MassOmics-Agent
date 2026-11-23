"""step11 从头鉴定工具单元测试（离线、合成数据，参照 tests/test_step10_library_matching.py 风格）。

被测对象：src/tools/step11_de_novo_identification.py（按官方规范审计修订版，1373 行）。
全部用例离线可跑：无 docker / 无 live SIRIUS / 无网络——所有外部调用（subprocess、
shutil.which、os.path.expanduser、logger）一律 monkeypatch；SIRIUS 解析用审计实测的
5.7.2 真实 TSV 表头合成数据。

覆盖（对应官方审计编号）：
A. _parse_mgf：标准块解析、CE/ACTIVATION ENERGY/ACTIVATIONENERGY 大小写不敏感、
   无 CE、非法峰行跳过、空文件、无 END 残缺块
B. _check_deepmass_mgf_tags：IONMODE/FORMULA 齐全无警告、缺失分别触发 warning、
   文件不存在仅 warning（不抛异常）
C. _aggregate_top_results：官方列名取 Consensus Score 最大行、无该列回退位置读取、
   空 CSV skipped 计数
D. _cfmid_energy_label：10/20/40（含 20eV/20.0）映射 low/med/high、None/非法值 → low
E. _write_cfmid_spec / _write_cfmid_candidates：行尾三列格式与 id smiles 候选行
F. _parse_cfmid_output：rank score cid smiles、科学计数分、畸形行跳过
G. _find_sirius：envs 通配（SIR-4）、pkgs 形态、显式非法路径 → None
H. _sirius_conda_prefix：envs 形态 → env 根（SIR-5）、pkgs 形态 → pkg 根、其他 → None
I. _sirius_version：版本解析 + --workspace/PATH/JAVA_HOME 注入、TimeoutExpired → None
J. _build_sirius_commands：6.x 复数子命令三段（SIR-1/2）、5.x 单数 + --input/--project
K. _parse_sirius_summaries：5.7.2 真实表头 rank=1 + SiriusScore、structure 优先、
   空目录占位行（SIR-9）
L. sirius_annotation_impl 端到端：阶段 2 SEVERE 降级 WARN 继续（SIR-8，含阶段 3 写入
   真实 TSV）、阶段 1 失败 → RuntimeError
M. get_restricted_tool_reasons：审计修正后的论文 DOI 文本
N. cfm_id/deepmass/sirius impl 签名默认值（CFM-1）
"""

import csv
import inspect
import os
import subprocess
import types
from pathlib import Path

import pytest

import src.tools.step11_de_novo_identification as step11

# ============================= 合成数据 helper（同 step10 测试风格） =============================

# SIRIUS 5.7.2 实测 formula_identifications.tsv 真实表头（audit_02 §1.2）
FORMULA_IDENT_HEADER = [
    "rank", "formulaRank", "molecularFormula", "adduct", "precursorFormula",
    "SiriusScore", "TreeScore", "IsotopeScore", "numExplainedPeaks",
    "explainedIntensity", "medianMassErrorFragmentPeaks(ppm)",
    "medianAbsoluteMassErrorFragmentPeaks(ppm)", "massErrorPrecursor(ppm)",
    "lipidClass", "ionMass", "retentionTimeInSeconds", "id",
]
# structure 结果在 formula 列基础上追加 InChIKey/SMILES（SIR-9：仅 structure 文件含这两列）
STRUCTURE_IDENT_HEADER = FORMULA_IDENT_HEADER[:-1] + ["InChIKey", "SMILES", "id"]


def _formula_ident_rows() -> list[list[str]]:
    """2 化合物 × 2 候选（rank=1/2），与 5.7.2 真实列序一致。"""
    return [
        [
            "1", "1", "C8H10N4O2", "[M+H]+", "C8H10N4O2", "100.0", "60.0", "40.0", "5",
            "0.98", "1.2", "2.1", "-0.5", "", "195.087", "123.4",
            "1_test_caffeine_caffeine_test",
        ],
        [
            "2", "2", "C9H12N4O2", "[M+H]+", "C9H12N4O2", "90.0", "55.0", "35.0", "4",
            "0.90", "1.5", "2.6", "-0.8", "", "209.103", "123.4",
            "1_test_caffeine_caffeine_test",
        ],
        [
            "1", "1", "C8H10N4O2", "[M+H]+", "C8H10N4O2", "95.0", "58.0", "37.0", "5",
            "0.95", "1.3", "2.2", "-0.6", "", "195.087", "124.0",
            "2_test_caffeine_caffeine_test",
        ],
        [
            "2", "2", "C8H12N4O", "[M+H]+", "C8H12N4O", "80.0", "48.0", "32.0", "3",
            "0.85", "1.8", "3.0", "-1.0", "", "181.108", "124.0",
            "2_test_caffeine_caffeine_test",
        ],
    ]


def _write_tsv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    """把 heads/rows 以 tab 分隔写入 TSV（模拟 write-summaries 输出）。"""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(header)
        writer.writerows(rows)


def _write_formula_identifications(summary_dir: Path) -> None:
    """在 summary 目录写入真实形态的 formula_identifications.tsv。"""
    _write_tsv(summary_dir / "formula_identifications.tsv", FORMULA_IDENT_HEADER, _formula_ident_rows())


def _write_structure_identifications(summary_dir: Path) -> None:
    """写入 structure_identifications.tsv（含 InChIKey/SMILES，仅在 structure 文件出现）。"""
    rows = [
        [
            "1", "1", "C8H10N4O2", "[M+H]+", "C8H10N4O2", "98.0", "58.0", "40.0", "5",
            "0.98", "1.2", "2.1", "-0.5", "", "195.087", "123.4",
            "RYYVLZVUVIJVGH-UHFFFAOYSA-N", "CN1C=NC2=C1C(=O)N(C(=O)N2C)C",
            "1_test_caffeine_caffeine_test",
        ],
        [
            "1", "1", "C8H10N4O2", "[M+H]+", "C8H10N4O2", "93.0", "55.0", "38.0", "4",
            "0.93", "1.4", "2.3", "-0.7", "", "195.087", "124.0",
            "RYYVLZVUVIJVGH-UHFFFAOYSA-N", "CN1C=NC2=C1C(=O)N(C(=O)N2C)C",
            "2_test_caffeine_caffeine_test",
        ],
    ]
    _write_tsv(summary_dir / "structure_identifications.tsv", STRUCTURE_IDENT_HEADER, rows)


def _sirius_input_dirs(tmp_path: Path) -> tuple[Path, Path]:
    """构造 sirius_annotation_impl 的最小输入：含 MGF 与特征表的输入目录 + 输出目录。"""
    in_dir = tmp_path / "sirius_in"
    out_dir = tmp_path / "sirius_out"
    in_dir.mkdir()
    (in_dir / "differential_spectra.mgf").write_text(
        "BEGIN IONS\nTITLE=feature_1\nPEPMASS=195.087\nCHARGE=1+\n100.0 500\nEND IONS\n",
        encoding="utf-8",
    )
    (in_dir / "differential_feature_table.csv").write_text(
        "Feature,mz\nfeature_1,195.087\n", encoding="utf-8"
    )
    return in_dir, out_dir


def _completed(returncode: int, stdout: str = "", stderr: str = "") -> types.SimpleNamespace:
    """构造 CompletedProcess 形状的假返回值（subprocess.run monkeypatch 用）。"""
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


# ============================= A. _parse_mgf =============================


def test_parse_mgf_standard_block(tmp_path):
    """验证点：标准 MGF 块（TITLE/PEPMASS/CHARGE/峰行）→ 字段与峰列表正确。"""
    mgf = tmp_path / "std.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=scan_1\nPEPMASS=100.05\nCHARGE=1+\n"
        "100.05 500\n50.01 100\nEND IONS\n",
        encoding="utf-8",
    )
    spectra = step11._parse_mgf(str(mgf))
    assert len(spectra) == 1
    spec = spectra[0]
    assert spec["title"] == "scan_1"
    assert spec["precursor_mz"] == pytest.approx(100.05)
    assert spec["charge"] == "1+"
    assert spec["peaks"] == [(100.05, 500.0), (50.01, 100.0)]


def test_parse_mgf_ce_metadata_case_insensitive(tmp_path):
    """验证点：CE= / ACTIVATION ENERGY= / ACTIVATIONENERGY=（大小写不敏感）→
    spec["energy"] 为原值字符串。"""
    mgf = tmp_path / "ce.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=scan_1\nCE=20\n100.0 1.0\nEND IONS\n"
        "BEGIN IONS\nTITLE=scan_2\nactivation energy=35\n100.0 1.0\nEND IONS\n"
        "BEGIN IONS\nTITLE=scan_3\nActivationEnergy=10\n100.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    spectra = step11._parse_mgf(str(mgf))
    assert [s["energy"] for s in spectra] == ["20", "35", "10"]
    assert spectra[0]["title"] == "scan_1"


def test_parse_mgf_no_ce_energy_none(tmp_path):
    """验证点：无 CE 元数据 → spec["energy"] 为 None（按实现断言）。"""
    mgf = tmp_path / "noce.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=x\nPEPMASS=100.0\nCHARGE=1+\n100.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    spec = step11._parse_mgf(str(mgf))[0]
    assert spec["energy"] is None


def test_parse_mgf_invalid_peak_lines_skipped(tmp_path):
    """验证点：非数值峰行（含长度不足单 token）跳过，合法峰行保留。"""
    mgf = tmp_path / "badpeak.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=x\nabc def\n100.0 notanumber\nnotapeak\n"
        "100.05 500\nEND IONS\n",
        encoding="utf-8",
    )
    spectra = step11._parse_mgf(str(mgf))
    assert spectra[0]["peaks"] == [(100.05, 500.0)]


def test_parse_mgf_empty_file_returns_empty(tmp_path):
    """验证点：空文件 → []。"""
    mgf = tmp_path / "empty.mgf"
    mgf.write_text("", encoding="utf-8")
    assert step11._parse_mgf(str(mgf)) == []


def test_parse_mgf_unclosed_block_not_produced(tmp_path):
    """验证点：BEGIN IONS 无 END IONS 的残缺块不产出谱图。"""
    mgf = tmp_path / "unclosed.mgf"
    mgf.write_text("BEGIN IONS\nTITLE=x\n100.0 1.0\n", encoding="utf-8")
    assert step11._parse_mgf(str(mgf)) == []


# ============================= B. _normalize_deepmass_mgf（官方输入标签补齐，DM2-9） =============================


def test_normalize_deepmass_adds_tags_and_infers_positive(tmp_path):
    """验证点：缺 PRECURSOR_MZ/IONMODE/COMPOUND_NAME、有 PEPMASS+CHARGE=1+ → 补写三项且按 CHARGE 符号推断 positive。"""
    mgf = tmp_path / "in.mgf"
    out = tmp_path / "norm.mgf"
    mgf.write_text(
        "BEGIN IONS\nFEATURE_ID=74\nPEPMASS=100.07616\nCHARGE=1+\n100.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    stats = step11._normalize_deepmass_mgf(str(mgf), str(out))
    assert stats["blocks"] == 1
    assert stats["added_precursor"] == 1
    assert stats["added_ionmode"] == 1
    assert stats["added_compound"] == 1
    assert stats["missing_formula"] == 1 and stats["missing_charge"] == 0
    text = out.read_text(encoding="utf-8")
    assert "PRECURSOR_MZ=100.07616" in text
    assert "IONMODE=positive" in text
    assert "COMPOUND_NAME=74" in text


def test_normalize_deepmass_negative_charge(tmp_path):
    """验证点：CHARGE=1- → IONMODE=negative。"""
    mgf = tmp_path / "in.mgf"
    out = tmp_path / "norm.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=t1\nPEPMASS=200.0\nCHARGE=1-\n100.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    step11._normalize_deepmass_mgf(str(mgf), str(out))
    assert "IONMODE=negative" in out.read_text(encoding="utf-8")


def test_normalize_deepmass_no_charge_not_inferred(tmp_path):
    """验证点：无 CHARGE → 不写 IONMODE、missing_charge=1（无法推断显式记录）。"""
    mgf = tmp_path / "in.mgf"
    out = tmp_path / "norm.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=t1\nPEPMASS=200.0\n100.0 1.0\nEND IONS\n", encoding="utf-8"
    )
    stats = step11._normalize_deepmass_mgf(str(mgf), str(out))
    assert stats["missing_charge"] == 1 and stats["added_ionmode"] == 0
    assert "IONMODE=" not in out.read_text(encoding="utf-8")


def test_normalize_deepmass_first_block_without_begin_ions(tmp_path):
    """验证点：真实数据形态——首块无 BEGIN IONS（FEATURE_ID= 起始）、第二块有 BEGIN IONS；
    两块均补标签、首块补丁插在文件首行（块首之前）。"""
    mgf = tmp_path / "in.mgf"
    out = tmp_path / "norm.mgf"
    mgf.write_text(
        "FEATURE_ID=74\nPEPMASS=100.07616\nCHARGE=1+\n100.0 1.0\nEND IONS\n"
        "BEGIN IONS\nFEATURE_ID=75\nPEPMASS=101.0\nCHARGE=1+\n101.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    stats = step11._normalize_deepmass_mgf(str(mgf), str(out))
    assert stats["blocks"] == 2
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("PRECURSOR_MZ=")
    joined = "\n".join(lines)
    assert joined.count("IONMODE=positive") == 2
    assert joined.count("COMPOUND_NAME=74") == 1
    assert joined.count("COMPOUND_NAME=75") == 1


def test_normalize_deepmass_existing_tags_untouched(tmp_path):
    """验证点：已有全部标签（含 FORMULA）→ 不重复补写、missing_formula=0、内容顺序保留。"""
    mgf = tmp_path / "in.mgf"
    out = tmp_path / "norm.mgf"
    src = (
        "BEGIN IONS\nIONMODE=negative\nPRECURSOR_MZ=200.0\nCOMPOUND_NAME=c1\n"
        "FORMULA=C7H6O2\nPEPMASS=200.0\n100.0 1.0\nEND IONS\n"
    )
    mgf.write_text(src, encoding="utf-8")
    stats = step11._normalize_deepmass_mgf(str(mgf), str(out))
    assert stats["added_precursor"] == 0
    assert stats["added_ionmode"] == 0
    assert stats["added_compound"] == 0
    assert stats["missing_formula"] == 0
    text = out.read_text(encoding="utf-8")
    assert text.count("IONMODE=") == 1 and text.count("FORMULA=") == 1


def test_normalize_deepmass_compound_name_from_title_sanitized(tmp_path):
    """验证点：无 FEATURE_ID 用 TITLE 值补 COMPOUND_NAME；非法文件名字符按下划线替换。"""
    mgf = tmp_path / "in.mgf"
    out = tmp_path / "norm.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=a b/c\nPEPMASS=200.0\nCHARGE=1+\n100.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    step11._normalize_deepmass_mgf(str(mgf), str(out))
    assert "COMPOUND_NAME=a_b_c" in out.read_text(encoding="utf-8")


def test_deepmass_impl_mounts_normalized_mgf(monkeypatch, tmp_path, capsys):
    """验证点（DM2-9 集成）：impl 运行前生成规范化 MGF 并挂载 deepmass_normalized 目录；
    规范化文件含按 CHARGE 推断的 IONMODE；stdout 含 [MGF 规范化] 与 FORMULA WARN。"""
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    model_dir = tmp_path / "model"
    data_dir = tmp_path / "data"
    model_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("DEEPMASS_MODEL_DIR", str(model_dir))
    monkeypatch.setenv("DEEPMASS_DATA_DIR", str(data_dir))
    (in_dir / "differential_spectra.mgf").write_text(
        "FEATURE_ID=74\nPEPMASS=100.07616\nCHARGE=1+\n100.0 1.0\nEND IONS\n",
        encoding="utf-8",
    )
    calls: list[list[str]] = []
    monkeypatch.setattr(
        step11.subprocess, "run",
        lambda cmd, **kw: (calls.append(cmd), _completed(0))[1],
    )
    step11.deepmass_annotation_impl(str(in_dir), str(out_dir), timeout=60)
    docker_cmd = calls[0]
    assert any("deepmass_normalized:/input:ro" in p for p in docker_cmd)
    norm_mgf = Path(out_dir) / "deepmass_normalized" / "differential_spectra.mgf"
    assert "IONMODE=positive" in norm_mgf.read_text(encoding="utf-8")
    out_text = capsys.readouterr()
    # 双通道兼容：src/mcp_server/server.py 模块级把 print() 重定向到 stderr
    # （MCP 通道防污染）；全量回归时若早期用例（如 test_registry 的
    # get_tool_registry 懒加载）先 import 过 server，print 输出进 stderr。
    out_all = out_text.out + out_text.err
    assert "[MGF 规范化]" in out_all
    assert "FORMULA=" in out_all


# ============================= C. _aggregate_top_results =============================

_DEEPMASS_SUMMARY_HEADER = [
    "Feature_ID", "Title", "MolecularFormula", "CanonicalSMILES", "InChIKey",
    "Database IDs", "Formula Score", "Structure Score", "Consensus Score", "DeepMASS_raw",
]


def _write_feature_csv(tmp_path: Path, fname: str, header: list[str], rows: list[list[str]]) -> None:
    with open(tmp_path / fname, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def test_aggregate_top_results_official_columns_max_score(tmp_path):
    """验证点：官方列名 CSV（首列空名=行索引 + 空格列名）→ 取 Consensus Score 最大行；
    summary 表头保留空格列名 "Database IDs"/"Consensus Score"。"""
    header = ["", "Title", "MolecularFormula", "CanonicalSMILES", "InChIKey",
              "Database IDs", "Formula Score", "Structure Score", "Consensus Score", "DeepMASS_raw"]
    rows = [
        ["0", "challenge_0", "C10H15N3O4", "S1", "K1", "DB1;DB2", "0.80", "0.90", "0.87", "1.00"],
        ["1", "challenge_0", "C10H15N3O5", "S2", "K2", "DB3", "0.90", "0.50", "0.62", "0.80"],
    ]
    _write_feature_csv(tmp_path, "Unknown_0.csv", header, rows)
    step11._aggregate_top_results(str(tmp_path))

    summary = tmp_path / "deepmass_summary.csv"
    assert summary.exists()
    with open(summary, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert lines[0] == _DEEPMASS_SUMMARY_HEADER
    assert len(lines) == 2
    assert lines[1][0] == "Unknown_0"  # feature_id = 文件名去扩展名
    assert lines[1][1] == "challenge_0"
    assert lines[1][5] == "DB1;DB2"  # "Database IDs" 空格列名取值
    assert lines[1][8] == "0.87"  # Consensus Score 最大行（0.87 > 0.62）


def test_aggregate_top_results_fallback_position_read(tmp_path, capsys):
    """验证点：无 "Consensus Score" 列 → 回退位置读取（跳过行索引列）且不崩溃，并打印 WARN。"""
    header = ["", "Title", "foo", "bar"]
    rows = [["0", "A", "x", "y"], ["1", "B", "z", "w"]]
    _write_feature_csv(tmp_path, "Unknown_0.csv", header, rows)
    step11._aggregate_top_results(str(tmp_path))

    summary = tmp_path / "deepmass_summary.csv"
    assert summary.exists()
    with open(summary, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert lines[1] == ["Unknown_0", "A", "x", "y"]
    cr = capsys.readouterr()
    assert "[WARN]" in cr.out + cr.err  # 双通道兼容 server.py print 重定向（MCP 通道防污染，全量回归时序依赖）


def test_aggregate_top_results_empty_csv_skipped(tmp_path, capsys):
    """验证点：空 CSV → skipped 计数（summary 仅表头，打印 0 features / 1 empty skipped）。"""
    (tmp_path / "Unknown_0.csv").write_text("", encoding="utf-8")
    step11._aggregate_top_results(str(tmp_path))

    summary = tmp_path / "deepmass_summary.csv"
    with open(summary, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert len(lines) == 1  # 仅表头
    cr = capsys.readouterr()
    assert "0 features" in cr.out + cr.err  # 双通道兼容 server.py print 重定向
    assert "1 empty skipped" in cr.out + cr.err


# ============================= D. _cfmid_energy_label =============================


@pytest.mark.parametrize(
    "energy_raw,expected",
    [
        ("10", "low"),
        ("20", "med"),
        ("40", "high"),
        ("20.0", "med"),
        # 期望（audit_03 CFM-3 映射语义，10/20/40 eV→low/med/high）：
        # "20eV" 去除 eV 单位后应为 20 → med；当前实现 rstrip("Vv") 后剩 "20e"，
        # float("20e") 抛 ValueError → 返回 "low"（疑似 bug，见最终报告）。
        ("20eV", "med"),
    ],
)
def test_cfmid_energy_label_valid_values(energy_raw, expected):
    """验证点：10/20/40（含 20.0/20eV 变体）→ low/med/high。"""
    assert step11._cfmid_energy_label(energy_raw) == expected


@pytest.mark.parametrize("energy_raw", [None, "abc", "NCE 30", ""])
def test_cfmid_energy_label_invalid_none_low(energy_raw):
    """验证点：None 与非法值 → "low"（单能级 low = 10 eV 假设）。"""
    assert step11._cfmid_energy_label(energy_raw) == "low"


# ============================= E. _write_cfmid_spec / _write_cfmid_candidates =============================


def test_write_cfmid_spec_trailing_energy_three_cols(tmp_path):
    """验证点：峰表行尾三列 {mz:.5f} {intensity:.2f} {energy}（CFM-2 实测固化格式），
    energy 来自 spec["energy"] 的映射（"20" → med）。"""
    spec = {"peaks": [(100.05, 500.0), (200.12345, 30.5)], "energy": "20"}
    spec_file = tmp_path / "spec_0.txt"
    step11._write_cfmid_spec(str(spec_file), spec)
    assert spec_file.read_text(encoding="utf-8").splitlines() == [
        "100.05000 500.00 med",
        "200.12345 30.50 med",
    ]


def test_write_cfmid_spec_no_energy_low(tmp_path):
    """验证点：无 energy（None/缺键）→ 能级标签默认 low。"""
    spec = {"peaks": [(100.05, 500.0)]}
    spec_file = tmp_path / "spec_no_energy.txt"
    step11._write_cfmid_spec(str(spec_file), spec)
    assert spec_file.read_text(encoding="utf-8").splitlines() == ["100.05000 500.00 low"]


def test_write_cfmid_candidates_id_smiles(tmp_path):
    """验证点：候选文件为 "id smiles" 逐行（官方 readInCandidates 格式）。"""
    cand_file = tmp_path / "cand_0.txt"
    step11._write_cfmid_candidates(
        str(cand_file), [("C00041", "CC(C(=O)O)N"), ("C00031", "C1CC(=O)NC1")]
    )
    assert cand_file.read_text(encoding="utf-8").splitlines() == [
        "C00041 CC(C(=O)O)N",
        "C00031 C1CC(=O)NC1",
    ]


# ============================= F. _parse_cfmid_output =============================


def test_parse_cfmid_output_basic():
    """验证点：官方 reportResults 行 "rank score cid smiles..." → 四元组，smiles 为余下 join。"""
    rows = step11._parse_cfmid_output(
        "1 0.5 C00041 CC(C(=O)O)N\n2 0 C00031 C1CC(=O)NC1\n"
    )
    assert rows == [
        (1, 0.5, "C00041", "CC(C(=O)O)N"),
        (2, 0.0, "C00031", "C1CC(=O)NC1"),
    ]


def test_parse_cfmid_output_scientific_score():
    """验证点：科学计数法 score（setprecision(8) 极小时）可解析。"""
    rows = step11._parse_cfmid_output("1 1e-08 C x\n")
    assert rows == [(1, 1e-08, "C", "x")]


def test_parse_cfmid_output_skips_malformed():
    """验证点：<3 字段行与首两字段非数值行跳过，合法行保留。"""
    text = (
        "1 0.5 C00041 CC(C(=O)O)N\n"
        "1 0.5\n"          # <3 字段
        "abc def C x\n"    # rank 非数值
        "2 notanum C00 y\n"  # score 非数值
        "3 0.9 C00031 C1CC(=O)NC1\n"
    )
    rows = step11._parse_cfmid_output(text)
    assert rows == [
        (1, 0.5, "C00041", "CC(C(=O)O)N"),
        (3, 0.9, "C00031", "C1CC(=O)NC1"),
    ]


# ============================= G. _find_sirius =============================


def _install_find_sirius_env(monkeypatch, tmp_path: Path) -> None:
    """统一探测环境：expanduser → tmp_path、which → None、无关 env vars 清掉。"""
    monkeypatch.setattr("os.path.expanduser", lambda *args: str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.delenv("SIRIUS_BIN", raising=False)
    monkeypatch.delenv("SIRIUS_EXE", raising=False)


def test_find_sirius_envs_wildcard(monkeypatch, tmp_path):
    """验证点：envs 形态（{home}/anaconda*/envs/*/bin/sirius）通配命中（SIR-4）。"""
    bin_path = tmp_path / "anaconda" / "envs" / "MOA_test" / "bin" / "sirius"
    bin_path.parent.mkdir(parents=True)
    bin_path.write_text("#!/bin/bash\necho 'SIRIUS 5.7.2'\n", encoding="utf-8")
    bin_path.chmod(0o755)
    _install_find_sirius_env(monkeypatch, tmp_path)
    assert step11._find_sirius() == str(bin_path)


def test_find_sirius_pkgs_wildcard(monkeypatch, tmp_path):
    """验证点：pkgs 形态（{home}/anaconda3/pkgs/sirius-ms-*/bin/sirius）通配命中。"""
    bin_path = tmp_path / "anaconda3" / "pkgs" / "sirius-ms-5.7.2-h601bc82_0" / "bin" / "sirius"
    bin_path.parent.mkdir(parents=True)
    bin_path.write_text("#!/bin/bash\necho 'SIRIUS 5.7.2'\n", encoding="utf-8")
    bin_path.chmod(0o755)
    _install_find_sirius_env(monkeypatch, tmp_path)
    assert step11._find_sirius() == str(bin_path)


def test_find_sirius_explicit_nonexistent_returns_none(monkeypatch, tmp_path):
    """验证点：显式传入不存在的 sirius_bin → None（不静默回退 PATH）。"""
    _install_find_sirius_env(monkeypatch, tmp_path)
    assert step11._find_sirius(str(tmp_path / "no" / "sirius")) is None


def test_find_sirius_skips_unstartable_automatic_candidate(monkeypatch, tmp_path):
    """验证点：PATH 候选存在但无法启动时，继续选择后续可启动候选。"""
    bad_bin = tmp_path / "path" / "sirius"
    good_bin = tmp_path / "sirius" / "bin" / "sirius"
    for bin_path in (bad_bin, good_bin):
        bin_path.parent.mkdir(parents=True)
        bin_path.write_text("#!/bin/bash\n", encoding="utf-8")
        bin_path.chmod(0o755)

    monkeypatch.setattr("os.path.expanduser", lambda *args: str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: str(bad_bin))
    monkeypatch.delenv("SIRIUS_BIN", raising=False)
    monkeypatch.delenv("SIRIUS_EXE", raising=False)
    monkeypatch.setattr(
        step11,
        "_sirius_version",
        lambda bin_path, conda_prefix, workspace=None: (5, 7, 2)
        if bin_path == str(good_bin)
        else None,
    )

    assert step11._find_sirius() == str(good_bin)


def test_find_sirius_explicit_unstartable_does_not_fallback(monkeypatch, tmp_path):
    """验证点：显式候选存在但无法启动时返回 None，不回退到 PATH。"""
    explicit_bin = tmp_path / "explicit" / "sirius"
    path_bin = tmp_path / "path" / "sirius"
    for bin_path in (explicit_bin, path_bin):
        bin_path.parent.mkdir(parents=True)
        bin_path.write_text("#!/bin/bash\n", encoding="utf-8")
        bin_path.chmod(0o755)

    monkeypatch.setattr("shutil.which", lambda name: str(path_bin))
    monkeypatch.delenv("SIRIUS_BIN", raising=False)
    monkeypatch.delenv("SIRIUS_EXE", raising=False)
    monkeypatch.setattr(
        step11,
        "_sirius_version",
        lambda bin_path, conda_prefix, workspace=None: (5, 7, 2)
        if bin_path == str(path_bin)
        else None,
    )

    assert step11._find_sirius(str(explicit_bin)) is None


def test_find_sirius_explicit_invalid_does_not_fallback_to_env(monkeypatch, tmp_path):
    """验证点：函数参数无效时不回退到可用的环境变量候选。"""
    env_bin = tmp_path / "env" / "sirius"
    env_bin.parent.mkdir(parents=True)
    env_bin.write_text("#!/bin/bash\n", encoding="utf-8")
    env_bin.chmod(0o755)
    monkeypatch.setenv("SIRIUS_BIN", str(env_bin))
    monkeypatch.delenv("SIRIUS_EXE", raising=False)
    monkeypatch.setattr(
        step11,
        "_sirius_version",
        lambda bin_path, conda_prefix, workspace=None: (5, 7, 2),
    )

    assert step11._find_sirius(str(tmp_path / "missing" / "sirius")) is None


def test_sirius_impl_reports_unstartable_candidate_before_analysis(monkeypatch, tmp_path):
    """验证点：存在但启动失败的候选应在分析前给出路径与探测命令。"""
    in_dir, out_dir = _sirius_input_dirs(tmp_path)
    bad_bin = tmp_path / "bad" / "sirius"
    bad_bin.parent.mkdir(parents=True)
    bad_bin.write_text("#!/bin/bash\n", encoding="utf-8")
    bad_bin.chmod(0o755)
    monkeypatch.setattr(step11, "_sirius_version", lambda *args, **kwargs: None)

    with pytest.raises(FileNotFoundError) as exc_info:
        step11.sirius_annotation_impl(
            input_dir=str(in_dir),
            output_dir=str(out_dir),
            sirius_bin=str(bad_bin),
        )

    message = str(exc_info.value)
    assert str(bad_bin) in message
    assert "无法启动" in message
    assert "--version" in message


# ============================= H. _sirius_conda_prefix =============================


def test_sirius_conda_prefix_env_form_returns_env_root(tmp_path):
    """验证点（SIR-5 审计语义）：envs 形态应返回 env 根（CONDA_PREFIX 供 launcher
    定位 $CONDA_PREFIX/share/sirius-ms-*/app）。"""
    env_root = tmp_path / "anaconda" / "envs" / "MOA_test"
    env_root.mkdir(parents=True)

    assert step11._sirius_conda_prefix(
        str(env_root / "bin" / "sirius")
    ) == str(env_root)


def test_sirius_conda_prefix_pkg_form(tmp_path):
    """验证点：pkgs 形态 → 返回 pkg 根。"""
    pkg_root = tmp_path / "anaconda" / "pkgs" / "sirius-ms-5.7.2-h601bc82_0"
    pkg_root.mkdir(parents=True)

    assert step11._sirius_conda_prefix(
        str(pkg_root / "bin" / "sirius")
    ) == str(pkg_root)


def test_sirius_conda_prefix_other_returns_none():
    """验证点：非 conda 布局路径/非 bin/sirius 结尾 → None。"""
    assert step11._sirius_conda_prefix("/usr/local/bin/sirius") is None
    assert step11._sirius_conda_prefix("/tmp/user/anaconda/envs/test/bin/python") is None


# ============================= I. _sirius_version =============================


def test_sirius_version_parse_and_env_injection(monkeypatch, tmp_path):
    """验证点：--version 输出解析为 (5,7,2)；命令含 --workspace= 且 PATH 前置 bin 目录、
    conda_prefix 的 bin/java 存在时 env["JAVA_HOME"] 被设置。"""
    calls: dict = {}

    def fake_run(cmd, **kwargs):
        calls["cmd"] = cmd
        calls["env"] = kwargs["env"]
        return _completed(0, stdout="SIRIUS 5.7.2\nSIRIUS lib: 4.12.13\n")

    monkeypatch.setattr(step11.subprocess, "run", fake_run)

    conda_prefix = tmp_path / "prefix"
    (conda_prefix / "bin").mkdir(parents=True)
    (conda_prefix / "bin" / "java").write_text("x", encoding="utf-8")
    bin_path = str(tmp_path / "envs" / "test" / "bin" / "sirius")
    workspace = str(tmp_path / "ws")

    assert step11._sirius_version(bin_path, str(conda_prefix), workspace=workspace) == (5, 7, 2)

    env = calls["env"]
    assert env["PATH"].startswith(os.path.dirname(bin_path) + os.pathsep)
    assert env["CONDA_PREFIX"] == str(conda_prefix)
    assert env["JAVA_HOME"] == str(conda_prefix)
    assert calls["cmd"][0] == bin_path
    assert f"--workspace={workspace}" in calls["cmd"]
    assert calls["cmd"][-1] == "--version"


def test_sirius_version_timeout_expired_returns_none(monkeypatch):
    """验证点：subprocess.run 抛 TimeoutExpired → 返回 None（探测失败退化）。"""
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=120, output=b"")

    monkeypatch.setattr(step11.subprocess, "run", fake_run)
    assert step11._sirius_version("/bin/sirius", None) is None


def test_sirius_version_nonzero_exit_returns_none(monkeypatch):
    """验证点：非零退出代表 launcher 不可用，不接受输出中的误导性版本文本。"""
    monkeypatch.setattr(
        step11.subprocess,
        "run",
        lambda *args, **kwargs: _completed(1, stdout="SIRIUS 5.7.2\n", stderr="launcher failed\n"),
    )

    assert step11._sirius_version("/bin/sirius", None) is None


# ============================= J. _build_sirius_commands =============================

_SIRIUS_BUILD_ARGS = dict(
    bin_path="/opt/sirius/bin/sirius",
    workspace="/out/ws",
    mgf_path="/in/differential_spectra.mgf",
    project_dir="/out/project",
    summary_dir="/out/summary",
    profile="orbitrap",
    database="pubchem",
)


def test_build_sirius_commands_v6_plural():
    """验证点：version=(6,0,0) → 3 段命令：段 1 复数 "formulas" 且无 --format；
    段 2 复数 "fingerprints"/"structures" + "--database"；段 3 write-summaries；
    全部含 --workspace=（SIR-1/2 修订后）。"""
    cmds = step11._build_sirius_commands(version=(6, 0, 0), **_SIRIUS_BUILD_ARGS)
    assert len(cmds) == 3
    assert "formulas" in cmds[0] and "--format" not in " ".join(cmds[0])
    assert "fingerprints" in cmds[1] and "structures" in cmds[1]
    assert "--database" in cmds[1] and cmds[1][-1] == "pubchem"
    assert "write-summaries" in cmds[2]
    for cmd in cmds:
        assert f"--workspace={_SIRIUS_BUILD_ARGS['workspace']}" in cmd


def test_build_sirius_commands_v5_singular():
    """验证点：version=(5,7,2) → 单数 "formula"/"fingerprint"/"structure"、
    "--input/--project" 写法、write-summaries 用 "--output"。"""
    cmds = step11._build_sirius_commands(version=(5, 7, 2), **_SIRIUS_BUILD_ARGS)
    assert "formula" in cmds[0] and "formulas" not in cmds[0]
    assert "fingerprint" in cmds[1] and "structure" in cmds[1]
    assert "--input" in cmds[0] and "--project" in cmds[0]
    assert cmds[2][-2:] == ["--output", "/out/summary"]


def test_build_sirius_commands_none_version_uses_v5():
    """验证点：version=None（探测失败退化）→ 走 5.x 分支。"""
    cmds = step11._build_sirius_commands(version=None, **_SIRIUS_BUILD_ARGS)
    assert "formula" in cmds[0]
    assert "--input" in cmds[0] and "--project" in cmds[0]


# ============================= K. _parse_sirius_summaries =============================

_SIRIUS_RESULT_HEADER = [
    "Feature_ID", "Rank", "Score", "MolecularFormula", "Adduct",
    "PrecursorFormula", "TreeScore", "IsotopeScore", "NumExplainedPeaks",
    "IonMass", "InChIKey", "SMILES", "SIRIUS_raw",
]


def test_parse_sirius_summaries_formula_tsv_rank1_score(tmp_path):
    """验证点：5.7.2 真实表头（无 score 列）→ 每特征取 rank=1、Score 列取到
    SiriusScore 非空（SIR-9）；InChIKey/SMILES 为 formula 文件预期空。"""
    summary_dir = tmp_path / "summary"
    summary_dir.mkdir()
    _write_formula_identifications(summary_dir)
    out = tmp_path / "out"
    out.mkdir()

    result = step11._parse_sirius_summaries(str(summary_dir), "feat.csv", str(out))
    assert result == str(out / "sirius_annotation_result.csv")
    with open(result, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert lines[0] == _SIRIUS_RESULT_HEADER
    assert len(lines) == 3  # 表头 + 2 特征
    by_fid = {row[0]: row for row in lines[1:]}
    top1 = by_fid["1_test_caffeine_caffeine_test"]
    assert top1[1] == "1"  # rank=1
    assert top1[2] == "100.0"  # SiriusScore（该特征 rank=1 行的 100.0 > 90.0）
    assert top1[3] == "C8H10N4O2"
    assert top1[4] == "[M+H]+"
    assert top1[5] == "C8H10N4O2"  # PrecursorFormula
    assert top1[6] == "60.0"  # TreeScore
    assert top1[7] == "40.0"  # IsotopeScore
    assert top1[8] == "5"  # NumExplainedPeaks
    assert top1[9] == "195.087"  # IonMass
    assert top1[10] == "" and top1[11] == ""  # formula 结果无 InChIKey/SMILES
    assert "SiriusScore=100.0" in top1[12]  # SIRIUS_raw 溯源含真实列名


def test_parse_sirius_summaries_structure_preferred(tmp_path):
    """验证点：同目录同时有 structure/formula 文件 → 优先解析 structure_identifications
    （InChIKey/SMILES 取自 structure 文件）。"""
    summary_dir = tmp_path / "summary"
    summary_dir.mkdir()
    _write_formula_identifications(summary_dir)
    _write_structure_identifications(summary_dir)
    out = tmp_path / "out"
    out.mkdir()

    result = step11._parse_sirius_summaries(str(summary_dir), "feat.csv", str(out))
    with open(result, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert len(lines) == 3
    by_fid = {row[0]: row for row in lines[1:]}
    top1 = by_fid["1_test_caffeine_caffeine_test"]
    assert top1[2] == "98.0"  # structure 文件的 SiriusScore（98.0 > formula 的 100.0 不可见，
    # 说明取的是 structure 文件行）
    assert top1[5] == "C8H10N4O2"  # PrecursorFormula（structure 文件亦有）
    assert top1[10] == "RYYVLZVUVIJVGH-UHFFFAOYSA-N"  # InChIKey
    assert top1[11] == "CN1C=NC2=C1C(=O)N(C(=O)N2C)C"  # SMILES
    assert "InChIKey=" in top1[12]


def test_parse_sirius_summaries_empty_dir_placeholder(tmp_path):
    """验证点：空 summary 目录 → 写出 "(no summaries)" 占位行，不抛异常。"""
    summary_dir = tmp_path / "empty_summary"
    summary_dir.mkdir()
    out = tmp_path / "out"
    out.mkdir()

    result = step11._parse_sirius_summaries(str(summary_dir), "feat.csv", str(out))
    with open(result, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert lines[0] == _SIRIUS_RESULT_HEADER
    assert lines[1][0] == "(no summaries)"
    assert "SIRIUS 运行成功但未生成注释汇总" in lines[1][12]


# ============================= L. sirius_annotation_impl 端到端（SIR-8 降级） =============================


def test_sirius_annotation_impl_severe_degradation_continues(monkeypatch, tmp_path, capsys):
    """验证点（SIR-8）：模拟 5.7.2 缺登录——阶段 1 formula rc=0、
    阶段 2 rc=0 + stderr "SEVERE: ... Service URL is null"、阶段 3 rc=0 并在该阶段把
    真实 formula_identifications.tsv 写入 summary_dir → 不抛异常、结果 CSV 有数据行、
    输出出现 WARN。"""
    in_dir, out_dir = _sirius_input_dirs(tmp_path)
    monkeypatch.setattr(
        step11,
        "_find_sirius",
        lambda sirius_bin=None, startup_failures=None: str(tmp_path / "bin" / "sirius"),
    )
    monkeypatch.setattr(step11, "_sirius_version", lambda *a, **k: (5, 7, 2))

    def fake_run(cmd, **kwargs):
        joined = " ".join(cmd)
        if "write-summaries" in joined:
            # 阶段 3：write-summaries 产出真实汇总文件（5.x 段末参数为 --output <summary_dir>）
            _write_formula_identifications(Path(cmd[-1]))
            return _completed(0)
        if "fingerprint" in joined:
            return _completed(
                0,
                stderr="SEVERE: <7>[FingerblastSubToolJob-7 | ...] Failed!\n"
                       "java.lang.NullPointerException: Service URL is null. "
                       "This might be caused by a missing login.",
            )
        if "formula" in joined:
            return _completed(0)
        return _completed(0)

    monkeypatch.setattr(step11.subprocess, "run", fake_run)
    step11.sirius_annotation_impl(input_dir=str(in_dir), output_dir=str(out_dir))

    result = out_dir / "sirius_annotation_result.csv"
    assert result.exists()
    with open(result, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    assert len(lines) == 3  # 表头 + 2 特征数据行
    assert lines[1][1] == "1" and lines[1][2] == "100.0"
    cr = capsys.readouterr()
    assert "WARN" in cr.out + cr.err  # 双通道兼容 server.py print 重定向（阶段 2 SEVERE → 降级 WARN 输出）


def test_sirius_annotation_impl_stage1_failure_raises(monkeypatch, tmp_path):
    """验证点：阶段 1（formula）rc=1 → RuntimeError（无任何可用结果，整链失败）。"""
    in_dir, out_dir = _sirius_input_dirs(tmp_path)
    monkeypatch.setattr(
        step11,
        "_find_sirius",
        lambda sirius_bin=None, startup_failures=None: str(tmp_path / "bin" / "sirius"),
    )
    monkeypatch.setattr(step11, "_sirius_version", lambda *a, **k: (5, 7, 2))

    def fake_run(cmd, **kwargs):
        if "formula" in " ".join(cmd):
            return _completed(1, stderr="boom: could not open input")
        return _completed(0)

    monkeypatch.setattr(step11.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="阶段 1"):
        step11.sirius_annotation_impl(input_dir=str(in_dir), output_dir=str(out_dir))


# ============================= M. 受限工具注册表（audit_04 修正 DOI） =============================


def test_restricted_tool_reasons_audit_04_dois():
    """验证点：注册表 reason 文本包含审计修正后的论文 DOI
    （csu_ms2/metdna/e_sgmn/neims 四项）。"""
    reasons = {r["tool"]: r["reason"] for r in step11.get_restricted_tool_reasons()}
    assert "10.1021/acs.analchem.5c01594" in reasons["csu_ms2"]
    assert "10.1038/s41467-019-09550-x" in reasons["metdna"]
    assert "10.1021/acs.analchem.5c00314" in reasons["e_sgmn"]
    assert "10.1021/acscentsci.9b00085" in reasons["neims"]


# ============================= N. 参数签名默认值（CFM-1） =============================


def test_cfmid_impl_signature_defaults():
    """验证点：cfm_id_annotation_impl 的 ppm_tol=10.0 / abs_tol=0.01 / prune_thresh=0.001
    （官方默认值），且 candidate_csv/timeout 在其前。"""
    params = inspect.signature(step11.cfm_id_annotation_impl).parameters
    assert params["ppm_tol"].default == 10.0
    assert params["abs_tol"].default == 0.01
    assert params["prune_thresh"].default == 0.001
    names = list(params)
    assert names.index("candidate_csv") < names.index("ppm_tol")
    assert names.index("timeout") < names.index("ppm_tol")


def test_deepmass_impl_signature():
    """验证点：deepmass_annotation_impl 尾部参数 timeout=3600。"""
    params = inspect.signature(step11.deepmass_annotation_impl).parameters
    assert list(params) == ["input_dir", "output_dir", "timeout"]
    assert params["timeout"].default == 3600


def test_sirius_impl_signature():
    """验证点：sirius_annotation_impl 签名与旧版一致
    （input_dir, output_dir, profile, database, timeout, sirius_bin）。"""
    params = inspect.signature(step11.sirius_annotation_impl).parameters
    assert list(params) == ["input_dir", "output_dir", "profile", "database", "timeout", "sirius_bin"]
    assert params["profile"].default == "orbitrap"
    assert params["database"].default == "pubchem"
    assert params["timeout"].default == 7200
    assert params["sirius_bin"].default is None
