"""GNPS 软件族单元测试（离线、全 mock）：spectral_annotation R 脚本捕获 + 经典分子网络算法行为 + 注册。

不运行真实 R、不依赖外部软件。R 侧 subprocess.run 被拦截（test_xcms 同款 _capture_r_script），
分子网络 impl 为纯 Python（NetworkX + numpy + pandas），在 tmp_path 合成 MGF 上端到端运行。

M17 新增行为覆盖：
- spectral_annotation_impl：输入前置校验 + R 脚本关键内容（Spectra/MetaboAnnotation/GNPS 库路径）
- molecular_networking_gnps_impl：sqrt+L2 归一化、前体窗口过滤、min_fragment_intensity、
  PIMT（precursor_tol_da）、MUTUAL TopK（AND）、max_connected_size 破大团、summary 参数回显
- 注册：molecular_networking_gnps / spectral_annotation 类别为 networking / library_matching
"""

import subprocess
import types

import numpy as np
import pandas as pd
import pytest

from src.tools._shared import _compute_all_vs_all_similarity, _parse_mgf
from src.tools.GNPS import molecular_networking_gnps_impl, spectral_annotation_impl

# ============================= MGF 构造 helper =============================


def _mgf_block(feature_id: str, precursor_mz: float, peaks, rt: float = 100.0) -> str:
    """构造一张 MGF 谱图块（TITLE=PEPMASS/峰对，格式与 xcms 输出一致）。"""
    lines = [
        "BEGIN IONS",
        f"TITLE={feature_id}",
        f"PEPMASS={precursor_mz}",
        f"RTINSECONDS={rt}",
        "CHARGE=1+",
    ]
    for mz, intensity in peaks:
        lines.append(f"{mz} {intensity}")
    lines.append("END IONS")
    return "\n".join(lines)


def _write_mgf(path, spectra) -> str:
    """把 spectra（list of dict: id/precursor/peaks）写入 MGF 文件。"""
    content = "\n".join(
        _mgf_block(sp["id"], sp["precursor"], sp["peaks"]) for sp in spectra
    )
    path.write_text(content, encoding="utf-8")
    return str(path)


def _run_networking(tmp_path, mgf, out_sub: str = "out", **overrides):
    """以宽松默认参数跑一次 molecular_networking_gnps_impl，返回输出目录。

    默认关掉会干扰单点验证的过滤（前体窗口/大团限制），各测试按需 override。
    """
    out = tmp_path / out_sub
    params = {
        "input_mgf": str(mgf),
        "output_dir": str(out),
        "min_cosine": 0.5,
        "min_matched_peaks": 1,
        "top_k": 10,
        "precursor_tol_da": 10.0,
        "max_connected_size": 0,
        "filter_precursor_window": False,
        "min_fragment_intensity": 0.0,
    }
    params.update(overrides)
    molecular_networking_gnps_impl(**params)
    return out


# ============================= A. spectral_annotation_impl（R 脚本捕获） =============================


def _capture_r_script(monkeypatch: pytest.MonkeyPatch) -> dict:
    """拦截 subprocess.run，在临时 R 文件被删除前读走其内容并捕获 argv。"""
    captured: dict = {}

    class _FakeRun:
        def __call__(self, argv, **kwargs):
            captured["argv"] = argv
            with open(argv[1], encoding="utf-8") as f:
                captured["script"] = f.read()
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr("src.tools.GNPS._get_rscript", lambda: "/fake/Rscript")
    # 离线：ramclust_clusters.csv 上溯探测在 tmp_path 下会漫游到 /tmp 甚至 /，
    # 这里 mock 掉避免测试变慢 / 不确定（本段只关心 R 脚本内容与 subprocess 调用）。
    monkeypatch.setattr("src.tools.GNPS._find_file_in_run", lambda *a, **k: None)
    return captured


@pytest.fixture
def annotation_input(tmp_path: pytest.TempPathFactory):
    """构造含 differential_spectra.mgf 与 differential_feature_table.csv 的输入目录。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    (in_dir / "differential_spectra.mgf").write_text(
        _mgf_block("FT00001", 300.5, [(100.0, 500), (200.0, 300)]),
        encoding="utf-8",
    )
    (in_dir / "differential_feature_table.csv").write_text(
        "Feature,mz\nFT00001,300.5\n",
        encoding="utf-8",
    )
    return in_dir


@pytest.fixture
def ann_script(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch,
               annotation_input):
    """运行 spectral_annotation_impl（R 被 mock），返回 {script, argv}。"""

    def _run(**overrides) -> dict:
        captured = _capture_r_script(monkeypatch)
        params = {
            "input_dir": str(annotation_input),
            "output_dir": str(tmp_path / "out"),
        }
        params.update(overrides)
        spectral_annotation_impl(**params)
        assert "script" in captured, "subprocess.run 未被调用（未捕获到 R 脚本）"
        return captured

    return _run


def test_annotation_missing_mgf_raises(tmp_path: pytest.TempPathFactory):
    """验证点：input_dir 缺 differential_spectra.mgf 时抛 FileNotFoundError，
    且在创建 output_dir 之前（不留空壳幽灵目录）。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    (in_dir / "differential_feature_table.csv").write_text(
        "Feature,mz\nFT00001,300.5\n", encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    with pytest.raises(FileNotFoundError, match="differential_spectra.mgf"):
        spectral_annotation_impl(input_dir=str(in_dir), output_dir=str(out_dir))
    assert not out_dir.exists(), "输入缺失时不应创建 output_dir"


def test_annotation_missing_feature_table_raises(tmp_path: pytest.TempPathFactory):
    """验证点：input_dir 缺 differential_feature_table.csv 时抛 FileNotFoundError。"""
    in_dir = tmp_path / "input"
    in_dir.mkdir()
    (in_dir / "differential_spectra.mgf").write_text(
        _mgf_block("FT00001", 300.5, [(100.0, 500)]), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    with pytest.raises(FileNotFoundError, match="differential_feature_table.csv"):
        spectral_annotation_impl(input_dir=str(in_dir), output_dir=str(out_dir))
    assert not out_dir.exists(), "输入缺失时不应创建 output_dir"


def test_annotation_script_has_core_library_pipeline(ann_script):
    """验证点：R 脚本含 Spectra/MetaboAnnotation 匹配管线全部关键要素。"""
    s = ann_script()["script"]
    assert "library(Spectra)" in s
    assert "library(MetaboAnnotation)" in s
    assert "Spectra(\n    mgf_path,\n    source = MsBackendMgf()\n)" in s
    assert "MsBackendMsp()" in s
    assert "CompareSpectraParam(" in s
    assert "requirePrecursor" in s
    assert "matchSpectra(query_spectra, lib_spectra, match_param, BPPARAM = bp)" in s
    # GNPS 库路径注入（R 侧按是否存在决定是否搜索）
    assert "GNPS-NIH-NATURALPRODUCTSLIBRARY_ROUND2_POSITIVE.msp" in s
    assert "GNPS-NIH-NATURALPRODUCTSLIBRARY_ROUND2_NEGATIVE.msp" in s
    assert "LC-MS-MS_Positive_Mode.msp" in s
    assert "spectraverse-1.0.1.mgf" in s
    assert "min_cosine <- 0.5" in s


def test_annotation_subprocess_invocation(ann_script):
    """验证点：subprocess.run 以 [_get_rscript(), r_file]（即 [/fake/Rscript, *.R]）调用。"""
    captured = ann_script()
    assert captured["argv"][0] == "/fake/Rscript"
    assert captured["argv"][1].endswith(".R")
    assert len(captured["argv"]) == 2


def test_annotation_params_flow_into_script(ann_script):
    """验证点：precursor_ppm/fragment_tol/min_cosine 及三个布尔开关正确渲染进 R 脚本。"""
    s = ann_script(
        precursor_ppm=15,
        fragment_tol=0.1,
        min_cosine=0.8,
        include_precursor=False,
        use_mona=False,
        use_spectraverse=False,
    )["script"]
    assert "prec_ppm <- 15" in s
    assert "frag_tol <- 0.1" in s
    assert "min_cosine <- 0.8" in s
    assert "include_precursor <- FALSE" in s
    assert "use_mona <- FALSE" in s
    assert "use_spectraverse <- FALSE" in s
    assert "requirePrecursor = include_precursor" in s


# ============================= B. molecular_networking_gnps_impl（算法行为） =============================


def test_networking_end_to_end_outputs(tmp_path: pytest.TempPathFactory):
    """验证点：端到端运行后 output_dir 生成全套网络文件（图/边/节点/家族/摘要）+ 拓扑图。"""
    mgf = _write_mgf(tmp_path / "in.mgf", [
        {"id": "A", "precursor": 300.5,
         "peaks": [(100, 900), (115, 500), (129, 300), (143, 200), (157, 800), (171, 400), (185, 600)]},
        {"id": "B", "precursor": 300.6,
         "peaks": [(115, 900), (129, 500), (143, 300), (157, 200), (171, 800), (185, 400), (199, 600)]},
    ])
    out = _run_networking(tmp_path, mgf)
    for name in ("molecular_network.graphml", "network_edges.csv",
                 "network_nodes.csv", "network_clusters.csv", "network_summary.txt"):
        assert (out / name).exists(), f"缺失输出文件: {name}"
    assert (out / "network_topology.png").exists()
    nodes = pd.read_csv(out / "network_nodes.csv")
    assert set(nodes["feature_id"]) == {"A", "B"}


def test_parse_mgf_sqrt_l2_normalization(tmp_path: pytest.TempPathFactory):
    """验证点：_parse_mgf 强度按 GNPS modified cosine 预处理——sqrt 变换 + 全谱 L2 归一化。"""
    raw = np.array([100.0, 900.0, 400.0])
    mgf = _write_mgf(tmp_path / "in.mgf", [
        {"id": "S1", "precursor": 500.0, "peaks": list(zip([100.0, 200.0, 300.0], raw))},
    ])
    spec = _parse_mgf(mgf)[0]
    sqrt_vals = np.sqrt(np.maximum(raw, 0.0))
    expected = sqrt_vals / np.linalg.norm(sqrt_vals)
    np.testing.assert_allclose(spec["intensity_array"], expected, atol=1e-12)
    # 每张谱图 L2 范数为 1（余弦 = 匹配峰点积）
    np.testing.assert_allclose(np.linalg.norm(spec["intensity_array"]), 1.0, atol=1e-12)


def test_parse_mgf_min_fragment_intensity(tmp_path: pytest.TempPathFactory):
    """验证点：min_fragment_intensity>0 时原始强度低于阈值的峰在 sqrt 前被剔除。"""
    mgf = _write_mgf(tmp_path / "in.mgf", [
        {"id": "S1", "precursor": 500.0,
         "peaks": [(100.0, 500), (200.0, 20), (300.0, 50)]},
    ])
    spec = _parse_mgf(mgf, min_intensity=100.0)[0]
    np.testing.assert_allclose(spec["mz_array"], [100.0])
    # 默认 0：不过滤
    spec_all = _parse_mgf(mgf)[0]
    assert len(spec_all["mz_array"]) == 3


def test_min_fragment_intensity_via_impl(tmp_path: pytest.TempPathFactory):
    """验证点：impl 层 min_fragment_intensity 传入 _parse_mgf——低强度峰不入网络节点。"""
    mgf = _write_mgf(tmp_path / "in.mgf", [
        {"id": "Q1", "precursor": 500.0, "peaks": [(100.0, 500), (200.0, 20)]},
        {"id": "Q2", "precursor": 600.0, "peaks": [(100.0, 500), (200.0, 30)]},
    ])
    out = _run_networking(tmp_path, mgf, min_fragment_intensity=100.0)
    nodes = pd.read_csv(out / "network_nodes.csv")
    for qid in ("Q1", "Q2"):
        n = int(nodes.loc[nodes["feature_id"] == qid, "num_peaks"].iloc[0])
        assert n == 1, f"{qid} 低强度峰(20/30 < 100)应被剔除，实际 num_peaks={n}"


def test_filter_precursor_window_drops_peaks_near_precursor(tmp_path: pytest.TempPathFactory):
    """验证点：filter_precursor_window=True 剔除前体 ±17 Da 内碎片峰（num_peaks 减少）；
    False 时保留。"""
    spectra = [
        {"id": "P1", "precursor": 300.0, "peaks": [(100.0, 500), (200.0, 300), (310.0, 400)]},
        {"id": "P2", "precursor": 400.0, "peaks": [(100.0, 500), (200.0, 300)]},
    ]
    mgf = _write_mgf(tmp_path / "in.mgf", spectra)

    out_on = _run_networking(tmp_path, mgf, out_sub="out_on", filter_precursor_window=True)
    nodes_on = pd.read_csv(out_on / "network_nodes.csv")
    p1_on = int(nodes_on.loc[nodes_on["feature_id"] == "P1", "num_peaks"].iloc[0])
    assert p1_on == 2  # 310.0 在 300±17 窗口内被剔除，剩 100/200

    out_off = _run_networking(tmp_path, mgf, out_sub="out_off", filter_precursor_window=False)
    nodes_off = pd.read_csv(out_off / "network_nodes.csv")
    p1_off = int(nodes_off.loc[nodes_off["feature_id"] == "P1", "num_peaks"].iloc[0])
    assert p1_off == 3  # 保留全部 3 个峰


def test_max_precursor_shift_filters_network_candidates(tmp_path: pytest.TempPathFactory):
    """验证点：两谱图共享全部碎片（cosine≈1）但前体 m/z 差 > 阈值时 PIMT 不成边。"""
    frags = [(100, 1000), (110, 1000), (120, 1000), (130, 1000), (140, 1000), (150, 1000)]
    mgf = _write_mgf(tmp_path / "in.mgf", [
        {"id": "S1", "precursor": 1000.0, "peaks": frags},
        {"id": "S2", "precursor": 1010.0, "peaks": frags},
    ])

    out_tight = _run_networking(tmp_path, mgf, out_sub="out_tight", max_precursor_shift=2.0)
    edges_tight = pd.read_csv(out_tight / "network_edges.csv")
    assert len(edges_tight) == 0  # Δ=10 Da > 2.0 → 不成边

    out_loose = _run_networking(tmp_path, mgf, out_sub="out_loose", max_precursor_shift=10.0)
    edges_loose = pd.read_csv(out_loose / "network_edges.csv")
    assert len(edges_loose) == 1  # Δ=10 <= 10.0 → 成边


def test_mutual_topk_keeps_both_endpoint_edges(tmp_path: pytest.TempPathFactory):
    """验证点：MUTUAL TopK（AND）——hub 的 Top-2 边只保留两端互为 TopK 的 2 条；
    OR 语义会保留全部 5 条。这是区分 AND/OR 的关键用例。"""
    # H 有 15 个核心峰(100-114)；L1..L5 分别与 H 共享 5/4/3/2/1 个峰（互不相交），
    # 各带一个互不相同的独特峰(601-605) → leaf-leaf 余弦为 0。
    hub = [(mz, 1000) for mz in range(100, 115)]
    leaves = [(100, 101, 102, 103, 104), (105, 106, 107, 108),
              (109, 110, 111), (112, 113), (114,)]
    spectra = [{"id": "H", "precursor": 900.0, "peaks": hub}]
    for i, shared in enumerate(leaves):
        peaks = [(mz, 1000) for mz in shared] + [(600 + i, 1000)]
        spectra.append({"id": f"L{i + 1}", "precursor": 900.0, "peaks": peaks})
    mgf = _write_mgf(tmp_path / "in.mgf", spectra)

    out = _run_networking(tmp_path, mgf, top_k=2, min_cosine=0.1, min_matched_peaks=1)
    edges = pd.read_csv(out / "network_edges.csv")
    assert len(edges) == 2
    endpoints = set(edges["source"]) | set(edges["target"])
    assert "H" in endpoints
    assert endpoints - {"H"} == {"L1", "L2"}  # H 的最强两条边


def test_max_connected_size_splits_oversized_family(tmp_path: pytest.TempPathFactory):
    """验证点：6 个共享核心碎片的谱图形成单个 6 节点分量；max_connected_size=4 时
    迭代移除最低余弦边，最大家族 ≤ 4 且边数少于不限制时。

    前体 m/z 故意互不相同（300~400 Da，跨度 100 Da）且 precursor_tol_da=1000 放行全部边：
    既保证 6 节点全连接，又避免全 0 前体差触发 _shared 绘图函数对空数组取 max 的边界问题。
    """
    spectra = [
        {"id": f"N{i}", "precursor": 300.0 + 20.0 * i,
         "peaks": [(100, 1000), (105, 1000), (110, 1000), (115, 1000), (120, 1000), (600 + i, 1000)]}
        for i in range(6)
    ]
    mgf = _write_mgf(tmp_path / "in.mgf", spectra)

    out_unlimited = _run_networking(
        tmp_path, mgf, out_sub="out_unlimited",
        max_connected_size=0, precursor_tol_da=1000.0,
    )
    fam_unlimited = pd.read_csv(out_unlimited / "network_clusters.csv")
    edges_unlimited = pd.read_csv(out_unlimited / "network_edges.csv")
    assert int(fam_unlimited["size"].max()) == 6  # 单个 6 节点连通分量
    assert len(edges_unlimited) == 15             # K6 全连接

    out_limited = _run_networking(
        tmp_path, mgf, out_sub="out_limited",
        max_connected_size=4, precursor_tol_da=1000.0,
    )
    fam_limited = pd.read_csv(out_limited / "network_clusters.csv")
    edges_limited = pd.read_csv(out_limited / "network_edges.csv")
    assert int(fam_limited["size"].max()) <= 4    # 最大家族被打破
    assert len(edges_limited) < len(edges_unlimited)


def test_summary_reports_new_gnps_params(tmp_path: pytest.TempPathFactory):
    """验证点：network_summary.txt 回显 M17 新增参数与 MUTUAL 标记。"""
    mgf = _write_mgf(tmp_path / "in.mgf", [
        {"id": "A", "precursor": 300.5,
         "peaks": [(100, 900), (115, 500), (129, 300), (143, 200), (157, 800), (171, 400), (185, 600)]},
        {"id": "B", "precursor": 300.6,
         "peaks": [(115, 900), (129, 500), (143, 300), (157, 200), (171, 800), (185, 400), (199, 600)]},
    ])
    out = _run_networking(
        tmp_path, mgf,
        precursor_tol_da=3.0, max_connected_size=50,
        filter_precursor_window=True, min_fragment_intensity=10.0,
    )
    summary = (out / "network_summary.txt").read_text(encoding="utf-8")
    for token in ("precursor_tol_da", "max_connected_size",
                  "filter_precursor_window", "min_fragment_intensity", "(MUTUAL)"):
        assert token in summary, f"summary 缺参数回显: {token}"


def test_shifted_fragment_matching_is_opt_in_and_uses_precursor_delta():
    spectra = [
        {"feature_id": "A", "precursor_mz": 100.0,
         "mz_array": np.array([50.0]), "intensity_array": np.array([1.0])},
        {"feature_id": "B", "precursor_mz": 101.0,
         "mz_array": np.array([51.0]), "intensity_array": np.array([1.0])},
    ]
    ordinary = _compute_all_vs_all_similarity(spectra, 0.01, 5, precursor_tol_da=2.0)
    shifted = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, precursor_tol_da=2.0,
        allow_shifted_fragment_matching=True,
    )
    assert ordinary[0]["matched_peaks"] == 0
    assert shifted[0]["matched_peaks"] == 1


def test_precursor_tolerance_is_independent_from_shifted_matching():
    spectra = [
        {"feature_id": "A", "precursor_mz": 100.0,
         "mz_array": np.array([50.0]), "intensity_array": np.array([1.0])},
        {"feature_id": "B", "precursor_mz": 101.0,
         "mz_array": np.array([51.0]), "intensity_array": np.array([1.0])},
    ]
    edges = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, precursor_tol_da=0.5,
        allow_shifted_fragment_matching=True,
    )
    assert len(edges) == 1
    assert edges[0]["matched_peaks"] == 1
    assert _compute_all_vs_all_similarity(spectra, 0.01, 5, max_precursor_shift=0.5,
                                           allow_shifted_fragment_matching=True) == []


# ============================= C. 注册 =============================


def test_sample_registry_gnps_categories(sample_registry):
    """验证点：conftest 快照中两个工具类别正确（networking / library_matching）。"""
    assert sample_registry["molecular_networking_gnps"]["category"] == "networking"
    assert sample_registry["spectral_annotation"]["category"] == "library_matching"


def test_live_registry_gnps_categories_and_params():
    """验证点：真实 FastMCP 注册表中两工具存在、类别正确，且新增参数进入 schema。"""
    from src.tool_registry import get_tool_registry, reset_cache

    reset_cache()
    reg = get_tool_registry()
    assert reg["molecular_networking_gnps"]["category"] == "networking"
    assert reg["spectral_annotation"]["category"] == "library_matching"
    params = reg["molecular_networking_gnps"]["params"]
    for p in ("precursor_tol_da", "max_connected_size",
              "filter_precursor_window", "min_fragment_intensity"):
        assert p in params, f"molecular_networking_gnps 缺参数: {p}"


def test_annotation_can_skip_kegg_and_limit_workers(ann_script):
    script = ann_script(kegg_lookup=False, n_cores=2)['script']
    assert 'kegg_lookup <- FALSE' in script
    assert 'n_workers <- 2' in script
    assert 'if (kegg_lookup) {' in script
    assert script.index('library_matches_all.csv') < script.index('!duplicated(anno_total$query_id)')


@pytest.mark.parametrize('cores', [0, -1, True, 1.5])
def test_annotation_rejects_invalid_worker_count(annotation_input, tmp_path, cores):
    with pytest.raises(ValueError, match='n_cores'):
        spectral_annotation_impl(str(annotation_input), str(tmp_path/'out'), n_cores=cores)
