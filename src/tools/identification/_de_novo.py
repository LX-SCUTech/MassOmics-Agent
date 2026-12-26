# 从头鉴定：DeepMASS2 / SIRIUS / CFM-ID / 受限论文模型
#
# 本模块实现从头（de novo）鉴定工具：
#   - DeepMASS2   ：深度学习语义相似度搜索（docker 调用，已有）
#   - SIRIUS      ：独立 Java 软件，子进程调用（T9.11.3，FR-T2）
#   - CFM-ID      ：论文模型（T9.11.5，FR-T3）：官方 Docker 镜像 wishartlab/cfmid
#                   （Docker Hub；GitHub wishartlab/cfmid 不存在）或本机 Conda 原生包 cfm-id
#                   （4.x，`<prefix>/bin/cfm-id` + `<prefix>/share/cfm-id-*/cfmid4/`）；后端由
#                   `_cfmid_runtime.resolve_runtime` 统一解析。论文（NAR 2022,
#                   doi:10.1093/nar/gkac383；Anal. Chem. 2021,
#                   doi:10.1021/acs.analchem.1c01465）
#   - CSU-MS2     ：论文模型，有公开实现但依赖外部安装；本模块的外部 CLI 调用约定尚未核验
#   - MetDNA      ：论文模型，受限未实现
#   - E-SGMN      ：论文模型，受限未实现：官方仓库 WangXinxin-2025/ESGMN
#                   仅含 README，无代码与预训练权重
#   - NEIMS       ：论文模型，受限未实现（T9.11.9，FR-T3）：Wei J.N. et al., ACS Cent. Sci.
#                   2019, 5(4):700–708, doi:10.1021/acscentsci.9b00085
#   - MS-Finder   ：不提供实现：仅 Windows 可运行，Linux 环境受限，
#                   功能由 SIRIUS 承担；无实现函数，原因见 `_RESTRICTED_TOOLS`。
#
# 受限工具（FR-T3 / FR-7.5）在 `_RESTRICTED_TOOLS` 注册表显式记录缺失原因，
# 运行总结通过 `get_restricted_tool_reasons()` 获取，不得静默跳过。
import csv
import glob
import logging
import os
from pathlib import Path
import re
import shutil
import shlex
import subprocess
from typing import Any, NoReturn

from src.tools.identification._cfmid_runtime import (
    CFMID_IMAGE,
    CFMIDResolveError,
    CFMIDRuntime,
    resolve_runtime as _resolve_cfmid_runtime,
)

logger = logging.getLogger(__name__)

DEEPMASS_IMAGE = "deepmass2:test"
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _resolve_deepmass_dir(env_key: str, *repository_candidates: str) -> str:
    configured = os.environ.get(env_key, "").strip()
    if configured:
        path = os.path.abspath(os.path.expanduser(configured))
        if os.path.isdir(path):
            return path
        raise FileNotFoundError(f"{env_key} is not an existing directory: {path}")
    for relative_path in repository_candidates:
        path = os.path.join(_PROJECT_ROOT, relative_path)
        if os.path.isdir(path):
            return path
    raise FileNotFoundError(
        f"{env_key} is required because no repository DeepMASS resource directory was found"
    )



# ===================== 受限工具注册表（T9.11.10 / FR-T3 / FR-7.5） =====================
# 受限/未实现工具显式记录缺失原因，供运行总结读取，绝不静默跳过。
_RESTRICTED_TOOLS: dict[str, dict[str, str]] = {
    "ms_finder": {
        "status": "受限未实现",
        "reason": "MS-Finder 仅提供 Windows 版本，Linux 环境无法运行（D18）；"
                  "其从头鉴定功能由 SIRIUS 承担，本脚本不提供实现函数。",
    },
    "csu_ms2": {
        "status": "有公开实现，但本模块外部 CLI 调用未核验",
        "reason": "论文 Xie T. et al., Anal. Chem. 2025, 97(25):13350–13360, "
                  "doi:10.1021/acs.analchem.5c01594；公开代码 tingxiecsu/CSU-MS2 的库检索为 Python API"
                  "（search_library.py / search_user_defined_library.py），无 --input/--output CLI，"
                  "当前仓库未验证兼容的 --input/--output 包装脚本；依赖 torch/RDKit/PyTorch Geometric/matchms，"
                  "检索库与权重经 HuggingFace（CSU-MS2-DB 数据集 / CSU-MS2 web server）获取；"
                  "核实并接通调用契约前保持受限。",
    },
    "metdna": {
        "status": "受限未实现",
        "reason": "MetDNA 公开 R 源码（ZhuMSLab/MetDNA，GPL-3.0；Shen X. et al., "
                  "Nat. Commun. 2019, 10:1516, doi:10.1038/s41467-019-09550-x）：仓库自带精简谱库"
                  "（data/rp.pos.rda、hilic.pos.rda 等），但论文全量 zhuMetLib 谱库需官方网页端"
                  "（学术注册）获取；依赖 R/Bioconductor 环境，故未集成。",
    },
    "e_sgmn": {
        "status": "受限未实现",
        "reason": "E-SGMN（Wang X. 等，Anal. Chem. 2025, doi:10.1021/acs.analchem.5c00314，"
                  "中科院大连化物所）：官方 GitHub 仓库 WangXinxin-2025/ESGMN 截至审计仅含 README、"
                  "无代码与预训练权重，无可运行实现。",
    },
    "neims": {
        "status": "受限未实现",
        "reason": "NEIMS（Wei J.N. et al., ACS Cent. Sci. 2019, 5(4):700–708, "
                  "doi:10.1021/acscentsci.9b00085）面向 GC/MS 的 EI 谱预测，与本系统 LC-MS/MS 的 "
                  "ESI-MS/MS 场景不匹配；且官方未发布公开代码与预训练权重（GitHub 无官方仓库，"
                  "仅有非官方复现）。",
    },
}


def get_restricted_tool_reasons() -> list[dict[str, str]]:
    """返回受限/未实现工具的显式记录（T9.11.10，供运行总结/日志使用）。

    Returns
    -------
    list[dict[str, str]]
        每项含 ``tool`` / ``status`` / ``reason`` 三字段。
    """
    return [
        {"tool": tool, "status": info["status"], "reason": info["reason"]}
        for tool, info in _RESTRICTED_TOOLS.items()
    ]


class ToolRestrictedError(RuntimeError):
    """受限工具异常：未实现或缺少外部依赖时抛出，携带工具名与缺失原因。

    主 Agent 捕获后应在运行总结中记录 ``.tool_name`` 与 ``.reason``
    （FR-7.5：受限工具缺失原因显式记录，不得静默跳过）。
    """

    def __init__(self, tool_name: str, reason: str) -> None:
        super().__init__(f"[受限] {tool_name}: {reason}")
        self.tool_name = tool_name
        self.reason = reason


def _raise_restricted(tool: str) -> NoReturn:
    """按注册表抛出对应受限原因；未登记工具抛通用受限异常。"""
    info = _RESTRICTED_TOOLS.get(tool)
    if info is None:
        raise ToolRestrictedError(tool, "未登记受限原因，请补充 _RESTRICTED_TOOLS。")
    raise ToolRestrictedError(tool, info["reason"])


# ===================== DeepMASS =====================
def deepmass_annotation_impl(
    input_dir: str,
    output_dir: str,
    timeout: int = 3600,
):
    """
    使用 DeepMASS2 对差异代谢物谱图进行深度学习注释。

    与 spectral_annotation（基于 GNPS 谱库余弦匹配，仅识别已知化合物）互补，
    本工具通过 Spec2Vec 质谱语义相似度搜索，可为完全未知的化合物预测
    结构相关的候选代谢物。候选来自官方结构数据库检索（分子式/精确质量过滤），
    本工具对其按 Spec2Vec 语义相似度+化学空间打分排序（Consensus Score =
    0.3×Formula Score + 0.7×Structure Score，官方 main.py）。

    官方输入规范（ReadMe "Data Input Specifications"）：``PRECURSOR_MZ`` 与
    ``IONMODE`` 为官方 Mandatory（缺失 IONMODE 时官方 CLI 恒按 positive 模型
    处理）、``COMPOUND_NAME`` 与 ``FORMULA`` 为 Recommended。本实现运行前
    自动对输入 MGF 做官方规范补齐（``_normalize_deepmass_mgf``）：补写
    ``PRECURSOR_MZ``（取块内 PEPMASS）、``IONMODE``（按 CHARGE 符号推断）、
    ``COMPOUND_NAME``（取 FEATURE_ID/TITLE，输出文件名随之与特征表对齐）；
    ``FORMULA`` 本链路无可靠分子式来源（特征表仅 mz/rt/intensity），不补写
    并打印提示（仅精确质量检索，失去化学空间约束）。实测吞吐约 32.5 s/feature
    （10 features ≈ 325s），大批量输入请按此预估。

    运行方式为镜像内官方 CLI 替代脚本 ``deepmass2_cli.py``（官方 README 文档化
    入口为 GUI：``python DeepMASS2.py``，README 无 docker/CLI 用法）；镜像为本
    项目按官方仓库 hcji/DeepMASS2_GUI main 分支自建（镜像内文件与仓库 main
    一致已核对）。

    Parameters
    ----------
    input_dir : str
        包含 differential_spectra.mgf 文件的目录路径
    output_dir : str
        保存注释结果 CSV 文件的输出目录路径
    timeout : int
        docker 子进程超时（秒），默认 3600（1 小时；官方流程含 hnswlib 加载
        ~3.2GB 资源 + Spec2Vec embedding + knn_query(300)，实测约 32.5 s/feature）

    Outputs
    -------
    每谱图生成一个 CSV 文件（首列为官方 CLI 写入的行索引列），包含以下列：
        Title, MolecularFormula, CanonicalSMILES, InChIKey, Database IDs,
        Formula Score, Structure Score, Consensus Score, DeepMASS_raw

    最终还会生成一个 deepmass_summary.csv 汇总文件，收集每个特征排名第一
    （官方 Consensus Score 降序第 1 名，0.3×Formula + 0.7×Structure）的候选
    化合物。
    """
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)
    mgf_file = os.path.join(input_abs, "differential_spectra.mgf")

    if not os.path.isfile(mgf_file):
        raise FileNotFoundError(
            f"Input MGF file not found: {mgf_file}\n"
            f"Please run data_preprocessing_xcms or equivalent first to generate "
            f"differential_spectra.mgf in the input directory."
        )

    model_dir = _resolve_deepmass_dir(
        "DEEPMASS_MODEL_DIR", os.path.join("DeepMASS", "model"), os.path.join("models", "deepmass", "model")
    )
    data_dir = _resolve_deepmass_dir(
        "DEEPMASS_DATA_DIR", os.path.join("DeepMASS", "data"), os.path.join("models", "deepmass", "data")
    )
    deepmass_image = os.environ.get("DEEPMASS_IMAGE", DEEPMASS_IMAGE).strip() or DEEPMASS_IMAGE

    os.makedirs(output_abs, exist_ok=True)

    # ———— 官方输入规范补齐：规范化 MGF 后挂载（只补标签、不改峰数据）————
    normalized_dir = os.path.join(output_abs, "deepmass_normalized")
    _clean_dir(normalized_dir)
    norm_mgf = os.path.join(normalized_dir, "differential_spectra.mgf")
    stats = _normalize_deepmass_mgf(mgf_file, norm_mgf)
    print(
        f"  [MGF 规范化] {stats['blocks']} 谱块：补 PRECURSOR_MZ "
        f"{stats['added_precursor']} 块、IONMODE {stats['added_ionmode']} 块、"
        f"COMPOUND_NAME {stats['added_compound']} 块"
    )
    logger.info(
        "DeepMASS MGF 规范化: %s", stats
    )
    if stats["missing_formula"]:
        logger.warning(
            "输入 MGF 缺少官方 Recommended 标签 FORMULA=，将失去化学空间约束能力"
            "（仅精确质量检索）；本链路特征表不含分子式，无法自动补写。"
        )
        print(
            "  [WARN] 所有谱块均缺 FORMULA= 标签（官方 Recommended）：本链路特征表"
            "不含分子式，无法自动补写；将仅按精确质量检索候选，无化学空间约束。"
        )
    if stats["missing_charge"]:
        logger.warning(
            "%d 个谱块无 CHARGE 标签，无法推断 IONMODE，DeepMASS 将按 positive "
            "模型处理这些谱。", stats["missing_charge"]
        )
        print(
            f"  [WARN] {stats['missing_charge']} 个谱块无 CHARGE，无法推断 IONMODE，"
            "DeepMASS 将按 positive 模型处理。"
        )

    cmd = [
        "docker", "run", "--rm",
        "-v", f"{normalized_dir}:/input:ro",
        "-v", f"{output_abs}:/output",
        "-v", f"{model_dir}:/app/model:ro",
        "-v", f"{data_dir}:/app/data:ro",
        "--entrypoint", "python",
        deepmass_image,
        "deepmass2_cli.py", "/input/differential_spectra.mgf", "/output/",
    ]

    logger.info(f"Running DeepMASS2: {' '.join(cmd)}")
    print("\nPerforming DeepMASS2 deep learning annotation...")
    print(f"  Input : {mgf_file}（已按官方规范归一化至 {norm_mgf}）")
    print(f"  Output: {output_abs}")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            timeout=timeout,  # 官方流程实测约 32.5 s/feature，可按输入规模预估
        )
    except subprocess.TimeoutExpired as exc:
        out_tail = exc.stdout or ""
        if isinstance(out_tail, bytes):
            out_tail = out_tail.decode("utf-8", errors="replace")
        raise RuntimeError(
            f"DeepMASS2 运行超时（>{timeout}s），请增大 timeout 或分批输入。\n"
            f"stdout 尾部: {out_tail[-2000:]}"
        ) from exc

    # Print stdout for visibility
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr, end="")

    if result.returncode != 0:
        raise RuntimeError(
            f"DeepMASS2 failed with exit code {result.returncode}\n"
            f"stderr: {result.stderr}"
        )

    # List generated files
    csv_files = [f for f in os.listdir(output_abs) if f.endswith(".csv")]
    print(f"  Generated {len(csv_files)} annotation CSV(s): {', '.join(csv_files)}")
    logger.info(f"DeepMASS2 completed, {len(csv_files)} CSV(s) generated")

    # Aggregate top-ranked candidate from each feature CSV into a summary file
    _aggregate_top_results(output_abs)


def _normalize_deepmass_mgf(mgf_path: str, out_path: str) -> dict[str, int]:
    """按官方 ReadMe "Data Input Specifications" 规范化 DeepMASS 输入 MGF（DM2-9 补齐）。

    逐谱块补写缺失标签（只补不删、保留原行与顺序）：
      - ``PRECURSOR_MZ=``（官方 Mandatory）：缺失时用块内 ``PEPMASS=`` 值补写；
      - ``IONMODE=``（官方 Mandatory）：缺失时按块内 ``CHARGE=`` 推断（含 ``-`` → negative，
        含 ``+`` → positive）；无 CHARGE 的块无法推断，记入 ``missing_charge`` 并跳过；
      - ``COMPOUND_NAME=``（官方 Recommended）：缺失时用块内 ``FEATURE_ID=`` 或 ``TITLE=`` 值
        补写（DeepMASS 输出文件名与汇总 Feature_ID 随之与特征表 feature_id 对齐）；
      - ``FORMULA=``（官方 Recommended）：本链路无可靠分子式来源（特征表仅 mz/rt/intensity），
        不补写，记入 ``missing_formula`` 供提示。

    谱块边界识别（兼容无 ``BEGIN IONS`` 的首块）：以 ``BEGIN IONS`` 起始的块按标准分割；
    文件首个非空行若不为 ``BEGIN IONS`` 则从文件头起作为首个谱块，块以 ``END IONS`` 结束。

    Parameters
    ----------
    mgf_path : str
        原始输入 MGF 路径
    out_path : str
        规范化后 MGF 输出路径（内容为原文件逐块补标签后的整体）

    Returns
    -------
    dict[str, int]
        ``blocks``（谱块数）、``added_precursor`` / ``added_ionmode`` / ``added_compound``
        （各标签补写块数）、``missing_formula``（无 FORMULA 的块数，恒等于块数）、
        ``missing_charge``（无 CHARGE 无法推断 IONMODE 的块数）。
    """
    with open(mgf_path, encoding="utf-8") as fh:
        lines = fh.readlines()

    # —— 按谱块分组（首块允许无 BEGIN IONS）——
    blocks: list[list[str]] = []
    cur: list[str] | None = None
    started = False
    for line in lines:
        s = line.strip().upper()
        if s == "BEGIN IONS":
            cur = [line]
            started = True
        elif s == "END IONS":
            if cur is not None:
                cur.append(line)
                blocks.append(cur)
                cur = None
        elif cur is None and not started and not line.strip():
            continue  # 文件头空行
        elif cur is None and not started:
            cur = [line]  # 首块无 BEGIN IONS：从文件首行起
            started = True
        elif cur is not None:
            cur.append(line)

    stats = {
        "blocks": len(blocks),
        "added_precursor": 0,
        "added_ionmode": 0,
        "added_compound": 0,
        "missing_formula": 0,
        "missing_charge": 0,
    }

    def _block_tags(block: list[str]) -> dict[str, str]:
        tags: dict[str, str] = {}
        for line in block:
            text = line.strip()
            if "=" not in text:
                continue
            key, _, value = text.partition("=")
            tags[key.upper()] = value.strip()
        return tags

    out_lines: list[str] = []
    for block in blocks:
        tags = _block_tags(block)
        charge = tags.get("CHARGE", "")

        ionmode = tags.get("IONMODE")
        inferred_ionmode: str | None = None
        if not ionmode:
            if "-" in charge:
                inferred_ionmode = "negative"
            elif "+" in charge:
                inferred_ionmode = "positive"

        precursor = tags.get("PRECURSOR_MZ")
        pepmass = tags.get("PEPMASS")

        compound = tags.get("COMPOUND_NAME")
        if not compound:
            compound = tags.get("FEATURE_ID") or tags.get("TITLE")
        if compound:
            compound = re.sub(r"[^A-Za-z0-9_.-]+", "_", compound)

        inserts: list[str] = []
        if not precursor and pepmass:
            inserts.append(f"PRECURSOR_MZ={pepmass}\n")
            stats["added_precursor"] += 1
        if not ionmode:
            if inferred_ionmode:
                inserts.append(f"IONMODE={inferred_ionmode}\n")
                stats["added_ionmode"] += 1
            else:
                stats["missing_charge"] += 1
        if not compound:
            pass  # 无 TITLE/FEATURE_ID 的块不补 COMPOUND_NAME（保持 Unknown_N 命名）
        else:
            if tags.get("COMPOUND_NAME") is None:
                inserts.append(f"COMPOUND_NAME={compound}\n")
                stats["added_compound"] += 1
        if not tags.get("FORMULA"):
            stats["missing_formula"] += 1

        # 插入位置：块首之后（首块无 BEGIN IONS 时插在首行之前）
        head = 1 if block[0].strip().upper() == "BEGIN IONS" else 0
        out_lines.extend(block[:head])
        out_lines.extend(inserts)
        out_lines.extend(block[head:])

    with open(out_path, "w", encoding="utf-8") as fh:
        fh.writelines(out_lines)
    return stats


def _aggregate_top_results(output_dir: str):
    """
    汇总每个特征排名第一候选化合物到 deepmass_summary.csv。

    聚合依据为官方排序语义：官方 main.py 按
    ``candidate.sort_values('Consensus Score', ascending=False)`` 取共识分
    最高行（Consensus Score = 0.3×Formula Score + 0.7×Structure Score）。
    读取时用 ``csv.DictReader`` 按列名取 "Consensus Score" 最大的行（官方
    ``df.to_csv(index=True)`` 输出首列为无名行索引列，跳过），float 转换
    失败的行跳过，全部不可解析则计 skipped；该列不存在时回退旧的位置读取
    逻辑并打印警告。summary 表头与官方列名统一为空格分隔。

    从 output_dir 下每个 CSV 文件中读取 Consensus Score 最高的行合并写入
    deepmass_summary.csv，列为 Feature_ID + 官方各列。
    """
    output_abs = os.path.abspath(output_dir)
    csv_files = sorted(
        f for f in os.listdir(output_abs)
        if f.endswith(".csv") and f != "deepmass_summary.csv"
    )

    summary_header = [
        "Feature_ID", "Title", "MolecularFormula", "CanonicalSMILES",
        "InChIKey", "Database IDs", "Formula Score", "Structure Score",
        "Consensus Score", "DeepMASS_raw",
    ]
    summary_rows = []
    skipped = 0

    for fname in csv_files:
        fpath = os.path.join(output_abs, fname)
        feature_id = os.path.splitext(fname)[0]
        with open(fpath, newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None:
                skipped += 1
                continue
            if "Consensus Score" not in reader.fieldnames:
                # 回退：官方列名不存在时按位置读取（第 0 行表头，第 1 行即行索引列
                # index=0 的候选）；重新打开文件，避免 DictReader 已消费表头行。
                logger.warning(
                    "deepmass CSV %s 无 'Consensus Score' 列，回退位置读取；"
                    "请确认官方 CLI 输出格式未变化。", fname
                )
                print(f"  [WARN] {fname} 无 'Consensus Score' 列，回退位置读取。")
                with open(fpath, newline="") as raw_fh:
                    raw_rows = list(csv.reader(raw_fh))
                if len(raw_rows) < 2:
                    skipped += 1
                    continue
                summary_rows.append([feature_id] + raw_rows[1][1:])
                continue
            top_row = None
            top_score: float | None = None
            for row in reader:
                try:
                    score = float(row["Consensus Score"])
                except (TypeError, ValueError):
                    continue
                if top_score is None or score > top_score:
                    top_score = score
                    top_row = row
            if top_row is None:
                skipped += 1
                continue
            summary_rows.append(
                [feature_id] + [
                    top_row.get("Title", ""),
                    top_row.get("MolecularFormula", ""),
                    top_row.get("CanonicalSMILES", ""),
                    top_row.get("InChIKey", ""),
                    top_row.get("Database IDs", ""),
                    top_row.get("Formula Score", ""),
                    top_row.get("Structure Score", ""),
                    top_row.get("Consensus Score", ""),
                    top_row.get("DeepMASS_raw", ""),
                ]
            )

    summary_path = os.path.join(output_abs, "deepmass_summary.csv")
    with open(summary_path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(summary_header)
        writer.writerows(summary_rows)

    print(
        f"  Summary → {summary_path} "
        f"({len(summary_rows)} features, {skipped} empty skipped)"
    )
    logger.info(
        f"deepmass_summary.csv written: {len(summary_rows)} features, "
        f"{skipped} empty files skipped"
    )


# ===================== 通用工具 =====================
def _clean_dir(path: str) -> None:
    """清空并重建目录（避免残留上次结果）。"""
    if os.path.isdir(path):
        shutil.rmtree(path)
    os.makedirs(path, exist_ok=True)


def _parse_mgf(mgf_path: str) -> list[dict[str, Any]]:
    """解析 MGF 文件，返回谱图列表。

    Returns
    -------
    list[dict[str, Any]]
        每个谱图含 ``title`` / ``precursor_mz`` / ``charge`` / ``energy`` /
        ``peaks`` 字段，``energy`` 为 MGF 中 ``CE=``（或 ``ACTIVATION ENERGY=`` /
        ``ACTIVATIONENERGY=``，大小写不敏感）的原始值字符串，无则 None；
        ``peaks`` 为 ``[(mz, intensity), ...]`` 列表。
    """
    from src.tools.shared.mgf import read_spectra

    spectra = []
    for spectrum in read_spectra(mgf_path):
        headers = spectrum.headers
        spectra.append({
            "title": headers.get("TITLE"), "scans": headers.get("SCANS"),
            "feature_id": spectrum.feature_id, "explicit_feature_id": bool(headers.get("FEATURE_ID")),
            "precursor_mz": spectrum.precursor_mz, "charge": headers.get("CHARGE"),
            "energy": headers.get("CE") or headers.get("ACTIVATION ENERGY") or headers.get("ACTIVATIONENERGY"),
            "peaks": spectrum.peaks,
        })
    return spectra


def _check_docker_image(image: str) -> None:
    """校验 Docker 镜像是否已安装；未安装时给出清晰指引。"""
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("未找到 docker 命令，请先安装并启动 Docker。") from exc
    if result.returncode != 0:
        raise FileNotFoundError(
            f"Docker 镜像 {image} 未安装。\n"
            f"请运行 `docker pull {image}` 后重试。"
        )


def _run_external_repo_tool(
    repo_home: str,
    entry_names: list[str],
    input_dir: str,
    output_dir: str,
    tool_key: str,
    timeout: int,
) -> None:
    """运行外部 Python 仓库工具的通用调用链。

    在 ``repo_home`` 下按 ``entry_names`` 依次查找推理入口脚本，
    以 ``python <entry> --input <input_dir> --output <output_dir>`` 子进程调用。
    找不到入口脚本时按受限工具抛出清晰原因。
    """
    entry: str | None = None
    for name in entry_names:
        cand = os.path.join(repo_home, name)
        if os.path.isfile(cand):
            entry = cand
            break
    if entry is None:
        raise ToolRestrictedError(
            tool_key,
            f"未在 {repo_home} 找到推理入口脚本（查找：{', '.join(entry_names)}），"
            f"请确认仓库结构与调用链约定后重试。",
        )

    cmd = ["python", entry, "--input", input_dir, "--output", output_dir]
    print(f"\nRunning {tool_key} via repo entry: {entry}")
    print(f"  Command: {' '.join(cmd)}")

    try:
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{tool_key} 子进程超时（>{timeout}s）。{exc}") from exc

    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr, end="")
    if result.returncode != 0:
        raise RuntimeError(
            f"{tool_key} 子进程失败（exit code {result.returncode}）\n"
            f"stderr: {(result.stderr or '')[-2000:]}"
        )
    print(f"  {tool_key} completed.")


# ===================== SIRIUS（T9.11.3，FR-T2） =====================
# SIRIUS 是独立 Java 软件，通过子进程调用。探测优先级：
#   参数 sirius_bin > 环境变量 SIRIUS_BIN / SIRIUS_EXE
#   > PATH 中的 sirius > 常见安装目录 > conda envs/pkgs 扫描。
# conda envs 扫描覆盖常规前缀（anaconda*/miniconda*/miniforge*）与隐藏的
# ``~/.conda/envs``（``conda create` 默认位置）。
_SIRIUS_COMMON_PATHS = [
    "{home}/sirius/bin/sirius",
    "/opt/sirius/bin/sirius",
    "/usr/local/sirius/bin/sirius",
    "/usr/bin/sirius",
]
_SIRIUS_CONDA_PATTERNS = [
    "{home}/anaconda*/envs/*/bin/sirius",
    "{home}/miniconda*/envs/*/bin/sirius",
    "{home}/miniforge*/envs/*/bin/sirius",
    "{home}/.conda/envs/*/bin/sirius",
    "{home}/anaconda3/pkgs/sirius-ms-*/bin/sirius",
    "{home}/miniconda3/pkgs/sirius-ms-*/bin/sirius",
    "{home}/miniforge3/pkgs/sirius-ms-*/bin/sirius",
    "/opt/*/sirius-ms-*/bin/sirius",
]


def _find_sirius(
    sirius_bin: str | None = None,
    startup_failures: list[str] | None = None,
) -> str | None:
    """探测可启动的 SIRIUS 可执行文件路径；未找到返回 None。

    显式指定（参数 ``sirius_bin`` 或环境变量 ``SIRIUS_BIN``/``SIRIUS_EXE``）时
    仅校验指定路径，无效即返回 None（不静默回退）；否则自动探测
    PATH → 常见安装目录 → conda_pkgs 扫描。候选除文件权限外还须通过
    ``sirius --version`` 启动探测；自动探测会跳过无法启动的候选。
    """
    def usable(path: str) -> bool:
        if not (os.path.isfile(path) and os.access(path, os.X_OK)):
            return False
        if _sirius_version(path, _sirius_conda_prefix(path)) is not None:
            return True
        if startup_failures is not None:
            startup_failures.append(path)
        return False

    if sirius_bin:
        return sirius_bin if usable(sirius_bin) else None

    explicit: list[str] = []
    for env_key in ("SIRIUS_BIN", "SIRIUS_EXE"):
        env_val = os.environ.get(env_key)
        if env_val:
            explicit.append(env_val)
    if explicit:
        for path in explicit:
            if usable(path):
                return path
        return None

    candidates: list[str] = []
    which = shutil.which("sirius")
    if which:
        candidates.append(which)
    home = os.path.expanduser("~")
    for pattern in _SIRIUS_COMMON_PATHS:
        candidates.append(pattern.format(home=home))
    for pattern in _SIRIUS_CONDA_PATTERNS:
        candidates.extend(sorted(glob.glob(pattern.format(home=home))))

    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if usable(candidate):
            return candidate
    return None


def _sirius_conda_prefix(bin_path: str) -> str | None:
    """若 sirius 来自 conda 包，返回包根目录（供设置 CONDA_PREFIX）。

    launcher 脚本用 ``$CONDA_PREFIX/share/sirius-ms-*/app`` 定位 boot jar
    （``JAR_HOME``），与脚本自身位置无关。两级判定：
      (a) envs 形态（``.../envs/<name>/bin/sirius``）→ 返回 env 根；
      (b) pkg 形态（``.../pkgs/sirius-ms-*/bin/sirius`` 或
          ``.../conda_pkgs/sirius-ms-*/bin/sirius``）→ 返回 pkg 根。
    两者均能使 ``$CONDA_PREFIX/share/sirius-ms-*/app`` 命中。
    """
    env_match = re.match(r"^(.*/envs/[^/]+)/bin/sirius$", bin_path)
    if env_match:
        env_root = env_match.group(1)
        return env_root if os.path.isdir(env_root) else None
    if "/conda_pkgs/sirius-ms-" in bin_path or "/pkgs/sirius-ms-" in bin_path:
        pkg_root = os.path.dirname(os.path.dirname(bin_path))
        return pkg_root if os.path.isdir(pkg_root) else None
    return None


# 成功版本探测缓存（进程内）：``sirius --version`` 需启动 JVM（实测 ~44 s），
# 同一次运行中 ``_find_sirius`` 与 ``sirius_annotation_impl`` 会重复探测。
# 仅缓存成功结果；失败（含启动/登录/网络相关失败）不缓存，下次重试。
# 键包含 bin、conda 前缀、launcher 脚本、真实解析后的 Java 与 SIRIUS jar 身份
# 以及 workspace，任一变化即失效；workspace 隔离避免日志/登录目录互相影响。
# 不缓存任何 stdout/stderr 内容（不保留登录或网络状态）。
_SIRIUS_VERSION_CACHE: dict[tuple[Any, ...], tuple[int, int, int]] = {}


def _sirius_identity(path: str) -> tuple[str, int, int, int] | None:
    """返回 ``path``（脚本或 jar，解析软链接后）的身份；不存在返回 None。

    身份由真实路径、大小、mtime 与 inode 组成，任一变化即视为版本失效。
    """
    try:
        real = os.path.realpath(path)
        stat = os.stat(real)
    except OSError:
        return None
    return (real, stat.st_size, stat.st_mtime_ns, stat.st_ino)


def _sirius_runtime_identity(
    bin_path: str,
    conda_prefix: str | None,
    workspace: str | None,
) -> tuple[Any, ...] | None:
    """构造版本探测缓存键；无法获取脚本身份时返回 None（不缓存）。

    launcher 脚本身份 + conda 前缀 + workspace + 真实 ``java`` 与 SIRIUS
    ``.jar``（应用 jar 位于 ``$CONDA_PREFIX/share/sirius-*/app`` 或脚本附近）。
    Java/jar 缺失时以其路径占位，路径或文件变化同样使缓存失效。
    """
    script = _sirius_identity(bin_path)
    if script is None:
        return None
    bin_dir = os.path.dirname(os.path.realpath(bin_path))
    java_name = "java.exe" if os.name == "nt" else "java"
    java_path = os.path.join(conda_prefix, "bin", java_name) if conda_prefix else ""
    if java_path and os.path.isfile(java_path):
        java = _sirius_identity(java_path)
    else:
        effective_path = bin_dir + os.pathsep + os.environ.get("PATH", "")
        java_path = shutil.which(java_name, path=effective_path) or java_path
        java = _sirius_identity(java_path) if java_path else None
    jar_paths: list[str] = []
    app_dirs = [os.path.join(bin_dir, "..", "app")]
    if conda_prefix:
        app_dirs += sorted(glob.glob(os.path.join(conda_prefix, "share", "sirius-*", "app")))
    for app_dir in app_dirs:
        jar_paths += glob.glob(os.path.join(app_dir, "*.jar"))
    jars = tuple(sorted(
        ident for ident in (_sirius_identity(path) for path in jar_paths) if ident
    ))
    return (
        os.path.realpath(bin_path), script, os.path.realpath(conda_prefix) if conda_prefix else None,
        os.path.realpath(workspace) if workspace else None, java, jars,
        os.environ.get("JAVA_HOME"),
        _sirius_identity(os.path.join(os.environ["JAVA_HOME"], "bin", java_name))
        if os.environ.get("JAVA_HOME") and not conda_prefix else None,
    )


def _sirius_version(
    bin_path: str,
    conda_prefix: str | None,
    workspace: str | None = None,
) -> tuple[int, int, int] | None:
    """探测 SIRIUS 主/次/补丁版本号；探测失败返回 None。

    探测同样会启动 JVM（``sirius --version``），故与主调用一致注入运行环境：
    PATH 前置 bin 所在目录（env 的 bin/ 或 pkg 的 bin/ 均自带 java）；
    conda 前缀 bin/java 存在时设 ``JAVA_HOME``；workspace 给定时用官方全局
    参数 ``--workspace=<path>`` 指定日志/缓存目录（避免只读 HOME 下
    ``.sirius-5.7`` 日志写失败，5.7.2 实测支持）。

    同一进程内相同安装（bin/脚本、Java、SIRIUS jar、conda 前缀与 workspace 均
    未变）的成功探测直接复用缓存，避免重复启动 JVM（约 44 s）；失败不缓存。
    """
    cache_key = _sirius_runtime_identity(bin_path, conda_prefix, workspace)
    if cache_key is not None:
        cached = _SIRIUS_VERSION_CACHE.get(cache_key)
        if cached is not None:
            return cached
    env = dict(os.environ)
    bin_dir = os.path.dirname(bin_path)
    if bin_dir:
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    if conda_prefix:
        env["CONDA_PREFIX"] = conda_prefix
        if os.path.isfile(os.path.join(conda_prefix, "bin", "java")):
            env["JAVA_HOME"] = conda_prefix
    cmd = [bin_path]
    if workspace:
        cmd.append(f"--workspace={workspace}")
    cmd.append("--version")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            env=env,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    text = f"{result.stdout}\n{result.stderr}"
    match = re.search(r"SIRIUS (\d+)\.(\d+)\.(\d+)", text)
    if match:
        version = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if cache_key is not None:
            _SIRIUS_VERSION_CACHE[cache_key] = version
        return version
    return None


def _read_positive_int_env(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def _detect_available_memory_mb() -> int:
    """Detect the tightest available memory budget (env override, cgroup v2/v1, MemAvailable)."""
    override = _read_positive_int_env("MOA_SIRIUS_MAX_MEMORY_MB")
    if override is not None:
        return override

    candidates: list[int] = []
    # cgroup v2: walk from current cgroup upward to root
    try:
        cg_text = Path("/proc/self/cgroup").read_text(encoding="utf-8", errors="ignore")
        rel_path = ""
        for line in cg_text.splitlines():
            if line.startswith("0::"):
                rel_path = line[3:].strip().lstrip("/")
                break
        cg_root = Path("/sys/fs/cgroup")
        cur = cg_root / rel_path if rel_path else cg_root
        visited: set[Path] = set()
        while cur not in visited and (cur == cg_root or cg_root in cur.parents):
            visited.add(cur)
            max_file = cur / "memory.max"
            cur_file = cur / "memory.current"
            if max_file.is_file():
                raw_max = max_file.read_text(encoding="utf-8", errors="ignore").strip()
                if raw_max.isdigit():
                    limit = int(raw_max)
                    used = 0
                    if cur_file.is_file():
                        raw_used = cur_file.read_text(encoding="utf-8", errors="ignore").strip()
                        if raw_used.isdigit():
                            used = int(raw_used)
                    candidates.append(max(512, (limit - used) // (1024 * 1024)))
            if cur == cg_root:
                break
            cur = cur.parent
    except OSError:
        pass

    # cgroup v1 fallback
    try:
        lim_p = Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")
        use_p = Path("/sys/fs/cgroup/memory/memory.usage_in_bytes")
        if lim_p.is_file():
            raw_lim = lim_p.read_text(encoding="utf-8", errors="ignore").strip()
            if raw_lim.isdigit():
                limit = int(raw_lim)
                if limit < (1 << 60):
                    used = 0
                    if use_p.is_file():
                        raw_use = use_p.read_text(encoding="utf-8", errors="ignore").strip()
                        if raw_use.isdigit():
                            used = int(raw_use)
                    candidates.append(max(512, (limit - used) // (1024 * 1024)))
    except OSError:
        pass

    # /proc/meminfo MemAvailable
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("MemAvailable:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    candidates.append(max(512, int(parts[1]) // 1024))
                break
    except OSError:
        pass

    return min(candidates) if candidates else 8192


def _sirius_resource_plan(available_mb: int, cpu_count: int | None = None) -> dict[str, int]:
    """Compute safe JVM heap, worker cores, and MGF batch size from available memory."""
    mem = max(512, int(available_mb))
    heap_mb = max(1536, min(10240, int(mem * 0.30)))
    cpus = max(1, cpu_count if cpu_count is not None else (os.cpu_count() or 1))
    cores_override = _read_positive_int_env("MOA_SIRIUS_CORES")
    cores = cores_override if cores_override is not None else max(1, min(4, cpus, max(1, mem // 6144)))
    batch_override = _read_positive_int_env("MOA_SIRIUS_BATCH_SIZE")
    batch_size = batch_override if batch_override is not None else max(80, min(250, mem // 160))
    return {
        "available_mb": mem,
        "heap_mb": heap_mb,
        "cores": cores,
        "batch_size": batch_size,
    }


def _split_mgf_spectra(mgf_path: str) -> list[str]:
    """Split an MGF file into individual BEGIN IONS ... END IONS spectrum blocks."""
    blocks: list[str] = []
    current: list[str] = []
    in_block = False
    with open(mgf_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            stripped = line.strip().upper()
            if stripped == "BEGIN IONS":
                in_block = True
                current = [line]
            elif in_block:
                current.append(line)
                if stripped == "END IONS":
                    blocks.append("".join(current))
                    current = []
                    in_block = False
    return blocks


def _merge_sirius_summary_dirs(batch_summary_dirs: list[str], target_summary_dir: str) -> None:
    """Merge TSV/CSV summary files across SIRIUS batches preserving union headers."""
    os.makedirs(target_summary_dir, exist_ok=True)
    grouped: dict[str, list[str]] = {}
    for sdir in batch_summary_dirs:
        if not os.path.isdir(sdir):
            continue
        for fname in sorted(os.listdir(sdir)):
            lower = fname.lower()
            if not (lower.endswith(".tsv") or lower.endswith(".csv")):
                continue
            fpath = os.path.join(sdir, fname)
            if os.path.isfile(fpath):
                grouped.setdefault(fname, []).append(fpath)

    for fname, files in sorted(grouped.items()):
        delimiter = "\t" if fname.lower().endswith(".tsv") else ","
        headers: list[str] = []
        seen_headers: set[str] = set()
        all_rows: list[dict[str, str]] = []
        for fpath in files:
            with open(fpath, newline="", encoding="utf-8", errors="replace") as fh:
                reader = csv.DictReader(fh, delimiter=delimiter)
                for col in reader.fieldnames or []:
                    if col not in seen_headers:
                        seen_headers.add(col)
                        headers.append(col)
                for row in reader:
                    all_rows.append(row)
        if not headers:
            continue
        out_path = os.path.join(target_summary_dir, fname)
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers, delimiter=delimiter, extrasaction="ignore")
            writer.writeheader()
            for row in all_rows:
                writer.writerow({col: row.get(col, "") for col in headers})


def _apply_sirius_jvm_opts(env: dict[str, str], heap_mb: int) -> None:
    """Append safe -Xms/-Xmx to SIRIUS_OPTS unless caller already set -Xmx."""
    existing_sirius = env.get("SIRIUS_OPTS", "")
    existing_java = env.get("JAVA_OPTS", "")
    if "-Xmx" in existing_sirius or "-Xmx" in existing_java:
        return
    init_mb = min(512, heap_mb)
    extra = f"-Xms{init_mb}m -Xmx{heap_mb}m"
    env["SIRIUS_OPTS"] = f"{existing_sirius} {extra}".strip()


def _build_sirius_commands(
    bin_path: str,
    version: tuple[int, int, int] | None,
    workspace: str,
    mgf_path: str,
    project_dir: str,
    summary_dir: str,
    profile: str,
    database: str,
    cores: int | None = None,
) -> list[list[str]]:
    """按 SIRIUS 版本生成子进程命令列表（6.6 在结构阶段包含 CANOPUS）。

    依据 5.7.2 实测与官方文档：``-i/-o``（``--input/--output/--project``）为
    5.x/6.x 通用全局参数；真正分裂点是子命令名（5.x 单数 ``formula`` /
    ``fingerprint`` / ``structure`` vs 6.x 复数 ``formulas`` / ``fingerprints`` /
    ``structures``）。``write-summaries`` 无 ``--format`` 参数（5.7.2 实测该
    参数未知，默认输出 TSV）；``--database`` 为 structure 子命令层参数。
    ``--workspace`` 为全局参数，置于 bin 之后。

    阶段语义（SIR-1/2/3）：
      1. formula        ：分子式注释（碎裂树 + 同位素），6.6 要求登录；
      2. fingerprints/classes/structures（6.6）：指纹、CANOPUS 分类与结构搜索，
         属 SIRIUS Web 服务（自 5.0 起需登录）；
      3. write-summaries：把 project 内结果导出汇总文件（默认 TSV）。
    """
    core_args = [f"--cores={int(cores)}"] if cores is not None and int(cores) > 0 else []
    if version and version >= (6, 6, 0):
        project_args = [bin_path, f"--workspace={workspace}", *core_args, "-o", project_dir]
        return [
            [bin_path, f"--workspace={workspace}", *core_args, "-i", mgf_path,
             "-o", project_dir, "formulas", "-p", profile],
            [bin_path, f"--workspace={workspace}", *core_args, "--recompute", "-o", project_dir,
             "fingerprints", "classes", "structures", "--database", database],
            [*project_args, "write-summaries", "-o", summary_dir],
        ]
    if version and version[0] >= 6:
        formula_cmd = [
            bin_path, f"--workspace={workspace}", *core_args,
            "-i", mgf_path, "-o", project_dir,
            "formulas", "-p", profile,
        ]
        structure_cmd = [
            bin_path, f"--workspace={workspace}", *core_args,
            "-i", mgf_path, "-o", project_dir,
            "fingerprints", "structures", "--database", database,
        ]
        summary_cmd = [
            bin_path, f"--workspace={workspace}", *core_args,
            "-o", project_dir, "write-summaries", "-o", summary_dir,
        ]
    else:
        formula_cmd = [
            bin_path, f"--workspace={workspace}",
            "--input", mgf_path, "--project", project_dir,
            "formula", "-p", profile,
        ]
        structure_cmd = [
            bin_path, f"--workspace={workspace}",
            "--input", mgf_path, "--project", project_dir,
            "fingerprint", "structure", "--database", database,
        ]
        summary_cmd = [
            bin_path, f"--workspace={workspace}",
            "--project", project_dir, "write-summaries", "--output", summary_dir,
        ]
    return [formula_cmd, structure_cmd, summary_cmd]


def _parse_sirius_summaries(
    summary_dir: str,
    feat_csv: str,
    output_abs: str,
) -> str:
    """解析 SIRIUS ``write-summaries`` 输出，合并特征表写统一结果。

    优先读取结构注释（structure_identifications），其次分子式注释
    （formula_identifications）；每个特征取 rank=1 候选。无注释文件时
    写出仅含说明行的占位结果，不静默失败。

    结构候选的 ``Score`` 优先取 ``CSI:FingerIDScore``；只有该列缺失时才读取
    ``SiriusScore``、``score`` 或 ``Score``。结构检索分数与分子式阶段的
    ``SiriusScore`` 不保证同一口径，输出 ``Score_Source`` 标记实际来源。
    ``id`` 列为 SIRIUS compound
    id（形如 ``1_<输入文件名>_<TITLE>``），与特征表 Feature_ID 非同标识，
    需按输入顺序/TITLE 对齐；InChIKey/SMILES 仅存在于 structure 结果文件
    （formula 结果无；缺登录未产出时为空属预期）。

    Returns
    -------
    str
        生成的 ``sirius_annotation_result.csv`` 完整路径。
    """
    result_path = os.path.join(output_abs, "sirius_annotation_result.csv")

    def _find_summary(*keys: str) -> str | None:
        for fname in sorted(os.listdir(summary_dir)):
            lower = fname.lower()
            if not (lower.endswith(".csv") or lower.endswith(".tsv")):
                continue
            if all(key in lower for key in keys):
                return os.path.join(summary_dir, fname)
        return None

    summary_file = None
    summary_rows = []
    preferred = ["compound_identifications.tsv", "structure_identifications.tsv",
                 "formula_identifications.tsv"]
    candidates = [os.path.join(summary_dir, name) for name in preferred]
    candidates += [_find_summary("compound", "identif"),
                   _find_summary("structure", "identif"), _find_summary("formula", "identif")]
    for candidate in dict.fromkeys(candidates):
        if not candidate or not os.path.isfile(candidate):
            continue
        delimiter = "\t" if candidate.lower().endswith(".tsv") else ","
        with open(candidate, newline="", encoding="utf-8", errors="replace") as fh:
            rows = list(csv.DictReader(fh, delimiter=delimiter))
        if rows:
            summary_file, summary_rows = candidate, rows
            break

    feature_ids = []
    if os.path.isfile(feat_csv):
        with open(feat_csv, newline="", encoding="utf-8-sig") as fh:
            feature_ids = [fid for row in csv.DictReader(fh)
                           if (fid := row.get("feature_id") or row.get("Feature_ID"))]

    header = [
        "Feature_ID", "Rank", "Score", "MolecularFormula", "Adduct",
        "PrecursorFormula", "TreeScore", "IsotopeScore", "NumExplainedPeaks",
        "IonMass", "InChIKey", "SMILES", "Score_Source", "SIRIUS_raw",
    ]

    if summary_file is None:
        raise RuntimeError(
            "SIRIUS 已完成调用但没有生成可解析的注释汇总文件。"
            "这不是零候选结果，请检查登录、网络、write-summaries 输出和输入谱图后重试。"
        )

    rows_by_feature: dict[str, list[list[str]]] = {}
    for row in summary_rows:
        fid = (row.get("id") or row.get("featureId") or row.get("Feature")
               or row.get("mappingFeatureId") or row.get("alignedFeatureId"))
        if row.get("mappingFeatureId"):
            matches = [value for value in feature_ids
                       if fid == value or fid.endswith("_" + value)]
            if len(matches) == 1:
                fid = matches[0]
        if not fid:
            continue
        rank = row.get("rank") or row.get("Rank") or row.get("structurePerIdRank") or row.get("structureRank") or row.get("formulaRank") or ""
        score_source = next(
            (key for key in ("CSI:FingerIDScore", "SiriusScore", "score", "Score")
             if row.get(key) not in (None, "")),
            "",
        )
        score = row.get(score_source, "") if score_source else ""
        formula = row.get("molecularFormula") or row.get("precursorFormula") or row.get("Formula") or ""
        adduct = row.get("adduct") or row.get("Adduct") or ""
        precursor_formula = row.get("precursorFormula") or row.get("PrecursorFormula") or ""
        tree_score = row.get("TreeScore") or row.get("treeScore") or ""
        isotope_score = row.get("IsotopeScore") or row.get("isotopeScore") or ""
        num_explained = row.get("numExplainedPeaks") or row.get("NumExplainedPeaks") or ""
        ion_mass = row.get("ionMass") or row.get("IonMass") or ""
        inchikey = row.get("InChIKey") or row.get("inchikey") or row.get("inchiKey") or row.get("InChIkey2D") or ""
        smiles = row.get("SMILES") or row.get("smiles") or row.get("Smiles") or ""
        rows_by_feature.setdefault(fid, []).append(
            [fid, rank, score, formula, adduct, precursor_formula,
             tree_score, isotope_score, num_explained, ion_mass,
             inchikey, smiles, score_source, _row_to_raw(row)]
        )

    # 每个特征取 rank=1（若 rank 缺失则按出现顺序第一条）
    output_rows: list[list[str]] = []
    for fid in sorted(rows_by_feature):
        feature_rows = rows_by_feature[fid]
        feature_rows.sort(key=lambda r: _rank_key(r[1]))
        top = feature_rows[0]
        output_rows.append(top[:14])

    with open(result_path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(output_rows)
    with open(os.path.join(output_abs, "sirius_annotation_candidates.csv"), "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(row[:14] for rows in rows_by_feature.values() for row in rows)
    return result_path


def _rank_key(rank_text: str) -> tuple[int, int]:
    """rank 排序键：非数字排末尾。"""
    try:
        return (0, int(rank_text))
    except (ValueError, TypeError):
        return (1, 0)


def _row_to_raw(row: dict[str, str]) -> str:
    """把 SIRIUS 汇总行序列化为紧凑字符串（供溯源）。"""
    items = [f"{k}={v}" for k, v in row.items() if v]
    return "|".join(items)[:2000]


def sirius_annotation_impl(
    input_dir: str,
    output_dir: str,
    profile: str = "orbitrap",
    database: str = "pubchem",
    timeout: int = 7200,
    sirius_bin: str | None = None,
) -> None:
    """
    SIRIUS 从头鉴定（分子式 + 结构注释）。

    SIRIUS 是独立 Java 软件（FR-T2），本实现完成“检测可执行文件 → 生成参数 →
    子进程运行 → 解析输出”的完整调用链（T9.11.3）：
      - 可执行文件探测：参数 ``sirius_bin`` > 环境变量 ``SIRIUS_BIN``/``SIRIUS_EXE``
        > PATH 中的 ``sirius`` > 常见安装目录 > conda 扫描（含 envs 形态，``_find_sirius``）
      - 三段式运行（``_build_sirius_commands``）：① formula（分子式注释，6.6 需要登录）
        → ② CSI:FingerID fingerprint/structure（Web 服务，需登录）→
        ③ write-summaries（汇总导出）。各段独立判定：阶段 ② 出现 SEVERE
        （如未登录）时打印 WARN 降级继续，保住阶段 ① 的分子式结果（SIR-3/7/8）
      - 输出解析：读取 ``write-summaries`` 生成的分子式/结构注释，合并特征表

    SIRIUS 未安装时抛出清晰的 ``FileNotFoundError``（含安装指引）；
    登录说明：实际 SIRIUS 6.6.4 连分子式阶段也要求登录与许可。6.6 及以后
    默认复用官方 ~/.sirius-<major>.<minor> 登录目录；MOA_SIRIUS_WORKSPACE 可覆盖。
    旧版本保留既有分子式与在线结构搜索的分阶段行为。

    Parameters
    ----------
    input_dir : str
        输入目录，须含 ``differential_spectra.mgf`` 与 ``differential_feature_table.csv``
    output_dir : str
        输出目录，生成 ``sirius_annotation_result.csv``（D23 命名）
    profile : str
        仪器 profile，如 ``orbitrap`` / ``qtof``
    database : str
        结构数据库，如 ``pubchem`` / ``all`` / ``bio``
    timeout : int
        单段子进程超时（秒）
    sirius_bin : str | None
        显式指定 sirius 可执行文件路径；None 时自动探测

    Outputs
    -------
    sirius_annotation_result.csv : 每个特征排名第一的结构候选 + 原始 SIRIUS 列
    """
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)
    mgf_path = os.path.join(input_abs, "differential_spectra.mgf")
    feat_csv = os.path.join(input_abs, "differential_feature_table.csv")

    if not os.path.isfile(mgf_path):
        raise FileNotFoundError(f"MGF 文件不存在: {mgf_path}")
    if not os.path.isfile(feat_csv):
        raise FileNotFoundError(f"特征表不存在: {feat_csv}")

    os.makedirs(output_abs, exist_ok=True)

    startup_failures: list[str] = []
    bin_path = _find_sirius(sirius_bin, startup_failures)
    if bin_path is None:
        startup_detail = ""
        error_summary = "未检测到 SIRIUS 可执行文件。"
        if startup_failures:
            rejected = "\n".join(f"  - {path}" for path in startup_failures)
            error_summary = "未检测到可启动的 SIRIUS。"
            startup_detail = (
                "\n检测到以下 SIRIUS 候选，但均无法启动：\n"
                f"{rejected}\n"
                "请在对应环境中运行 `<候选路径> --version`，并检查 Java 版本、"
                "CONDA_PREFIX 及 SIRIUS 安装文件是否完整。"
            )
        raise FileNotFoundError(
            f"{error_summary}请安装 SIRIUS（Java 独立软件）后重试，"
            "安装地址: https://bio.informatik.uni-jena.de/software/sirius/\n"
            "并使以下任一方式可被发现：\n"
            "  1) 安装后确保 `sirius` 在 PATH 中；\n"
            "  2) 设置环境变量 SIRIUS_BIN=<sirius 可执行文件路径>；\n"
            f"  3) 调用时传参 sirius_bin=<路径>。{startup_detail}"
        )

    conda_prefix = _sirius_conda_prefix(bin_path)

    project_dir = os.path.join(output_abs, "sirius_project")
    summary_dir = os.path.join(output_abs, "sirius_summary")
    workspace_dir = os.path.join(output_abs, "sirius_workspace")
    _clean_dir(summary_dir)
    os.makedirs(workspace_dir, exist_ok=True)

    version = _sirius_version(bin_path, conda_prefix, workspace=workspace_dir)

    if version and version >= (6, 6, 0):
        project_dir += ".sirius"
        if os.path.exists(project_dir):
            raise FileExistsError(f"SIRIUS 项目已经存在，请使用新的 output_dir：{project_dir}")
    else:
        _clean_dir(project_dir)

    configured_workspace = os.environ.get("MOA_SIRIUS_WORKSPACE", "").strip()
    if configured_workspace:
        workspace_dir = os.path.abspath(os.path.expanduser(configured_workspace))
    elif version and version >= (6, 6, 0):
        workspace_dir = os.path.expanduser(f"~/.sirius-{version[0]}.{version[1]}")
    os.makedirs(workspace_dir, exist_ok=True)

    # 共用运行环境：PATH 前置 bin 所在目录（env 的 bin/ 或 pkg 的 bin/ 均自带
    # java，SIRIUS 5.7.2 需 Java 17+）；CONDA_PREFIX 供 launcher 定位 boot jar。
    env = dict(os.environ)
    bin_dir = os.path.dirname(bin_path)
    if bin_dir:
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    if conda_prefix:
        env["CONDA_PREFIX"] = conda_prefix
        if os.path.isfile(os.path.join(conda_prefix, "bin", "java")):
            env["JAVA_HOME"] = conda_prefix

    resource_plan = _sirius_resource_plan(_detect_available_memory_mb())
    _apply_sirius_jvm_opts(env, resource_plan["heap_mb"])
    blocks = _split_mgf_spectra(mgf_path)
    batch_size = resource_plan["batch_size"]

    print("\nPerforming SIRIUS annotation for unknown compounds...")
    print(f"  SIRIUS binary : {bin_path}  (version {version if version else 'unknown'})")
    print(f"  Input         : {mgf_path}  ({len(blocks)} spectra)")
    print(f"  Project       : {project_dir}")
    print(f"  Workspace     : {workspace_dir}")
    print(
        f"  Resources     : available={resource_plan['available_mb']} MB, "
        f"heap={resource_plan['heap_mb']} MB, cores={resource_plan['cores']}, "
        f"batch_size={batch_size}"
    )

    modern = bool(version and version >= (6, 6, 0))
    severe_pat = re.compile(r"SEVERE|Login ERROR|Unexpected Error|Could not (find|open)")
    oom_pat = re.compile(r"OutOfMemoryError|Cannot allocate memory", re.I)
    login_markers = ("SEVERE", "Service URL is null", "No login Found")
    stage_names = (
        "阶段 1（formula，本地分子式注释）",
        "阶段 2（CSI:FingerID 指纹 + 结构数据库搜索，Web 服务）",
        "阶段 3（write-summaries 汇总导出）",
    )
    if modern:
        stage_names = (
            stage_names[0],
            "阶段 2（CSI:FingerID 指纹、CANOPUS 与结构数据库搜索）",
            "阶段 3（汇总导出）",
        )

    def _run_batch(batch_mgf: str, batch_project: str, batch_summary: str, label: str = "") -> None:
        commands = _build_sirius_commands(
            bin_path, version, workspace_dir, batch_mgf,
            batch_project, batch_summary, profile, database,
            cores=resource_plan["cores"],
        )
        prefix = f"[{label}] " if label else ""
        for stage_idx, cmd in enumerate(commands):
            print(f"\n  >> {prefix}{stage_names[stage_idx]}")
            print(f"  Command       : {' '.join(cmd)}")
            logger.info("[SIRIUS] %s%s: %s", prefix, stage_names[stage_idx], " ".join(cmd))

            try:
                result = subprocess.run(
                    cmd, capture_output=True, encoding="utf-8", timeout=timeout, env=env
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    f"SIRIUS {prefix}{stage_names[stage_idx]} 运行超时（>{timeout}s），"
                    f"请分批或增大 timeout。{exc}"
                ) from exc

            if result.stdout:
                print(result.stdout)
            if result.stderr:
                print(result.stderr, end="")

            combined = f"{result.stdout}\n{result.stderr}"
            if result.returncode in (-9, 137) or oom_pat.search(combined):
                raise RuntimeError(
                    f"SIRIUS {prefix}{stage_names[stage_idx]} 因内存超限被系统终止"
                    f"（exit code {result.returncode}；"
                    f"available={resource_plan['available_mb']} MB, "
                    f"heap={resource_plan['heap_mb']} MB, "
                    f"cores={resource_plan['cores']}, "
                    f"batch_size={batch_size}）。"
                    f"可通过 MOA_SIRIUS_BATCH_SIZE 或 MOA_SIRIUS_CORES 进一步调小批次/并发。"
                )

            severe = bool(severe_pat.search(combined))
            if stage_idx == 0 and severe:
                # SIRIUS 6.6 starts an asynchronous online version check before
                # formula jobs. A network timeout there is logged as SEVERE even
                # when the local formula workflow finishes successfully.
                version_check_only = (
                    re.search(r"(?m)^SEVERE\s+.*Error getting version\s*$", combined)
                    and "Workflow has been finished" in combined
                )
                if version_check_only:
                    severe = any(
                        "Error getting version" not in line
                        for line in combined.splitlines()
                        if severe_pat.search(line)
                    )
            argument_error = re.search(r"Unmatched arguments?|Unknown options?|Unknown command|Missing required", combined, re.I)
            if argument_error:
                raise RuntimeError(
                    f"SIRIUS {prefix}{stage_names[stage_idx]} 参数错误（exit code {result.returncode}）\n"
                    f"{combined[-4000:]}"
                )
            if version and version >= (6, 6, 0) and re.search(
                r"Login ERROR|Please Login|Not logged in|No login Found", combined, re.I
            ):
                login_command = shlex.join([bin_path, f"--workspace={workspace_dir}",
                                            "login", "--email", "您的注册邮箱", "--password"])
                raise RuntimeError(
                    f"SIRIUS 当前工作目录尚未登录。请在终端执行：{login_command}"
                )

            if stage_idx == 0:
                if result.returncode != 0 or severe:
                    hint = ""
                    if version and version >= (6, 6, 0):
                        hint = "\nSIRIUS 6.6 需要有效账户登录及许可，请检查登录状态与在线服务。"
                    elif version and version[0] >= 5:
                        hint = (
                            "\n提示：本地分子式注释（碎裂树 + 同位素）无需登录；"
                            "CSI:FingerID 指纹预测与结构搜索、CANOPUS 属 SIRIUS Web 服务，"
                            "需登录 SIRIUS 账户与许可（官方文档 account-and-license），"
                            "登录缺失时阶段 2 会以 WARN 降级、不影响本阶段结果。"
                        )
                    raise RuntimeError(
                        f"SIRIUS {prefix}{stage_names[stage_idx]} 失败（exit code {result.returncode}）\n"
                        f"output: {combined[-2000:]}{hint}"
                    )
            elif stage_idx == 1:
                if result.returncode != 0:
                    raise RuntimeError(
                        f"SIRIUS {prefix}{stage_names[stage_idx]} 失败（exit code {result.returncode}）\n"
                        f"stderr: {(result.stderr or '')[-2000:]}"
                    )
                if severe:
                    login_hint = (
                        "（检测到登录相关标记：SEVERE / Service URL is null / No login Found）"
                        if any(marker in combined for marker in login_markers)
                        else ""
                    )
                    print(
                        f"  [WARN] {prefix}{stage_names[stage_idx]} 出现 SEVERE{login_hint}，"
                        f"该段结果可能缺失（如未登录 CSI:FingerID）；"
                        f"保留阶段 1 的分子式结果继续。"
                    )
                    logger.warning(
                        "[SIRIUS] %s%s 出现 SEVERE（%s），降级 WARN 继续",
                        prefix, stage_names[stage_idx], login_hint or "未知原因",
                    )
            else:
                if result.returncode != 0:
                    raise RuntimeError(
                        f"SIRIUS {prefix}{stage_names[stage_idx]} 失败（exit code {result.returncode}）\n"
                        f"stderr: {(result.stderr or '')[-2000:]}"
                    )
                if severe:
                    print(
                        f"  [WARN] {prefix}{stage_names[stage_idx]} 出现 SEVERE 错误，"
                        f"汇总结果可能不完整；继续尝试解析已有文件。"
                    )
                    logger.warning("[SIRIUS] %s%s 出现 SEVERE，降级 WARN 继续", prefix, stage_names[stage_idx])

    if len(blocks) > batch_size:
        batches_root = os.path.join(output_abs, "sirius_batches")
        os.makedirs(batches_root, exist_ok=True)
        batch_summary_dirs: list[str] = []
        total_batches = (len(blocks) + batch_size - 1) // batch_size
        print(f"  Batching      : splitting {len(blocks)} spectra into {total_batches} sequential batches")
        for idx, start in enumerate(range(0, len(blocks), batch_size), 1):
            chunk = blocks[start:start + batch_size]
            batch_dir = os.path.join(batches_root, f"batch_{idx:03d}")
            os.makedirs(batch_dir, exist_ok=True)
            batch_mgf = os.path.join(batch_dir, "batch.mgf")
            with open(batch_mgf, "w", encoding="utf-8") as bfh:
                bfh.write("\n".join(b.rstrip("\n") for b in chunk) + "\n")
            batch_project = os.path.join(batch_dir, "sirius_project.sirius")
            batch_summary = os.path.join(batch_dir, "sirius_summary")
            _run_batch(batch_mgf, batch_project, batch_summary, label=f"batch {idx}/{total_batches}")
            batch_summary_dirs.append(batch_summary)
        _merge_sirius_summary_dirs(batch_summary_dirs, summary_dir)
    else:
        _run_batch(mgf_path, project_dir, summary_dir)

    result_csv = _parse_sirius_summaries(summary_dir, feat_csv, output_abs)
    from src.tools.identification.consensus import publish_pathway_candidates
    publish_pathway_candidates(input_dir, output_abs,
        os.path.join(output_abs, "sirius_annotation_candidates.csv"), tool="SIRIUS")
    print(f"  Summary → {result_csv}")
    logger.info("SIRIUS completed, result CSV: %s", result_csv)


# 兼容旧名（历史引用），委托给新实现
def sirius_unknowns_annotation_impl(
    input_dir: str,
    output_dir: str,
    profile: str = "orbitrap",
    database: str = "pubchem",
    timeout: int = 7200,
    sirius_bin: str | None = None,
) -> None:
    """SIRIUS 注释（旧名兼容包装，行为等同 ``sirius_annotation_impl``）。"""
    sirius_annotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        profile=profile,
        database=database,
        timeout=timeout,
        sirius_bin=sirius_bin,
    )


# ===================== CFM-ID（T9.11.5，FR-T3） =====================
# CFM-ID 有公开实现，两种运行方式由 `_cfmid_runtime.resolve_runtime` 统一解析：
#   - Docker：官方镜像 wishartlab/cfmid（CFM-ID 4.x），容器内模型位于
#     /trained_models_cfmid4.0/<ionization>/（镜像布局）；
#   - 原生 ：Conda 包 cfm-id（4.4.x），可执行文件 <prefix>/bin/cfm-id，模型位于
#     <prefix>/share/cfm-id-*/cfmid4/<ionization>/（包布局）。
# 后端选择：MOA_CFMID_BACKEND=auto|docker|native（默认 auto：可用 Docker 优先，其次原生）；
# 显式覆盖 MOA_CFMID_BIN / MOA_CFMID_MODEL_DIR。原生运行以 argv + cwd=cfmid_work 调用，
# 不经 shell。两种方式都对未知 MS/MS 谱图逐一与候选结构做碎片谱预测 + 匹配评分。候选结构来源：
#   1) 参数 candidate_csv 指定（列 Feature_ID, SMILES [, Candidate_ID]）
#   2) input_dir 下 cfmid_candidates.csv
#   3) differential_feature_table.csv 中含 SMILES/smiles 的列
def _load_candidates(
    candidate_csv: str | None,
    input_abs: str,
    feat_csv: str,
) -> dict[str, list[tuple[str, str]]]:
    """加载每个特征（MGF TITLE / 特征表 Feature 列）的候选结构。

    Returns
    -------
    dict[str, list[tuple[str, str]]]
        feature_id → [(candidate_id, smiles), ...]
    """
    candidates_map: dict[str, list[tuple[str, str]]] = {}

    auto_csv = os.path.join(input_abs, "cfmid_candidates.csv")
    candidate_source = (
        os.path.abspath(candidate_csv) if candidate_csv
        else auto_csv if os.path.isfile(auto_csv)
        else None
    )
    if candidate_source:
        if not os.path.isfile(candidate_source):
            raise FileNotFoundError(f"CFM-ID 候选文件不存在: {candidate_source}")
        seen: dict[str, set[tuple[str, str]]] = {}
        with open(candidate_source, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                fid = row.get("Feature_ID") or row.get("feature_id") or row.get("ID")
                smi = row.get("SMILES") or row.get("Smiles") or row.get("smiles")
                if not fid or not smi:
                    continue
                provided_cid = row.get("Candidate_ID") or ""
                duplicate_key = (provided_cid, smi)
                feature_seen = seen.setdefault(fid, set())
                if duplicate_key in feature_seen:
                    continue
                feature_seen.add(duplicate_key)
                cid = provided_cid or str(len(candidates_map.get(fid, [])) + 1)
                candidates_map.setdefault(fid, []).append((cid, smi))
        return candidates_map

    # 回退：从特征表 SMILES 类列取候选
    if os.path.isfile(feat_csv):
        seen_feature_smiles: set[tuple[str, str]] = set()
        with open(feat_csv, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                fid = row.get("Feature_ID") or row.get("feature_id") or row.get("ID") or row.get("Feature")
                smi = None
                for key, value in row.items():
                    if value and "smiles" in key.lower():
                        smi = value
                        break
                if fid and smi and (fid, smi) not in seen_feature_smiles:
                    seen_feature_smiles.add((fid, smi))
                    candidates_map.setdefault(fid, []).append(("", smi))
    return candidates_map


def _cfmid_energy_label(energy_raw: str | None) -> str:
    """把 MGF 的碰撞能（CE）原始值映射为 CFM-ID 能级标签。

    官方 4.0 工作流为多碰撞能（10/20/40 eV，NAR 2022），识别支持
    "one or more" 能级（单能级合法）。float 解析后取最接近的
    {10: low, 20: med, 40: high}；解析失败或为 None 时返回 "low"
    （单能级 low = 10 eV 假设）。
    """
    if energy_raw is None:
        return "low"
    text = str(energy_raw).strip()
    # 去掉单位后缀（eV/V/v，大小写不敏感），仅保留数值部分。
    text = re.sub(r"(?i)ev?$", "", text).strip()
    try:
        ce = float(text)
    except (TypeError, ValueError):
        return "low"
    return min((10, "low"), (20, "med"), (40, "high"),
               key=lambda pair: abs(pair[0] - ce))[1]


def _write_cfmid_spec(spec_file: str, spec: dict[str, Any]) -> None:
    """写 CFM-ID 峰表（mz intensity energy 三列，行尾能级标签）。

    注释（CFM-2 实测固化）：pinned 镜像（CFM-ID 4.4.7）实测**要求**行尾
    ``mz intensity energy`` 三列格式；官方文档的"块头 low/med/high"格式在该
    镜像上会静默产出全 0 分（rc=0），**禁止**改回块头格式；升级镜像前需对
    5 组峰表格式探针回归。能级标签经 ``_cfmid_energy_label`` 从 MGF 的 CE 值
    映射（无 CE 时默认 low；单能级 low = 10 eV 假设，官方支持 one or more CE）。
    """
    energy = _cfmid_energy_label(spec.get("energy"))
    with open(spec_file, "w", encoding="utf-8") as fh:
        for mz, intensity in spec["peaks"]:
            fh.write(f"{mz:.5f} {intensity:.2f} {energy}\n")


def _write_cfmid_candidates(cand_file: str, candidates: list[tuple[str, str]]) -> None:
    """写 CFM-ID 候选文件（id smiles）。"""
    with open(cand_file, "w", encoding="utf-8") as fh:
        for cid, smiles in candidates:
            fh.write(f"{cid} {smiles}\n")


def _parse_cfmid_output(text: str) -> list[tuple[int, float, str, str]]:
    """解析 cfm-id 输出行：``rank score candidate_id smiles``。"""
    rows: list[tuple[int, float, str, str]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            rank = int(parts[0])
            score = float(parts[1])
        except ValueError:
            continue
        rows.append((rank, score, parts[2], " ".join(parts[3:])))
    return rows


def _cfmid_arguments(
    idx: int,
    top_k: int,
    ppm_tol: float,
    abs_tol: float,
    prune_thresh: float,
    param: str,
    config: str,
) -> list[str]:
    """官方 cfm-id 位置参数（ID 与输出名随工作目录固定，不含模型路径）。

    顺序（CFM-ID 4 usage）: ``spec NO_ID cand num_highest ppm_tol abs_tol prune_thresh
    param_output.log param_config.txt Dice 1 out``；谱/候选文件按 ``spec_<idx>.txt`` /
    ``cand_<idx>.txt`` 写入 cfmid_work，输出 ``out_<idx>.txt``。
    """
    return [
        f"spec_{idx}.txt", "NO_ID", f"cand_{idx}.txt", str(top_k),
        f"{ppm_tol:g}", f"{abs_tol:g}", f"{prune_thresh:g}",
        param, config, "Dice", "1", f"out_{idx}.txt",
    ]


def _docker_cfmid_command(runtime: CFMIDRuntime, workdir: str, args: list[str]) -> list[str]:
    """Docker 后端命令：挂载 cfmid_work 到 /cfmid/public/ 并在其中调用 cfm-id。"""
    inner_cmd = "cd /cfmid/public/; cfm-id " + shlex.join(args)
    mounts = ["-v", f"{workdir}:/cfmid/public/"]
    if runtime.model_dir:
        mounts += ["-v", f"{runtime.model_dir}:{runtime.model_dir}:ro"]
    return [runtime.executable, "run", "--rm", *mounts,
            runtime.image or CFMID_IMAGE, "sh", "-c", inner_cmd]


def _native_cfmid_command(runtime: CFMIDRuntime, args: list[str]) -> list[str]:
    """原生后端命令：argv 直接调用 <prefix>/bin/cfm-id，调用方设 cwd=cfmid_work（无 shell）。"""
    return [runtime.executable, *args]


def cfm_id_annotation_impl(
    input_dir: str,
    output_dir: str,
    ionization: str = "[M+H]+",
    top_k: int = 5,
    candidate_csv: str | None = None,
    timeout: int = 3600,
    ppm_tol: float = 10.0,
    abs_tol: float = 0.01,
    prune_thresh: float = 0.001,
) -> None:
    """
    CFM-ID 从头鉴定（候选结构评分）。

    CFM-ID 有公开实现：官方 Docker 镜像 ``wishartlab/cfmid``（Docker Hub；
    GitHub ``wishartlab/cfmid`` 仓库不存在）或本机 Conda 原生包 ``cfm-id``（4.x）。
    论文：CFM-ID 4.0 Web 服务器
    （NAR 2022, doi:10.1093/nar/gkac383）与算法篇（Anal. Chem. 2021,
    doi:10.1021/acs.analchem.1c01465）。
    本实现调用 ``cfm-id``，对未知 MS/MS 谱图逐一与候选
    结构做碎片谱预测 + 匹配评分（FR-T3，有公开实现 → 集成）。

    运行方式由 ``src.tools.identification._cfmid_runtime.resolve_runtime`` 统一解析
    （与规划器 ``inspect_resources("CFM-ID")`` 使用同一规则）：
      - ``MOA_CFMID_BACKEND=auto``（默认）：可用的 Docker 镜像优先，其次原生包；
      - ``docker``：仅官方镜像，容器内模型 ``/trained_models_cfmid4.0/<ionization>/``；
      - ``native``：仅本机 ``<prefix>/bin/cfm-id``（先 ``sys.prefix`` 后 PATH），模型取
        匹配前缀的 ``<prefix>/share/cfm-id-*/cfmid4/<ionization>/``，argv + ``cwd`` 调用，
        不经 shell；
      - ``MOA_CFMID_BIN`` / ``MOA_CFMID_MODEL_DIR`` 为精确覆盖，显式值无效即报错。
    显式后端不会静默改用其它后端；无法解析时抛出 ``CFMIDResolveError``
    （含每项观测到的缺失原因）。

    候选结构来源按优先级选择且不合并：
      1) 指定 ``candidate_csv`` 时只读取该文件
      2) 否则，若存在 ``input_dir/cfmid_candidates.csv``，只读取该文件
      3) 前两项均未选中时，读取 ``differential_feature_table.csv`` 中含 SMILES/smiles 的列
    同一特征内重复的 ``(Candidate_ID, SMILES)`` 行只保留首次出现；未提供
    ``Candidate_ID`` 时，相同 SMILES 的重复行也只保留首次出现。

    无候选结构的特征被跳过并在结果中记录（``cfm-id`` 需要候选集进行评分）。

    Parameters
    ----------
    input_dir : str
        输入目录，须含 ``differential_spectra.mgf`` 与 ``differential_feature_table.csv``
    output_dir : str
        输出目录，生成 ``cfm_id_annotation_result.csv``（D23 命名）
    ionization : str
        电离模式，``[M+H]+`` 或 ``[M-H]-``，决定所用 CFM-ID 预训练模型
    top_k : int
        每特征返回的候选数量上限（对应官方 ``num_highest``）
    candidate_csv : str | None
        显式候选文件路径；None 时按上述顺序自动查找
    timeout : int
        每个谱图子进程超时（秒）
    ppm_tol : float
        峰匹配 ppm 容差，默认 10.0（官方 4.4.7 usage 默认 10 ppm）
    abs_tol : float
        峰匹配绝对容差（Da），默认 0.01（官方默认；峰匹配取 ppm/abs 较大者）
    prune_thresh : float
        碎片化剪枝概率阈值，默认 0.001（官方默认）
        （``Dice`` 为官方 ESI-MS/MS 默认打分、``1`` 为官方 ESI 默认后处理开关）

    Outputs
    -------
    cfm_id_annotation_result.csv : 每特征候选排序（rank/score/Candidate_ID/SMILES/原始输出）
    """
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)
    mgf_path = os.path.join(input_abs, "differential_spectra.mgf")
    feat_csv = os.path.join(input_abs, "differential_feature_table.csv")

    if not os.path.isfile(mgf_path):
        raise FileNotFoundError(f"MGF 文件不存在: {mgf_path}")
    if not os.path.isfile(feat_csv):
        raise FileNotFoundError(f"特征表不存在: {feat_csv}")

    if ionization not in ("[M+H]+", "[M-H]-"):
        raise ValueError(
            f"不支持的 ionization {ionization}，CFM-ID 仅支持 [M+H]+ / [M-H]-。"
        )
    if candidate_csv and not os.path.isfile(candidate_csv):
        raise FileNotFoundError(f"CFM-ID 候选文件不存在: {os.path.abspath(candidate_csv)}")

    # 后端解析（Docker / 原生包）与分析前校验；显式后端失败时不静默改用其它后端。
    try:
        runtime = _resolve_cfmid_runtime(ionization)
    except CFMIDResolveError as exc:
        raise FileNotFoundError(str(exc)) from exc

    os.makedirs(output_abs, exist_ok=True)

    spectra = _parse_mgf(mgf_path)
    if not spectra:
        raise RuntimeError(f"{mgf_path} 中未解析到任何谱图。")

    candidates_map = _load_candidates(candidate_csv, input_abs, feat_csv)
    if not candidates_map:
        raise RuntimeError(
            "未找到任何候选结构。请提供候选文件（Feature_ID, SMILES）于 "
            "cfmid_candidates.csv，或通过参数 candidate_csv 指定。"
        )
    identities = [spec["feature_id"] for spec in spectra]
    explicit = {}
    for spec in spectra:
        identity = spec["feature_id"]
        if identity in explicit and not (explicit[identity] and spec["explicit_feature_id"]):
            raise ValueError(f"CFM-ID has ambiguous repeated scan/title identity: {identity}")
        explicit[identity] = spec["explicit_feature_id"]
    if not any(identity in candidates_map for identity in identities):
        raise ValueError("CFM-ID query feature identities have no intersection with candidate structures")

    workdir = os.path.join(output_abs, "cfmid_work")
    os.makedirs(workdir, exist_ok=True)

    print("\nPerforming CFM-ID candidate scoring...")
    print(f"  Backend      : {runtime.backend} ({runtime.label})")
    print(f"  Models       : {runtime.param_output}")
    print(f"  Ionization   : {ionization}")
    print(f"  Spectra      : {len(spectra)}")
    print(f"  Features w/ candidates: {sum(identity in candidates_map for identity in identities)}")

    result_rows: list[list[str]] = []
    for idx, spec in enumerate(spectra):
        title = identities[idx]
        cands = candidates_map.get(title, [])
        if not cands:
            result_rows.append([title, "", "", "", "", "NO_CANDIDATES"])
            continue

        spec_file = os.path.join(workdir, f"spec_{idx}.txt")
        cand_file = os.path.join(workdir, f"cand_{idx}.txt")
        out_path = os.path.join(workdir, f"out_{idx}.txt")
        if os.path.exists(out_path):
            os.remove(out_path)
        _write_cfmid_spec(spec_file, spec)
        _write_cfmid_candidates(cand_file, cands)

        args = _cfmid_arguments(idx, top_k, ppm_tol, abs_tol, prune_thresh,
                                runtime.param_output, runtime.param_config)
        if runtime.backend == "native":
            cmd = _native_cfmid_command(runtime, args)
            run_kwargs: dict[str, Any] = {"cwd": workdir}
        else:
            cmd = _docker_cfmid_command(runtime, workdir, args)
            run_kwargs = {}

        try:
            result = subprocess.run(cmd, capture_output=True, encoding="utf-8",
                                    timeout=timeout, **run_kwargs)
        except subprocess.TimeoutExpired as exc:
            result_rows.append([title, "", "", "", "", f"TIMEOUT: {exc}"])
            continue
        except OSError as exc:
            result_rows.append([title, "", "", "", "", f"ERROR: {exc}"])
            continue

        if result.returncode != 0:
            result_rows.append([title, "", "", "", "", f"ERROR: {(result.stderr or '')[-200:]}"])
            continue

        text = ""
        if os.path.isfile(out_path):
            with open(out_path, encoding="utf-8") as fh:
                text = fh.read()
        ranks = _parse_cfmid_output(text)
        if not ranks:
            # rc=0 且无排名输出是"静默失败"形态（如块头格式峰表），
            # 附上进程 stdout 尾部便于排查（CFM-9）。
            stdout_tail = (result.stdout or "")[-200:]
            result_rows.append(
                [title, "", "", "", "", f"NO_RANKED_OUTPUT (stdout 尾部: {stdout_tail})"]
            )
            continue
        for rank, score, cid, smiles in ranks:
            result_rows.append([title, str(rank), str(score), cid, smiles, text.strip()])

    result_path = os.path.join(output_abs, "cfm_id_annotation_result.csv")
    with open(result_path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Feature_ID", "Candidate_Rank", "Score", "Candidate_ID", "SMILES", "CFM_ID_raw"])
        writer.writerows(result_rows)

    ranked_rows = [row for row in result_rows if row[1]]
    print(f"  Result → {result_path} ({len(result_rows)} rows; ranked={len(ranked_rows)})")
    logger.info("CFM-ID completed, result CSV: %s", result_path)
    if not ranked_rows:
        raise RuntimeError(
            "CFM-ID 没有产生任何可解析的排名结果。"
            "结果文件已保留逐谱诊断，请交由 B 判断是否重试、修改候选来源或更换方法。"
        )
    from src.tools.identification.consensus import publish_pathway_candidates
    publish_pathway_candidates(input_dir, output_abs, result_path, tool="CFM-ID")


# ===================== CSU-MS2（T9.11.6，FR-T3） =====================
def csu_ms2_annotation_impl(
    input_dir: str,
    output_dir: str,
    repo_home: str | None = None,
    timeout: int = 7200,
) -> None:
    """
    CSU-MS2 跨模态对比学习化合物鉴定（有公开实现，依赖外部安装）。

    公开实现：``tingxiecsu/CSU-MS2``（Xie T. et al., Anal. Chem. 2025,
    97(25):13350–13360, doi:10.1021/acs.analchem.5c01594，跨模态对比学习
    检索）。官方用法为 Python API（``ModelInference`` 等，见仓库 README），
    无 ``--input/--output`` CLI，需包装脚本接入。
    当前子进程调用约定尚未与公开仓库入口核验，不应因为设置
    ``CSUMS2_HOME`` 就视为已可用。缺少仓库或入口时显式报受限；即使发现
    同名脚本，实际 ``--input/--output`` 参数兼容性仍需后续核实。

    Parameters
    ----------
    input_dir : str
        输入目录，须含 ``differential_spectra.mgf``
    output_dir : str
        输出目录，生成 ``csu_ms2_annotation_result.csv``（D23 命名）
    repo_home : str | None
        CSU-MS2 仓库根目录；None 时读取环境变量 ``CSUMS2_HOME``
    timeout : int
        子进程超时（秒）

    Outputs
    -------
    csu_ms2_annotation_result.csv : 检索到的结构候选（依赖仓库实现输出）
    """
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)
    mgf_path = os.path.join(input_abs, "differential_spectra.mgf")
    if not os.path.isfile(mgf_path):
        raise FileNotFoundError(f"MGF 文件不存在: {mgf_path}")
    os.makedirs(output_abs, exist_ok=True)

    home = repo_home or os.environ.get("CSUMS2_HOME") or os.environ.get("CSUMS2_REPO")
    if not home or not os.path.isdir(home):
        _raise_restricted("csu_ms2")

    _run_external_repo_tool(
        repo_home=home,
        entry_names=["search_user_defined_library.py", "search_library.py", "infer.py"],
        input_dir=input_abs,
        output_dir=output_abs,
        tool_key="csu_ms2",
        timeout=timeout,
    )


# ===================== MetDNA（T9.11.7，FR-T3） =====================
def metdna_annotation_impl(input_dir: str, output_dir: str) -> None:
    """
    MetDNA 代谢网络注释（受限未实现，FR-T3/FR-7.5）。

    原因：MetDNA 公开 R 源码（ZhuMSLab/MetDNA，GPL-3.0；Shen X. et al.,
    Nat. Commun. 2019, 10:1516, doi:10.1038/s41467-019-09550-x）：仓库自带
    精简谱库（data/rp.pos.rda 等），但论文全量 zhuMetLib 谱库需官方网页端
    （学术注册）获取；依赖 R/Bioconductor 环境，故未集成。本工具显式标注
    受限，不静默跳过（T9.11.10）。

    Parameters
    ----------
    input_dir : str
        输入目录
    output_dir : str
        输出目录
    """
    _raise_restricted("metdna")


# ===================== E-SGMN（T9.11.8，FR-T3） =====================
def e_sgmn_annotation_impl(input_dir: str, output_dir: str) -> None:
    """
    E-SGMN 增强结构引导分子网络注释（受限未实现，FR-T3/FR-7.5）。

    原因：E-SGMN（Wang X. 等, Anal. Chem. 2025, doi:10.1021/acs.analchem.
    5c00314，中科院大连化物所）：官方 GitHub 仓库 WangXinxin-2025/ESGMN
    截至审计仅含 README、无代码与预训练权重，无可运行实现。本工具显式
    标注受限，不静默跳过（T9.11.10）。

    Parameters
    ----------
    input_dir : str
        输入目录
    output_dir : str
        输出目录
    """
    _raise_restricted("e_sgmn")


# ===================== NEIMS（T9.11.9，FR-T3） =====================
def neims_annotation_impl(input_dir: str, output_dir: str) -> None:
    """
    NEIMS 神经网络 EI 质谱预测（受限未实现，FR-T3/FR-7.5）。

    原因：NEIMS（Wei J.N. et al., ACS Cent. Sci. 2019, 5(4):700–708,
    doi:10.1021/acscentsci.9b00085）面向 GC/MS 的 EI 谱预测，与本系统
    LC-MS/MS 的 ESI-MS/MS 场景不匹配；且官方未发布公开代码与预训练权重。
    本工具显式标注受限，不静默跳过（T9.11.10）。

    Parameters
    ----------
    input_dir : str
        输入目录
    output_dir : str
        输出目录
    """
    _raise_restricted("neims")
