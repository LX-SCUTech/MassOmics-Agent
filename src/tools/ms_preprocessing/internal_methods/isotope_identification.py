# step4 同位素鉴定：OpenMS IsotopeTools / MetaboliteAdductDecharger
import subprocess
from typing import Any

from src.table_contracts import normalize_feature_table, read_table
from src.tools._shared import _get_rscript

# ===== M15/M16: isotope_analysis_openms 迁移至软件脚本 → re-export 占位（单一事实来源，FR-S.4）=====
from src.tools.OpenMS import isotope_analysis_openms_impl as isotope_analysis_openms_impl


# ===================== 共享输入发现与同位素簇分配 =====================
def _read_feature_table(input_dir: str):
    """读取特征表 CSV，返回 (df, sample_cols, input_path)。

    列格式: feature_id,mz,rt_med,<sample1>,<sample2>,...（按候选文件名依次尝试）。
    """
    import os
    candidates = [
        "feature_table_filtered.csv",
        "feature_table.csv",
    ]
    input_path = input_dir if os.path.isfile(input_dir) else None
    for c in ([] if input_path else candidates):
        p = os.path.join(input_dir, c)
        if os.path.isfile(p):
            input_path = p
            break
    if input_path is None:
        raise FileNotFoundError(
            f"No feature table found in {input_dir}. Tried: {candidates}"
        )
    df, sample_cols = normalize_feature_table(read_table(input_path))
    return df, sample_cols, input_path


def _intensity_correlated(a, b, threshold):
    """样本强度向量 a/b 的皮尔逊相关是否 >= threshold（共享非缺失样本数 < 2 时放行）。"""
    import numpy as np

    if threshold is None or threshold <= 0:
        return True
    mask = ~(np.isnan(a) | np.isnan(b))
    if mask.sum() < 2:
        return True
    if np.std(a[mask]) == 0.0 or np.std(b[mask]) == 0.0:
        return True
    r = np.corrcoef(a[mask], b[mask])[0, 1]
    return r >= threshold


def _assign_isotope_clusters(
    mz, rt, sample_mat, mass_shift=1.00335, mz_tol=0.005, rt_tol=30.0, corr_threshold=0.5,
    check_ratio=False, ratio_tolerance=0.5, monotonic=False, rejection_counts=None,
):
    """贪心分配同位素簇。按跨样本均值强度降序选锚峰（M0），
    将 Δm≈k*mass_shift、保留时间相近且样本强度轮廓相关的未分配特征并入同一簇。
    返回 (cluster_id, isotopologue_offset)。
    可选开关（默认关闭，行为与旧版完全一致）：
      - check_ratio / ratio_tolerance：M1/M0 丰度比理论校验，超出容忍度拒绝并入
      - monotonic：k 级强度单调递减约束（当前成员均值不高于上一级成员）
      - rejection_counts：dict（含 ratio/monotonic 键），累计被拒绝并入次数，供 summary 使用
    """
    import numpy as np

    n = len(mz)
    cluster_id = np.zeros(n, dtype=int)
    offset = np.zeros(n, dtype=int)
    assigned = np.zeros(n, dtype=bool)
    sort_idx = np.argsort(mz)
    sorted_mz = mz[sort_idx]
    mean_intensity = np.nanmean(sample_mat, axis=1)
    order = np.argsort(-mean_intensity)
    cid = 0
    for anchor in order:
        if assigned[anchor]:
            continue
        cid += 1
        assigned[anchor] = True
        cluster_id[anchor] = cid
        offset[anchor] = 0
        cluster_means = {0: mean_intensity[anchor]}
        k = 1
        while k <= 8:
            target = mz[anchor] + k * mass_shift
            j = np.searchsorted(sorted_mz, target - mz_tol)
            while j < n and sorted_mz[j] <= target + mz_tol:
                idx = sort_idx[j]
                rt_ok = True
                if not (np.isnan(rt[idx]) or np.isnan(rt[anchor])):
                    rt_ok = abs(rt[idx] - rt[anchor]) <= rt_tol
                if (not assigned[idx] and rt_ok
                        and _intensity_correlated(sample_mat[anchor], sample_mat[idx], corr_threshold)):
                    # 可选 M1/M0 丰度比校验（仅对 M+1 成员，即 k=1）
                    if check_ratio and k == 1 and not _check_m1_ratio(
                            mean_intensity[anchor], mean_intensity[idx], ratio_tolerance):
                        if rejection_counts is not None:
                            rejection_counts["ratio"] += 1
                        j += 1
                        continue
                    # 可选强度单调递减：当前成员均值不高于上一级成员
                    if monotonic and k > 1:
                        prev_mean = cluster_means.get(k - 1)
                        if prev_mean is not None and mean_intensity[idx] > prev_mean:
                            if rejection_counts is not None:
                                rejection_counts["monotonic"] += 1
                            j += 1
                            continue
                    assigned[idx] = True
                    cluster_id[idx] = cid
                    offset[idx] = k
                    cluster_means[k] = mean_intensity[idx]
                    break
                j += 1
            k += 1
    return cluster_id, offset


# ===================== R 集成基础设施（参照 step2 _run_kpic_r 模式） =====================
_R_MISSING_EXIT = 20  # R 脚本以 quit(status=20) 表示缺 R 包（与 step2/step13 约定一致）


def _run_r_script(r_script: str) -> "subprocess.CompletedProcess[str] | None":
    """运行临时 .R 脚本：写入临时文件 → subprocess.run → 清理临时文件 → 返回 proc。

    Rscript 不可用或 R 子进程执行异常时返回 None，由调用方回退纯 Python。
    """
    import os
    import pathlib
    import tempfile

    try:
        rscript = _get_rscript()
    except FileNotFoundError:
        print("  [R] Rscript 不可用")
        return None
    with tempfile.NamedTemporaryFile(mode="w", suffix=".R", delete=False, encoding="utf-8") as f:
        f.write(r_script)
        r_file = f.name
    try:
        env = os.environ.copy()
        repo_rlib = pathlib.Path(__file__).resolve().parents[4] / "rlib_B"
        if not env.get("R_LIBS_USER") and repo_rlib.is_dir():
            env["R_LIBS_USER"] = str(repo_rlib)
        proc = subprocess.run([rscript, r_file], capture_output=True, text=True, env=env)
    except Exception as e:  # noqa: BLE001
        print(f"  [R] R 子进程执行异常: {e}")
        os.unlink(r_file)
        return None
    os.unlink(r_file)
    return proc


def _rscript_available() -> bool:
    """Rscript 是否可用（_find_rscript 抛 FileNotFoundError 视为不可用）。"""
    try:
        _get_rscript()
        return True
    except FileNotFoundError:
        return False


def _find_raw_ms_files(directory: str, only_mzml: bool = False) -> list[str]:
    """在目录下 glob 原始 MS 文件（*.mzML/*.mzXML/*.cdf；only_mzml 时仅 *.mzML）。"""
    import glob
    import os

    patterns = ["*.mzML"] if only_mzml else ["*.mzML", "*.mzXML", "*.cdf"]
    files: list[str] = []
    for pat in patterns:
        files.extend(glob.glob(os.path.join(directory, pat)))
    return sorted(files)


# ===================== ISOXPRESS：同位素峰模式识别 =====================
def _check_m1_ratio(m0_mean: float, m1_mean: float, ratio_tolerance: float) -> bool:
    """M1/M0 实测丰度比 vs 理论比 相对偏差校验（^13C 自然丰度模型）。

    碳数估 nC=(M1/M0)/0.0111，理论比≈round(nC)*0.0111；相对偏差超出 ratio_tolerance 返回 False。
    无有效丰度比（M0<=0 或 M1<0）时放行。
    """
    p13c = 0.0111
    if not (m0_mean > 0 and m1_mean >= 0):
        return True
    r = m1_mean / m0_mean
    n_c = r / p13c
    n_i = max(1, min(300, int(round(n_c))))
    theoretical = n_i * p13c
    if theoretical <= 0:
        return True
    rel_dev = abs(r - theoretical) / theoretical
    return rel_dev <= ratio_tolerance


def _assign_clusters_best_charge(mz, rt, sample_mat, charge=1, max_charge=3,
                                 mz_tol=0.005, rt_tol=30.0, corr_threshold=0.5,
                                 check_ratio=False, ratio_tolerance=0.5, monotonic=False):
    """遍历 z in 1..max_charge（含用户 charge），选"多峰簇中特征数最多"的电荷方案。

    平局取小 charge。返回 (cluster_id, isotopologue_offset, best_z, multi_feature_count, rejection_counts)。
    """
    import numpy as np

    z_list = [z for z in range(1, max(max_charge, 1) + 1)]
    if int(charge) not in z_list:
        z_list.append(int(charge))
    best_multi = -1
    best_z: int | None = None
    best_cid = None
    best_off = None
    best_rej: dict[str, int] = {}
    for z in z_list:
        rej: dict[str, int] = {"ratio": 0, "monotonic": 0}
        cid, off = _assign_isotope_clusters(
            mz, rt, sample_mat,
            mass_shift=1.0033548378 / max(int(z), 1),
            mz_tol=mz_tol, rt_tol=rt_tol, corr_threshold=corr_threshold,
            check_ratio=check_ratio, ratio_tolerance=ratio_tolerance,
            monotonic=monotonic, rejection_counts=rej,
        )
        counts = np.bincount(cid)
        multi = int(counts[counts > 1].sum())
        # 平局取小 charge：z_list 升序，仅在严格大于时替换
        if multi > best_multi:
            best_multi = multi
            best_z = z
            best_cid, best_off = cid, off
            best_rej = rej
    if best_z is None or best_cid is None or best_off is None:
        raise RuntimeError("charge traversal produced no cluster result")
    return best_cid, best_off, best_z, best_multi, best_rej


def isotope_identification_isoxpress_impl(
    input_dir: str,
    output_dir: str,
    charge: int = 1,
    mz_tol_ppm: float = 10.0,
    rt_tol: float = 30.0,
    corr_threshold: float = 0.5,
    max_charge: int = 3,
    check_ratio: bool = False,
    ratio_tolerance: float = 0.5,
    monotonic: bool = False,
):
    """ISOXPRESS 同位素峰模式识别（高分辨）。

    在特征表中检测 M/M+1/M+2 同位素簇：Δm≈1.0033548378/z Da（精确同位素质量差）、
    保留时间相近、样本间强度轮廓相关的特征归为同一簇。
    工程完善（全部默认关闭，默认行为与旧版兼容）：
      - max_charge：遍历 z in 1..max_charge 各跑一次簇分配，选"多峰簇中特征数最多"的方案；
        charge 参数作为单电荷优先（加入遍历集合）
      - check_ratio / ratio_tolerance：M1/M0 实测丰度比 vs 理论比相对偏差校验，超出拒绝并入簇
      - monotonic：k 级强度单调递减约束
    输出列：isotope_cluster_id, isotopologue_offset, isotopologue_count。
    查无官方出处，算法复现+工程完善。
    """
    import os

    import numpy as np
    import pandas as pd

    df, sample_cols, input_path = _read_feature_table(input_dir)
    os.makedirs(output_dir, exist_ok=True)

    mz = df["mz"].values.astype(float)
    rt = df["rt_med"].values.astype(float)
    mat = df[sample_cols].values.astype(float)
    mz_tol_da = float(np.median(mz)) * mz_tol_ppm * 1e-6
    cluster_id, offset, best_z, multi_count, rej = _assign_clusters_best_charge(
        mz, rt, mat,
        charge=charge, max_charge=max_charge,
        mz_tol=mz_tol_da, rt_tol=rt_tol, corr_threshold=corr_threshold,
        check_ratio=check_ratio, ratio_tolerance=ratio_tolerance, monotonic=monotonic,
    )
    df["isotope_cluster_id"] = cluster_id
    df["isotopologue_offset"] = offset
    counts = pd.Series(cluster_id).value_counts()
    df["isotopologue_count"] = df["isotope_cluster_id"].map(counts).astype(int)

    result_path = os.path.join(output_dir, "isotope_identification_isoxpress_result.csv")
    df.to_csv(result_path, index=False)
    n_multi = int((df["isotopologue_count"] > 1).sum())
    n_clusters = int(df["isotope_cluster_id"].nunique())
    summary = [
        "ISOXPRESS isotope pattern recognition summary",
        "=" * 50,
        f"Input: {input_path}",
        f"Features: {len(df)}",
        f"Isotope clusters: {n_clusters}",
        f"Features in multi-peak clusters: {n_multi}",
        f"charge: {charge}, max_charge: {max_charge}, mz_tol_ppm: {mz_tol_ppm}, rt_tol: {rt_tol} s",
        f"check_ratio: {check_ratio}, ratio_tolerance: {ratio_tolerance}, monotonic: {monotonic}",
        f"Best charge (z): {best_z}",
    ]
    if check_ratio or monotonic:
        summary.append(f"Rejected joins - ratio: {rej['ratio']}, monotonic: {rej['monotonic']}")
    summary.append("Note: ISOXPRESS 查无官方出处，算法复现+工程完善")
    summary.append(f"Output: {result_path}")
    with open(os.path.join(output_dir, "isotope_identification_isoxpress_summary.txt"), "w") as f:
        f.write("\n".join(summary))

    print("\n[ISOXPRESS] isotope pattern recognition complete")
    print(f"  {n_multi} features grouped into multi-peak isotope clusters (best z={best_z})")
    return None


# ===================== TARMET：靶向特征提取/注释（R 优先 + Python 回退） =====================
def _resolve_tarmet_targets(input_dir: str, targets, targets_csv: str) -> list[dict[str, Any]]:
    """解析 targets（参数优先，否则读 input_dir/targets_csv）。

    除旧版 name/mz/rt 外，保留 TarMet 官方 formula/adduct/ppm/rtmin/rtmax
    等字段，供 R 主路径生成理论同位素模式。
    """
    import os

    import numpy as np
    import pandas as pd

    target_list: list[dict[str, Any]] = []
    if targets:
        for t in targets:
            item = {
                "name": str(t.get("name", "target")),
                "mz": float(t["mz"]),
                "rt": (float(t["rt"]) if t.get("rt") is not None else np.nan),
            }
            for key in ("formula", "adduct", "element", "isotope", "number", "ppm", "rtmin", "rtmax", "scale", "height", "snr"):
                if key in t and t.get(key) is not None and not (isinstance(t.get(key), float) and np.isnan(t.get(key))):
                    item[key] = t[key]
            _tarmet_rt_window(item, 30.0)
            target_list.append(item)
    else:
        tc_path = os.path.join(input_dir, targets_csv)
        if not os.path.isfile(tc_path):
            raise ValueError(
                f"No targets provided and targets file '{targets_csv}' not found in {input_dir}."
            )
        tdf = pd.read_csv(tc_path)
        # 官方配置有时使用 target 作为名称列；保留旧版 name/mz 接口。
        name_col = "name" if "name" in tdf.columns else ("target" if "target" in tdf.columns else None)
        if name_col is None or "mz" not in tdf.columns:
            raise ValueError(
                f"targets file must have 'name' (or 'target') and 'mz' columns; got {list(tdf.columns)}"
            )
        has_rt = "rt" in tdf.columns
        for _, row in tdf.iterrows():
            item = {
                "name": str(row[name_col]),
                "mz": float(row["mz"]),
                "rt": (float(row["rt"]) if has_rt and pd.notna(row.get("rt")) else np.nan),
            }
            for key in ("formula", "adduct", "element", "isotope", "number", "ppm", "rtmin", "rtmax", "scale", "height", "snr"):
                if key in tdf.columns and pd.notna(row.get(key)):
                    item[key] = row[key]
            _tarmet_rt_window(item, 30.0)
            target_list.append(item)
    return target_list


def _match_targets_to_features(df, target_list, mz_tol_ppm: float, rt_tol: float):
    """按目标自己的 ppm 与 RT 窗口匹配特征，返回 (best_name, best_ppm, best_rt_err)。

    `rtmin`/`rtmax` 明确按秒解释；缺省时使用旧版 `rt ± rt_tol` 窗口。
    """
    import numpy as np

    feat_mz = df["mz"].values.astype(float)
    feat_rt = df["rt_med"].values.astype(float)
    best_name = np.array([""] * len(df), dtype=object)
    best_ppm = np.full(len(df), np.nan)
    best_rt_err = np.full(len(df), np.nan)
    for t in target_list:
        tmz = float(t["mz"])
        target_ppm = float(t.get("ppm", mz_tol_ppm))
        if not np.isfinite(target_ppm) or target_ppm <= 0:
            raise ValueError(f"Invalid TarMet ppm for target {t['name']!r}: {target_ppm}")
        tol_da = tmz * target_ppm * 1e-6
        rt_min, rt_max = _tarmet_rt_window(t, rt_tol)
        trt = float(t["rt"])
        for i in range(len(df)):
            if np.isnan(feat_mz[i]) or abs(feat_mz[i] - tmz) > tol_da:
                continue
            if not np.isnan(feat_rt[i]) and (
                (rt_min is not None and feat_rt[i] < rt_min)
                or (rt_max is not None and feat_rt[i] > rt_max)
            ):
                continue
            ppm = (feat_mz[i] - tmz) / tmz * 1e6
            if np.isnan(best_ppm[i]) or abs(ppm) < abs(best_ppm[i]):
                best_name[i] = t["name"]
                best_ppm[i] = ppm
                best_rt_err[i] = (
                    (feat_rt[i] - trt)
                    if not np.isnan(trt) and not np.isnan(feat_rt[i])
                    else np.nan
                )
    return best_name, best_ppm, best_rt_err


def _tarmet_rt_window(target: dict[str, Any], rt_tol: float) -> tuple[float | None, float | None]:
    """Resolve TarMet RT bounds in seconds and reject malformed/mixed-unit input."""
    import math

    def finite_value(key: str) -> float | None:
        value = target.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid TarMet {key} for target {target['name']!r}: {value!r}") from exc
        if not math.isfinite(value):
            return None
        if value < 0:
            raise ValueError(f"TarMet {key} must be non-negative seconds for target {target['name']!r}")
        return value

    rt_min = finite_value("rtmin")
    rt_max = finite_value("rtmax")
    if (rt_min is None) != (rt_max is None):
        raise ValueError(f"TarMet rtmin/rtmax must be provided together for target {target['name']!r}")
    if rt_min is not None:
        if rt_max < rt_min:
            raise ValueError(f"TarMet rtmax must be >= rtmin for target {target['name']!r}")
        return rt_min, rt_max
    try:
        rt = float(target.get("rt", float("nan")))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid TarMet rt for target {target['name']!r}") from exc
    if not math.isfinite(rt):
        return None, None
    if rt < 0:
        raise ValueError(f"TarMet rt must be non-negative seconds for target {target['name']!r}")
    return max(0.0, rt - float(rt_tol)), rt + float(rt_tol)


# ---- 官方 TarMet 核心函数源码内嵌（eics/peaks/alignment/baseline/quantify/input）----
# rcdk 依赖已删除：getElements/getElementNum/getCandidateFormula 不嵌入；
# getMzWithTracer 的 rcdk::get.formula 改为直接使用调用方传入的 mz。
_TARMET_R_FUNCTIONS = r"""
# ===== TarMet official source: eics.R =====
LoadData <- function(filename)
{
  splitname <- strsplit(filename,"\\.")[[1]]
  if(tolower(splitname[length(splitname)]) == "cdf"){
    msobj <- openMSfile(filename,backend="netCDF")
  }else if (tolower(splitname[length(splitname)]) == "mzml"){
    msobj <- openMSfile(filename,backend="pwiz")
  }else{
    msobj <- openMSfile(filename,backend="Ramp")
  }

  peakInfo <- peaks(msobj)
  headerInfo <- header(msobj)
  whMS1 <- which(headerInfo$msLevel==1)
  peakInfo <- peakInfo[whMS1]

  peakInfo <- lapply(peakInfo, function(spectrum) {
    keep <- spectrum[,2] > 1e-6
    output <- as.data.frame(spectrum[keep,,drop = FALSE])
    colnames(output) <- c('mz','intensity')
    return(output)
  })

  scanTime <- round(headerInfo$retentionTime[whMS1],3)
  # close(msobj)

  return(list(path=filename, times=scanTime, peaks = peakInfo))
}

getEIC <- function(raw, rtrange=c(0,Inf), mzrange){
  scanrange <- findInterval(rtrange, raw$times)
  rt <- raw$times[(scanrange[1]+1) : scanrange[2]]
  intensity <- unlist(lapply((scanrange[1]+1) : scanrange[2], function(s){
    ind <- findInterval(mzrange, raw$peaks[[s]]$mz)
    if (ind[2] > ind[1]){
      return(sum(raw$peaks[[s]]$intensity[(ind[1]+1) : ind[2]]))
    } else {
      return(0)
    }
  }))

  if (min(diff(rt)) > 0.5){
    rt1 <- seq(rt[1], rt[length(rt)], 0.5)
    intensity <- approx(rt, intensity, rt1)$y
    rt <- rt1
  }

  return(list(rt = rt, intensity = intensity))
}

getIsotopicPattern <- function(formula, adduct, threshold, resolution){
  data("isotopes", package = "enviPat")
  data("adducts", package = "enviPat")
  d <- adduct
  if (!is.numeric(d)){d <- which(d == adducts$Name)}
  checked <- check_chemform(isotopes, formula)
  if (d > 0){
    if (as.numeric(adducts[d, 4]) == 2){
      chemform <- mergeform(checked[,2], checked[,2])
    } else if (as.numeric(adducts[d, 4]) == 3){
      chemform <- mergeform(checked[,2], checked[,2], checked[,2])
    } else {
      chemform <- checked[, 2]
    }
    if (adducts[d, 7] != 'FALSE'){
      chemform <- mergeform(chemform, adducts[d, 7])
    }
    if (adducts[d, 8] != 'FALSE'){
      chemform <- subform(chemform, adducts[d, 8])
    }
  }
  checked <- check_chemform(isotopes, chemform)
  pattern <- isowrap(isotopes, checked, resmass=FALSE, threshold = threshold, resolution = resolution)[[1]]
  return(as.data.frame(pattern))
}

getMzWithTracer <- function(mz, adduct, element = c('C'), isotope = c('13C'), number = c(3)){
  data("isotopes", package = "enviPat")
  data("adducts", package = "enviPat")
  d <- adduct
  if (!is.numeric(d)){d <- which(d == adducts$Name)}

  mass <- mz  # rcdk 依赖删除：formula 参数改由调用方直接传 mz
  mass <- (mass + adducts$Mass[d])

  addmass <- 0
  if (!is.null(element) && length(element)==length(number) && length(element) == length(isotope)) {
    for (i in seq_along(element)) {
      m1 <- isotopes$mass[element[i] == isotopes$element][1]
      m2 <- isotopes$mass[isotope[i] == isotopes$isotope][1]
      addmass <- unlist(lapply(0:number[i] * (m2 - m1), function(s) s+addmass))
    }
  }
  charge <- abs(adducts$Charge[d])
  mzs <- (mass+addmass)/charge

  return(mzs)
}

getMzRanges <- function(mzs, resolution, ppm){
  mzranges <- do.call(rbind, lapply(mzs, function(mz){
    delta <- max(mz/resolution, 0.5*ppm*mz/10^6)
    data.frame(mzmin=mz-delta, mzmax=mz+delta)
  }))
  return(mzranges)
}

getMzEICs <- function(raw, mzranges, rtranges, baseline=TRUE, smooth=FALSE){
  out <- lapply(1:nrow(mzranges), function(s){
    eic <- getEIC(raw, rtrange=rtranges, mzrange=as.numeric(mzranges[s,]))
    if (smooth) {
      eic$intensity <- smooth.spline(eic$intensity)$y
    }
    if (baseline){
      bl <- tryCatch(airPLS(eic$intensity), error = function(e) {
        cat("[airPLS] EIC", s, "基线扣除失败, 该 EIC 跳过基线扣除:", conditionMessage(e), "\n")
        NULL
      })
      if (!is.null(bl)) eic$intensity <- eic$intensity - bl
    }
    eic
  })
  names(out) <- paste(round(mzranges[,1],4), round(mzranges[,2],4), sep = '-')
  return(out)
}
# ===== TarMet official source: peaks.R =====
getIsotopicPeaks <- function(eics, SNR.Th = 4, peakScaleRange = 5, peakThr = 0, theoretical = NULL, fineness='High'){
  if (fineness=='High'){
    fineval = 0.05
  } else if(fineness=='Medium'){
    fineval = 0.5
  } else {
    fineval = 2
  }

  peakScaleRange <- round(peakScaleRange/ mean(diff(eics[[1]]$rt)))
  eic_mat <- do.call(rbind, lapply(eics, function(e) e$intensity))
  eic <- list(rt=eics[[1]]$rt, intensity=apply(eic_mat, 2, max))
  if (sum(eic$intensity)==0) return(NULL)
  MajorPeaks <- try(
    peakDetectionCWT(eic$intensity, scales = c(1, seq(2, round(0.05*length(eic$intensity)), fineval)), SNR.Th = SNR.Th,
      peakScaleRange = peakScaleRange, peakThr = peakThr)
  )
  if (class(MajorPeaks)=='try-error'){
    return(NULL)
  }
  if (length((MajorPeaks$majorPeakInfo$peakIndex)) < 1) {return(NULL)}
  PeakWidths <- widthEstimationCWT(eic$intensity, MajorPeaks$majorPeakInfo)

  Position <- unique(MajorPeaks$majorPeakInfo$peakIndex)
  Start <- sapply(2:length(PeakWidths), function(s){
    PeakWidths[[s]][1]
  })
  End <- sapply(2:length(PeakWidths), function(s){
    PeakWidths[[s]][length(PeakWidths[[s]])]
  })

  Area <- do.call(rbind, lapply(eics, function(eic){
    sapply(1:length(Position), function(p){
      integration(eic$rt[Start[p]:End[p]], eic$intensity[Start[p]:End[p]] )
    })
  }))
  if (!is.null(theoretical)){
    Similarity <- sapply(1:ncol(Area), function(s){
      round(getIsotopicSimilarity(Area[,s], theoretical),3)
    })
  } else {
    Similarity <- NA
  }
  PeakArea <- as.data.frame(round(Area,2))
  colnames(PeakArea) <- c(paste('Peak', 1:length(Position)))
  PeakInfo <- data.frame(Name = paste('Peak', 1:length(Position)),
                         Position = eic$rt[Position],
                         Start = eic$rt[Start],
                         End = eic$rt[End],
                         Similarity = Similarity)
  Index <- data.frame(Position=Position, Start=Start, End=End)

  return(list(PeakInfo = PeakInfo, PeakArea = PeakArea, Index = Index))
}

getArea <- function(eics, rtmin, rtmax){
  areas <- sapply(eics, function(eic){
    Start <- findInterval(rtmin, eic$rt)+1
    End <- findInterval(rtmax, eic$rt)
    Area <- integration(eic$rt[Start:End], eic$intensity[Start:End])
    Area
  })

  return(areas)
}

integration <- function(x,yf){
  n <- length(x)
  integral <- 0.5*sum((x[2:n] - x[1:(n-1)]) * (yf[2:n] + yf[1:(n-1)]))
  return(integral)
}

getIsotopicSimilarity <- function(iso_int1, iso_int2) {
  iso_int1 <- (iso_int1/sum(iso_int1)) [iso_int2!=0]
  iso_int2 <- (iso_int2/sum(iso_int2)) [iso_int2!=0]
  score_i <- sapply(seq_along(iso_int1), function(s){
    (1-abs(iso_int1[s]-iso_int2[s])/iso_int2[s])*iso_int2[s]
  })
  score <- sum(score_i)

  return(score)
}

# clone from baselineWavelet

cwt <- function(ms, scales=1, wavelet='mexh') {
  if (wavelet == 'mexh') {
    psi_xval <- seq(-8, 8, length=1024)
    psi <- (2/sqrt(3) * pi^(-0.25)) * (1 - psi_xval^2) *exp(-psi_xval^2/2)
    #plot(psi_xval, psi)
  } else if (wavelet=='haar') {
    psi_xval <- seq(0,1,length=1024)
    psi <- c(0,rep(1,511),rep(-1,511),0)
  }else if (is.matrix(wavelet)) {
    if (nrow(wavelet) == 2) {
      psi_xval <- wavelet[1,]
      psi <- wavelet[2,]
    } else if (ncol(wavelet) == 2) {
      psi_xval <- wavelet[,1]
      psi <- wavelet[,2]
    } else {
      stop('Unsupported wavelet format!')
    }
  } else {
    stop('Unsupported wavelet!')
  }

  oldLen <- length(ms)
  ms <- extendNBase(ms, nLevel=NULL, base=2)
  len <- length(ms)
  nbscales <- length(scales)
  wCoefs <- NULL

  psi_xval <- psi_xval - psi_xval[1]
  dxval <- psi_xval[2]
  xmax  <- psi_xval[length(psi_xval)]
  for (i in 1:length(scales)) {
    scale.i <- scales[i]
    f <- rep(0, len)
    j <- 1 + floor((0:(scale.i * xmax))/(scale.i * dxval))
    if (length(j) == 1)		j <- c(1, 1)
    lenWave <- length(j)
    f[1:lenWave] <- rev(psi[j]) - mean(psi[j])
    if (length(f) > len) stop(paste('scale', scale.i, 'is too large!'))
    wCoefs.i <- 1/sqrt(scale.i) * convolve(ms, f)
    ## Shift the position with half wavelet width
    wCoefs.i <- c(wCoefs.i[(len-floor(lenWave/2) + 1) : len], wCoefs.i[1:(len-floor(lenWave/2))])
    wCoefs <- cbind(wCoefs, wCoefs.i)
  }
  if (length(scales) == 1) wCoefs <- matrix(wCoefs, ncol=1)
  colnames(wCoefs) <- scales
  wCoefs <- wCoefs[1:oldLen,,drop=FALSE]
  return(wCoefs)
}

widthEstimationCWT <- function(x,majorPeakInfo) {

  wCoefs_haar <- cwt(x, 1:max(majorPeakInfo$peakScale), wavelet='haar')
  peakIndex <- majorPeakInfo$peakIndex
  peakScale <- majorPeakInfo$peakScale[findInterval(majorPeakInfo$peakIndex,majorPeakInfo$allPeakIndex)]

  peakWidth <- list()
  peakWidth[["peakIndex"]]= majorPeakInfo$peakIndex

  for(i in 1:length(peakIndex)){
    peakIndex.i=peakIndex[i]
    peakScale.i=peakScale[i]
    wCoefs_haar.i=wCoefs_haar[,peakScale.i]
    wCoefs_haar.i.abs=abs(wCoefs_haar.i)
    localmax=localMaximum(-wCoefs_haar.i.abs,winSize=5)
    #    localmax=localmax & abs(wCoefs_haar.i)<(
    #      mean(wCoefs_haar.i.abs[localmax==1])+0.5*sd(wCoefs_haar.i.abs[localmax==1]))
    localmax=as.numeric(localmax)
    localmax[peakIndex]=0
    localmax[(peakIndex.i-peakScale.i/2+1):(peakIndex.i+peakScale.i/2-1)]=0

    Lef =0
    Rig =0

    peakScale.i.3=2*peakScale.i


    if(i==1){
      maxIndexL=max(c((peakIndex.i-peakScale.i.3),1))
    }else{
      maxIndexL=max(c((peakIndex.i-peakScale.i.3),peakIndex[i-1]))
    }

    if(i==length(peakIndex)){
      minIndexR=min(c((peakIndex.i+peakScale.i.3),length(localmax)))
    } else{
      minIndexR=min(c((peakIndex.i+peakScale.i.3),peakIndex[i+1]))
    }
    ignoreL=1:maxIndexL
    ignoreR=minIndexR:length(localmax)
    localmax[c(ignoreL,ignoreR)]=0
    localmax[c(peakIndex.i,(peakIndex.i-(peakScale.i/2)):(peakIndex.i+(peakScale.i/2)))]=0
    bi=which(localmax==1)

    biLeft=bi[bi<peakIndex.i]
    useL= maxIndexL:peakIndex.i
    minIndexLeft=useL[which.min(x[useL])]

    if(length(biLeft)==0){
      Lef=minIndexLeft
    }else{
      minbaselineIndexLeft=biLeft[which.min(x[biLeft])]
      if(minIndexLeft>=(peakIndex.i-peakScale.i/2+1)){
        Lef=minbaselineIndexLeft
      }else{
        Lef=max(c(minIndexLeft,minbaselineIndexLeft))
      }
    }

    biRight=bi[bi>peakIndex.i]
    useR= peakIndex.i:minIndexR
    minIndexRight=useR[which.min(x[useR])]

    if(length(biRight)==0){
      Rig= minIndexRight
    }else{
      minbaselineIndexRight=biRight[which.min(x[biRight])]
      if(minIndexRight<=(peakIndex.i+peakScale.i/2-1)){
        Rig=minbaselineIndexRight
      }else{
        Rig=min(c(minIndexRight,minbaselineIndexRight))
      }
    }

    if (Rig < Lef) Rig <- Lef  # 宽度下界保护：避免 Lef:Rig 逆序
    peakWidth[[paste(peakIndex.i)]]=Lef:Rig

  }

  return(peakWidth)
}

extendNBase <-  function(x, nLevel=1, base=2, ...) {
  if (!is.matrix(x)) x <- matrix(x, ncol=1)

  nR <- nrow(x)
  if (is.null(nLevel)) {
    nR1 <- nextn(nR, base)
  } else {
    nR1 <- ceiling(nR / base^nLevel) * base^nLevel
  }
  if (nR != nR1) {
    x <- extendLength(x, addLength=nR1-nR, ...)
  }

  return(x)
}

extendLength <- function(x, addLength=NULL, method=c('reflection', 'open', 'circular'), direction=c('right', 'left',
  'both')) {
  if (is.null(addLength)) stop('Please provide the length to be added!')
  if (!is.matrix(x)) x <- matrix(x, ncol=1)
  method <- match.arg(method)
  direction <- match.arg(direction)

  nR <- nrow(x)
  nR1 <- nR + addLength
  if (direction == 'both') {
    left <- right <- addLength
  } else if (direction == 'right') {
    left <- 0
    right <- addLength
  } else if (direction == 'left') {
    left <- addLength
    right <- 0
  }

  if (right > 0) {
    x <- switch(method,
                reflection =rbind(x, x[nR:(2 * nR - nR1 + 1), , drop=FALSE]),
                open = rbind(x, matrix(rep(x[nR,], addLength), ncol=ncol(x), byrow=TRUE)),
                circular = rbind(x, x[1:(nR1 - nR),, drop=FALSE]))
  }

  if (left > 0) {
    x <- switch(method,
                reflection =rbind(x[addLength:1, , drop=FALSE], x),
                open = rbind(matrix(rep(x[1,], addLength), ncol=ncol(x), byrow=TRUE), x),
                circular = rbind(x[(2 * nR - nR1 + 1):nR,, drop=FALSE], x))
  }
  if (ncol(x) == 1)  x <- as.vector(x)

  return(x)
}
# ===== TarMet official source: alignment.R =====
getAlignedEICs <- function(eics, ind, shift, segment, align=TRUE) {
  if (length(eics)==1 | shift<0 | segment<1){
    return(eics)
  }

  rtout <- eics[[ind]][[1]]$rt
  references <- lapply(eics[[ind]], function(eic) eic$intensity)

  segSize <- round(segment/mean(diff(rtout)))
  Shift <- round(shift/mean(diff(rtout)))

  for (i in seq_along(eics)[-ind]) {
    for (j in seq_along(references)){
      spectra <- eics[[i]][[j]]
      spectra <- approx(x=spectra$rt, y=spectra$intensity, xout=rtout, rule = 2)$y
      if (align) {
        aligned <- PAFFT(t(spectra), t(references[[j]]), segSize, Shift)$alignedSpectrum
      } else {
        aligned <- spectra
      }
      eics[[i]][[j]]$rt <- rtout
      eics[[i]][[j]]$intensity <- as.numeric(aligned)
    }
  }

  return(eics)
}

PAFFT <- function(spectra,reference,segSize,shift){
  lags <- alignedSpectrum <- matrix(0,nrow(spectra),ncol(spectra))
  for (i in 1:nrow(spectra)){
    startpos <- 1
    aligned <- c()
    shifts <- rep(0,ncol(spectra))
    while (startpos <= ncol(spectra)){
      endpos <- startpos+(segSize*2)
      if (endpos>=ncol(spectra)){
        samseg <- spectra[i,startpos:ncol(spectra)]
        refseg <- reference[startpos:ncol(spectra)]
      }else{
        samseg <- spectra[i,(startpos+segSize):(endpos-1)]
        refseg <- reference[(startpos+segSize):(endpos-1)]
        minpos <- findMin(samseg,refseg)
        endpos <- as.numeric(startpos+minpos+segSize)
        samseg <- spectra[i,startpos:endpos]
        refseg <- reference[startpos:endpos]
      }
      lag <- FFTcorr(samseg,refseg,shift)
      samseg <- as.numeric(samseg)
      shifts[startpos:(startpos+length(refseg)-1)] <- lag
      aligned <- c(aligned,as.numeric(move(samseg,lag)))
      startpos <- endpos+1
    }
    alignedSpectrum[i,] <- aligned
    lags[i,] <- shifts
  }
  return(list(alignedSpectrum=alignedSpectrum,lags=lags))
}

FFTcorr <- function(spectrum, target, shift){
  spectrum <- t(as.matrix(spectrum))
  target <- t(as.matrix(target))
  M <- ncol(target)
  diff <- 1000000
  for (i in 1:20){
    curdiff <- ((2^i)-M)
    if (curdiff>0&curdiff<diff){diff <- curdiff}
  }
  target <- cbind(target,t(rep(0,diff)))
  spectrum <- cbind(spectrum,t(rep(0,diff)))
  M <- M+diff
  X <- fft(as.numeric(target))
  Y <- fft(as.numeric(spectrum))
  R <- X*Conj(Y)
  R <- R/M
  rev <- fft(R,inverse=TRUE)/length(rev)
  vals <- Re(rev)
  maxpos <- 1
  maxi <- -1
  if (M<shift){shift <- M}
  for (i in 1:shift){
    if (vals[i] > maxi){
      maxi = vals[i]
      maxpos = i
    }
    if (vals[length(vals)-i+1] > maxi){
      maxi = vals[length(vals)-i+1];
      maxpos = length(vals)-i+1;
    }
  }
  if (maxi < 0.1){lag <- 0
  return(lag)}
  if (maxpos > length(vals)/2){
    lag = maxpos-length(vals)-1
    return(lag)
  }else{lag <- maxpos-1
  return(lag)}
}

move <- function(seg, lag){
  if (lag == 0 || lag >= length(seg)){
    movedSeg <- seg
    return(movedSeg)
  }
  if (lag > 0){
    ins <- rep(1,lag)*seg[1]
    movedSeg <- c(ins,seg[1:(length(seg)-lag)])
    return(movedSeg)
  }
  if (lag < 0){
    lag <- abs(lag);
    ins <- rep(1,lag)*seg[length(seg)]
    movedSeg <- c(seg[(lag+1):length(seg)],ins)
    return(movedSeg)
  }
}

findMin <- function(samseg,refseg){
  Is <- order(samseg)
  Ir <- order(refseg)
  minposA <- c()
  minInt <- c()
  minpos <- NA
  for (i in 1:round(length(Is)/20)){
    for (j in 1:round(length(Is)/20)){
      if (Ir[j]==Is[i]){minpos <- Is[i]
      return(minpos)}
    }
  }
  if (is.na(minpos)){minpos <- Is[1]}
  return(minpos)
}
# ===== TarMet official source: baseline.R =====
airPLS <- function(x,lambda=10,differences=1, itermax=20){
  x = as.vector(x)
  if (sum(abs(x)) == 0) return(rep(0,length(x)))  # 零信号提前退出，避免 w 全 0 奇异矩阵
  m = length(x)
  w = rep(1,m)
  control = 1
  i = 1
  while(control==1){
    z = WhittakerSmooth(x,w,lambda,differences)
    d = x-z
    sum_smaller = abs(sum(d[d<0]))
    if(sum_smaller<0.001*sum(abs(x))||i==itermax)
    {
      control = 0
    }
    w[d>=0] = 0
    w[d<0] = exp(i*abs(d[d<0])/sum_smaller)
    w[1] = exp(i*max(d[d<0])/sum_smaller)
    w[m] = exp(i*max(d[d<0])/sum_smaller)
    i=i+1
  }
  return(z)
}

WhittakerSmooth <- function(x,w,lambda,differences=1) {
  x=as.vector(x)
  L=length(x)
  E=spMatrix(L,L,i=seq(1,L),j=seq(1,L),rep(1,L))
  D=as(diff(E,1,differences),"dgCMatrix")
  W=as(spMatrix(L,L,i=seq(1,L),j=seq(1,L),w),"dgCMatrix")
  background=solve((W+lambda*t(D)%*%D),w*x);
  return(as.vector(background))
}
# ===== TarMet official source: quantify.R =====
getQuantifiedResult <- function(SamplesEICs, targetRtLeft, targetRtRight){
  res <- lapply(SamplesEICs, function(EICs){
    round(getArea(EICs, targetRtLeft, targetRtRight), 2)
  })
  res <- do.call(cbind, res)
  return(res)
}
# ===== TarMet official source: input.R =====
getSampleName <- function(files){
  Names <- sapply(files, function(f){
    Name <- strsplit(f,'/')[[1]]
    Name[length(Name)]
  })
  return(as.character(Names))
}


getTargets <- function(config, define) {
  info <- read.csv(config)
  if (define=='mass-to-charge'){
    return(info$mz)
  } else {
    return(as.character(info$formula))
  }
}



"""


def _build_tarmet_r_script(raw_files: list[str], targets, params: dict[str, Any]) -> str:
    """生成 TarMet R 主路径脚本 = 官方核心函数源码内嵌 + 参数化主逻辑。

    主逻辑：对每个 target 用 m/z + 1.0033548378*(0:(max_iso-1))/charge 生成同位素体 m/z 集
    （max_iso 默认 4 = M0..M3），getMzRanges → getMzEICs（每文件）→ getIsotopicPeaks（首文件）→
    getAlignedEICs 对齐 → getQuantifiedResult 定量，输出 tarmet_r_peaks.csv / tarmet_r_summary.csv。
    """
    import math

    files_lit = ", ".join(repr(f.replace("\\", "/")) for f in raw_files)
    outdir_r = str(params["output_dir"]).replace("\\", "/")
    rt_tol = float(params["rt_tol"])
    max_iso = int(params.get("max_iso", 4))
    iso_expr = f"0:({max_iso - 1})"

    t_lines = []
    for t in targets:
        def target_number(key: str, default: float, integer: bool = False) -> float | int:
            value = t.get(key, default)
            try:
                value = int(value) if integer else float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid TarMet {key} for target {t['name']!r}: {value!r}") from exc
            if not math.isfinite(float(value)) or float(value) < 0:
                raise ValueError(f"TarMet {key} must be non-negative for target {t['name']!r}")
            return value

        name_r = repr(str(t["name"]))
        formula_r = repr(str(t.get("formula", "")))
        adduct_r = repr(str(t.get("adduct", "")))
        element_r = repr(str(t.get("element", "C")))
        isotope_r = repr(str(t.get("isotope", "13C")))
        number = target_number("number", max_iso - 1, integer=True)
        rt_left_value, rt_right_value = _tarmet_rt_window(t, rt_tol)
        rt_left = repr(rt_left_value) if rt_left_value is not None else "-Inf"
        rt_right = repr(rt_right_value) if rt_right_value is not None else "Inf"
        target_ppm = target_number("ppm", params["mz_tol_ppm"])
        target_scale = target_number("scale", params["scale"])
        target_height = target_number("height", params["height"])
        target_snr = target_number("snr", params["snr"])
        target_rtmin = repr(rt_left_value) if "rtmin" in t else "NULL"
        target_rtmax = repr(rt_right_value) if "rtmax" in t else "NULL"
        t_lines.append(
            f'  list(name = {name_r}, mz = {float(t["mz"])!r}, rt_left = {rt_left}, rt_right = {rt_right}, '
            f'formula = {formula_r}, adduct = {adduct_r}, element = {element_r}, isotope = {isotope_r}, number = {number!r}, '
            f'ppm = {target_ppm!r}, resolution = {float(params["resolution"])!r}, '
            f'charge = {int(params["charge"])!r}, '
            f'threshold = {float(params.get("threshold", 0.01))!r}, '
            f'scale = {target_scale!r}, height = {target_height!r}, snr = {target_snr!r}, '
            f'rtmin = {target_rtmin}, rtmax = {target_rtmax}, '
            f'fineness = {params["fineness"]!r}, shift = {int(params["shift"])!r}, '
            f'segment = {int(params["segment"])!r})'
        )
    targets_r = ",\n".join(t_lines)

    main = f'''\
.libPaths(c(Sys.getenv("R_LIBS_USER"), .libPaths()))
if (!requireNamespace("mzR", quietly=TRUE) ||
    !requireNamespace("MassSpecWavelet", quietly=TRUE) ||
    !requireNamespace("enviPat", quietly=TRUE) ||
    !requireNamespace("Matrix", quietly=TRUE)) quit(status={_R_MISSING_EXIT})
suppressMessages({{library(mzR); library(MassSpecWavelet); library(enviPat); library(Matrix)}})
files <- c({files_lit})
outdir <- "{outdir_r}"
targets <- list(
{targets_r}
)
res_peaks <- list()
    res_summary <- list()
for (ti in seq_along(targets)) {{
  tg <- targets[[ti]]
  theoretical <- NULL
  pattern_mode <- "direct_mz"
  if (nzchar(tg$formula) && nzchar(tg$adduct)) {{
    theoretical <- tryCatch(
      getIsotopicPattern(tg$formula, tg$adduct, tg$threshold, tg$resolution),
      error = function(e) NULL
    )
    if (!is.null(theoretical) && nrow(theoretical) > 0) pattern_mode <- "formula_pattern"
  }}
  if (is.null(theoretical) && nzchar(tg$adduct) && tg$number > 0 && nzchar(tg$element)) {{
    tracer <- tryCatch(getMzWithTracer(tg$mz, tg$adduct, tg$element, tg$isotope, tg$number), error = function(e) NULL)
    if (!is.null(tracer) && length(tracer) > 0) {{
      mzs <- as.numeric(tracer)
      pattern_mode <- "tracer_mz"
    }} else mzs <- tg$mz + 1.0033548378 * {iso_expr} / tg$charge
  }} else if (!is.null(theoretical)) {{
    mzs <- as.numeric(theoretical[, "m/z"])
  }} else mzs <- tg$mz + 1.0033548378 * {iso_expr} / tg$charge
  mzr <- getMzRanges(mzs, tg$resolution, tg$ppm)
  rtr <- c(tg$rt_left, tg$rt_right)
  EICs <- lapply(files, function(f) {{
    raw <- LoadData(f)
    getMzEICs(raw, mzr, rtr, baseline = FALSE, smooth = FALSE)
  }})
  names(EICs) <- getSampleName(files)
  peaks1 <- getIsotopicPeaks(EICs[[1]], SNR.Th = tg$snr, peakScaleRange = tg$scale,
                             peakThr = if (tg$height > 0) tg$height else NULL,
                             theoretical = if (!is.null(theoretical)) as.numeric(theoretical[, "abundance"]) else NULL,
                             fineness = tg$fineness)
  if (is.null(peaks1) || nrow(peaks1$PeakInfo) == 0) {{
    res_summary[[length(res_summary) + 1]] <- data.frame(
      target = tg$name, isotopologue_count = 0L, matched_peak_count = 0L,
      peak_area_sum = 0, peak_selection = NA_character_,
      selected_peak_index = NA_integer_, stringsAsFactors = FALSE)
    next
  }}
  # TarMet selects the strongest candidate peak: similarity when a theoretical
  # isotope pattern is available, otherwise summed isotopologue peak area.
  similarity_metric <- peaks1$PeakInfo$Similarity
  if (!any(is.finite(similarity_metric))) similarity_metric <- colSums(peaks1$PeakArea, na.rm = TRUE)
  if (any(is.finite(peaks1$PeakInfo$Similarity))) {{
    selected_peak <- which.max(ifelse(is.finite(similarity_metric), similarity_metric, -Inf))
    peak_selection <- "which.max(Similarity)"
  }} else {{
    selected_peak <- which.max(ifelse(is.finite(similarity_metric), similarity_metric, -Inf))
    peak_selection <- "which.max(PeakArea)"
  }}
  aligned <- getAlignedEICs(EICs, 1, tg$shift, tg$segment, align = TRUE)
  peak_count <- 0L
  peak_area_sum <- 0
  for (p in selected_peak) {{
    rtL <- peaks1$PeakInfo$Start[p]
    rtR <- peaks1$PeakInfo$End[p]
    areas <- getQuantifiedResult(aligned, rtL, rtR)
    for (iso in seq_len(nrow(areas))) {{
      row <- data.frame(target = tg$name, isotopologue_idx = iso - 1L,
                        rt_position = peaks1$PeakInfo$Position[p],
                        rt_start = rtL, rt_end = rtR,
                        similarity = peaks1$PeakInfo$Similarity[p], pattern_mode = pattern_mode,
                        peak_selection = peak_selection,
                        stringsAsFactors = FALSE)
      for (s in seq_len(ncol(areas))) {{
        row[[paste0("area_", names(aligned)[s])]] <- areas[iso, s]
      }}
      res_peaks[[length(res_peaks) + 1]] <- row
      peak_count <- peak_count + 1L
    }}
    peak_area_sum <- peak_area_sum + sum(areas, na.rm = TRUE)
  }}
  res_summary[[length(res_summary) + 1]] <- data.frame(
    target = tg$name, isotopologue_count = nrow(areas),
    matched_peak_count = peak_count, peak_area_sum = peak_area_sum,
    peak_selection = peak_selection, selected_peak_index = selected_peak,
    stringsAsFactors = FALSE)
}}
if (length(res_peaks) > 0) {{
  peaks_df <- do.call(rbind, res_peaks)
}} else {{
  peaks_df <- data.frame(target = character(0), isotopologue_idx = integer(0),
                         rt_position = numeric(0), rt_start = numeric(0),
                         rt_end = numeric(0), similarity = numeric(0),
                         pattern_mode = character(0), peak_selection = character(0),
                         stringsAsFactors = FALSE)
}}
summary_df <- do.call(rbind, res_summary)
write.csv(peaks_df, file.path(outdir, "tarmet_r_peaks.csv"), row.names = FALSE)
write.csv(summary_df, file.path(outdir, "tarmet_r_summary.csv"), row.names = FALSE)
'''
    return _TARMET_R_FUNCTIONS + "\n" + main


def _parse_tarmet_r_output(output_dir: str, target_list) -> tuple[dict[str, Any], dict[str, Any]]:
    """读回 tarmet_r_peaks.csv / tarmet_r_summary.csv，按 target 分组返回两个 dict。"""
    import os

    import pandas as pd

    peaks_path = os.path.join(output_dir, "tarmet_r_peaks.csv")
    summary_path = os.path.join(output_dir, "tarmet_r_summary.csv")
    peaks_df = pd.read_csv(peaks_path)
    summary_df = pd.read_csv(summary_path)
    names = [t["name"] for t in target_list]
    peaks_by_target = {name: peaks_df[peaks_df["target"] == name] for name in names}
    summary_by_target = {name: summary_df[summary_df["target"] == name] for name in names}
    return peaks_by_target, summary_by_target


def _finalize_tarmet_r_result(input_dir: str, output_dir: str, target_list,
                              summary_by_target, mz_tol_ppm: float, rt_tol: float,
                              raw_file_count: int | None = None,
                              r_status: dict[str, Any] | None = None) -> None:
    """汇总 R 定量结果，写 isotope_identification_tarmet_result.csv 与 summary。

    若存在 feature 表且能匹配，则在特征表基础上补 tarmet_target/tarmet_mz_error_ppm/
    tarmet_rt_error_s 列及 R 面积列（r_isotopologue_count/r_matched_peak_count/r_peak_area_sum）；
    否则独立输出 R 汇总。
    """
    import os

    import numpy as np
    import pandas as pd

    rows = []
    for t in target_list:
        s = summary_by_target.get(t["name"])
        if s is not None and len(s) > 0:
            rows.append(s.iloc[0].to_dict())
    r_summary_df = pd.DataFrame(rows) if rows else pd.DataFrame(
        columns=["target", "isotopologue_count", "matched_peak_count", "peak_area_sum"]
    )
    meta: dict[str, tuple[Any, Any, Any, Any, Any, Any]] = {}
    for t in target_list:
        s = summary_by_target.get(t["name"])
        if s is not None and len(s) > 0:
            meta[t["name"]] = (
                s.iloc[0]["isotopologue_count"], s.iloc[0]["matched_peak_count"], s.iloc[0]["peak_area_sum"],
                s.iloc[0].get("pattern_mode", "direct_mz"), s.iloc[0].get("peak_selection", ""),
                s.iloc[0].get("selected_peak_index", np.nan),
            )

    try:
        df, _sample_cols, _input_path = _read_feature_table(input_dir)
    except (FileNotFoundError, ValueError):
        df = None

    if df is not None:
        best_name, best_ppm, best_rt_err = _match_targets_to_features(df, target_list, mz_tol_ppm, rt_tol)
        df["tarmet_target"] = best_name
        df["tarmet_mz_error_ppm"] = best_ppm
        df["tarmet_rt_error_s"] = best_rt_err
        r_counts: list[Any] = []
        r_peaks: list[Any] = []
        r_areas: list[Any] = []
        r_pattern_modes: list[Any] = []
        r_peak_selections: list[Any] = []
        r_selected_peaks: list[Any] = []
        for name in df["tarmet_target"]:
            if name:
                r_counts.append(meta[name][0])
                r_peaks.append(meta[name][1])
                r_areas.append(meta[name][2])
                r_pattern_modes.append(meta[name][3])
                r_peak_selections.append(meta[name][4])
                r_selected_peaks.append(meta[name][5])
            else:
                r_counts.append(np.nan)
                r_peaks.append(np.nan)
                r_areas.append(np.nan)
                r_pattern_modes.append("")
                r_peak_selections.append("")
                r_selected_peaks.append(np.nan)
        df["r_isotopologue_count"] = r_counts
        df["r_matched_peak_count"] = r_peaks
        df["r_peak_area_sum"] = r_areas
        df["r_pattern_mode"] = r_pattern_modes
        df["r_peak_selection"] = r_peak_selections
        df["r_selected_peak_index"] = r_selected_peaks
        result_df = df
    else:
        result_df = r_summary_df.copy()
        result_df["tarmet_target"] = result_df["target"]
        result_df["tarmet_mz_error_ppm"] = np.nan
        result_df["tarmet_rt_error_s"] = np.nan

    status = r_status or {
        "attempted": True, "python_degraded": False, "returncode": 0,
        "reason": "", "mode": "official_tarmet_r",
    }
    result_df["python_degraded"] = bool(status.get("python_degraded", False))
    result_df["r_returncode"] = status.get("returncode", 0)
    result_df["r_failure_reason"] = status.get("reason", "")
    result_df["analysis_mode"] = status.get("mode", "official_tarmet_r")

    result_path = os.path.join(output_dir, "isotope_identification_tarmet_result.csv")
    result_df.to_csv(result_path, index=False)
    n_match = (
        int((result_df["tarmet_target"].notna()
             & result_df["tarmet_target"].astype(str).str.strip().ne("")).sum())
        if "tarmet_target" in result_df else 0
    )
    summary = [
        "TARMET targeted feature annotation summary (R 主路径)",
        "=" * 50,
        f"Mode: R (官方 TarMet 算法), targets: {len(target_list)}, raw MS files: {raw_file_count if raw_file_count is not None else len(_find_raw_ms_files(input_dir))}",
        f"Targets quantified: {len(meta)}",
        f"Matched features (feature table): {n_match}",
        f"analysis mode: {status.get('mode', 'official_tarmet_r')}",
        f"R attempted: {bool(status.get('attempted', True))}",
        f"R returncode: {status.get('returncode', 0)}",
        f"R failure reason: {status.get('reason', '')}",
        f"mz_tol_ppm: {mz_tol_ppm}, rt_tol: {rt_tol} s",
        f"Output: {result_path}",
    ]
    with open(os.path.join(output_dir, "isotope_identification_tarmet_summary.txt"), "w") as f:
        f.write("\n".join(summary))
    print("\n[TARMET] targeted feature annotation complete (R 主路径)")
    print(f"  quantified {len(meta)} targets from raw MS files")


def _tarmet_r_main(input_dir: str, output_dir: str, target_list, raw_files: list[str],
                   mz_tol_ppm: float, rt_tol: float, charge: int, resolution: float,
                   mode: str, max_iso: int = 4,
                   r_status: dict[str, Any] | None = None) -> tuple[bool, str]:
    """TarMet R 主路径：官方算法对原始 MS 数据做靶向同位素定量。

    返回 (success, reason)：success 表示 R 定量是否成功；失败时 reason 记录失败原因
    （供外层日志与优雅回退使用），成功时 reason 为空字符串。
    """
    import os

    os.makedirs(output_dir, exist_ok=True)
    params = {
        "output_dir": output_dir,
        "mz_tol_ppm": mz_tol_ppm,
        "rt_tol": rt_tol,
        "charge": charge,
        "resolution": resolution,
        "mode": mode,
        "max_iso": max_iso,
        "scale": 5,
        "height": 0,
        "snr": 4,
        "fineness": "Medium",
        "shift": 20,
        "segment": 20,
        "threshold": 0.01,
    }
    status = r_status if r_status is not None else {}
    status.update({"attempted": True, "python_degraded": False, "returncode": None,
                   "reason": "", "stderr": "", "mode": "official_tarmet_r"})
    r_script = _build_tarmet_r_script(raw_files, target_list, params)
    proc = _run_r_script(r_script)
    if proc is None:
        reason = "Rscript 不可用"
        status["reason"] = reason
        print(f"  [TARMET] {reason}，回退 Python")
        return False, reason
    status["returncode"] = int(proc.returncode)
    status["stderr"] = (proc.stderr or "")[-4000:]
    if proc.returncode == _R_MISSING_EXIT:
        reason = "官方 R 包缺失（mzR/MassSpecWavelet/enviPat/Matrix）"
        status["reason"] = reason
        print(f"  [TARMET] {reason}，回退 Python")
        return False, reason
    if proc.returncode != 0:
        reason = f"R 脚本执行失败 (code={proc.returncode}):\n{proc.stderr[-1500:]}"
        status["reason"] = reason
        print(f"  [TARMET] {reason}")
        return False, reason
    summary_path = os.path.join(output_dir, "tarmet_r_summary.csv")
    if not os.path.isfile(summary_path):
        reason = "R 执行未生成 tarmet_r_summary.csv"
        status["reason"] = reason
        print(f"  [TARMET] {reason}，回退 Python")
        return False, reason
    try:
        _peaks_by_target, summary_by_target = _parse_tarmet_r_output(output_dir, target_list)
    except Exception as exc:  # noqa: BLE001
        reason = f"R 输出解析失败: {type(exc).__name__}: {exc}"
        status["reason"] = reason
        print(f"  [TARMET] {reason}，回退 Python")
        return False, reason
    _finalize_tarmet_r_result(input_dir, output_dir, target_list, summary_by_target, mz_tol_ppm, rt_tol,
                              raw_file_count=len(raw_files), r_status=status)
    return True, ""


def _tarmet_python_fallback(input_dir: str, output_dir: str, target_list,
                            mz_tol_ppm: float, rt_tol: float,
                            r_fail_reason: str = "",
                            raw_file_count: int = 0,
                            r_status: dict[str, Any] | None = None) -> None:
    """Python 回退：在特征表中按 mz/rt 窗口匹配目标（R 不可用/无原始 MS 数据/ R 路径失败时）。

    r_fail_reason：R 主路径失败原因（如有），写入 summary 供诊断。
    """
    import os

    df, _sample_cols, input_path = _read_feature_table(input_dir)
    os.makedirs(output_dir, exist_ok=True)
    best_name, best_ppm, best_rt_err = _match_targets_to_features(df, target_list, mz_tol_ppm, rt_tol)
    df["tarmet_target"] = best_name
    df["tarmet_mz_error_ppm"] = best_ppm
    df["tarmet_rt_error_s"] = best_rt_err
    status = r_status or {
        "attempted": bool(r_fail_reason), "python_degraded": True,
        "returncode": None, "reason": r_fail_reason, "mode": "python_fallback",
    }
    df["python_degraded"] = True
    df["r_returncode"] = status.get("returncode")
    df["r_failure_reason"] = status.get("reason", r_fail_reason)
    df["analysis_mode"] = status.get("mode", "python_fallback")

    result_path = os.path.join(output_dir, "isotope_identification_tarmet_result.csv")
    df.to_csv(result_path, index=False)
    n_match = int((df["tarmet_target"].notna()
                   & df["tarmet_target"].astype(str).str.strip().ne("")).sum())
    summary = [
        "TARMET targeted feature annotation summary (Python 回退)",
        "=" * 50,
        f"Input: {input_path}",
        f"Features: {len(df)}",
        f"Targets: {len(target_list)}",
        f"Matched features: {n_match}",
        f"raw MS files: {int(raw_file_count)}",
        f"analysis mode: {status.get('mode', 'python_fallback')}",
        f"R attempted: {bool(status.get('attempted', bool(r_fail_reason)))}",
        f"R returncode: {status.get('returncode')}",
        f"R failure reason: {status.get('reason', r_fail_reason)}",
        f"mz_tol_ppm: {mz_tol_ppm}, rt_tol: {rt_tol} s",
        f"Output: {result_path}",
    ]
    if status.get("reason", r_fail_reason):
        summary.append(f"Note: R 主路径失败后回退 —— {status.get('reason', r_fail_reason)}")
    with open(os.path.join(output_dir, "isotope_identification_tarmet_summary.txt"), "w") as f:
        f.write("\n".join(summary))

    print("\n[TARMET] targeted feature annotation complete (Python 回退)")
    print(f"  {n_match}/{len(df)} features matched to targets")
    return None


def _tarmet_r_failure_output(input_dir: str, output_dir: str, target_list,
                             r_fail_reason: str, fb_error: Exception,
                             raw_file_count: int = 0,
                             r_status: dict[str, Any] | None = None) -> None:
    """R 主路径失败且 input_dir 无特征表可回退时的优雅降级：写结果 CSV（空匹配）+ 失败原因 summary。

    避免抛 FileNotFoundError 中断整个流程；下游仍可读到 isotope_identification_tarmet_result.csv。
    """
    import os

    import numpy as np
    import pandas as pd

    os.makedirs(output_dir, exist_ok=True)
    rows = [{"target": t["name"], "mz": float(t["mz"])} for t in target_list]
    result_df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["target", "mz"])
    result_df["tarmet_target"] = ""
    result_df["tarmet_mz_error_ppm"] = np.nan
    result_df["tarmet_rt_error_s"] = np.nan
    status = r_status or {
        "attempted": bool(r_fail_reason), "python_degraded": True,
        "returncode": None, "reason": r_fail_reason,
        "mode": "python_fallback_unavailable",
    }
    result_df["python_degraded"] = True
    result_df["r_returncode"] = status.get("returncode")
    result_df["r_failure_reason"] = status.get("reason", r_fail_reason)
    result_df["analysis_mode"] = status.get("mode", "python_fallback_unavailable")
    result_path = os.path.join(output_dir, "isotope_identification_tarmet_result.csv")
    result_df.to_csv(result_path, index=False)
    summary = [
        "TARMET targeted feature annotation summary (R 失败 + 无特征表回退)",
        "=" * 50,
        f"Targets: {len(target_list)}",
        f"raw MS files: {int(raw_file_count)}",
        f"analysis mode: {status.get('mode', 'python_fallback_unavailable')}",
        f"R attempted: {bool(status.get('attempted', bool(r_fail_reason)))}",
        f"R returncode: {status.get('returncode')}",
        f"R 主路径原因: {r_fail_reason or '(R 未触发)'}",
        f"Python 回退失败: {type(fb_error).__name__}: {fb_error}",
        "Note: R 主路径无定量结果，且 input_dir 无 feature_table.csv 可回退。请提供特征表或修复 R 路径。",
        f"Output: {result_path}",
    ]
    with open(os.path.join(output_dir, "isotope_identification_tarmet_summary.txt"), "w") as f:
        f.write("\n".join(summary))
    print(f"\n[TARMET] R 主路径失败且无特征表可回退（{type(fb_error).__name__}），产出失败原因 summary")


def isotope_identification_tarmet_impl(
    input_dir: str,
    output_dir: str,
    targets: list | None = None,
    targets_csv: str = "targets.csv",
    mz_tol_ppm: float = 10.0,
    rt_tol: float = 30.0,
    raw_data_dir: str = "",
    mode: str = "targeted",
    charge: int = 1,
    resolution: float = 50000.0,
    max_iso: int = 4,
):
    """TARMET 靶向特征提取/注释（R 优先 + Python 回退）。

    R 主路径触发条件（全部满足）：Rscript 可用 && 能找到原始 MS 文件（raw_data_dir 非空用之，
    否则 input_dir 下 *.mzML/*.mzXML/*.cdf）&& 至少解析出 1 个含 mz 的 target。
    满足时用官方 TarMet R 算法做靶向同位素定量（tarmet_r_peaks.csv / tarmet_r_summary.csv）；
    否则回退 Python 特征表匹配（输出列：tarmet_target, tarmet_mz_error_ppm, tarmet_rt_error_s）。
    max_iso：R 路径同位素窗口宽度（M0..M(max_iso-1)），默认 4（M0..M3，官方直输模式）；
    可设 6/8 对应 tracer 模式下官方 number 参数概念（如 13C6 全标记 M+6 需 max_iso>=7）。
    R 路径失败时优雅回退 Python；若 input_dir 也无特征表，则产出失败原因 summary 而非抛异常。
    """
    target_list = _resolve_tarmet_targets(input_dir, targets, targets_csv)
    if len(target_list) == 0:
        raise ValueError("No targets resolved; provide targets or a targets csv file.")

    raw_dir = raw_data_dir if raw_data_dir else input_dir
    raw_files = _find_raw_ms_files(raw_dir)
    r_fail_reason = ""
    r_status: dict[str, Any] = {
        "attempted": False, "python_degraded": True, "returncode": None,
        "reason": "", "stderr": "", "mode": "python_fallback",
    }
    r_available = _rscript_available()
    if r_available and len(raw_files) > 0:
        used_r, r_fail_reason = _tarmet_r_main(
            input_dir, output_dir, target_list, raw_files,
            mz_tol_ppm, rt_tol, charge, resolution, mode, max_iso, r_status,
        )
        if used_r:
            return None
    else:
        reasons = []
        if not r_available:
            reasons.append("Rscript 不可用")
        if not raw_files:
            reasons.append("未找到原始 MS 文件")
        r_fail_reason = "R 未触发: " + "；".join(reasons)
        r_status["reason"] = r_fail_reason

    r_status.update({"python_degraded": True, "mode": "python_fallback"})

    try:
        _tarmet_python_fallback(input_dir, output_dir, target_list, mz_tol_ppm, rt_tol,
                                r_fail_reason=r_fail_reason,
                                raw_file_count=len(raw_files), r_status=r_status)
    except (FileNotFoundError, ValueError) as e:
        r_status["mode"] = "python_fallback_unavailable"
        _tarmet_r_failure_output(input_dir, output_dir, target_list, r_fail_reason, e,
                                 raw_file_count=len(raw_files), r_status=r_status)
    return None


# ===================== AssayR：同位素分布分析（R 优先 + Python 回退） =====================
def _resolve_assayr_targets(input_dir: str, mz_tol_ppm: float, rt_tol: float,
                            corr_threshold: float, charge: int) -> list[dict[str, Any]]:
    """解析 AssayR 代谢物 target 列表：targets.csv 优先，否则从特征表多峰簇锚（offset==0）推断。"""
    import os

    import numpy as np
    import pandas as pd

    tc_path = os.path.join(input_dir, "targets.csv")
    if os.path.isfile(tc_path):
        tdf = pd.read_csv(tc_path)
        if "mz" in tdf.columns:
            target_list: list[dict[str, Any]] = []
            for _, row in tdf.iterrows():
                name = (
                    str(row["name"])
                    if "name" in tdf.columns and pd.notna(row.get("name"))
                    else f"mz_{row['mz']}"
                )
                rt = float(row["rt"]) if "rt" in tdf.columns and pd.notna(row.get("rt")) else np.nan
                target_list.append({"name": name, "mz": float(row["mz"]), "rt": rt})
            return target_list

    try:
        df, sample_cols, _input_path = _read_feature_table(input_dir)
    except (FileNotFoundError, ValueError):
        return []
    mz = df["mz"].values.astype(float)
    rt = df["rt_med"].values.astype(float)
    mat = df[sample_cols].values.astype(float)
    mz_tol_da = float(np.median(mz)) * mz_tol_ppm * 1e-6
    _cid, offset = _assign_isotope_clusters(
        mz, rt, mat,
        mass_shift=1.0033548378 / max(int(charge), 1),
        mz_tol=mz_tol_da, rt_tol=rt_tol, corr_threshold=corr_threshold,
    )
    targets: list[dict[str, Any]] = []
    for i in range(len(df)):
        if offset[i] == 0:
            targets.append({
                "name": str(df.iloc[i]["feature_id"]),
                "mz": float(mz[i]),
                "rt": float(rt[i]),
            })
    return targets


def _build_assayr_config(input_dir: str, targets, config_csv: str,
                         params: dict[str, Any]) -> str | None:
    """生成 AssayR 15 列配置 tsv；config_csv 给定且存在则用之，否则从 targets 生成。返回配置路径或 None。"""
    import math
    import os

    import pandas as pd

    if config_csv:
        p = config_csv if os.path.isabs(config_csv) else os.path.join(input_dir, config_csv)
        if os.path.isfile(p):
            _validate_assayr_config(p)
            return p
        return None
    if not targets:
        return None
    os.makedirs(params["output_dir"], exist_ok=True)
    rows = []
    for t in targets:
        rt = t.get("rt")
        if rt is not None and not (isinstance(rt, float) and math.isnan(rt)):
            rt_min = max(0.0, (float(rt) - params["rt_tol"] / 2) / 60.0)
            rt_max = (float(rt) + params["rt_tol"] / 2) / 60.0
            if rt_max <= rt_min:
                rt_max = rt_min + 0.5
        else:
            rt_min, rt_max = 0.0, 1000.0
        rows.append({
            "target": str(t["name"]),
            "name": str(t["name"]),
            "mz": round(float(t["mz"]), 4),
            "ppm": params["mz_tol_ppm"],
            "rt.min": rt_min,
            "rt.max": rt_max,
            "seconds": params.get("seconds", 14),
            "threshold": params.get("threshold", 0),
            "known.alternatives": "TBC",
            "C13": params.get("c13_max", 3),
            "N15": params.get("n15_max", 0),
            "H2": params.get("h2_max", 0),
            "event": 1,
            "interactive": "no",
            "comment": "",
        })
    cols = [
        "target", "name", "mz", "ppm", "rt.min", "rt.max", "seconds", "threshold",
        "known.alternatives", "C13", "N15", "H2", "event", "interactive", "comment",
    ]
    df = pd.DataFrame(rows, columns=cols)
    config_path = os.path.join(params["output_dir"], "assayr_config.tsv")
    df.to_csv(config_path, sep="\t", index=False)
    _validate_assayr_config(config_path)
    return config_path


def _validate_assayr_config(config_path: str) -> None:
    """Validate the AssayR 0.1.5 15-column TSV contract before invoking R."""
    required = [
        "target", "name", "mz", "ppm", "rt.min", "rt.max", "seconds", "threshold",
        "known.alternatives", "C13", "N15", "H2", "event", "interactive", "comment",
    ]
    import pandas as pd

    try:
        config = pd.read_csv(config_path, sep="\t")
    except (FileNotFoundError, pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
        raise ValueError(f"Invalid AssayR config {config_path}: {exc}") from exc
    missing = [col for col in required if col not in config.columns]
    if missing:
        raise ValueError(f"AssayR config missing columns: {missing}")
    if config.empty:
        raise ValueError("AssayR config must contain at least one target row")
    for col in ("mz", "ppm", "rt.min", "rt.max", "seconds", "threshold", "C13", "N15", "H2"):
        values = pd.to_numeric(config[col], errors="coerce")
        if values.isna().any() or (values < 0).any():
            raise ValueError(f"AssayR config column {col!r} must contain non-negative numbers")
    if (config["rt.max"] < config["rt.min"]).any():
        raise ValueError("AssayR config requires rt.max >= rt.min (minutes)")


def _count_assayr_config_targets(config_path: str | None) -> int:
    """Return the number of analyte rows in a user/generated AssayR config."""
    if not config_path:
        return 0
    import pandas as pd

    try:
        config = pd.read_csv(config_path, sep="\t")
    except (FileNotFoundError, pd.errors.EmptyDataError, pd.errors.ParserError):
        return 0
    return int(len(config))


def _build_assayr_r_script(config_path: str, mzml_dir: str, out_dir: str) -> str:
    """生成 AssayR R 主路径脚本：加载官方包 → run.config.tics 抽 XIC → run.config.peaks 峰检测定量。"""
    config_r = config_path.replace("\\", "/")
    mzml_r = mzml_dir.replace("\\", "/")
    out_r = out_dir.replace("\\", "/")
    return f'''\
.libPaths(c(Sys.getenv("R_LIBS_USER"), .libPaths()))
if (!requireNamespace("AssayR", quietly=TRUE)) quit(status={_R_MISSING_EXIT})
suppressMessages(library(AssayR))
setwd("{out_r}")
tics_dir <- run.config.tics(path.to.config.tsv = "{config_r}", path.to.mzMLs = "{mzml_r}")
result <- run.config.peaks(path.to.config.tsv = "{config_r}", path.to.tics = tics_dir,
                           Interactive = FALSE, chrom.pattern = "std|standard",
                           chrom.match.mode = "omit", shorten.col.names = TRUE)
write.csv(result, "result1.csv", row.names = TRUE)
'''


def _assayr_iso_offset(label: str) -> int:
    """从 AssayR 列名解析同位素偏移（C13/N15/H2 重原子数之和，无重原子时返回 0）。"""
    import re

    total = 0
    for pat in (r"-13C-(\d+)", r"-15N-(\d+)", r"-2H-(\d+)"):
        m = re.search(pat, str(label))
        if m:
            total += int(m.group(1))
    return total


def _assayr_sample_name(label: str) -> str:
    """从 AssayR 列名剥离同位素后缀与 m/z 范围残迹，得样本名（best-effort）。

    AssayR 0.1.5 的 shorten.names + sub() 清理后，列名形如：
      M0:  n02_n1-60minutepulse10（M0 尾缀 0 直接粘连）或 n179_05-179_06_0（单文件时带 m/z 范围残迹）
      M≥1: n02_n1-60minutepulse1-13C-1
    仅剥离同位素后缀与官方 M0 标记；保留其余列名主体，避免不同官方列
    因宽泛的 m/z 正则被错误压缩为同一个 sample 名。
    """
    import re

    s = str(label)
    # 1. 剥 M≥1 同位素标记 -(13C|15N|2H)-N
    s = re.sub(r"-(13C|15N|2H)-\d+", "", s)
    # 2. 剥 M0 尾缀 0（与 AssayR 包自身 gsub('...|0$','') 一致）：先剥 -0/.0/_0，再剥裸尾 0
    s = re.sub(r"(?:[-._]0)$", "", s)
    s = re.sub(r"0$", "", s)
    # AssayR 单文件输出可能保留 m/z 范围（例如 n179_05-179_06）；这是
    # 官方列名中唯一可用于区分该列的主体，不能再用宽泛正则删除。
    return s.rstrip("._-")


def _parse_assayr_r_output(out_dir: str, target_list) -> Any:
    """读回 AssayR result1.csv（行=代谢物+peakN，列=样本-isotopologue），
    转长表（metabolite, peak, isotopologue, sample, area），写 assayr_area_matrix.csv，返回长表。"""
    import os

    import pandas as pd

    result_path = os.path.join(out_dir, "result1.csv")
    empty_cols = ["metabolite_peak", "sample_iso", "area", "metabolite", "peak", "isotopologue", "sample"]
    try:
        df = pd.read_csv(result_path, index_col=0)
    except (pd.errors.EmptyDataError, FileNotFoundError):
        empty = pd.DataFrame(columns=empty_cols)
        empty.to_csv(os.path.join(out_dir, "assayr_area_matrix.csv"), index=False)
        return empty
    if df.empty:
        empty = pd.DataFrame(columns=empty_cols)
        empty.to_csv(os.path.join(out_dir, "assayr_area_matrix.csv"), index=False)
        return empty
    df = df.reset_index()
    first = df.columns[0]
    df = df.rename(columns={first: "metabolite_peak"})
    sample_iso_cols = [c for c in df.columns if c != "metabolite_peak"]
    if not sample_iso_cols:
        empty = pd.DataFrame(columns=empty_cols)
        empty.to_csv(os.path.join(out_dir, "assayr_area_matrix.csv"), index=False)
        return empty
    long = pd.melt(
        df, id_vars=["metabolite_peak"], value_vars=sample_iso_cols,
        var_name="sample_iso", value_name="area",
    )
    parts = long["metabolite_peak"].astype(str).str.rsplit(n=1, expand=True)
    long["metabolite"] = parts[0].fillna("")
    long["peak"] = parts[1].fillna("") if parts.shape[1] > 1 else ""
    long["isotopologue"] = long["sample_iso"].map(_assayr_iso_offset)
    long["sample"] = long["sample_iso"].map(_assayr_sample_name)
    long["area"] = pd.to_numeric(long["area"], errors="coerce")
    long = long[long["area"].notna()]
    out_path = os.path.join(out_dir, "assayr_area_matrix.csv")
    long.to_csv(out_path, index=False)
    return long


def _finalize_assayr_r_result(output_dir: str, targets, area_long, params: dict[str, Any]) -> None:
    """按代谢物和 AssayR peak 聚合 R 面积，聚合全部 isotopologue（M0..M(max_iso-1)，max_iso=c13_max+n15_max+h2_max），
    输出每个 isotopologue 的面积/丰度 + M0/M1/M2 占比 + 碳数估计/M1_excess（p=0.0111），
    写 isotope_identification_assayr_result.csv 与 summary。"""
    import os

    import numpy as np
    import pandas as pd

    p13c = 0.0111
    max_iso = int(params["c13_max"]) + int(params["n15_max"]) + int(params["h2_max"])
    records = []
    samples = sorted(area_long["sample"].unique()) if len(area_long) > 0 else []
    if len(area_long) > 0:
        group_keys = area_long[["metabolite", "peak"]].drop_duplicates().sort_values(["metabolite", "peak"])
    else:
        group_keys = pd.DataFrame(columns=["metabolite", "peak"])
    for cid, row_key in enumerate(group_keys.itertuples(index=False), start=1):
        metab, peak = row_key.metabolite, row_key.peak
        sub = area_long[(area_long["metabolite"] == metab) & (area_long["peak"] == peak)]
        per_iso = sub.groupby("isotopologue")["area"].sum()
        if len(per_iso) == 0:
            continue
        total = float(per_iso.sum())
        # 有效上限：max_iso 与数据实际出现的最大 offset 取较大者（config 可能抽到 M3-M6）
        iso_max = max(max_iso, int(per_iso.index.max()))
        m0 = float(per_iso.get(0, 0.0))
        m1 = float(per_iso.get(1, 0.0))
        m2 = float(per_iso.get(2, 0.0))
        f0, f1, f2 = (
            (m0 / total, m1 / total, m2 / total)
            if total > 0 else (0.0, 0.0, 0.0)
        )
        est_c = np.nan
        t1, t2 = 0.0, 0.0
        if m0 > 0 and m1 > 0:
            est_c = min(max((m1 / m0) / p13c, 1.0), 300.0)
            n_i = int(round(est_c))
            t1 = n_i * p13c * (1 - p13c) ** (n_i - 1)
            t2 = n_i * (n_i - 1) / 2 * p13c ** 2 * (1 - p13c) ** (n_i - 2)
            t0 = (1 - p13c) ** n_i
            tot_t = t0 + t1 + t2
            t1, t2 = t1 / tot_t, t2 / tot_t
        for k in range(0, iso_max + 1):
            area_k = float(per_iso.get(k, 0.0))
            rec = {
                "metabolite": metab,
                "peak": peak,
                "isotope_cluster_id": cid,
                "isotopologue_offset": int(k),
                "isotopologue_area": area_k,
                "isotopologue_frac": area_k / total if total > 0 else 0.0,
                "isotopologue_frac_M0": f0,
                "isotopologue_frac_M1": f1,
                "isotopologue_frac_M2": f2,
                "theoretical_frac_M1": t1,
                "theoretical_frac_M2": t2,
                "est_carbon_count": est_c,
                "M1_excess_frac": max(0.0, f1 - t1),
                "python_degraded": bool(params.get("r_status", {}).get("python_degraded", False)),
                "r_returncode": params.get("r_status", {}).get("returncode"),
                "r_failure_reason": params.get("r_status", {}).get("reason", ""),
                "analysis_mode": params.get("r_status", {}).get("mode", "r"),
            }
            for s in samples:
                val = sub[(sub["sample"] == s) & (sub["isotopologue"] == k)]["area"].sum()
                rec[s] = val
            records.append(rec)
    base_cols = [
        "metabolite", "peak", "isotope_cluster_id", "isotopologue_offset", "isotopologue_area", "isotopologue_frac",
        "isotopologue_frac_M0", "isotopologue_frac_M1", "isotopologue_frac_M2",
        "theoretical_frac_M1", "theoretical_frac_M2", "est_carbon_count", "M1_excess_frac",
        "python_degraded", "r_returncode", "r_failure_reason",
        "analysis_mode",
    ]
    out_df = pd.DataFrame(records) if records else pd.DataFrame(columns=base_cols)
    result_path = os.path.join(output_dir, "isotope_identification_assayr_result.csv")
    out_df.to_csv(result_path, index=False)
    n_metab = int(out_df["metabolite"].nunique()) if len(out_df) > 0 else 0
    observed_iso_max = int(out_df["isotopologue_offset"].max()) if len(out_df) > 0 else max_iso
    summary = [
        "AssayR isotopologue distribution analysis summary (R 主路径)",
        "=" * 50,
        f"Metabolites quantified: {n_metab}",
        f"Peaks quantified: {len(group_keys)}",
        f"Targets configured: {params.get('config_target_count', len(targets))}",
        f"charge: {params['charge']}, mz_tol_ppm: {params['mz_tol_ppm']}, rt_tol: {params['rt_tol']} s",
        f"c13_max: {params['c13_max']}, n15_max: {params['n15_max']}, h2_max: {params['h2_max']}",
        f"Isotopologue range: M0..M{observed_iso_max} (configured max_iso = {max_iso})，全部 isotopologue 面积与丰度已输出",
        "est_carbon_count/M1_excess_frac: natural-abundance heuristic; enriched tracer data require per-isotopologue fractions",
        "RT contract: input rt/rt_tol are seconds; generated AssayR rt.min/rt.max are minutes",
        f"python_degraded: {bool(params.get('r_status', {}).get('python_degraded', False))}",
        f"analysis mode: {params.get('r_status', {}).get('mode', 'r')}",
        f"R returncode: {params.get('r_status', {}).get('returncode', 0)}",
        f"Output: {result_path}",
    ]
    with open(os.path.join(output_dir, "isotope_identification_assayr_summary.txt"), "w") as f:
        f.write("\n".join(summary))
    print("\n[AssayR] isotopologue distribution analysis complete (R 主路径)")
    print(f"  aggregated all isotopologues (M0..M{observed_iso_max}) for {n_metab} metabolites")


def _assayr_r_main(input_dir: str, output_dir: str, config_path: str, mzml_dir: str,
                   targets, params: dict[str, Any]) -> bool:
    """AssayR R 主路径：官方包做稳定同位素示踪定量。成功返回 True，否则返回 False。"""
    import os

    os.makedirs(output_dir, exist_ok=True)
    status = params.setdefault("r_status", {})
    status.update({"attempted": True, "python_degraded": False, "returncode": None,
                   "reason": "", "stderr": "", "mode": "r"})
    r_script = _build_assayr_r_script(config_path, mzml_dir, output_dir)
    proc = _run_r_script(r_script)
    if proc is None:
        status.update({"reason": "Rscript unavailable"})
        print("  [AssayR] Rscript 不可用，回退 Python")
        return False
    status["returncode"] = int(proc.returncode)
    status["stderr"] = (proc.stderr or "")[-4000:]
    if proc.returncode == _R_MISSING_EXIT:
        status.update({"reason": "AssayR package unavailable"})
        print("  [AssayR] 官方 AssayR R 包缺失，回退 Python")
        return False
    if proc.returncode != 0:
        reason = f"R process failed (code={proc.returncode})"
        if status["stderr"]:
            reason += f": {status['stderr'][-1000:]}"
        status.update({"reason": reason})
        print(f"  [AssayR] R 脚本执行失败 (code={proc.returncode}):\n{proc.stderr[-1500:]}")
        return False
    result_path = os.path.join(output_dir, "result1.csv")
    if not os.path.isfile(result_path):
        status.update({"reason": "R process did not create result1.csv"})
        print("  [AssayR] R 执行未生成 result1.csv，回退 Python")
        return False
    try:
        area_long = _parse_assayr_r_output(output_dir, targets)
    except Exception as exc:  # noqa: BLE001
        status.update({"reason": f"result1.csv parse failed: {type(exc).__name__}: {exc}"})
        print(f"  [AssayR] result1.csv 解析失败，回退 Python: {exc}")
        return False
    _finalize_assayr_r_result(output_dir, targets, area_long, params)
    return True


def _assayr_python_fallback(input_dir: str, output_dir: str, charge: int, mz_tol_ppm: float,
                            rt_tol: float, corr_threshold: float,
                            c13_max: int = 3, n15_max: int = 0, h2_max: int = 0,
                            r_status: dict[str, Any] | None = None,
                            config_target_count: int = 0) -> None:
    """Python 回退：对特征表同位素簇聚合全部 isotopologue（每个特征即一个 isotopologue），
    输出每个同位素体的面积（isotopologue_area）与丰度（isotopologue_frac）+ M0/M1/M2 占比 +
    ^13C 理论分布与 M1 富集度。"""
    import os

    import numpy as np
    import pandas as pd

    df, sample_cols, input_path = _read_feature_table(input_dir)
    os.makedirs(output_dir, exist_ok=True)

    mz = df["mz"].values.astype(float)
    rt = df["rt_med"].values.astype(float)
    mat = df[sample_cols].values.astype(float)
    mass_shift = 1.00335 / max(int(charge), 1)
    mz_tol_da = float(np.median(mz)) * mz_tol_ppm * 1e-6
    cluster_id, offset = _assign_isotope_clusters(
        mz, rt, mat,
        mass_shift=mass_shift,
        mz_tol=mz_tol_da,
        rt_tol=rt_tol,
        corr_threshold=corr_threshold,
    )
    df["isotope_cluster_id"] = cluster_id
    df["isotopologue_offset"] = offset

    n = len(df)
    frac_M0 = np.zeros(n)
    frac_M1 = np.zeros(n)
    frac_M2 = np.zeros(n)
    theo_M1 = np.zeros(n)
    theo_M2 = np.zeros(n)
    nC = np.full(n, np.nan)
    excess_M1 = np.zeros(n)
    iso_area = np.zeros(n)
    iso_frac = np.zeros(n)

    p13c = 0.0111
    for cid in np.unique(cluster_id):
        idx = np.where(cluster_id == cid)[0]
        off_mean = {}
        for ii, o in zip(idx, offset[idx]):
            off_mean[int(o)] = float(np.nanmean(mat[ii]))
        # 全 isotopologue 聚合：分母为该簇全部成员强度
        total = sum(off_mean.values())
        if total <= 0:
            continue
        m0 = off_mean.get(0, 0.0)
        m1 = off_mean.get(1, 0.0)
        m2 = off_mean.get(2, 0.0)
        f0, f1, f2 = m0 / total, m1 / total, m2 / total
        est_c = np.nan
        t1, t2 = 0.0, 0.0
        if m0 > 0 and m1 > 0:
            est_c = min(max((m1 / m0) / p13c, 1.0), 300.0)
            n_i = int(round(est_c))
            t1 = n_i * p13c * (1 - p13c) ** (n_i - 1)
            t2 = n_i * (n_i - 1) / 2 * p13c ** 2 * (1 - p13c) ** (n_i - 2)
            t0 = (1 - p13c) ** n_i
            tot_t = t0 + t1 + t2
            t1, t2 = t1 / tot_t, t2 / tot_t
        for ii in idx:
            area_k = float(np.nanmean(mat[ii]))
            frac_M0[ii], frac_M1[ii], frac_M2[ii] = f0, f1, f2
            theo_M1[ii], theo_M2[ii] = t1, t2
            nC[ii] = est_c
            excess_M1[ii] = max(0.0, f1 - t1)
            iso_area[ii] = area_k
            iso_frac[ii] = area_k / total if total > 0 else 0.0

    df["isotopologue_area"] = iso_area
    df["isotopologue_frac"] = iso_frac
    df["isotopologue_frac_M0"] = frac_M0
    df["isotopologue_frac_M1"] = frac_M1
    df["isotopologue_frac_M2"] = frac_M2
    df["theoretical_frac_M1"] = theo_M1
    df["theoretical_frac_M2"] = theo_M2
    df["est_carbon_count"] = nC
    df["M1_excess_frac"] = excess_M1
    status = r_status or {}
    df["python_degraded"] = True
    df["r_returncode"] = status.get("returncode")
    df["r_failure_reason"] = status.get("reason", "")
    df["analysis_mode"] = "python_fallback"

    result_path = os.path.join(output_dir, "isotope_identification_assayr_result.csv")
    df.to_csv(result_path, index=False)
    n_clusters = int(df["isotope_cluster_id"].nunique())
    n_multi = int((pd.Series(cluster_id).value_counts() > 1).sum())
    summary = [
        "AssayR isotopologue distribution analysis summary (Python 回退)",
        "=" * 50,
        f"Input: {input_path}",
        f"Features: {len(df)}",
        f"Isotope clusters: {n_clusters}",
        f"Multi-peak clusters: {n_multi}",
        f"charge: {charge}, mz_tol_ppm: {mz_tol_ppm}, rt_tol: {rt_tol} s",
        f"c13_max: {c13_max}, n15_max: {n15_max}, h2_max: {h2_max}",
        f"Targets configured: {config_target_count}",
        "全部 isotopologue 面积与丰度已输出（isotopologue_area / isotopologue_frac）",
        "est_carbon_count/M1_excess_frac: natural-abundance heuristic; enriched tracer data require per-isotopologue fractions",
        "RT contract: feature-table rt_med/rt_tol are interpreted as seconds in the fallback path",
        "python_degraded: True",
        "analysis mode: python_fallback",
        f"R attempted: {bool(status.get('attempted', False))}",
        f"R returncode: {status.get('returncode')}",
        f"R failure reason: {status.get('reason', '')}",
        f"R stderr: {status.get('stderr', '')}",
        f"Output: {result_path}",
    ]
    with open(os.path.join(output_dir, "isotope_identification_assayr_summary.txt"), "w") as f:
        f.write("\n".join(summary))

    print("\n[AssayR] isotopologue distribution analysis complete (Python 回退)")
    print(f"  aggregated all isotopologues for {len(df)} features")
    return None


def isotope_identification_assayr_impl(
    input_dir: str,
    output_dir: str,
    charge: int = 1,
    mz_tol_ppm: float = 10.0,
    rt_tol: float = 30.0,
    corr_threshold: float = 0.5,
    config_csv: str = "",
    raw_data_dir: str = "",
    c13_max: int = 3,
    n15_max: int = 0,
    h2_max: int = 0,
):
    """AssayR 同位素分布（isotopologue distribution）分析（R 优先 + Python 回退）。

    R 主路径触发条件（全部满足）：Rscript 可用 && rlib_B 中 AssayR 包可用 &&
    有 mzML 文件（raw_data_dir 或 input_dir 下 *.mzML）&& config 可用（config_csv 指定，或能从 targets 生成）。
    满足时用官方 AssayR R 包做稳定同位素示踪定量（result1.csv → assayr_area_matrix.csv），
    并在 Python 端按 c13/n15/h2 上限聚合全部 isotopologue（每个输出 isotopologue_area /
    isotopologue_frac）+ M0/M1/M2 占比 + ^13C 碳数估计与 M1 富集度；
    否则回退 Python 特征表簇计算（同款全 isotopologue 聚合）。
    输出列：isotopologue_area, isotopologue_frac, isotopologue_frac_M0/M1/M2,
    theoretical_frac_M1/M2, est_carbon_count, M1_excess_frac。
    """
    import os

    os.makedirs(output_dir, exist_ok=True)
    mzml_dir = raw_data_dir if raw_data_dir else input_dir
    mzml_files = _find_raw_ms_files(mzml_dir, only_mzml=True)
    targets = _resolve_assayr_targets(input_dir, mz_tol_ppm, rt_tol, corr_threshold, charge)
    params = {
        "output_dir": output_dir,
        "charge": charge,
        "mz_tol_ppm": mz_tol_ppm,
        "rt_tol": rt_tol,
        "corr_threshold": corr_threshold,
        "c13_max": c13_max,
        "n15_max": n15_max,
        "h2_max": h2_max,
        "seconds": 14,
        "threshold": 0,
    }
    config_path = _build_assayr_config(input_dir, targets, config_csv, params)
    params["config_target_count"] = _count_assayr_config_targets(config_path)
    r_status = params["r_status"] = {
        "attempted": False, "python_degraded": False, "returncode": None,
        "reason": "", "stderr": "", "mode": "python_fallback",
    }

    r_available = _rscript_available()
    if r_available and len(mzml_files) > 0 and config_path is not None:
        used_r = _assayr_r_main(input_dir, output_dir, config_path, mzml_dir, targets, params)
        if used_r:
            return None
    else:
        reasons = []
        if not r_available:
            reasons.append("Rscript unavailable")
        if not mzml_files:
            reasons.append("no mzML files")
        if config_path is None:
            reasons.append("no AssayR config")
        r_status["reason"] = "R not attempted: " + "; ".join(reasons)

    _assayr_python_fallback(input_dir, output_dir, charge, mz_tol_ppm, rt_tol, corr_threshold,
                            c13_max=c13_max, n15_max=n15_max, h2_max=h2_max,
                            r_status=r_status, config_target_count=int(params["config_target_count"]))
    return None
