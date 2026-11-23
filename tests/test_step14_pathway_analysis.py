"""step14 通路分析（KEGG/HMDB/Reactome/BioCyc）单元测试。

被测对象：src/tools/step14_pathway_analysis.py（2026-08-26 四库版，KEGG 保持现状）。
设计约束：全部用例离线、不调真实 R（真 R 全链路由 test_py/PathwayAnalysis/run_step14.py e2e 覆盖）；
R 桥（_run_ora_enricher）用「解析 R 脚本内 result_out/mapping_tsv 路径的 fake subprocess」模拟
enricher 输出协议（DONE/EMPTY_REASON），验证脚本字符串与读写契约。

覆盖：
A. 输出契约：_RESULT_COLUMNS 9 列；_write_empty_outcome_db 写出空表+原因
B. 参数默认值（inspect.signature）：4 个 impl 签名与 MCP 契约一致
C. ID 解析：_detect_id_column 大小写不敏感；_extract_ids 剥前缀/切分/去重
D. 输入校验：缺表 FileNotFoundError；缺必需列 ValueError（reactome/biocyc；hmdb 无映射列）
E. 映射解析：_resolve_db_mapping_tsv 参数优先/默认文件/缺省 None
F. HMDB ID 解析三通道（列直取 / SMILES 精确匹配 / KEGG 官方交叉映射，monkeypatch 官方数据）
G. Reactome：_reactome_response_to_df 官方字段映射；在线服务失败返回 None
H. R 桥与 summary：fake subprocess 全链路（result+summary 产出）；EMPTY_REASON 空表路径
"""
import inspect
import re
import subprocess
import urllib.request

import pandas as pd
import pytest

import src.tools.step14_pathway_analysis as step14

ROWS = step14._RESULT_COLUMNS  # noqa: SLF001


# ============================= A. 输出契约 =============================
def test_result_columns_contract():
    assert ROWS == ["ID", "Description", "GeneRatio", "BgRatio",
                    "pvalue", "p.adjust", "qvalue", "geneID", "Count"]


def test_write_empty_outcome_db(tmp_path):
    res = tmp_path / "pathway_analysis_hmdb_result.csv"
    summ = tmp_path / "pathway_analysis_hmdb_summary.txt"
    step14._write_empty_outcome_db(  # noqa: SLF001
        "hmdb", str(res), str(summ), "in.csv", "来源说明", "测试原因")
    df = pd.read_csv(res)
    assert list(df.columns) == ROWS and df.empty
    text = summ.read_text(encoding="utf-8")
    assert "# pathway_analysis_hmdb 摘要" in text
    assert "# 原因: 测试原因" in text and "# 来源: 来源说明" in text


# ============================= B. 参数默认值 =============================
@pytest.mark.parametrize("name", ["pathway_analysis_kegg_impl",
                                  "pathway_analysis_hmdb_impl",
                                  "pathway_analysis_reactome_impl",
                                  "pathway_analysis_biocyc_impl"])
def test_impl_signature_defaults(name):
    sig = inspect.signature(getattr(step14, name))
    assert sig.parameters["input_dir"].annotation is str
    assert sig.parameters["output_dir"].annotation is str
    assert sig.parameters["pvalue_cutoff"].default == 0.05
    assert sig.parameters["padj_method"].default == "BH"
    assert sig.parameters["top_n"].default == 15
    if name != "pathway_analysis_kegg_impl":
        assert sig.parameters["min_gs"].default == 3
        assert sig.parameters["max_gs"].default == 500


def test_reactome_extra_params():
    sig = inspect.signature(step14.pathway_analysis_reactome_impl)
    assert sig.parameters["species"].default == "Homo sapiens"
    assert sig.parameters["use_online"].default is True
    assert sig.parameters["timeout"].default == 15.0


# ============================= C. ID 解析 =============================
def test_detect_id_column_case_insensitive():
    df = pd.DataFrame({"ChEBI": ["1"], "HMDB_ID": ["HMDB0000001"], "x": [1]})
    assert step14._detect_id_column(df, step14._REACTOME_COLUMN_CANDIDATES) == "ChEBI"  # noqa: SLF001
    assert step14._detect_id_column(df, step14._HMDB_COLUMN_CANDIDATES) == "HMDB_ID"  # noqa: SLF001
    assert step14._detect_id_column(df, ["chebi_id"]) is None


def test_extract_ids_prefix_sep_dedupe():
    df = pd.DataFrame({"chebi": ["CHEBI:15377", " 16496 ,99999", "CHEBI:15377", None, "NA"]})
    ids = step14._extract_ids(df, "chebi", step14._CHEBI_ID_RE, step14._CHEBI_PREFIXES)  # noqa: SLF001
    assert ids == ["15377", "16496", "99999"]


def test_extract_ids_bad_formats_skipped():
    df = pd.DataFrame({"hmdb_id": ["HMDB0000001", "HMDB12345", "abc", "HMDB0000002;HMDB0000003"]})
    ids = step14._extract_ids(df, "hmdb_id", step14._HMDB_ID_RE, ("HMDB:",))  # noqa: SLF001
    assert ids == ["HMDB0000001", "HMDB0000002", "HMDB0000003"]


def test_extract_ids_biocyc():
    df = pd.DataFrame({"biocyc_id": ["CPD-15776", "CPD-123;CPD-456", "15776"]})
    ids = step14._extract_ids(df, "biocyc_id", step14._BIOCYC_ID_RE, ())  # noqa: SLF001
    assert ids == ["CPD-15776", "CPD-123", "CPD-456"]


# ============================= D. 输入校验 =============================
def _write_input(tmp_path, df):
    p = tmp_path / "differential_feature_table.csv"
    df.to_csv(p, index=False)
    return tmp_path


def test_missing_input_table_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        step14.pathway_analysis_kegg_impl(str(tmp_path), str(tmp_path / "out"))


def test_reactome_missing_chebi_raises(tmp_path):
    d = _write_input(tmp_path, pd.DataFrame({"kegg_id": ["C00031"]}))
    with pytest.raises(ValueError, match="ChEBI"):
        step14.pathway_analysis_reactome_impl(str(d), str(tmp_path / "out"), use_online=False)


def test_biocyc_missing_id_raises(tmp_path):
    d = _write_input(tmp_path, pd.DataFrame({"kegg_id": ["C00031"]}))
    with pytest.raises(ValueError, match="BioCyc"):
        step14.pathway_analysis_biocyc_impl(str(d), str(tmp_path / "out"))


def test_hmdb_no_resolvable_column_raises(tmp_path):
    d = _write_input(tmp_path, pd.DataFrame({"mz": [180.0]}))
    with pytest.raises(ValueError, match="HMDB"):
        step14.pathway_analysis_hmdb_impl(str(d), str(tmp_path / "out"))


# ============================= E. 映射解析 =============================
def test_resolve_db_mapping_tsv(tmp_path, monkeypatch):
    monkeypatch.setattr(step14, "_DB_FILE_DIR", str(tmp_path))  # noqa: SLF001
    assert step14._resolve_db_mapping_tsv("hmdb", None) is None  # noqa: SLF001
    (tmp_path / "hmdb_pathway.tsv").write_text("cpd:HMDB0000001\tpath:SMP0000001\n", encoding="utf-8")
    assert step14._resolve_db_mapping_tsv("hmdb", None) == str(tmp_path / "hmdb_pathway.tsv")  # noqa: SLF001
    explicit = tmp_path / "custom.tsv"
    explicit.write_text("x\ty\n", encoding="utf-8")
    assert step14._resolve_db_mapping_tsv("hmdb", str(explicit)) == str(explicit)  # noqa: SLF001
    with pytest.raises(FileNotFoundError):
        step14._resolve_db_mapping_tsv("hmdb", str(tmp_path / "nope.tsv"))  # noqa: SLF001


# ============================= F. HMDB ID 三通道 =============================
def test_resolve_hmdb_ids_direct_column():
    df = pd.DataFrame({"hmdb_id": ["HMDB0000001", "HMDB0000002"]})
    ids, note = step14._resolve_hmdb_ids(df)
    assert ids == ["HMDB0000001", "HMDB0000002"] and "HMDB ID 列" in note


def test_resolve_hmdb_ids_via_smiles(monkeypatch):
    monkeypatch.setattr(step14, "_HMDB_KEY_CACHE", {"CCO": "HMDB0000008", "CC(=O)O": "HMDB0000042"})  # noqa: SLF001
    df = pd.DataFrame({"smiles": ["CCO", "UNKNOWN_SMI", "CC(=O)O"]})
    ids, note = step14._resolve_hmdb_ids(df)
    assert ids == ["HMDB0000008", "HMDB0000042"] and "SMILES" in note


def test_resolve_hmdb_ids_via_kegg_cross(monkeypatch):
    monkeypatch.setattr(step14, "_HMDB_KEGG_CACHE", {"C00031": "HMDB0000042"})  # noqa: SLF001
    df = pd.DataFrame({"kegg_id": ["C00031", "C99999"]})
    ids, note = step14._resolve_hmdb_ids(df)
    assert ids == ["HMDB0000042"] and "kegg" in note.lower()


def test_resolve_hmdb_ids_none():
    df = pd.DataFrame({"mz": [1.0]})
    ids, note = step14._resolve_hmdb_ids(df)
    assert ids == [] and "无 HMDB" in note


# ============================= G. Reactome 官方响应映射 =============================
def test_reactome_response_to_df():
    data = {
        "summary": {"token": "t1", "type": "OVERREPRESENTATION"},
        "pathways": [
            {"stId": "R-HSA-1430728", "name": "Metabolism",
             "entities": {"found": 2, "total": 100, "pValue": 0.001, "fdr": 0.01}},
            {"stId": "R-HSA-196854", "name": "Metabolism of vitamins",
             "entities": {"pValue": 0.5, "fdr": 0.9}},
        ],
    }
    df = step14._reactome_response_to_df(data)
    assert list(df.columns) == ROWS
    row0 = df.iloc[0]
    assert row0["ID"] == "R-HSA-1430728" and row0["Count"] == 2
    assert row0["GeneRatio"] == "2/100" and row0["p.adjust"] == 0.01
    row1 = df.iloc[1]
    assert row1["GeneRatio"] == "" and row1["Count"] == ""


def test_reactome_analysis_service_failure(monkeypatch):
    def fake_urlopen(req, timeout=None, context=None):
        raise OSError("network down")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert step14._reactome_analysis_service(["15377"], "Homo sapiens", 1.0) is None


# fake subprocess：解析 R 脚本内的 result_out/mapping_tsv，模拟 enricher 输出协议
class _FakeR:
    def __init__(self, mode: str, n_rows: int = 3):
        self.mode = mode
        self.n_rows = n_rows

    def __call__(self, cmd, capture_output=True, text=True):
        r_file = cmd[1]
        script = open(r_file, encoding="utf-8").read()
        result_out = re.search(r'result_out <- "([^"]+)"', script).group(1)
        mapping_tsv = re.search(r'mapping_tsv <- "([^"]+)"', script).group(1)
        if self.mode == "no_significant":
            pd.DataFrame(columns=ROWS).to_csv(result_out, index=False)
            return subprocess.CompletedProcess(cmd, 0, "EMPTY_REASON: no_significant\n", "")
        # DONE: 从映射文件取前 n_rows 条通路造结果行
        paths = []
        with open(mapping_tsv, encoding="utf-8") as fh:
            for line in fh:
                p = line.rstrip("\n").split("\t")[1].removeprefix("path:")
                if p not in paths:
                    paths.append(p)
        rows = [{"ID": p, "Description": p, "GeneRatio": "1/3", "BgRatio": "10/1000",
                 "pvalue": 0.001 + i * 0.01, "p.adjust": 0.01 + i * 0.02,
                 "qvalue": 0.01 + i * 0.02, "geneID": "X", "Count": 1}
                for i, p in enumerate(paths[: self.n_rows])]
        pd.DataFrame(rows).to_csv(result_out, index=False)
        return subprocess.CompletedProcess(cmd, 0, "DONE\n", "")


@pytest.fixture
def fake_r(monkeypatch):
    def _install(mode="done", n_rows=3):
        fake = _FakeR(mode, n_rows)
        monkeypatch.setattr(step14.subprocess, "run", fake)
        monkeypatch.setattr(step14, "_get_rscript", lambda: "/fake/Rscript")
        return fake
    return _install


# ============================= H. R 桥与 summary =============================
def test_ora_enricher_done_roundtrip(tmp_path, fake_r):
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\ncpd:B\tpath:PWY-1\ncpd:A\tpath:PWY-2\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    fake_r("done", 2)
    step14._run_ora_enricher(["A", "B"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    df = pd.read_csv(out)
    assert list(df.columns) == ROWS and len(df) == 2
    assert set(df["ID"]) == {"PWY-1", "PWY-2"}


def test_ora_enricher_empty_protocol(tmp_path, fake_r):
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    fake_r("no_significant")
    step14._run_ora_enricher(["A"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    assert pd.read_csv(out).empty


def test_write_db_summary_sig_sort(tmp_path):
    out = tmp_path / "res.csv"
    pd.DataFrame([
        {"ID": "P1", "Description": "d1", "GeneRatio": "1/3", "BgRatio": "1/9",
         "pvalue": 0.01, "p.adjust": 0.09, "qvalue": 0.05, "geneID": "x", "Count": 1},
        {"ID": "P2", "Description": "d2", "GeneRatio": "1/3", "BgRatio": "1/9",
         "pvalue": 0.001, "p.adjust": 0.02, "qvalue": 0.01, "geneID": "y", "Count": 2},
        {"ID": "P3", "Description": "d3", "GeneRatio": "1/3", "BgRatio": "1/9",
         "pvalue": 0.5, "p.adjust": 0.99, "qvalue": 0.8, "geneID": "z", "Count": 1},
    ]).to_csv(out, index=False)
    summ = tmp_path / "s.txt"
    step14._write_db_summary("biocyc", str(summ), "in.csv", "源", "param=x", str(out), 15, 0.05)  # noqa: SLF001
    text = summ.read_text(encoding="utf-8")
    assert "富集通路数: 3; 显著通路数: 1" in text
    assert "P2\td2" in text and "P1" not in text.split("\n")[-1]  # 仅 P2(0.02)≤0.05 入显著段


def test_impl_hmdb_full_path_mocked_r(tmp_path, fake_r, monkeypatch):
    """HMDB impl 全链路（mock R）：真实库表 + 官方文件缺省时用参数映射。"""
    monkeypatch.setattr(step14, "_DB_FILE_DIR", str(tmp_path))  # noqa: SLF001
    monkeypatch.setattr(step14, "_HMDB_KEY_CACHE", {})  # noqa: SLF001
    monkeypatch.setattr(step14, "_HMDB_KEGG_CACHE", {})  # noqa: SLF001
    mapping = tmp_path / "custom_hmdb.tsv"
    mapping.write_text("cpd:HMDB0000001\tpath:SMP0000001\n"
                       "cpd:HMDB0000002\tpath:SMP0000001\n", encoding="utf-8")
    d = _write_input(tmp_path, pd.DataFrame({"hmdb_id": ["HMDB0000001", "HMDB0000002"]}))
    out_dir = tmp_path / "out"
    fake_r("done", 1)
    step14.pathway_analysis_hmdb_impl(str(d), str(out_dir), hmdb_pathway_tsv=str(mapping))
    assert (out_dir / "pathway_analysis_hmdb_result.csv").is_file()
    assert (out_dir / "pathway_analysis_hmdb_summary.txt").is_file()
    assert "富集通路数: 1" in (out_dir / "pathway_analysis_hmdb_summary.txt").read_text(encoding="utf-8")


def test_impl_hmdb_empty_mapping_degrade(tmp_path, monkeypatch):
    """映射文件缺失 -> 空富集表 + 原因说明（无 R 调用）。"""
    monkeypatch.setattr(step14, "_DB_FILE_DIR", str(tmp_path))  # noqa: SLF001
    monkeypatch.setattr(step14, "_HMDB_KEY_CACHE", {})  # noqa: SLF001
    monkeypatch.setattr(step14, "_HMDB_KEGG_CACHE", {})  # noqa: SLF001
    d = _write_input(tmp_path, pd.DataFrame({"hmdb_id": ["HMDB0000001"]}))
    out_dir = tmp_path / "out"
    step14.pathway_analysis_hmdb_impl(str(d), str(out_dir))
    summ = (out_dir / "pathway_analysis_hmdb_summary.txt").read_text(encoding="utf-8")
    assert "原因: 未找到 hmdb_pathway.tsv" in summ
    assert pd.read_csv(out_dir / "pathway_analysis_hmdb_result.csv").empty


def test_impl_biocyc_empty_mapping_degrade(tmp_path):
    """BioCyc 官方数据缺失 -> 空富集表 + 明确原因（本机 biocyc.org 不可达的如实降级）。"""
    d = _write_input(tmp_path, pd.DataFrame({"biocyc_id": ["CPD-15776"]}))
    out_dir = tmp_path / "out"
    step14.pathway_analysis_biocyc_impl(str(d), str(out_dir))
    summ = (out_dir / "pathway_analysis_biocyc_summary.txt").read_text(encoding="utf-8")
    assert "原因: 未找到 biocyc_pathway.tsv" in summ
    assert "biocyc.org 不可达" in summ
    assert pd.read_csv(out_dir / "pathway_analysis_biocyc_result.csv").empty
