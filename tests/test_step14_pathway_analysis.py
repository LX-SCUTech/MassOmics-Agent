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
H. R 桥与 summary：分两段验证，不声称在 Python 中执行了 R 逻辑——
   (1) 静态断言生成的 R 脚本把 as.data.frame(res) 投影到 res_cols（补缺列、按序、drop=FALSE）；
   (2) fake subprocess 按该脚本「投影后应落盘」的形态（12 列 R 帧 -> 九列）写出结果，
       验证 Python 读回恰为契约九列、顺序/值不变、后端特有列被丢弃、缺列补空、空表协议。
       geneID/ID 等文本列一律以 str 读回并断言，避免 pandas 数值推断掩盖类型问题
I. Reactome 离线映射发布版本文档为 release 98（不得再残留 release 92）
"""
import inspect
import hashlib
import json
import re
import subprocess
import urllib.request
from pathlib import Path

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
    assert sig.parameters["observed_universe"].default is None


def test_reactome_uses_local_background_when_online_was_requested(tmp_path, monkeypatch, fake_r):
    input_dir = _write_input(tmp_path, pd.DataFrame({"chebi_id": ["100", "200"]}))
    mapping = tmp_path / "reactome.tsv"
    mapping.write_text("cpd:100\tpath:P1\ncpd:200\tpath:P1\n", encoding="utf-8")
    Path(str(mapping) + ".manifest.json").write_text(json.dumps({
        "species": "Homo sapiens", "release": "synthetic-test",
        "sha256": hashlib.sha256(mapping.read_bytes()).hexdigest(),
    }))

    def online_must_not_run(*args, **kwargs):
        raise AssertionError("Reactome online service cannot apply a caller-provided universe")

    monkeypatch.setattr(step14, "_reactome_analysis_service", online_must_not_run)
    monkeypatch.setattr(step14, "_resolve_names_tsv", lambda db: None)
    fake = fake_r("no_significant")
    output_dir = tmp_path / "reactome_output"
    step14.pathway_analysis_reactome_impl(
        str(input_dir), str(output_dir), reactome_pathway_tsv=str(mapping),
        use_online=True, observed_universe=["100", "200"], min_gs=1,
    )
    summary = (output_dir / "pathway_analysis_reactome_summary.txt").read_text(encoding="utf-8")
    assert fake.universe_ids == ["100", "200"]
    assert "跳过无法接受自定义背景的在线服务" in summary
    assert "background_mode=observed_universe" in summary


@pytest.mark.parametrize("name", ["pathway_analysis_kegg_impl",
                                  "pathway_analysis_hmdb_impl",
                                  "pathway_analysis_reactome_impl",
                                  "pathway_analysis_biocyc_impl"])
def test_ora_methods_accept_observed_universe(name):
    assert "observed_universe" in inspect.signature(getattr(step14, name)).parameters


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


# 真实 clusterProfiler as.data.frame(enricher 结果) 的后端特有列（九列契约之外）
BACKEND_EXTRA_COLUMNS = ["RichFactor", "FoldEnrichment", "zScore"]


# ---------------------------------------------------------------------------
# fake R 两段式，明确区分「断言 R 脚本内容」与「使用 R 脚本产出」：
#
#   1) _assert_r_script_contract(script)：静态断言生成的 R 脚本确实把
#      as.data.frame(res) 投影到 res_cols（补缺列 + 按 res_cols 顺序 + drop=FALSE）。
#      这是对 R 脚本内容的检查——Python 不会执行 R，故此处只断言脚本文本。
#   2) _FakeR：subprocess.run 的替身。R 脚本内容通过第 1 步校验后，fake 按该脚本产物
#      「应该是什么」直接写出结果文件（即 as.data.frame(res) 的 12 列已按 res_cols 投影），
#      模拟真实 R 执行后的输出，用于验证 Python 读回与 summary 契约。
#      若脚本未投影，fake 拒绝产出并抛 AssertionError，避免用错误的 R 产物掩盖问题。
# ---------------------------------------------------------------------------
def _assert_r_script_contract(script):
    """断言 R 脚本把 enrich_df 投影到 res_cols（补缺列、按 res_cols 排序、drop=FALSE）。"""
    assert "missing_cols <- setdiff(res_cols, colnames(enrich_df))" in script
    assert re.search(
        r"enrich_df <- enrich_df\[\s*,\s*res_cols\s*,\s*drop\s*=\s*FALSE\s*\]", script
    )
    res_cols_literal = re.search(r'res_cols <- c\((.*?)\)', script, re.S)
    assert res_cols_literal is not None
    assert re.findall(r'"([^"]+)"', res_cols_literal.group(1)) == ROWS
    assert "universe = universe" in script
    assert "tryCatch(" not in script


class _FakeR:
    """subprocess.run 替身：模拟「已按新 R 脚本投影」后的 enricher 输出。

    - no_significant：按 EMPTY_REASON 协议写九列空表。
    - done：从映射文件按出现顺序取前 n_rows 条唯一通路，各造一行；先构造带后端特有列
      的 12 列 R 帧（列序故意打乱，RichFactor/FoldEnrichment/zScore 混在契约列之间），
      再按 R 脚本 res_cols 投影结果写出九列——即真实 R 投影后本应落盘的形态。
    """

    def __init__(self, mode: str, n_rows: int = 3):
        self.mode = mode
        self.n_rows = n_rows

    def __call__(self, cmd, capture_output=True, text=True):
        r_file = cmd[1]
        script = open(r_file, encoding="utf-8").read()
        result_out = re.search(r'result_out <- "([^"]+)"', script).group(1)
        mapping_tsv = re.search(r'mapping_tsv <- "([^"]+)"', script).group(1)
        universe_file = re.search(r'universe_file <- "([^"]+)"', script).group(1)
        self.query_ids = Path(re.search(r'compound_file <- "([^"]+)"', script).group(1)).read_text().splitlines()
        self.universe_ids = Path(universe_file).read_text().splitlines()
        _assert_r_script_contract(script)  # R 脚本未投影 -> 不产出错误形态的结果
        if self.mode == "no_significant":
            # 真实 R 的 write_empty() 在投影前提前退出，同样写出九列空表
            pd.DataFrame(columns=ROWS).to_csv(result_out, index=False)
            return subprocess.CompletedProcess(cmd, 0, "EMPTY_REASON: no_significant\n", "")
        paths = _unique_pathways(mapping_tsv)[: self.n_rows]
        df = self._r_frame(paths)
        if df.empty:
            # 真实 R：映射列齐全但无可富集通路（nrow(df) == 0）同样走 write_empty
            pd.DataFrame(columns=ROWS).to_csv(result_out, index=False)
            return subprocess.CompletedProcess(cmd, 0, "EMPTY_REASON: no_significant\n", "")
        # 模拟 R 侧投影：先补缺列（NA），再按 res_cols 排序（对应脚本 missing_cols +
        # enrich_df[, res_cols, drop = FALSE] 两步），最后写盘
        df = pd.concat([df, pd.DataFrame(columns=[c for c in ROWS if c not in df.columns])])
        df[ROWS].to_csv(result_out, index=False)
        return subprocess.CompletedProcess(cmd, 0, "DONE\n", "")

    @staticmethod
    def _r_frame(paths):
        """as.data.frame(enricher()) 该次调用的完整 R 帧（含混排的后端特有列）。

        为每条通路生成确定且显著的递增 pvalue/p.adjust/qvalue，避免随机抽样；
        每行值可用于验证九列投影是否保留对应结果。
        注：真实 enricher 的 qvalue 由经验抽样得到，样本过少时可能整行舍弃；
        本 fake 固定为显著值，避免用例结果依赖随机抽样。
        """
        rows = [{"ID": p, "Description": f"pathway {p}", "GeneRatio": "1/3",
                 "BgRatio": "10/1000", "pvalue": 0.001 + i * 0.01,
                 "p.adjust": 0.01 + i * 0.02, "qvalue": 0.01 + i * 0.02,
                 "geneID": f"C{i + 1:05d}", "Count": 1,
                 "RichFactor": 0.5 + i, "FoldEnrichment": 2.0 + i, "zScore": 1.0 + i}
                for i, p in enumerate(paths)]
        # 实测布局：后端特有列夹在契约列之间，列序与契约不同
        columns = ["Description", "ID", "RichFactor", "pvalue", "qvalue", "GeneRatio",
                   "p.adjust", "geneID", "Count", "BgRatio", "FoldEnrichment", "zScore"]
        return pd.DataFrame(rows, columns=columns)


def _unique_pathways(mapping_tsv):
    """按映射文件出现顺序返回唯一通路 ID（与 R 侧 term2gene 行为一致）。"""
    paths = []
    with open(mapping_tsv, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            p = parts[1].removeprefix("path:")
            if p not in paths:
                paths.append(p)
    return paths


@pytest.fixture
def fake_r(monkeypatch):
    def _install(mode="done", n_rows=3):
        fake = _FakeR(mode, n_rows)
        monkeypatch.setattr(step14.subprocess, "run", fake)
        monkeypatch.setattr(step14, "_get_rscript", lambda: "/fake/Rscript")
        return fake
    return _install


# ============================= H. R 桥与 summary =============================
def _read_result_str(path, **kwargs):
    """读结果 CSV；geneID/ID/Description 等文本列强制为 str，避免 pandas 数值/日期推断。"""
    dtypes = {"ID": "str", "Description": "str", "GeneRatio": "str", "BgRatio": "str",
              "geneID": "str"}
    dtypes.update(kwargs)
    return pd.read_csv(path, dtype=dtypes)


def test_ora_enricher_done_roundtrip(tmp_path, fake_r):
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\ncpd:B\tpath:PWY-1\ncpd:A\tpath:PWY-2\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    fake_r("done", 2)  # 2 条唯一通路 -> 2 行
    step14._run_ora_enricher(["A", "B"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    df = _read_result_str(out)
    assert list(df.columns) == ROWS and len(df) == 2
    assert df["ID"].tolist() == ["PWY-1", "PWY-2"]


def test_r_script_projects_result_to_contract_columns(tmp_path, monkeypatch):
    """生成的 R 脚本必须把 as.data.frame(res) 投影到契约九列（仅断言脚本文本）。

    这里只用 subprocess.run 的替身抓取脚本文本，不产生也不读取任何结果文件——
    Python 并未执行 R 逻辑，本用例不声称验证 R 的运行时行为。
    """
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\n", encoding="utf-8")
    seen = {}

    def _capture_script_only(cmd, capture_output=True, text=True):
        seen["script"] = open(cmd[1], encoding="utf-8").read()
        return subprocess.CompletedProcess(cmd, 0, "DONE\n", "")

    monkeypatch.setattr(step14.subprocess, "run", _capture_script_only)
    monkeypatch.setattr(step14, "_get_rscript", lambda: "/fake/Rscript")
    step14._run_ora_enricher(["A"], str(mapping), None, str(tmp_path / "res.csv"),  # noqa: SLF001
                             0.05, "BH", 0.1, 3, 500)
    assert "res_cols <- c(" in seen["script"]
    _assert_r_script_contract(seen["script"])


def test_ora_enricher_12col_result_keeps_canonical_nine(tmp_path, fake_r):
    """R 侧 12 列（含 3 个后端特有列）经 R 投影后：输出恰九列、顺序固定、值不变。

    夹具与期望一致：映射含 2 条唯一通路（PWY-1/PWY-2）-> 2 行输出。
    """
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\ncpd:B\tpath:PWY-1\ncpd:A\tpath:PWY-2\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    fake_r("done", 2)
    step14._run_ora_enricher(["A", "B"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    df = _read_result_str(out)
    assert list(df.columns) == ROWS
    assert len(df) == 2
    assert df["ID"].tolist() == ["PWY-1", "PWY-2"]
    assert df["Description"].tolist() == ["pathway PWY-1", "pathway PWY-2"]
    assert df["GeneRatio"].tolist() == ["1/3", "1/3"]
    assert df["BgRatio"].tolist() == ["10/1000", "10/1000"]
    assert df["geneID"].tolist() == ["C00001", "C00002"]  # 文本列，保持 str
    assert all(isinstance(v, str) for v in df["geneID"])
    assert df["pvalue"].tolist() == pytest.approx([0.001, 0.011])
    assert df["p.adjust"].tolist() == pytest.approx([0.01, 0.03])
    assert df["qvalue"].tolist() == pytest.approx([0.01, 0.03])
    assert df["Count"].tolist() == [1, 1]
    assert [c for c in df.columns if c in BACKEND_EXTRA_COLUMNS] == []


def test_ora_enricher_uses_observed_universe_and_audits_excluded_query(tmp_path, fake_r):
    mapping = tmp_path / "m.tsv"
    mapping.write_text(
        "cpd:A\tpath:PWY-1\ncpd:B\tpath:PWY-1\ncpd:C\tpath:PWY-2\n",
        encoding="utf-8",
    )
    out = tmp_path / "res.csv"
    fake = fake_r("no_significant")
    audit = step14._run_ora_enricher(  # noqa: SLF001
        ["A", "C"], str(mapping), None, str(out), 0.05, "BH", 0.1, 1, 500,
        observed_universe=["cpd:A", "B", "not-mapped"],
    )
    assert fake.query_ids == ["A"]
    assert fake.universe_ids == ["A", "B"]
    assert audit == {
        "background_mode": "observed_universe",
        "background_requested": 3,
        "background_mapped": 2,
        "query_requested": 2,
        "query_in_background": 1,
        "query_outside_background": 1,
    }


@pytest.mark.parametrize("universe, error", [
    ([], ValueError),
    (["not-mapped"], ValueError),
    ("A", TypeError),
])
def test_ora_enricher_rejects_invalid_observed_universe(tmp_path, monkeypatch, universe, error):
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\n", encoding="utf-8")
    monkeypatch.setattr(step14, "_get_rscript", lambda: "/must/not/run")
    with pytest.raises(error, match="observed_universe"):
        step14._run_ora_enricher(  # noqa: SLF001
            ["A"], str(mapping), None, str(tmp_path / "res.csv"),
            0.05, "BH", 0.1, 1, 500, observed_universe=universe,
        )


def test_ora_enricher_runtime_error_is_not_converted_to_empty_result(tmp_path, monkeypatch):
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\n", encoding="utf-8")

    def failed_r(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "unused argument (pvalueType = 'Nominal')")

    monkeypatch.setattr(step14, "_get_rscript", lambda: "/fake/Rscript")
    monkeypatch.setattr(step14.subprocess, "run", failed_r)
    with pytest.raises(RuntimeError, match="unused argument"):
        step14._run_ora_enricher(  # noqa: SLF001
            ["A"], str(mapping), None, str(tmp_path / "res.csv"),
            0.05, "BH", 0.1, 1, 500,
        )


def test_kegg_ora_passes_observed_universe_to_enricher(tmp_path, monkeypatch):
    input_dir = _write_input(tmp_path, pd.DataFrame({"kegg_id": ["C101", "C102"]}))
    mapping = tmp_path / "kegg.tsv"
    mapping.write_text(
        "cpd:C101\tpath:P1\ncpd:C102\tpath:P1\ncpd:C103\tpath:P2\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(step14, "_get_pathway_names", lambda: {})
    seen = {}

    def fake_r(cmd, **kwargs):
        script = Path(cmd[1]).read_text(encoding="utf-8")
        query_file = re.search(r'compound_file <- "([^\"]+)"', script).group(1)
        universe_file = re.search(r'universe_file <- "([^\"]+)"', script).group(1)
        seen["query"] = Path(query_file).read_text().splitlines()
        seen["universe"] = Path(universe_file).read_text().splitlines()
        seen["script"] = script
        result_path = re.search(r'result_out <- "([^\"]+)"', script).group(1)
        pd.DataFrame(columns=ROWS).to_csv(result_path, index=False)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(step14, "_get_rscript", lambda: "/fake/Rscript")
    monkeypatch.setattr(step14.subprocess, "run", fake_r)
    output_dir = tmp_path / "kegg_output"
    step14.pathway_analysis_kegg_impl(
        str(input_dir), str(output_dir), compound_pathway_tsv=str(mapping),
        observed_universe=["C101", "C103"],
    )
    assert seen["query"] == ["C101"]
    assert seen["universe"] == ["C101", "C103"]
    assert "universe = universe" in seen["script"]
    summary = (output_dir / "pathway_analysis_kegg_summary.txt").read_text(encoding="utf-8")
    assert "background_mode=observed_universe" in summary
    assert "query_outside_background=1" in summary


def test_ora_enricher_honours_unique_pathway_count(tmp_path, fake_r):
    """n_rows 超过唯一通路数时，输出行数 = 唯一通路数（不虚构行）。"""
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\ncpd:B\tpath:PWY-1\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    fake_r("done", 2)  # 请求 2 行，但只有 1 条唯一通路
    step14._run_ora_enricher(["A", "B"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    df = _read_result_str(out)
    assert list(df.columns) == ROWS and df["ID"].tolist() == ["PWY-1"]


def test_ora_enricher_missing_contract_columns_filled(tmp_path, fake_r, monkeypatch):
    """R 侧缺失的契约列（如 qvalue/geneID）在投影中补 NA，已有值不变，列序仍为九列。"""

    class _PartialColumnsR(_FakeR):
        @staticmethod
        def _r_frame(paths):
            # 仅部分契约列 + 一个后端特有列；缺 qvalue/geneID/BgRatio——
            # 模拟 R 侧 setdiff 补 NA 的情形，行数仍由唯一通路数决定
            rows = [{"Description": "partial", "ID": p, "pvalue": 0.01,
                     "p.adjust": 0.02, "Count": 2, "RichFactor": 0.1}
                    for p in paths]
            return pd.DataFrame(rows)

    fake = _PartialColumnsR("done", 1)
    monkeypatch.setattr(step14.subprocess, "run", fake)
    monkeypatch.setattr(step14, "_get_rscript", lambda: "/fake/Rscript")
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:74160\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    step14._run_ora_enricher(["A"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    df = _read_result_str(out)
    assert list(df.columns) == ROWS
    assert df["ID"].tolist() == ["74160"]  # 全数字 ID 仍按文本读取
    assert df["Count"].tolist() == [2]
    assert df[["BgRatio", "qvalue", "geneID"]].isna().all().all()
    assert BACKEND_EXTRA_COLUMNS[0] not in df.columns


def test_ora_enricher_empty_protocol(tmp_path, fake_r):
    mapping = tmp_path / "m.tsv"
    mapping.write_text("cpd:A\tpath:PWY-1\n", encoding="utf-8")
    out = tmp_path / "res.csv"
    fake_r("no_significant")
    step14._run_ora_enricher(["A"], str(mapping), None, str(out), 0.05, "BH", 0.1, 3, 500)  # noqa: SLF001
    df = _read_result_str(out)
    assert df.empty and list(df.columns) == ROWS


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
    result = pd.read_csv(out_dir / "pathway_analysis_hmdb_result.csv")
    assert list(result.columns) == ROWS
    assert (out_dir / "pathway_analysis_hmdb_summary.txt").is_file()
    assert "富集通路数: 1" in (out_dir / "pathway_analysis_hmdb_summary.txt").read_text(encoding="utf-8")


def test_impl_hmdb_empty_mapping_degrade(tmp_path, monkeypatch):
    """映射文件缺失 -> 明确资源错误且无成功产物。"""
    monkeypatch.setattr(step14, "_DB_FILE_DIR", str(tmp_path))  # noqa: SLF001
    monkeypatch.setattr(step14, "_HMDB_KEY_CACHE", {})  # noqa: SLF001
    monkeypatch.setattr(step14, "_HMDB_KEGG_CACHE", {})  # noqa: SLF001
    d = _write_input(tmp_path, pd.DataFrame({"hmdb_id": ["HMDB0000001"]}))
    out_dir = tmp_path / "out"
    with pytest.raises(FileNotFoundError, match="hmdb_pathway.tsv"):
        step14.pathway_analysis_hmdb_impl(str(d), str(out_dir))
    assert not (out_dir / "pathway_analysis_hmdb_result.csv").exists()
    assert not (out_dir / "pathway_analysis_hmdb_summary.txt").exists()


def test_impl_biocyc_empty_mapping_degrade(tmp_path):
    """BioCyc 官方数据缺失 -> 明确资源错误且无成功产物。"""
    d = _write_input(tmp_path, pd.DataFrame({"biocyc_id": ["CPD-15776"]}))
    out_dir = tmp_path / "out"
    with pytest.raises(FileNotFoundError, match="biocyc_pathway.tsv"):
        step14.pathway_analysis_biocyc_impl(str(d), str(out_dir))
    assert not (out_dir / "pathway_analysis_biocyc_result.csv").exists()
    assert not (out_dir / "pathway_analysis_biocyc_summary.txt").exists()


# ============================= I. Reactome 发布版本文档 =============================
def test_reactome_release_documentation_is_v98():
    """Reactome 离线映射已升级到 v98，模块文档不得再宣称 release 92。"""
    doc = step14.pathway_analysis_reactome_impl.__doc__ or ""
    assert "release 98" in doc
    module_source = inspect.getsource(step14)
    assert "release 92" not in module_source
    assert "download.reactome.org/92" not in module_source
    for line in module_source.splitlines():
        if "ChEBI2Reactome" in line:
            assert "92" not in line, line
