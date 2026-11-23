"""共享 fixtures：mock subprocess / 临时目录 / 合成数据 / 注册表快照。"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

# 保证测试可从仓库根导入 src
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def tmp_workspace(tmp_path: Path) -> Path:
    """每个测试独立的临时工作区，模拟一个 run 目录。"""
    return tmp_path


@pytest.fixture
def mock_rscript(monkeypatch: pytest.MonkeyPatch):
    """拦截 Rscript 子进程调用：把真实 Rscript 换成返回合成输出的 fake。"""

    def _install(fake_script_lines: list[str], returncode: int = 0, stdout: str = ""):
        fake = os.path.join(tempfile.gettempdir(), f"fake_rscript_{os.getpid()}.sh")
        with open(fake, "w") as f:
            f.write("#!/bin/bash\n")
            for line in fake_script_lines:
                f.write(f"echo {line}\n")
            f.write(f"exit {returncode}\n")
        os.chmod(fake, 0o755)
        monkeypatch.setattr("shutil.which", lambda name: fake if name == "Rscript" else None)
        return fake

    return _install


@pytest.fixture
def mock_subprocess_run(monkeypatch: pytest.MonkeyPatch):
    """拦截 subprocess.run，返回可编程的 CompletedProcess。"""

    def _install(returncode: int = 0, stdout: str = "", stderr: str = ""):
        import subprocess

        class _Fake:
            def __init__(self):
                self.returncode = returncode
                self.stdout = stdout
                self.stderr = stderr

            def __call__(self, *args, **kwargs):
                return self

        fake = _Fake()
        monkeypatch.setattr(subprocess, "run", fake)
        return fake

    return _install


@pytest.fixture
def synthetic_feature_csv(tmp_path: Path) -> Path:
    """合成峰表 CSV（含 feature_id/mz/rt_med/样本列）。"""
    csv_path = tmp_path / "feature_table.csv"
    rows = [
        "feature_id,mz,rt_med,sample1,sample2",
        "M1,100.05,1.0,1234,1100",
        "M2,200.10,2.0,5678,5300",
        "M3,300.15,3.0,9012,8800",
    ]
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return csv_path


@pytest.fixture
def synthetic_mgf(tmp_path: Path) -> Path:
    """合成 MGF 谱图文件（3 张谱）。"""
    mgf_path = tmp_path / "spectra.mgf"
    content = "\n".join(
        [
            "BEGIN IONS",
            "TITLE=scan_1",
            "PEPMASS=100.05",
            "CHARGE=1+",
            "100.05 500",
            "50.01 100",
            "END IONS",
            "BEGIN IONS",
            "TITLE=scan_2",
            "PEPMASS=200.10",
            "CHARGE=1+",
            "200.10 800",
            "150.02 200",
            "END IONS",
            "BEGIN IONS",
            "TITLE=scan_3",
            "PEPMASS=300.15",
            "CHARGE=1+",
            "300.15 600",
            "250.05 150",
            "END IONS",
        ]
    )
    mgf_path.write_text(content, encoding="utf-8")
    return mgf_path


@pytest.fixture
def sample_registry() -> dict:
    """注册表快照：覆盖主干 7 步工具名 + 参数签名 + 类别。"""
    return {
        "convert_raw_to_mzml_msconvert": {"category": "data_conversion", "defaults": {"peak_picking": True}},
        "data_preprocessing_xcms": {"category": "data_preprocessing", "defaults": {"ppm": 15}},
        "redundant_feature_filtering_camera": {"category": "redundant_feature_filtering", "defaults": {}},
        "feature_filtering_and_missing_value_imputation_knn": {
            "category": "missing_value_imputation",
            "defaults": {"k": 10},
        },
        "statistical_analysis_mixomics": {"category": "statistical_analysis", "defaults": {"seed": 123}},
        "extract_differential_features": {"category": "differential_feature_extraction", "defaults": {}},
        "spectral_annotation": {"category": "library_matching", "defaults": {"min_cosine": 0.5}},
        "molecular_networking_gnps": {"category": "networking", "defaults": {"min_cosine": 0.7}},
        "kegg_compound_enrichment": {"category": "enrichment_analysis", "defaults": {}},
    }
