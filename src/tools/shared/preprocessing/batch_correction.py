# step7 批次效应校正：WaveICA / MetNormalizer / MetaboGroupS（官方 R 包优先；失败回退 Python 等价/近似实现）
import os
import shutil
import subprocess
import tempfile

import numpy as np
import pandas as pd

from src.table_contracts import normalize_feature_table, read_table, sample_name
from src.tools._shared import _get_rscript, _r_libpaths_prefix
from src.tools.step6_missing_value_imputation import (
    _MISSING_PRESENCE_BASIS,
    _QC_BASIS_CHOICES,
    _normalize_states,
    _state_observed_frame,
    _validate_basis,
)

# 特征表候选文件名（优先级从高到低，与 step6 一致）
_INPUT_CANDIDATES = [
    "feature_table_filtered_imputed.csv",  # step6 KNN/missForest/BPCA 输出
    "feature_table_lcms_preprocessed.csv",  # step6 SI 前处理输出（不填补）
    "feature_table_redundancy_filtered.csv",
    "feature_table_filtered.csv",
    "camera/feature_table_filtered.csv",
    "feature_table.csv",
]

# 元数据列别名（大小写 / 中英文）
_SAMPLE_COL_ALIASES = ["Sample", "sample", "SampleName", "sample_name", "sampleID", "样本名", "样本"]
_BATCH_COL_ALIASES = ["Batch", "batch", "批次", "batch_id", "BatchID", "BATCH", "Run", "run", "RunID"]
_GROUP_COL_ALIASES = ["Group", "group", "组", "condition", "Condition", "class", "Class"]
_QC_COL_ALIASES = ["is_qc", "is_QC", "Is_QC", "QC", "qc", "SampleType", "sample_type", "type", "Type"]
_INJ_COL_ALIASES = ["injection_order", "Injection_Order", "injectionOrder", "InjectionOrder", "injection", "order", "Order", "run_order", "Sequence"]
_QC_TRUE_VALUES = {"qc", "q", "pool", "quality control", "1", "true"}


# ===================== 输入解析 helper =====================
def _strip_ext(name):
    """去掉样本名的文件后缀（.mzML/.mzXML/.raw/.csv 等），便于元数据匹配。"""
    return sample_name(name)


def _resolve_alias(df, aliases):
    """在 DataFrame 中按候选别名找第一个存在的列名。"""
    for a in aliases:
        if a in df.columns:
            return a
    return None


def _find_input_csv(input_dir):
    """定位特征表 CSV；input_dir 本身是文件时直接用。"""
    if os.path.isfile(input_dir):
        return input_dir
    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"input_dir 不存在: {input_dir}")
    for cand in _INPUT_CANDIDATES:
        p = os.path.join(input_dir, cand)
        if os.path.isfile(p):
            return p
    # 兜底：目录内任意含 feature 的 CSV
    for fn in sorted(os.listdir(input_dir)):
        if fn.lower().endswith(".csv") and "feature" in fn.lower():
            return os.path.join(input_dir, fn)
    raise FileNotFoundError(
        f"{input_dir} 下未找到特征表（尝试: {_INPUT_CANDIDATES}）"
    )


def _load_feature_table(input_file):
    """读取特征表并归一化为 feature_id,mz,rt_med,<样本列>。"""
    df, sample_cols = normalize_feature_table(read_table(input_file))
    renamed = [_strip_ext(c) for c in sample_cols]
    if len(set(renamed)) != len(renamed) or any(
        c in df.columns and c not in sample_cols for c in renamed
    ):
        raise ValueError("样本名去除文件后缀后重复或与属性列冲突")
    df = df.rename(columns=dict(zip(sample_cols, renamed)))
    return df, renamed


def _load_metadata(metadata_csv, sample_cols, batch_column, group_column,
                   qc_column, injection_column, *, acquisition_csv=None):
    """解析样本元数据，返回 dict（meta + 各列名）。"""
    if not os.path.isfile(metadata_csv):
        raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
    meta = pd.read_csv(metadata_csv)
    sample_col = _resolve_alias(meta, _SAMPLE_COL_ALIASES)
    if sample_col is None:
        raise ValueError(
            f"元数据缺少样本名列（尝试: {_SAMPLE_COL_ALIASES}），实际列: {list(meta.columns)}"
        )
    meta = meta.copy()
    meta["_sample"] = meta[sample_col].map(_strip_ext)

    batch_col = batch_column or _resolve_alias(meta, _BATCH_COL_ALIASES)
    group_col = group_column or _resolve_alias(meta, _GROUP_COL_ALIASES)
    qc_col = qc_column or _resolve_alias(meta, _QC_COL_ALIASES)
    inj_col = injection_column or _resolve_alias(meta, _INJ_COL_ALIASES)
    for parameter, column in (("batch_column", batch_col), ("group_column", group_col),
                              ("qc_column", qc_col), ("injection_column", inj_col)):
        if column is not None and column not in meta.columns:
            raise ValueError(f"{parameter} '{column}' 不存在于元数据列: {list(meta.columns)}")

    meta["_batch"] = None
    if batch_col is not None:
        meta["_batch"] = meta[batch_col].astype(str).replace(
            {"nan": None, "NaN": None, "None": None}
        )
    meta["_group"] = None
    if group_col is not None:
        meta["_group"] = meta[group_col].astype(str).replace(
            {"nan": None, "NaN": None, "None": None}
        )
    meta["_is_qc"] = False
    if qc_col is not None:
        def _is_qc(v):
            if pd.isna(v):
                return False
            return str(v).strip().lower() in _QC_TRUE_VALUES
        meta["_is_qc"] = meta[qc_col].map(_is_qc)
    meta["_injection"] = None
    if inj_col is not None:
        meta["_injection"] = pd.to_numeric(meta[inj_col], errors="coerce")
    if acquisition_csv and os.path.isfile(acquisition_csv):
        acquisition = pd.read_csv(acquisition_csv)
        required = {"sample_id", "acquisition_order", "order_status"}
        if not required.issubset(acquisition.columns):
            raise ValueError("Acquisition companion lacks explicit sample/order/status fields")
        acquisition = acquisition.loc[acquisition.order_status.eq("observed_from_timestamp")].copy()
        acquisition["sample_id"] = acquisition.sample_id.map(sample_name)
        acquisition["acquisition_order"] = pd.to_numeric(acquisition.acquisition_order, errors="coerce")
        if not np.isfinite(acquisition.acquisition_order).all():
            raise ValueError("Observed acquisition order contains non-finite values")
        if acquisition.sample_id.duplicated().any() or acquisition.acquisition_order.duplicated().any():
            raise ValueError("Acquisition sample identities or orders are ambiguous")
        order = meta["_sample"].map(acquisition.set_index("sample_id").acquisition_order)
        declared = pd.to_numeric(meta["_injection"], errors="coerce")
        common = declared.notna() & order.notna()
        if (common.sum() >= 2 and
                meta.loc[common].assign(_order=declared[common]).sort_values("_order")["_sample"].tolist()
                != meta.loc[common].assign(_order=order[common]).sort_values("_order")["_sample"].tolist()):
            raise ValueError("Metadata injection order conflicts with measured acquisition order")
        meta["_injection"] = declared.fillna(order)

    meta_sample_examples = list(meta["_sample"].head(10))
    meta = meta[meta["_sample"].isin(set(sample_cols))].copy()
    if len(meta) == 0:
        raise ValueError(
            f"元数据样本与特征表样本无交集。元数据样本例: {meta_sample_examples}"
        )
    return {"meta": meta, "batch_col": batch_col, "group_col": group_col,
            "qc_col": qc_col, "injection_col": inj_col}


def _annotate_samples(sample_cols, meta_info):
    """为每个样本列生成 {sample,batch,group,is_qc,injection,annotated} 记录。"""
    def _group_label(value):
        if value is None or pd.isna(value):
            return None
        label = str(value).strip()
        if label.casefold() in {"", "nan", "none", "<na>", "null"}:
            return None
        return label

    if meta_info is None:
        return [{"sample": s, "batch": None, "group": None, "is_qc": False,
                 "injection": None, "annotated": False} for s in sample_cols]
    meta = meta_info["meta"]
    idx = {s: i for i, s in enumerate(meta["_sample"])}
    out = []
    for s in sample_cols:
        i = idx.get(s)
        if i is None:
            out.append({"sample": s, "batch": None, "group": None, "is_qc": False,
                        "injection": None, "annotated": False})
        else:
            r = meta.iloc[i]
            out.append({"sample": s, "batch": r["_batch"], "group": _group_label(r["_group"]),
                        "is_qc": bool(r["_is_qc"]), "injection": r["_injection"],
                        "annotated": True})
    return out


def _has_multi_batch(samples):
    bs = {s["batch"] for s in samples if s["batch"] is not None}
    return len(bs) >= 2


def _batch_order(samples):
    seen = []
    for s in samples:
        if s["batch"] is not None and s["batch"] not in seen:
            seen.append(s["batch"])
    return seen


# ===================== 算法等价实现（Python，官方 R 包不可用时回退） =====================
def _waveica_python(df, sample_cols, samples, n_components=10, batch_pvalue=0.05, seed=123):
    """WaveICA 近似实现（Python/FastICA）：提取独立成分，去除批次/漂移相关成分后重建。

    官方（dengkuistat/WaveICA，Deng et al. 2019 Anal. Chim. Acta）为 waveslim::modwt
    小波多尺度分解 + unbiased_stICA（JADE 四阶累积量联合对角化）+ 减法重建；本实现为
    **近似实现**：不做小波分解，直接对强度矩阵做一次 sklearn FastICA（FastICA≠官方
    unbiased_stICA/JADE），逐成分用 ANOVA F 检验（无批次时按进样序线性回归，官方 2.0 为
    GAM 平滑 r.sq≥Cutoff，线性回归仅为低配近似）识别批次/漂移相关成分并置零重建；
    log2 变换与 clip≥0 为**非官方外围处理**（官方无 log、无 clip，减法重建），仅为数值
    稳定而保留。有 group 信息时实现官方 t2 保护：与批次显著相关且与 group 也显著相关的
    成分保留不删（避免把生物学差异当批次效应去掉）。官方 R 包可用时优先走 _r_waveica。
    """
    from scipy import stats
    from sklearn.decomposition import FastICA

    X = df[sample_cols].to_numpy(dtype=float)  # features × samples
    Xl = np.log2(X + 1.0)  # 非官方外围处理（见 docstring）
    Xl = np.nan_to_num(Xl, nan=0.0, posinf=0.0, neginf=0.0)
    nan_mask = np.isnan(X)
    n_s = X.shape[1]
    notes = []
    if n_s < 3:
        notes.append("样本数不足（<3），未校正")
        return X.copy(), notes
    Xt = Xl.T  # samples × features
    fvar = Xt.var(axis=0)
    if (fvar < 1e-12).all():
        notes.append("所有特征零方差，未校正")
        return X.copy(), notes
    n_ica = int(max(2, min(n_components, n_s - 1, Xt.shape[1])))
    try:
        ica = FastICA(n_components=n_ica, random_state=seed, max_iter=1000,
                      whiten="unit-variance", tol=1e-4)
        S = ica.fit_transform(Xt)  # samples × n_ica
    except Exception as e:
        notes.append(f"FastICA 失败（{e}），未校正")
        return X.copy(), notes
    flagged = set()
    if _has_multi_batch(samples):
        groups = {b: np.array([i for i in range(n_s) if samples[i]["batch"] == b],
                              dtype=int) for b in _batch_order(samples)}
        for k in range(n_ica):
            try:
                _f, p = stats.f_oneway(*[S[groups[b], k] for b in groups])
            except Exception:
                p = 1.0
            if p < batch_pvalue:
                flagged.add(k)
        notes.append("批次相关成分识别：逐成分 ANOVA F 检验")
        # 官方 group 保护（normFact t2 逻辑）：与 batch 显著相关(p<t) 且与 group
        # 也显著相关(p<t2) 的成分**保留**不删；t2 按官方默认 0.05
        gset = sorted({s["group"] for s in samples if s["group"] is not None})
        if len(gset) >= 2 and flagged:
            gidx = {g: np.array([i for i in range(n_s) if samples[i]["group"] == g],
                                dtype=int) for g in gset}
            if all(len(v) >= 2 for v in gidx.values()):
                keep = set()
                for k in flagged:
                    try:
                        _f, pg = stats.f_oneway(*[S[gidx[g], k] for g in gset])
                    except Exception:
                        pg = 1.0
                    if pg < 0.05:  # 官方 t2=0.05
                        keep.add(k)
                if keep:
                    flagged -= keep
                    notes.append(
                        f"group 保护：与 group 也显著相关(p<0.05)的成分 {sorted(keep)} 保留不删"
                    )
    else:
        # 无批次信息：2.0 思路的低配近似。官方 2.0 用 GAM 平滑 r.sq≥Cutoff(0.1) 判漂移成分，
        # 此处为对进样序的线性回归 p 值（仅注释标注，不做 GAM）
        x = np.array([s["injection"] if s["injection"] is not None else i
                      for i, s in enumerate(samples)], dtype=float)
        for k in range(n_ica):
            try:
                _sl, _it, _r, p, _se = stats.linregress(x, S[:, k])
            except Exception:
                p = 1.0
            if p < batch_pvalue:
                flagged.add(k)
        notes.append("无批次信息：按进样序线性回归识别漂移相关成分（官方 2.0 为 GAM r.sq 阈值，此为近似）")
    if not flagged:
        notes.append("未识别到批次/漂移相关成分，保留原始数据")
        return X.copy(), notes
    S_mod = S.copy()
    S_mod[:, sorted(flagged)] = 0.0
    Xc = ica.inverse_transform(S_mod)  # samples × features
    Xc = np.clip(Xc, 0.0, None)
    X_back = np.clip(np.exp2(Xc) - 1.0, 0.0, None).T  # 转回 features × samples
    X_back[nan_mask] = np.nan
    notes.append(f"去除批次相关独立成分 {sorted(flagged)} 后重建（官方为减法重建，本文置零为近似）")
    return X_back, notes


def _metnormalizer_python(df, sample_cols, samples, svr_c=1.0, svr_gamma=None,
                          seed=123, multiple=5, epsilon=0.1, dimension1=True):
    """MetNormalizer 算法等价（Python/SVR）：原始强度除法校正 y' = y/ypredict。

    官方（Shen et al. 2016, Metabolomics 12:89，DOI 10.1007/s11306-016-0996-5）：
    逐峰以与该峰 Pearson 最相关的 top-multiple 个峰（默认 5；在全体样本上算相关）或
    进样顺序（multiple=1）为自变量，用 **QC 样本**训练 e1071::svm（RBF、C=1、
    epsilon=0.1、gamma=1/n_predictors、scale=TRUE），预测全部样本后做**除法**校正
    y'=y/ypredict（无 log、无减漂移）；dimension1=TRUE（官方默认）时再逐特征乘回
    **原始 QC 中位数**以保持原始强度量级；非正值/NaN/Inf 一律置 0。
    官方 R 包 metNor 可无头调用且本机已装（优先走 _r_metnormalizer）；本实现为 sklearn
    等价近似（sklearn 与 e1071 求解器不同，数值非逐位一致）。**无 QC 时官方不工作**
    （论文无 no-QC 方案）：此处保留脚本自定义的"批次中位数对齐"降级以保持无 QC 数据可用；
    无批次/无进样信息时仅记录不校正。
    """
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVR

    X = df[sample_cols].to_numpy(dtype=float)  # features × samples
    nonfinite = ~np.isfinite(X)
    if nonfinite.any():
        # 官方输入（data.csv）不允许 NA/Inf（checkData 报错）；此处按"非正值→0"惯例填充
        X = np.where(nonfinite, 0.0, X)
        notes = ["输入含 NaN/Inf，按 0 处理（官方输入不允许缺失；输出中对应位置按官方规则置 0）"]
    else:
        notes = []
    n_s = X.shape[1]
    nf = X.shape[0]
    qc_idx = [i for i in range(n_s) if samples[i]["is_qc"]]
    if not qc_idx:
        # 官方要求必有 QC（无 QC 直接失败）；此为脚本自定义降级路径（非官方行为）
        notes.append("无 QC 样本：官方 metNor 不做校正（要求 QC 训练集）；降级为脚本自定义'批次中位数对齐'")
        res = X.copy()
        if _has_multi_batch(samples):
            annotated = [i for i in range(n_s) if samples[i]["batch"] is not None]
            if len(annotated) >= 3:
                ref = np.nanmedian(res[:, annotated], axis=1)
                for b in _batch_order(samples):
                    idx = [i for i in range(n_s) if samples[i]["batch"] == b]
                    if not idx:
                        continue
                    m = np.nanmedian(res[:, idx], axis=1)
                    scale = np.ones_like(m)
                    ok = m > 0
                    scale[ok] = ref[ok] / m[ok]
                    res[:, idx] *= scale[:, None]
                notes.append("按批次逐特征中位数比例对齐（脚本自定义，官方无此分支）")
            else:
                notes.append("标注样本过少，不做校正")
        else:
            notes.append("无批次信息：不做校正（仅记录）")
        return res, notes
    if len(qc_idx) < 3:
        notes.append(f"QC 样本不足 3 个（{len(qc_idx)}），无法训练 SVR；未校正")
        return X.copy(), notes
    # 进样位置坐标（公共工具 multiple=1 已验证真实顺序；helper 保留缺失位置兼容）。
    x = np.array([s["injection"] if s["injection"] is not None else np.nan
                  for s in samples], dtype=float)
    pos = 0.0
    for b in _batch_order(samples):
        idx = [i for i in range(n_s) if samples[i]["batch"] == b]
        if all(samples[i]["injection"] is not None for i in idx):
            for i in idx:
                x[i] = samples[i]["injection"]
        else:
            for k, i in enumerate(idx):
                x[i] = pos + k
        pos += len(idx) + 1.0
    tail = pos
    for i in range(n_s):
        if not np.isfinite(x[i]):
            x[i] = tail
            tail += 1.0
    # 自变量选择：multiple=1 → 进样序；multiple>=2 → top-n 最相关峰（官方在全体样本上算相关）
    multiple = max(1, int(multiple))
    n_pred = 0
    pred_matrix = None  # nf × n_s：每行的自变量取值（multiple>=2 时）
    use_injection = True
    if multiple == 1:
        notes.append("multiple=1：自变量为进样顺序（官方对 mrm 数据的默认）")
    else:
        n_pred = min(multiple, nf - 1)
        if n_pred >= 1:
            use_injection = False
            with np.errstate(invalid="ignore", divide="ignore"):
                corr = np.corrcoef(X)  # 全体样本（rbind(sample,QC)，与官方一致）
            pred_matrix = np.full((nf, n_pred), -1, dtype=int)
            for g in range(nf):
                others = np.argsort(np.abs(corr[g]))[::-1]
                sel = [o for o in others if o != g][:n_pred]
                pred_matrix[g, : len(sel)] = sel if len(sel) else -1
            notes.append(
                f"multiple={multiple}：自变量为与该峰 Pearson 最相关 top-{n_pred} 峰"
                "（官方在全体样本上算相关）"
            )
        else:
            notes.append("特征数不足（<2），回退进样顺序自变量")
    out = X.copy()
    corrected_rows = []
    n_corr = 0
    fit_errors = []
    for g in range(nf):
        y = X[g, qc_idx]
        keep = np.isfinite(y) & (y > 0)
        if int(keep.sum()) < 3:
            continue
        if not use_injection:
            preds = pred_matrix[g]
            preds = preds[preds >= 0]
            if len(preds) < 1:
                continue
            X_train = X[np.ix_(preds, qc_idx)].T  # (n_qc × n_pred)
            X_pred = X[np.ix_(preds, np.arange(n_s))].T  # (n_s × n_pred)
            gp = (svr_gamma if svr_gamma is not None else 1.0 / max(1, len(preds)))
        else:
            X_train = x[qc_idx].reshape(-1, 1)
            X_pred = x.reshape(-1, 1)
            gp = 1.0 if svr_gamma is None else svr_gamma  # e1071 单变量默认 gamma=1
        try:
            # 官方 scale=TRUE 的对应：对自变量/因变量做标准化训练（参考官方 svr_function）
            sx = StandardScaler().fit(X_train[keep])
            sy = StandardScaler().fit(y[keep].reshape(-1, 1))
            model = SVR(kernel="rbf", C=svr_c, epsilon=epsilon, gamma=gp,
                        max_iter=2000, tol=1e-3)
            model.fit(sx.transform(X_train[keep]),
                      sy.transform(y[keep].reshape(-1, 1)).ravel())
            yp = sy.inverse_transform(
                model.predict(sx.transform(X_pred)).reshape(-1, 1)
            ).ravel()
            with np.errstate(invalid="ignore", divide="ignore"):
                ratio = X[g] / yp
                # 官方：NaN/Inf/负值 → 置 0
                ratio = np.where(np.isfinite(ratio) & (ratio >= 0), ratio, 0.0)
            out[g] = ratio
            corrected_rows.append(g)
            n_corr += 1
        except Exception as exc:
            fit_errors.append(str(exc))
            continue
    if n_corr == 0:
        detail = fit_errors[0] if fit_errors else "QC 正值观测不足"
        raise RuntimeError(f"MetNormalizer 未成功校正任何特征：{detail}")
    if dimension1:
        # 官方 dimension1=TRUE：逐特征乘原始 QC 中位数，输出保持原始强度量级
        qc_med = np.nanmedian(X[:, qc_idx], axis=1)
        out[corrected_rows] *= qc_med[corrected_rows, None]
        notes.append("dimension1=TRUE：输出乘回原始 QC 逐峰中位数（官方默认，保持原始强度量级）")
    notes.append(
        f"基于 QC 样本的 SVR 除法校正完成（{n_corr}/{nf} 个特征）；"
        f"SVR 参数：RBF、C={svr_c}、epsilon={epsilon}、"
        f"gamma={'1/n_predictors' if svr_gamma is None else svr_gamma}、StandardScaler 标准化（对应官方 scale=TRUE）"
    )
    notes.append("异常值处理：非正值/NaN/Inf → 置 0（官方行为；不再保留输入 NaN 掩码）")
    return out, notes


def _validate_metnormalizer_input(df, sample_cols, samples, multiple, *, require_nonconstant_qc=False):
    """公共工具不允许以无 QC、未填补数据或虚构进样序宣告校正成功。"""
    qc = [i for i, sample in enumerate(samples) if sample["is_qc"]]
    if len(qc) < 3:
        raise ValueError(f"MetNormalizer QC 样本至少需要 3 个，当前 {len(qc)}；请补齐 QC 元数据")
    missing = [sample["sample"] for sample in samples if not sample["annotated"]]
    if missing:
        raise ValueError(f"MetNormalizer 元数据缺少样本记录: {missing}")
    values = df[sample_cols].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("MetNormalizer 输入含 NaN/Inf；请先完成缺失值填补并检查非有限值")
    if not np.any((values[:, qc] > 0).sum(axis=1) >= 3):
        raise ValueError("MetNormalizer 无可训练特征：每个特征至少需要 3 个正值 QC 观测")
    constant_qc = np.ptp(values[:, qc], axis=1) == 0
    if require_nonconstant_qc and constant_qc.any():
        identities = df.loc[constant_qc, "feature_id"].astype(str).tolist()
        raise ValueError(
            f"MetNormalizer QC 响应恒定（零方差），原生 SVR 无法训练；"
            f"feature_id={identities[:20]}，共 {len(identities)} 个。"
            "插补得到的有限常量不构成 QC 测量证据。请由 A 根据原始 QC 观测选择显式上游过滤，"
            "或说明不采用可选校正的依据；本工具不扰动数值、不静默透传或切换算法。"
        )
    if int(multiple) < 1:
        raise ValueError("MetNormalizer multiple 必须至少为 1")
    if int(multiple) == 1:
        injection = np.array([s["injection"] if s["injection"] is not None else np.nan
                              for s in samples], dtype=float)
        if not np.isfinite(injection).all() or len(np.unique(injection)) != len(injection):
            raise ValueError("MetNormalizer multiple=1 需要所有样本真实、有限且唯一的进样顺序")
    elif len(df) < 2:
        raise ValueError("MetNormalizer multiple>=2 需要至少 2 个特征作为相关峰自变量")


def evaluate_qc_correction(
    frame,
    sample_cols,
    samples=None,
    *,
    feature_ids=None,
    qc_samples=None,
    injection_order=None,
    predictor_count=5,
    svr_c=1.0,
    svr_gamma=None,
    epsilon=0.1,
    states=None,
    qc_measurement_basis="legacy_finite",
    seed=123,
):
    """Leave-one-QC-out 校正评价（Python sklearn SVR 变体，非官方 R 后端）。

    每个 fold 只用其余 QC 训练：predictor 选择、标准化、SVR 拟合、predictor 缺失中位数与
    median baseline 全部仅来自训练 QC；heldout QC 只作为预测输入与残差目标，不参与任何
    学习/筛选/尺度/中位数估计。
    - predictor：predictor_count>=2 时按训练 QC（basis 观测且有限正值）Pearson 相关取 top
      峰并排除目标峰；predictor 是否可用只看其在训练 QC 的观测数，heldout 是否缺失不改变
      predictor 集合。predictor_count==1 且进样序可用时用进样序时间模型（对应 metNor
      multiple=1）。
    - 目标：heldout 真实 detected 且有限正值（states 非 legacy 时按 basis 判定）。
    - heldout predictor 值缺失/未观测时用训练 QC 中位数占位（不改变拟合），不使用 heldout
      自身估计任何统计量。
    - 非法（非有限/<=0）预测不置 0、不计入有效覆盖，单独记为失败；非有限预测记 None（JSON
      null），绝不写 NaN。
    - 返回 records/per_feature/per_qc/overall；不设“每 QC 不恶化”门槛，只输出事实。
    """
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVR

    _validate_basis(qc_measurement_basis, "qc_measurement_basis", _QC_BASIS_CHOICES)
    if int(predictor_count) < 1:
        raise ValueError("predictor_count must be >= 1")
    sample_cols = [str(c) for c in sample_cols]
    df = frame.copy()
    df["feature_id"] = df["feature_id"].astype(str)
    if df["feature_id"].duplicated().any():
        raise ValueError("evaluate_qc_correction 要求 feature_id 唯一")
    if feature_ids is not None:
        order = {str(f): i for i, f in enumerate(feature_ids)}
        df = df[df["feature_id"].isin(set(order))].copy()
        df["__order"] = df["feature_id"].map(order)
        df = df.sort_values("__order").drop(columns="__order")
    feature_order = df["feature_id"].tolist()
    position = {f: i for i, f in enumerate(feature_order)}
    missing_cols = [c for c in sample_cols if c not in df.columns]
    if missing_cols:
        raise ValueError(f"评价矩阵缺少样本列: {missing_cols}")

    inj = {}
    if samples is not None:
        inj.update({str(s["sample"]): s.get("injection") for s in samples})
    if injection_order is not None:
        inj.update({str(k): v for k, v in injection_order.items()})
    resolved_qc = None
    if samples is not None:
        resolved_qc = [str(s["sample"]) for s in samples if s.get("is_qc")]
    if qc_samples is not None:
        resolved_qc = [str(q) for q in qc_samples]
    if resolved_qc is None:
        raise ValueError("evaluate_qc_correction 需要 samples 或 qc_samples 指定 QC")
    qc_set = set(resolved_qc)
    qc_list = [q for q in sample_cols if q in qc_set]

    result = {
        "status": "unavailable",
        "backend": "python_sklearn_svr",
        "implementation_variant": "training_qc_predictors",
        "predictor_source": "training_qc_only",
        "baseline": "training_qc_positive_median_per_fold",
        "qc_measurement_basis": qc_measurement_basis,
        "predictor_count": int(predictor_count),
        "svr_c": float(svr_c),
        "svr_gamma": svr_gamma,
        "epsilon": float(epsilon),
        "n_qc": len(qc_list),
        "qc_samples": qc_list,
        "records": [],
        "folds": [],
        "per_feature": pd.DataFrame(columns=["feature_id"]),
        "per_qc": pd.DataFrame(columns=["fold"]),
        "overall": {},
        "caveats": [
            "python_sklearn_svr 变体不是官方 R metNor 后端，不能称为官方独立评价",
            "少量 QC 的 leave-one-out 方差大，属 limited evidence，不构成外部独立质量保证",
            "不设每 QC 不恶化门槛；采用/不采用由 A 依据完整事实决定",
        ],
    }
    if len(qc_list) < 2:
        result["reason"] = "fewer than two QC samples; leave-one-out not evaluable"
        return result

    X_all = df[sample_cols].to_numpy(dtype=float)
    observed = np.isfinite(X_all)
    if qc_measurement_basis != _MISSING_PRESENCE_BASIS:
        if states is None:
            raise RuntimeError(
                f"qc_measurement_basis={qc_measurement_basis!r} 需要显式 states；"
                "不能用有限值冒认 detected。"
            )
        state_bool = _state_observed_frame(df, sample_cols, states, qc_measurement_basis)
        observed = observed & state_bool.to_numpy()
    col_index = {c: i for i, c in enumerate(sample_cols)}
    # 训练可用单元：basis 判定为观测，且数值有限且为正。相关筛选、predictor 中位数与
    # SVR 拟合只允许使用它；heldout 是否可观测绝不参与 predictor 选择或拟合范围。
    trainable = observed & np.isfinite(X_all) & (X_all > 0)

    records = []
    for held in qc_list:
        train_qc = [q for q in qc_list if q != held]
        train_idx = [col_index[q] for q in train_qc]
        held_idx = col_index[held]
        train_inj = [inj.get(q) for q in train_qc]
        finite_train_inj = [float(v) for v in train_inj
                            if v is not None and np.isfinite(v)]
        held_inj = inj.get(held)
        extrapolation = bool(finite_train_inj) and held_inj is not None and np.isfinite(held_inj) and (
            float(held_inj) < min(finite_train_inj) or float(held_inj) > max(finite_train_inj)
        )
        # 训练 QC 相关矩阵：只使用训练 fold 内 basis 观测且有限正值的单元；
        # heldout 列完全不参与相关计算（避免 heldout 可用性改变 predictor 组合）。
        train_slice = X_all[:, train_idx]
        train_mask = trainable[:, train_idx]
        tf = pd.DataFrame(np.where(train_mask, train_slice, np.nan).T, columns=feature_order)
        with np.errstate(invalid="ignore", divide="ignore"):
            corr = tf.corr(method="pearson", min_periods=3)
        fold_evaluated = 0
        fold_failed = 0
        for gi, feature_id in enumerate(feature_order):
            target_train = X_all[gi, train_idx]
            target_obs = trainable[gi, train_idx]
            y_use = target_train[target_obs]
            held_value = X_all[gi, held_idx]
            # heldout 目标：只有 basis 观测且有限正值才可评价；不填补、不置 0、不计入覆盖。
            held_ok = bool(trainable[gi, held_idx])
            base = {
                "fold": held, "feature_id": feature_id,
                "fit_qc_ids": list(train_qc), "n_fit_qc": len(train_qc),
                "extrapolation": extrapolation,
            }
            if y_use.size < 3:
                base.update({"status": "insufficient_training_qc", "residual": None,
                             "baseline_residual": None, "predictor_ids": []})
                records.append(base); fold_failed += 1
                continue
            if not held_ok:
                base.update({"status": "heldout_not_observed_positive", "residual": None,
                             "baseline_residual": None, "predictor_ids": []})
                records.append(base); fold_failed += 1
                continue
            baseline = float(np.median(y_use))
            base["baseline_prediction"] = baseline
            baseline_residual = float(np.log(held_value / baseline))

            use_injection = (
                int(predictor_count) == 1
                and len(finite_train_inj) == len(train_qc)
                and held_inj is not None and np.isfinite(held_inj)
            )
            if use_injection:
                predictor_ids = ["injection_order"]
                pv = np.array([[float(inj[q])] for q in train_qc])
                test_pred = np.array([[float(held_inj)]])
            else:
                predictor_ids = []
                if feature_id in corr.index:
                    ranked = corr[feature_id].drop(labels=[feature_id], errors="ignore")
                    ranked = ranked[np.isfinite(ranked.to_numpy())].abs().sort_values(ascending=False)
                    predictor_ids = [str(f) for f in ranked.index[:int(predictor_count)]]
                valid_positions = []
                valid_ids = []
                for pid in predictor_ids:
                    pi = position[pid]
                    # predictor 是否可用只取决于训练 QC 的观测事实；heldout 是否缺失不参与选择，
                    # 否则 heldout 可用性会改变 predictor 集合与拟合维度（留出泄漏）。
                    if int(trainable[pi, train_idx].sum()) >= 3:
                        valid_positions.append(pi); valid_ids.append(pid)
                predictor_ids = valid_ids
                if not valid_positions:
                    base.update({"status": "no_valid_predictors", "predictor_ids": [],
                                 "predicted": None, "observed": float(held_value),
                                 "residual": None, "baseline_residual": baseline_residual})
                    records.append(base); fold_failed += 1
                    continue
                pv_full = X_all[np.ix_(valid_positions, train_idx)].T
                pv_obs = trainable[np.ix_(valid_positions, train_idx)].T
                # 训练 QC 上按观测状态+有限正值估计的 predictor 中位数（仅训练范围）。
                pv_full = np.where(pv_obs, pv_full, np.nan)
                median = np.nanmedian(pv_full, axis=0)
                pv = pv_full[target_obs]
                pv = np.where(np.isfinite(pv), pv, median)
                test_pred = X_all[np.ix_(valid_positions, [held_idx])].T
                test_obs = trainable[np.ix_(valid_positions, [held_idx])].T
                # heldout predictor 缺失（NaN/未观测）→ 用训练中位数占位：predictor 集合、
                # scaler 与拟合输入保持不变，仅在预测输入处替换，绝不改动用 heldout 估计的 fit。
                test_pred = np.where(test_obs & np.isfinite(test_pred), test_pred, median)

            try:
                sx = StandardScaler().fit(pv)
                sy = StandardScaler().fit(y_use.reshape(-1, 1))
                model = SVR(
                    kernel="rbf", C=svr_c, epsilon=epsilon,
                    gamma=(svr_gamma if svr_gamma is not None
                           else 1.0 / max(1, len(predictor_ids))),
                    max_iter=2000, tol=1e-3,
                )
                model.fit(sx.transform(pv), sy.transform(y_use.reshape(-1, 1)).ravel())
                predicted = float(sy.inverse_transform(
                    model.predict(sx.transform(test_pred)).reshape(-1, 1)).ravel()[0])
            except Exception as exc:
                base.update({"status": "fit_or_predict_failed", "failure_reason": str(exc),
                             "predictor_ids": predictor_ids, "predicted": None,
                             "observed": float(held_value), "residual": None,
                             "baseline_residual": baseline_residual})
                records.append(base); fold_failed += 1
                continue
            if not np.isfinite(predicted) or predicted <= 0:
                base.update({"status": "nonpositive_or_nonfinite_prediction",
                             "predictor_ids": predictor_ids,
                             # 非有限预测写 JSON null，绝不把 NaN 放进记录。
                             "predicted": (float(predicted) if np.isfinite(predicted) else None),
                             "observed": float(held_value), "residual": None,
                             "baseline_residual": baseline_residual})
                records.append(base); fold_failed += 1
                continue
            base.update({
                "status": "evaluated", "predictor_ids": predictor_ids,
                "predicted": predicted, "observed": float(held_value),
                "residual": float(np.log(held_value / predicted)),
                "baseline_residual": baseline_residual,
            })
            records.append(base); fold_evaluated += 1
        result["folds"].append({
            "heldout_qc": held, "fit_qc_ids": train_qc,
            "n_evaluated": fold_evaluated, "n_failed": fold_failed,
            "extrapolation": extrapolation,
        })

    records_df = pd.DataFrame(records)
    if records_df.empty:
        result["reason"] = "no evaluable records"
        return result
    evaluated = records_df[records_df["status"] == "evaluated"]
    per_feature_rows = []
    for feature_id, group in records_df.groupby("feature_id", sort=False):
        ev = group[group["status"] == "evaluated"]
        base_res = ev["baseline_residual"].astype(float).abs()
        corr_res = ev["residual"].astype(float).abs()
        per_feature_rows.append({
            "feature_id": feature_id,
            "n_folds": int(len(group)),
            "n_evaluated": int(len(ev)),
            "n_failed": int((group["status"] != "evaluated").sum()),
            "median_abs_residual_baseline": float(np.median(base_res)) if len(base_res) else None,
            "median_abs_residual_correction": float(np.median(corr_res)) if len(corr_res) else None,
            "failure_statuses": ";".join(sorted(set(
                group.loc[group["status"] != "evaluated", "status"].astype(str)
            ))),
        })
    per_feature = pd.DataFrame(per_feature_rows)
    per_qc_rows = []
    for held, group in records_df.groupby("fold", sort=False):
        ev = group[group["status"] == "evaluated"]
        per_qc_rows.append({
            "heldout_qc": held,
            "n_evaluated": int(len(ev)),
            "n_failed": int((group["status"] != "evaluated").sum()),
            "median_abs_residual_baseline": (
                float(np.median(ev["baseline_residual"].astype(float).abs())) if len(ev) else None),
            "median_abs_residual_correction": (
                float(np.median(ev["residual"].astype(float).abs())) if len(ev) else None),
        })
    per_qc = pd.DataFrame(per_qc_rows)
    overall = {
        "n_records": int(len(records_df)),
        "n_evaluated": int(len(evaluated)),
        "valid_coverage": float(len(evaluated) / len(records_df)),
        "n_failed": int((records_df["status"] != "evaluated").sum()),
        "n_extrapolated": int(records_df["extrapolation"].sum()),
        "median_abs_residual_baseline": (
            float(np.median(evaluated["baseline_residual"].astype(float).abs()))
            if len(evaluated) else None),
        "median_abs_residual_correction": (
            float(np.median(evaluated["residual"].astype(float).abs()))
            if len(evaluated) else None),
    }
    result.update({
        "records": records,
        "status": "limited" if len(evaluated) else "unavailable",
        "per_feature": per_feature,
        "per_qc": per_qc,
        "overall": overall,
    })
    return result


def _metabogroups_python(df, sample_cols, samples, method="auto", transform="log2",
                         feature_cv_threshold=None, knn_neighbors=5, n_pcs=2,
                         bins=None, seed=123, entropy_csv=None):
    """MetaboGroupS 官方流程（Wang et al. 2018, Anal. Chem. 90:11124-11130）— Python 等价实现。

    官方定位：评估 median / standard / VSN / RUV-random / QC-SVR / EigenMS / QC-RLSC 七种
    归一化方法的在线平台，基于**组熵**（PCA 分数欧氏距离矩阵分箱频率的 James–Stein 收缩熵，
    Eq.2/3）自动选优。本实现按官方流程：预处理（0→NaN、删 NA>50% 特征、KNN 填补、可选
    log2/log/log10/none 变换、可选 CV>阈值删特征）→ 7 方法在变换后数据上各执行一次 →
    每种方法做 prcomp 等价 PCA 得样本分数 → 逐组欧氏距离→分箱→JS 收缩熵（组内熵），
    另算全体样本距离分布的收缩熵作为组间量（论文未给独立组间熵公式，此为本实现候选形式）→
    选优：QC 组存在时用"QC 组熵相对其它组熵的 CV 最小"（Figure 4 落地规则），无 QC 组时用
    "组内熵低 + 组间熵高"（mean(组内熵) − 组间熵 最小）→ 输出最优方法的校正数据
    （回变换到原始强度量级）。论文未详述部分（主成分数、分箱数、PCA 是否标准化、组间熵公式）
    均已按建议假设实现并在注释/摘要标注"论文未详述，本实现假设…"。官方为在线 Shiny 平台，
    无可安装 R 包；QC 依赖方法（QC-SVR/QC-RLSC/EigenMS）无 QC 时跳过并在摘要注明。
    entropy_csv：可选，组熵评估结果另写为独立旁路 CSV（字段 method × 各组成员熵 +
    intergroup_entropy + is_best；与 summary 组熵表同一数据源），不影响 result.csv 契约。
    """
    if method != "auto" and method not in ("median", "standard", "vsn", "ruv_random",
                                           "qc_svr", "eigenms", "qc_rlsc"):
        raise ValueError(
            f"method 不合法: {method}（可选 auto 或 median/standard/vsn/ruv_random/qc_svr/eigenms/qc_rlsc）"
        )
    if transform not in ("log2", "log", "log10", "none"):
        raise ValueError(f"transform 不合法: {transform}（可选 log2/log/log10/none）")

    X = df[sample_cols].to_numpy(dtype=float)  # features × samples
    notes = ["MetaboGroupS 官方流程（7 归一化 + 组熵选优，Python 等价实现；官方为在线平台，无本地 R 包）"]
    groups_all = sorted({s["group"] for s in samples if s["group"] is not None})
    if not groups_all:
        # 无组信息 → 组熵与选优不可用，明确降级提示
        notes.append("无组信息（metadata 无 group 列）：官方组熵选优不可用，按 median 归一化输出（脚本自定义降级）")
        Xp, keep_idx, notes = _mg_preprocess(X, transform, feature_cv_threshold, knn_neighbors, notes)
        Xn = _mg_norm_median(Xp, samples, notes)
        res = _mg_backtransform(np.asarray(Xn, dtype=float), transform)
        full = X.copy()
        full[keep_idx] = res
        notes.append("预处理删除的特征（NA>50%/CV 过滤）在结果中保留原始强度")
        return full, notes

    Xp, keep_idx, notes = _mg_preprocess(X, transform, feature_cv_threshold, knn_neighbors, notes)
    # QC 组判定：QC 样本所属的单一组标签（QC 无组标签时按伪组 "QC" 参与组熵评估，便于
    # 应用"QC 组熵相对其它组熵 CV 最小"主判据——官方 Table 2/Figure 4 中 QC 亦为一组）
    qc_samps = [i for i, s in enumerate(samples) if s["is_qc"]]
    qc_groups = {samples[i]["group"] for i in qc_samps if samples[i]["group"] is not None}
    if qc_samps and not qc_groups:
        groups_all = sorted(set(groups_all + ["QC"]))
        qc_group = "QC"
        notes.append("QC 样本无组标签：按伪组 'QC' 参与组熵评估（假设），QC 熵 CV 主判据可用")
    else:
        qc_group = next(iter(qc_groups)) if len(qc_groups) == 1 else None
        if qc_samps and qc_group is None:
            notes.append("QC 样本分属多个组，无单一 QC 组：QC 熵 CV 主判据不可用，改用组内/组间综合评分")
        elif qc_group is not None:
            notes.append(f"QC 组判定：'{qc_group}'（QC 熵 CV 主判据可用）")
    sample_group = [s["group"] if s["group"] is not None else None for s in samples]
    if qc_group == "QC":
        for i, s in enumerate(samples):
            if sample_group[i] is None and s["is_qc"]:
                sample_group[i] = "QC"

    methods = _MG_METHODS if method == "auto" else [method]
    results, eval_res, skipped = {}, {}, []
    for m in methods:
        fn = {
            "median": _mg_norm_median,
            "standard": _mg_norm_standard,
            "vsn": _mg_norm_vsn,
            "ruv_random": lambda X_, s_, n_: _mg_norm_ruv_random(X_, s_, n_, seed=seed),
            "qc_svr": _mg_norm_qc_svr,
            "eigenms": _mg_norm_eigenms,
            "qc_rlsc": lambda X_, s_, n_: _mg_norm_qc_rlsc(
                X_, s_, n_, transform=transform
            ),
        }[m]
        Xn = fn(Xp, samples, notes)
        if Xn is None:
            skipped.append(m)
            continue
        Xn = np.asarray(Xn, dtype=float)
        eval_res[m] = _mg_group_entropies(Xn, sample_group, groups_all, n_pcs, bins)
        results[m] = Xn
    if skipped:
        notes.append("方法可用性：")
        notes.append(f"  跳过（不可评）: {', '.join(skipped)}")
        notes.append(f"  可评: {', '.join(sorted(results)) or '无'}")
    if not results:
        notes.append("所有指定方法均不可用（QC/组信息不足），输出经预处理的原始数据（回变换）")
        full = X.copy()
        full[keep_idx] = _mg_backtransform(Xp, transform)
        return full, notes

    # 组熵表文本（方法 × 组）
    notes.append("组熵表（方法 × 组内熵 + 组间熵，值越小=组内越聚集）：")
    notes.extend(_mg_entropy_table_lines(eval_res, groups_all))

    if method == "auto":
        best, reason = _mg_select_best(eval_res, qc_group)
        notes.append(f"自动选优（{reason}）→ 最优方法: {best}")
    else:
        best, reason = method, "用户指定方法"
        notes.append(f"指定方法: {method}")
    if entropy_csv and eval_res:
        # 组熵表独立旁路 CSV：与上面 summary 组熵表同一数据源（eval_res），避免两处不一致；
        # is_best 仅标记最终选优出的方法（单方法时即该行）
        _mg_write_entropy_csv(eval_res, groups_all, best, entropy_csv)
        notes.append(f"组熵表独立 CSV: {entropy_csv}（与 result.csv 同目录；"
                     "下游按精确文件名发现输入，不受旁路文件影响；数值与上表同一数据源）")
    Xn_best = results[best]
    res = _mg_backtransform(Xn_best, transform)
    full = X.copy()
    full[keep_idx] = res
    # 论文未详述部分的假设与全部方法的官方出处
    notes.append(
        "论文未详述，本实现假设：主成分数 n_pcs=" + str(n_pcs) + "、PCA 仅中心化（prcomp 等价，不缩放）、"
        "距离分箱默认 Sturges 规则、组间熵采用全体样本 PCA 分数距离分布的收缩熵（候选形式）"
    )
    notes.append(
        "官方出处：median=Delongchamp 2004（10.1089/dna.2004.23.653）；"
        "standard=Boysen 2018（10.1021/acs.analchem.7b04457）；"
        "vsn=Veselkov 2011（10.1021/ac201065j）；"
        "ruv_random=De Livera 2015（10.1021/ac502439y）；"
        "qc_svr=Shen 2016（10.1007/s11306-016-0996-5，即 MetNormalizer 官方方法）；"
        "eigenms=Karpievitch 2014（10.1371/journal.pone.0116221）；"
        "qc_rlsc=Dudzik 2018（10.1016/j.jpba.2017.07.056）"
    )
    notes.append("预处理删除的特征（NA>50%/CV 过滤）在结果中保留原始强度")
    return full, notes


# ============ MetaboGroupS 内部函数（预处理 / 7 方法 / 组熵 / 选优） ============
_MG_METHODS = ["median", "standard", "vsn", "ruv_random", "qc_svr", "eigenms", "qc_rlsc"]


def _mg_preprocess(X, transform, feature_cv_threshold, knn_neighbors, notes):
    """官方预处理管线（论文 p11125-11126）：0→NaN、删 NA 比例>50% 的特征、KNN 填补、
    可选 log 变换、可选 CV>阈值 删特征。返回 (Xp, keep_idx, notes)，keep_idx 为保留特征
    在原始特征表中的行号（用于把校正结果映射回与输入特征数一致的输出）。"""
    from sklearn.impute import KNNImputer

    X = X.astype(float).copy()
    X[X == 0] = np.nan  # 官方：0 值视为缺失
    na_ratio = np.isnan(X).mean(axis=1)
    keep = np.flatnonzero(na_ratio <= 0.5)
    X = X[keep]
    if X.shape[0] == 0:
        raise ValueError("MetaboGroupS 预处理后无剩余特征（全部特征 NA 比例>50%）")
    notes.append(f"预处理：0→NaN；删除 NA 比例>50% 的特征（{X.shape[0]}/{na_ratio.size} 保留）")
    if X.shape[1] >= 2:
        nn = max(1, min(knn_neighbors, X.shape[0] - 1))  # 行=特征，按特征邻近关系填补
        X = KNNImputer(n_neighbors=nn).fit_transform(X)
    else:
        med = np.nanmedian(X, axis=1)
        X = np.where(np.isnan(X), np.nan_to_num(med)[:, None], X)
    notes.append(f"KNN 填补（KNNImputer，n_neighbors={min(knn_neighbors, X.shape[0] - 1)}；论文 ref 35）")
    if transform == "log2":
        X = np.log2(np.maximum(X, 1e-9))  # 截断避免 -inf（≤1e-9 的强度）
        notes.append("变换：log2（论文默认；≤1e-9 截断避免 -inf）")
    elif transform == "log":
        X = np.log(np.maximum(X, 1e-9))
        notes.append("变换：log（自然对数）")
    elif transform == "log10":
        X = np.log10(np.maximum(X, 1e-9))
        notes.append("变换：log10")
    else:
        notes.append("变换：none（不做变换）")
    if feature_cv_threshold is not None:
        # 论文对病例数据按 CV>0.3 删特征（基于 log2 数据）；默认关闭
        mean = np.nanmean(X, axis=1)
        std = np.nanstd(X, axis=1)
        cv = std / np.maximum(np.abs(mean), 1e-12)
        keep2 = np.flatnonzero(cv <= feature_cv_threshold)
        X = X[keep2]
        keep = keep[keep2]
        notes.append(f"CV 过滤：删除 CV>{feature_cv_threshold} 的特征（{X.shape[0]} 保留）")
    notes.append(f"后续 7 方法归一化与组熵均在{transform}变换后的数据上进行（官方 p11126）")
    return X, keep, notes


def _mg_norm_median(X, samples, notes):
    """Median 归一化（Delongchamp et al. 2004, DNA Cell Biol. 23:653，DOI 10.1089/dna.2004.23.653）：
    每样本除以样本中位数；在 log 变换域等价为减去样本中位数（论文未给公式，此为通行形式）。"""
    return X - np.median(X, axis=0, keepdims=True)


def _mg_norm_standard(X, samples, notes):
    """Standard 归一化（Boysen et al. 2018, Anal. Chem. 90:1363，DOI 10.1021/acs.analchem.7b04457）：
    通行形式为每样本 z-score（减均值除标准差；论文未给公式，Boysen 2018 仅为论文所引出处）。"""
    mu = np.mean(X, axis=0, keepdims=True)
    sd = np.std(X, axis=0, keepdims=True)
    sd = np.where(sd < 1e-12, 1.0, sd)
    return (X - mu) / sd


def _mg_norm_vsn(X, samples, notes):
    """VSN 近似实现（Veselkov et al. 2011, Anal. Chem. 83:5864，DOI 10.1021/ac201065j）：
    官方为 R Bioconductor 包 vsn 的 glog 模型（论文未给公式）；本实现为 glog/asinh 近似：
    逐特征估计方差参数 φ 后做 asinh(x/(2√φ)) 变换（标注的近似实现）。"""
    phi = np.var(X, axis=1)
    phi = np.maximum(phi, 1e-12)
    return np.arcsinh(X / (2.0 * np.sqrt(phi)[:, None]))


def _mg_norm_ruv_random(X, samples, notes, seed=123):
    """RUV-random 近似实现（De Livera et al. 2015, Anal. Chem. 87:3606，DOI 10.1021/ac502439y）：
    随机抽取对照特征子集，用 SVD 估计不想要的变异因子，对每个特征回归并扣除因子贡献
    （残差化）。官方为 R RUVnormalize（Bioconductor）；本实现为标注的近似实现。无需 QC。"""
    rng = np.random.default_rng(seed)
    nf = X.shape[0]
    k_controls = min(max(4, int(nf * 0.2)), nf)
    if nf < 2:
        return X.copy()
    controls = rng.choice(nf, size=k_controls, replace=False)
    row_mean = np.nanmean(X, axis=1, keepdims=True)
    C = X - row_mean
    _Uc, _sc, Vtc = np.linalg.svd(C[controls], full_matrices=False)
    k = min(2, Vtc.shape[0])
    if k < 1:
        return X.copy()
    W = Vtc.T[:, :k]  # samples × k
    Xn = C.copy()
    for g in range(nf):
        beta = np.linalg.lstsq(W, C[g], rcond=None)[0]
        Xn[g] = C[g] - W @ beta
    notes.append(f"RUV-random：{k} 个不想要变异因子（随机对照 {k_controls} 特征）已扣除")
    return Xn + row_mean


def _mg_injection(samples):
    """进样坐标向量（缺失进样序按行序续排），返回 length=n_samples 的 float 数组。"""
    x = np.array([s["injection"] if s["injection"] is not None else np.nan
                  for s in samples], dtype=float)
    if np.isnan(x).any():
        nxt = float(np.nanmax(x)) + 1.0 if np.isfinite(x).any() else 1.0
        for i in range(len(x)):
            if np.isnan(x[i]):
                x[i] = nxt
                nxt += 1.0
    return x


def _mg_norm_qc_svr(X, samples, notes):
    """QC-SVR（Shen et al. 2016, Metabolomics 12:89，DOI 10.1007/s11306-016-0996-5；
    即 MetNormalizer 官方方法）：需 QC 与进样序，无 QC 时不可用。以进样序为自变量拟合
    SVR 漂移趋势并逐特征去除（log 变换域减法对应官方原始强度除法 y'=y/ypredict）。"""
    from sklearn.svm import SVR

    qc = [i for i, s in enumerate(samples) if s["is_qc"]]
    if len(qc) < 3:
        notes.append("QC-SVR：QC 样本不足 3 个，跳过（官方需 QC 训练集）")
        return None
    x = _mg_injection(samples)
    xq = x[qc]
    Xn = X.copy()
    n_done = 0
    for g in range(X.shape[0]):
        y = np.asarray(X[g, qc], dtype=float)
        keep = np.isfinite(y)
        if int(keep.sum()) < 3:
            continue
        try:
            # e1071::svm 单自变量默认 gamma=1、C=1、epsilon=0.1（官方 MetNormalizer 默认）
            model = SVR(kernel="rbf", C=1.0, epsilon=0.1, gamma=1.0)
            model.fit(xq[keep].reshape(-1, 1), y[keep])
            trend = model.predict(x.reshape(-1, 1))
            ref = np.median(trend[qc])
            Xn[g] = X[g] - (trend - ref)
            n_done += 1
        except Exception:
            continue
    notes.append(f"QC-SVR：{n_done}/{X.shape[0]} 特征按进样序 SVR 趋势校正（log 域，对应官方除法）")
    return Xn


def _mg_norm_qc_rlsc(X, samples, notes, *, transform="log2"):
    """QC-RLSC（Dudzik et al. 2018, J. Pharm. Biomed. Anal. 147:149，DOI 10.1016/j.jpba.2017.07.056）：
    需 QC 与进样序，无 QC 时不可用。复用 shared.preprocessing 的自然对数域 robust LOWESS 实现，
    校正后恢复到当前变换域。frac=0.67、it=3 是工程设定；本实现不声称与 R 实现数值等价。"""
    from src.tools.shared.preprocessing import fit_qc_rlsc_on_log

    qc = [i for i, s in enumerate(samples) if s["is_qc"]]
    if len(qc) < 3:
        notes.append("QC-RLSC：QC 样本不足 3 个，跳过（官方需 QC）")
        return None
    x = _mg_injection(samples)
    if transform == "log2":
        log_scale = np.log(2.0)
        log_values = (X * log_scale).T
    elif transform == "log":
        log_scale = 1.0
        log_values = X.T
    elif transform == "log10":
        log_scale = np.log(10.0)
        log_values = (X * log_scale).T
    elif transform == "none":
        if not np.isfinite(X).all() or (X <= 0).any():
            notes.append("QC-RLSC：未变换强度含非有限或非正值，无法转为自然对数，跳过")
            return None
        log_scale = None
        log_values = np.log(X).T
    else:
        raise ValueError(f"QC-RLSC 不支持的变换: {transform}")

    frac = 0.67
    try:
        result = fit_qc_rlsc_on_log(
            log_values,
            np.array([bool(sample["is_qc"]) for sample in samples], dtype=bool),
            x,
            frac=frac,
            it=3,
        )
    except ValueError as exc:
        notes.append(f"QC-RLSC：共享校正未执行，{exc}")
        return None

    if log_scale is None:
        corrected = result["corrected_linear"].T
    else:
        corrected = (result["corrected_log"] / log_scale).T
    audit = result["audit"]
    notes.append(
        f"QC-RLSC：{X.shape[0]}/{X.shape[0]} 特征按共享稳健 LOWESS 漂移曲线校正 "
        f"（{transform} 变换域；内部使用自然对数后减趋势、加 QC 趋势中位数；"
        f"frac={frac}，it=3；{audit['variant']}，与 R 实现不声称数值等价）"
    )
    return corrected


def _mg_norm_eigenms(X, samples, notes):
    """EigenMS 近似实现（Karpievitch et al. 2014, PLoS ONE 9:e116221，DOI 10.1371/journal.pone.0116221）：
    官方依赖 QC 与进样序元数据（本实现 DE 判断需要 QC），无 QC 跳过；需≥2 组做关联显著性检验。
    SVD 分解 → 对本征因子做分组关联 ANOVA，未能解释组信号且方差占比≥0.01 的因子视为不想要的
    变异并从数据中扣除（官方为逐代谢物假设检验筛显著本征因子，本实现为标注的近似）。"""
    from scipy import stats

    if not any(s["is_qc"] for s in samples):
        notes.append("EigenMS：无 QC 样本（官方需要 QC 与进样序元数据），跳过")
        return None
    groups = sorted({s["group"] for s in samples if s["group"] is not None})
    if len(groups) < 2:
        notes.append("EigenMS：组信息不足 2 组，跳过")
        return None
    row_mean = np.nanmean(X, axis=1, keepdims=True)
    C = X - row_mean
    U, s, Vt = np.linalg.svd(C, full_matrices=False)
    V = Vt.T  # samples × rank
    n_factors = min(5, V.shape[1])
    var_total = float(np.sum(s ** 2))
    gidx = {g: np.array([i for i, ss in enumerate(samples) if ss["group"] == g], dtype=int)
            for g in groups}
    remove = []
    for k in range(n_factors):
        z = V[:, k]
        try:
            _f, p = stats.f_oneway(*[z[gidx[g]] for g in groups])
        except Exception:
            p = 1.0
        share = (s[k] ** 2) / var_total if var_total > 0 else 0.0
        if p >= 0.05 and share >= 0.01:
            remove.append(k)
    Xn = C.copy()
    for k in remove:
        Xn -= s[k] * np.outer(U[:, k], V[:, k])
    notes.append(f"EigenMS：{len(remove)}/{n_factors} 个本征因子（与组不显著相关）被扣除")
    return Xn + row_mean


def _mg_pca_scores(X, n_pcs):
    """prcomp 等价 PCA（中心化、不缩放；论文未述主成分数，n_pcs 默认 2 为假设），
    返回样本分数矩阵（samples × n_pcs）；样本过少时返回 (空, 0)。"""
    from sklearn.decomposition import PCA

    Xt = X.T  # samples × features
    if Xt.shape[0] < 2:
        return np.zeros((0, Xt.shape[0])), 0
    n_comp = max(1, min(int(n_pcs), Xt.shape[0] - 1, Xt.shape[1]))
    if n_comp < 1:
        return np.zeros((0, Xt.shape[0])), 0
    pca = PCA(n_components=n_comp)
    return pca.fit_transform(Xt), n_comp


def _mg_js_shrink_entropy(counts):
    """James–Stein 收缩熵（Hausser & Strimmer 2009, JMLR 10:1469-1484，ref 37；R 包 entropy
    method="shrink" 的 Python 移植，数值非逐位一致）。counts：各箱计数（可为 0）。"""
    counts = np.asarray(counts, dtype=float)
    n = float(counts.sum())
    if n <= 0:
        return 0.0
    K = counts.size
    p = counts / n
    t = np.full(K, 1.0 / K)  # 均匀目标
    num = float(np.sum((p - t) ** 2))
    den = num + float(np.sum(p * (1.0 - p)) / n)
    lam = 1.0 if den <= 0 else min(1.0, num / den)
    ps = (1.0 - lam) * p + lam * t
    ps = ps[ps > 0]
    return float(-np.sum(ps * np.log(ps)))


def _mg_group_entropies(Xn, sample_group, groups, n_pcs, bins):
    """对单个方法的归一化结果计算组内熵（方法 × 组）与组间熵（候选形式）。
    sample_group：每样本的组标签（含伪组映射，见 _metabogroups_python）。"""
    from scipy.spatial.distance import pdist

    scores, n_used = _mg_pca_scores(Xn, n_pcs)
    if n_used == 0:
        return {"intra": {}, "inter": None}
    intra = {}
    for g in groups:
        idx = np.array([i for i, sg in enumerate(sample_group) if sg == g], dtype=int)
        if len(idx) >= 2:
            d = pdist(scores[idx])
            nb = int(bins) if bins else max(1, int(np.ceil(np.log2(d.size) + 1)))  # Sturges 规则
            cts, _ = np.histogram(d, bins=nb)
            intra[g] = _mg_js_shrink_entropy(cts)
    inter = None
    if len(scores) >= 2:
        d = pdist(scores)
        nb = int(bins) if bins else max(1, int(np.ceil(np.log2(d.size) + 1)))
        cts, _ = np.histogram(d, bins=nb)
        inter = _mg_js_shrink_entropy(cts)
    return {"intra": intra, "inter": inter}


def _mg_write_entropy_csv(eval_res, groups, best, csv_path):
    """组熵评估结果独立 CSV（旁路文件，D23 前缀）：method × 各组成员熵 + intergroup_entropy
    + is_best（0/1，标记自动选优/指定方法选出的行）。数值与 summary 组熵表同一数据源
    （eval_res）且同格式（.3f，"-" 表示缺失），仅多出 method 与 is_best 列。"""
    cols = ["method"] + [str(g) for g in groups] + ["intergroup_entropy", "is_best"]
    rows = []
    for m, ev in eval_res.items():
        row = {"method": m}
        for g in groups:
            h = ev["intra"].get(g)
            row[str(g)] = "-" if h is None else f"{h:.3f}"
        row["intergroup_entropy"] = "-" if ev["inter"] is None else f"{ev['inter']:.3f}"
        row["is_best"] = 1 if m == best else 0
        rows.append(row)
    parent = os.path.dirname(csv_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    pd.DataFrame(rows, columns=cols).to_csv(csv_path, index=False)


def _mg_entropy_table_lines(eval_res, groups):
    """组熵表（方法 × 组）的简洁文本行。"""
    cols = ["方法"] + [str(g) for g in groups] + ["组间熵"]
    width = max(8, max(len(c) for c in cols) + 2)
    lines = ["  ".join(c.ljust(width) for c in cols)]
    for m, ev in eval_res.items():
        row = [m]
        for g in groups:
            h = ev["intra"].get(g)
            row.append("-" if h is None else f"{h:.3f}")
        row.append("-" if ev["inter"] is None else f"{ev['inter']:.3f}")
        lines.append("  ".join(c.ljust(width) for c in row))
    lines.append(
        "注：组内熵 = 组内样本 PCA 分数欧氏距离分箱频率的 James–Stein 收缩熵（Eq.2/3）；"
        "组间熵为候选形式（全体样本距离分布收缩熵）"
    )
    return lines


def _mg_select_best(eval_res, qc_group):
    """按官方选优规则选择最优方法：
    - QC 组存在：QC 组熵相对其它组熵的 CV 最小（Figure 4 落地规则，p11128）；
    - 无 QC 组：组内熵低 + 组间熵高（mean(组内熵) − 组间熵 最小，论文原则）。
    返回 (方法名, 理由)。"""
    scored = []
    for m, ev in eval_res.items():
        intra = ev["intra"]
        if not intra:
            continue
        if qc_group is not None and qc_group in intra and ev["inter"] is not None:
            vals = np.fromiter(intra.values(), dtype=float)
            meanv = float(vals.mean())
            cv = float(vals.std()) / meanv if meanv > 0 else float("inf")
            scored.append((cv, float(np.mean(list(intra.values()))), m))
        else:
            inter = ev["inter"] if ev["inter"] is not None else 0.0
            scored.append((float(np.mean(list(intra.values()))) - inter, 0.0, m))
    if not scored:
        return None, "无可用组熵，无法选优"
    scored.sort(key=lambda t: (t[0], t[1], t[2]))
    best = scored[0][2]
    if qc_group is not None and qc_group in eval_res[best]["intra"]:
        reason = f"QC 组('{qc_group}')熵相对其它组熵的 CV 最小（Figure 4 规则）"
    else:
        reason = "组内熵低 + 组间熵高的综合评分最小（论文原则）"
    return best, reason


def _mg_backtransform(Xn, transform):
    """把变换域的归一化结果回变换到原始强度量级（log2→2^x，log→e^x，log10→10^x，none 原样）。"""
    if transform == "log2":
        return np.power(2.0, Xn)
    if transform == "log":
        return np.exp(Xn)
    if transform == "log10":
        return np.power(10.0, Xn)
    return Xn


# ===================== R 官方路径（包可用时优先；否则回退 Python） =====================
def _r_available(pkg):
    """检查 R 包是否可用（rlib_B 优先）。"""
    try:
        rscript = _get_rscript()
    except Exception:
        return False
    script = f'{_r_libpaths_prefix()}; cat(requireNamespace("{pkg}", quietly=TRUE))'
    try:
        res = subprocess.run([rscript, "-e", script],
                             capture_output=True, text=True, timeout=120)
        return res.returncode == 0 and res.stdout.strip().upper() in ("TRUE", "1")
    except Exception:
        return False


def _run_r(script, timeout=900):
    """运行 R 脚本；前置 conda 编译环境 PATH（rlib_B 包的加载/运行需要，见调研事实 5 节）。"""
    rscript = _get_rscript()
    conda_bin = os.path.dirname(os.path.abspath(rscript))
    env = dict(os.environ)
    env["PATH"] = conda_bin + os.pathsep + env.get("PATH", "")
    with tempfile.NamedTemporaryFile(mode="w", suffix=".R", delete=False) as f:
        f.write(script)
        r_file = f.name
    try:
        return subprocess.run([rscript, r_file], capture_output=True, text=True,
                              timeout=timeout, env=env)
    finally:
        os.unlink(r_file)


def _read_r_waveica_out(csv_path, sample_names):
    """读回 WaveICA R 输出（样本×特征，行名=样本名），返回 features×samples（按 sample_names 顺序）。"""
    if not os.path.isfile(csv_path):
        return None
    try:
        d = pd.read_csv(csv_path, index_col=0)
    except Exception:
        return None
    if any(s not in d.index for s in sample_names):
        return None
    return d.reindex(sample_names).to_numpy(dtype=float).T


def _read_metnor_out(csv_path, sample_cols, n_features):
    """读回 metNor 输出 data_svr_normalization.csv（行=特征，列=name/mz/rt/RSD/样本），
    返回 features×samples（按 sample_cols 顺序）。"""
    if not os.path.isfile(csv_path):
        return None
    try:
        d = pd.read_csv(csv_path)
    except Exception:
        return None
    if len(d) != n_features:
        return None
    if any(s not in d.columns for s in sample_cols):
        return None
    return d[sample_cols].to_numpy(dtype=float)  # 行=特征、列=样本 → features × samples


def _read_metnor_rsd(csv_path, n_features):
    """读回官方 data_svr_normalization.csv 的逐峰 RSD 列（sample.nor.rsd / QC.nor.rsd，
    百分比单位），按官方"峰序号索引"行序对应原始特征行序（与 _read_metnor_out 同规则）。
    列缺失或行数不符时该列为全 NaN。返回 {"sample": array, "qc": array}。"""
    out = {"sample": np.full(n_features, np.nan), "qc": np.full(n_features, np.nan)}
    if not os.path.isfile(csv_path):
        return out
    try:
        d = pd.read_csv(csv_path)
    except Exception:
        return out
    if len(d) != n_features:
        return out
    for key, col in (("sample", "sample.nor.rsd"), ("qc", "QC.nor.rsd")):
        if col in d.columns:
            out[key] = pd.to_numeric(d[col], errors="coerce").to_numpy(dtype=float)
    return out


def _per_feature_rsd_pct(X):
    """逐峰 RSD% = std/mean*100（官方 RSD compare plot 同指标；mean=0/非有限 → NaN）。"""
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.nanmean(X, axis=1)
        std = np.nanstd(X, axis=1)
    rsd = np.full(X.shape[0], np.nan)
    ok = np.isfinite(mean) & (mean != 0) & np.isfinite(std)
    rsd[ok] = std[ok] / mean[ok] * 100.0
    return rsd


def _median_fmt(v):
    """RSD 中位数格式化：非有限/空 → 'N/A'。"""
    return "N/A" if not np.isfinite(v) else f"{v:.2f}"


def _r_path(p):
    """R 脚本内嵌路径统一为正斜杠。"""
    return p.replace(os.sep, "/")


def _r_waveica(df, sample_cols, samples, output_dir):
    """WaveICA 官方 R 包路径：多批次带 batch 标签走 WaveICA 1.0（官方默认 K=20/t=0.05/t2=0.05）；
    无批次/单批次但有进样序走 WaveICA2.0（WaveICA_2.0，alpha=0、Cutoff=0.1、K=20）。
    两包已实测装于 rlib_B（调研事实 5 节）；包不可用/数据不满足/调用失败返回 None（回退 Python 近似）。
    """
    n_s = len(samples)
    multi = _has_multi_batch(samples)
    has_inj = any(s["injection"] is not None for s in samples)
    mode = None
    if multi:
        sub = [i for i in range(n_s) if samples[i]["batch"] is not None]
        if len(sub) >= 3 and _r_available("WaveICA"):
            mode = "1.0"
        else:
            return None
    elif has_inj and n_s >= 3 and _r_available("WaveICA2.0"):
        sub = list(range(n_s))
        mode = "2.0"
    else:
        return None
    # 样本行排序：进样序（NA 的最后）；无进样序则按批次出现顺序（官方示例先 order(injection.order)）
    brank = {b: k for k, b in enumerate(_batch_order(samples))}
    def _key(i):
        s = samples[i]
        inj = s["injection"] if s["injection"] is not None else float("inf")
        return (inj, brank.get(s["batch"], 0), i)
    order = sorted(sub, key=_key)
    names = [sample_cols[i] for i in order]
    M = df[sample_cols].to_numpy(dtype=float)[:, order].T  # samples × features（已按进样序排序）
    # 写 R 输入：样本×特征（行=样本、列=特征），行名=样本名；meta 同序对齐
    feat_ids = df["feature_id"].astype(str).tolist()
    int_df = pd.DataFrame(M, index=names, columns=feat_ids)
    int_df.insert(0, "Sample", names)
    int_csv = os.path.join(output_dir, "_r_intensity.csv")
    int_df.to_csv(int_csv, index=False)
    meta_rows = []
    inj = []
    for i in order:
        s = samples[i]
        meta_rows.append({
            "Sample": s["sample"],
            "Batch": "" if s["batch"] is None else s["batch"],
            "Group": "" if s["group"] is None else s["group"],
            "Injection": "" if s["injection"] is None else s["injection"],
        })
        inj.append(s["injection"] if s["injection"] is not None else np.nan)
    meta_csv = os.path.join(output_dir, "_r_waveica_meta.csv")
    pd.DataFrame(meta_rows).to_csv(meta_csv, index=False)
    # 2.0：进样序向量必须无缺失（缺失按行序续排）
    if mode == "2.0":
        inj_arr = np.asarray(inj, dtype=float)
        if np.isnan(inj_arr).any():
            nxt = float(np.nanmax(inj_arr)) + 1.0
            for i in range(len(inj_arr)):
                if np.isnan(inj_arr[i]):
                    inj_arr[i] = nxt
                    nxt += 1.0
        inj = inj_arr.tolist()
    out_csv = os.path.join(output_dir, "_r_waveica_corrected.csv")
    try:
        if mode == "1.0":
            script = f'''
{_r_libpaths_prefix()}
suppressMessages(library(WaveICA))
int <- read.csv("{_r_path(int_csv)}", check.names = FALSE, row.names = 1)
meta <- read.csv("{_r_path(meta_csv)}", check.names = FALSE, na.strings = "")
M <- as.matrix(int)  # 样本 x 特征（行=进样序，Python 端已排好序）
batch <- as.character(meta$Batch)
grp <- as.character(meta$Group)
use_group <- !any(is.na(grp))
res <- tryCatch(
  if (use_group) {{
    WaveICA::WaveICA(data = M, wf = "haar", batch = batch, group = grp,
                     K = 20, t = 0.05, t2 = 0.05, alpha = 0)
  }} else {{
    WaveICA::WaveICA(data = M, wf = "haar", batch = batch,
                     K = 20, t = 0.05, t2 = 0.05, alpha = 0)
  }},
  error = function(e) {{ cat("R_WAVEICA_ERR:", conditionMessage(e), "\\n"); quit(status = 1) }}
)
M2 <- res$data_wave
if (is.null(M2)) {{ cat("R_WAVEICA_ERR: no data_wave in result\\n"); quit(status = 1) }}
if (nrow(M2) != nrow(M)) {{ cat("R_WAVEICA_ERR: dim mismatch\\n"); quit(status = 1) }}
colnames(M2) <- colnames(M)
write.csv(M2, "{_r_path(out_csv)}")  # 样本 x 特征，行名=样本名，不再转置
'''
            r_label, r_note = (
                "WaveICA（R 官方 1.0）",
                "使用 R 官方 WaveICA 1.0 包校正（modwt 小波 + JADE stICA，"
                "按批次标签识别漂移）",
            )
        else:
            script = f'''
{_r_libpaths_prefix()}
suppressMessages(library(WaveICA2.0))
int <- read.csv("{_r_path(int_csv)}", check.names = FALSE, row.names = 1)
meta <- read.csv("{_r_path(meta_csv)}", check.names = FALSE, na.strings = "")
M <- as.matrix(int)  # 样本 x 特征
inj <- as.numeric(meta$Injection)
res <- tryCatch(
  WaveICA2.0::WaveICA_2.0(data = M, Injection_Order = inj, alpha = 0, Cutoff = 0.1, K = 20),
  error = function(e) {{ cat("R_WAVEICA_ERR:", conditionMessage(e), "\\n"); quit(status = 1) }}
)
M2 <- res$data_wave
if (is.null(M2)) {{ cat("R_WAVEICA_ERR: no data_wave in result\\n"); quit(status = 1) }}
if (nrow(M2) != nrow(M)) {{ cat("R_WAVEICA_ERR: dim mismatch\\n"); quit(status = 1) }}
colnames(M2) <- colnames(M)
write.csv(M2, "{_r_path(out_csv)}")
'''
            r_label, r_note = (
                "WaveICA（R 官方 2.0）",
                "使用 R 官方 WaveICA2.0 包校正（无批次标签，GAM 平滑 r.sq≥Cutoff "
                "判进样序漂移成分）",
            )
        res_proc = _run_r(script, timeout=1800)
        if res_proc.returncode != 0:
            print(f"  [WARN] WaveICA R 路径失败，回退 Python 近似:\n{res_proc.stderr}")
            return None
        arr = _read_r_waveica_out(out_csv, names)  # features × len(order)
        if arr is None:
            return None
        full = df[sample_cols].to_numpy(dtype=float).copy()
        full[:, order] = arr
        notes = [r_note]
        skipped = [sample_cols[i] for i in range(n_s) if i not in set(order)]
        if skipped:
            notes.append(f"无批次标注样本 {len(skipped)} 个未参与 R 校正，保留原始强度值")
        if mode == "1.0":
            notes.append("样本行按进样序排序后调用（官方示例顺序）；batch/group 向量随之对齐")
        return full, notes, r_label
    finally:
        for p in (int_csv, meta_csv, out_csv):
            if os.path.isfile(p):
                os.unlink(p)


def _r_metnormalizer(df, sample_cols, samples, output_dir, multiple=5, threads=3,
                     minfrac_qc=0.0, minfrac_sample=0.0, optimization=True):
    """MetNormalizer 官方 R 包路径（metNor 无头调用，官方 metNor/SXTsvrNor 可无头运行，已装 rlib_B）。
    需要 QC 样本；后端不可用/输出不可解析时返回 None，R 执行失败保留日志并抛出原错误。
    调用方按显式后端策略决定失败或 Python 变体回退。

    minfrac_qc / minfrac_sample / optimization / multiple / threads 直接透传给官方
    metNor()；论文 SI Section 4 使用 minfrac.qc=0、minfrac.sample=0、optimization=TRUE、
    multiple=5、threads=4。
    """
    if not _r_available("MetNormalizer"):
        return None
    qc = [i for i, s in enumerate(samples) if s["is_qc"]]
    if len(qc) < 3:
        print(f"  [WARN] MetNormalizer R 路径需要≥3 个 QC 样本（当前 {len(qc)}），回退 Python 等价近似")
        return None
    nf = df.shape[0]
    work = os.path.join(output_dir, "_metnor_r")
    os.makedirs(work, exist_ok=True)
    data_csv = os.path.join(work, "data.csv")
    info_csv = os.path.join(work, "sample.info.csv")
    r_succeeded = False
    try:
        # 官方输入格式（checkData）：data.csv = name,mz,rt + 样本列（无 NA/Inf，按 0 填充）；
        # sample.info.csv = sample.name / injection.order / class（QC|Subject）
        mat = df[sample_cols].to_numpy(dtype=float)
        mat = np.where(np.isfinite(mat), mat, 0.0)
        out_df = pd.DataFrame({
            "name": df["feature_id"].astype(str),
            "mz": df["mz"],
            "rt": df["rt_med"],
        })
        for j, c in enumerate(sample_cols):
            out_df[c] = mat[:, j]
        out_df.to_csv(data_csv, index=False)
        inj = np.array([s["injection"] if s["injection"] is not None else np.nan
                        for s in samples], dtype=float)
        synthetic_order = not np.isfinite(inj).all()
        if synthetic_order:
            nxt = float(np.nanmax(inj)) + 1.0 if np.isfinite(inj).any() else 1.0
            for i in range(len(inj)):
                if np.isnan(inj[i]):
                    inj[i] = nxt
                    nxt += 1.0
        info = pd.DataFrame({
            "sample.name": sample_cols,
            "injection.order": inj,
            "class": ["QC" if s["is_qc"] else "Subject" for s in samples],
        })
        info.to_csv(info_csv, index=False)
        # 小数据（特征/样本极少）下 R 端 BiocParallel 多 worker 可能报错，失败后自动用 threads=1 重试一次
        res_proc = None
        for attempt_number, attempt_threads in enumerate((int(threads), 1), start=1):
            script = f'''
{_r_libpaths_prefix()}
suppressMessages(library(MetNormalizer))
work_dir <- "{_r_path(work)}"
res <- tryCatch(
  metNor(path = work_dir, minfrac.qc = {float(minfrac_qc)}, minfrac.sample = {float(minfrac_sample)},
         optimization = {str(bool(optimization)).upper()},
         multiple = {int(multiple)}, threads = {int(attempt_threads)}),
  error = function(e) {{ cat("R_METNOR_ERR:", conditionMessage(e), "\\n"); quit(status = 1) }}
)
'''
            res_proc = _run_r(script, timeout=1800)
            for stream in ("stdout", "stderr"):
                log_path = os.path.join(output_dir, f"metnormalizer_r_attempt_{attempt_number}_{stream}.log")
                with open(log_path, "w", encoding="utf-8") as handle:
                    handle.write(getattr(res_proc, stream, "") or "")
            if res_proc.returncode == 0:
                break
        if res_proc is None or res_proc.returncode != 0:
            detail = ((res_proc.stdout or "") + "\n" + (res_proc.stderr or "")) if res_proc else "no result"
            marker = detail.rfind("R_METNOR_ERR:")
            if marker >= 0:
                detail = detail[marker:]
            raise RuntimeError(f"MetNormalizer R failed: {detail[-6000:]}")
        out_csv = os.path.join(work, "svr_normalization_result", "data_svr_normalization.csv")
        arr = _read_metnor_out(out_csv, sample_cols, nf)  # features × samples
        if arr is None:
            print("  [WARN] MetNormalizer R 路径输出解析失败，回退 Python 等价近似")
            return None
        # 官方产物整目录保留（data_svr_normalization.csv / data_svr_normalization /
        # RSD compare plot.pdf / normalization_file）+ R 输入（input/ 下，便于复现）；
        # 均为旁路文件，result.csv/summary.txt 契约不变，下游 step8 按精确文件名发现输入不受影响
        official_dir = os.path.join(output_dir, "metnormalizer_official_output")
        shutil.copytree(os.path.join(work, "svr_normalization_result"), official_dir,
                        dirs_exist_ok=True)
        input_dir = os.path.join(official_dir, "input")
        os.makedirs(input_dir, exist_ok=True)
        shutil.copy2(data_csv, os.path.join(input_dir, "data.csv"))
        shutil.copy2(info_csv, os.path.join(input_dir, "sample.info.csv"))
        rule_desc = "进样序" if int(multiple) == 1 else "top-multiple 最相关峰（官方在全体样本上算相关）"
        notes = [
            "使用 R 官方 metNor 路径校正（原始强度除法 y'=y/ypredict；"
            "dimension1=TRUE 乘原始 QC 中位数保持强度量级）",
            f"自变量规则：multiple={multiple}（{rule_desc}）",
            f"metNor 参数：minfrac.qc={minfrac_qc}, minfrac.sample={minfrac_sample}, "
            f"optimization={optimization}, multiple={multiple}, threads={threads}"
            "（论文 SI Section 4 使用 0 / 0 / TRUE / 5 / 4）",
            "官方无批次列、整表一次训练（所有批次 QC 合并为训练集）；非正值/NaN/Inf 置 0",
            f"官方 R 产物保留: {official_dir}"
            "（data_svr_normalization.csv、data_svr_normalization、RSD compare plot.pdf、"
            f"normalization_file；R 输入 data.csv、sample.info.csv 在 {input_dir}，便于复现）",
        ]
        if synthetic_order:
            notes.append("sample.info.csv 的缺失 injection.order 仅使用软件行索引；"
                         "不是实测进样顺序，multiple>=2 的相关峰校正不使用该索引训练")
        # 逐峰 RSD 对比: 校正后 = 官方 CSV 列（官方输出）; 校正前 = 本脚本从输入原始强度计算
        #（官方 RSD compare plot 同指标 std/mean*100；官方 CSV 未输出校正前 RSD）
        rsd_official = _read_metnor_rsd(out_csv, nf)
        X_in = df[sample_cols].to_numpy(dtype=float)
        qc_idx = [i for i, s in enumerate(samples) if s["is_qc"]]
        rsd_before_all = _per_feature_rsd_pct(X_in)
        rsd_before_qc = (_per_feature_rsd_pct(X_in[:, qc_idx]) if qc_idx
                         else np.full(nf, np.nan))
        notes.append("逐峰 RSD 对比（中位数，%）：")
        notes.append("  校正后 RSD（全部样本，sample.nor.rsd，官方输出）: "
                     + _median_fmt(float(np.nanmedian(rsd_official["sample"]))))
        notes.append("  校正后 RSD（QC 样本，QC.nor.rsd，官方输出）: "
                     + _median_fmt(float(np.nanmedian(rsd_official["qc"]))))
        notes.append("  校正前 RSD（全部样本，本脚本计算（官方 RSD compare plot 同指标，"
                     "官方 CSV 未输出校正前 RSD））: "
                     + _median_fmt(float(np.nanmedian(rsd_before_all))))
        notes.append("  校正前 RSD（QC 样本，本脚本计算（口径同上））: "
                     + _median_fmt(float(np.nanmedian(rsd_before_qc))))
        r_succeeded = True
        return arr, notes, "MetNormalizer（R 官方 metNor）"
    finally:
        if r_succeeded:
            shutil.rmtree(work, ignore_errors=True)


# ===================== 输出与摘要 =====================
def _batch_metrics(X, samples):
    """计算批次间/批次内样本谱相关中位数与特征级批次分离度（校正前后对比用）。"""
    Xl = np.log2(X + 1.0)
    Xl = np.nan_to_num(Xl, nan=0.0)
    out = {}
    sel = [i for i in range(len(samples)) if samples[i]["batch"] is not None]
    if len(sel) >= 4:
        C = np.corrcoef(Xl[:, sel])
        within, between = [], []
        for a in range(len(sel)):
            for b in range(a + 1, len(sel)):
                r = C[a, b]
                if not np.isfinite(r):
                    continue
                if samples[sel[a]]["batch"] == samples[sel[b]]["batch"]:
                    within.append(r)
                else:
                    between.append(r)
        if within:
            out["median_within_corr"] = float(np.median(within))
        if between:
            out["median_between_corr"] = float(np.median(between))
    bs = _batch_order(samples)
    if len(bs) >= 2:
        meds = []
        for i in range(X.shape[0]):
            means = [
                float(np.nanmean(Xl[i, [j for j in range(X.shape[1]) if samples[j]["batch"] == b]]))
                for b in bs
            ]
            if any(not np.isfinite(m) for m in means):
                continue
            span = max(means) - min(means)
            meds.append(span / (max(abs(m) for m in means) + 1e-9))
        if meds:
            out["median_batch_sep"] = float(np.median(meds))
    return out


def _write_outputs(df, sample_cols, corrected, result_file, summary_file, method,
                   notes, samples, input_file, before, after):
    """写校正后特征表 + 摘要 txt。"""
    out = df.copy()
    out[sample_cols] = corrected
    out.to_csv(result_file, index=False)
    lines = [
        "批次效应校正摘要",
        "=" * 40,
        f"输入特征表: {input_file}",
        f"校正方法: {method}",
        f"特征数: {df.shape[0]}",
        f"样本数: {len(sample_cols)}",
    ]
    bs = _batch_order(samples)
    if bs:
        lines.append(f"检测到批次: {len(bs)}")
        for b in bs:
            lines.append(f"  {b}: {sum(1 for s in samples if s['batch'] == b)} 样本")
    else:
        lines.append("未提供批次标签，未计算批次间指标；实际校正方法及执行情况见下方记录")
    lines.append(f"QC 样本数: {sum(1 for s in samples if s['is_qc'])}")
    for note in notes:
        lines.append(f"· {note}")
    if before and after:
        lines.append("校正前后批次间对比:")
        for key in ("median_between_corr", "median_within_corr", "median_batch_sep"):
            if key in before and key in after:
                lines.append(f"  {key}: {before[key]:.4f} → {after[key]:.4f}")
    lines.append("D16 说明: 批次效应校正的真实效果需含 QC 样本的数据验证；本步当前以 L1 验收。")
    with open(summary_file, "w") as f:
        f.write("\n".join(lines))


def _json_safe(value):
    """把 numpy/pandas 标量转成可 JSON 序列化的值（非有限浮点 → None）。"""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    return value


def _per_feature_correction_audit(df, sample_cols, corrected, feature_ids, *, quantity_requires_positive=False):
    """Record numerical changes and invalid loss of positive measured intensity."""
    X = df[sample_cols].to_numpy(dtype=float)
    Y = np.asarray(corrected, dtype=float)
    rows = []
    for i, feature_id in enumerate(feature_ids):
        x, y = X[i], Y[i]
        changed = not np.allclose(x, y, equal_nan=True, atol=1e-12, rtol=1e-9)
        invalid_positive = np.isfinite(x) & (x > 0) & (~np.isfinite(y) | (y <= 0))
        rows.append({
            "feature_id": str(feature_id),
            "changed": bool(changed),
            "correction_status": ("invalid_output" if (quantity_requires_positive and invalid_positive.any()) or (~np.isfinite(y)).any()
                                  else "changed" if changed else "unchanged"),
            "quantity_requires_positive": bool(quantity_requires_positive),
            "positive_input_nonpositive_output": int(invalid_positive.sum()),
            "input_nonfinite": int((~np.isfinite(x)).sum()),
            "output_nonfinite": int((~np.isfinite(y)).sum()),
            "input_positive": int((x > 0).sum()),
            "output_positive": int((y > 0).sum()),
            "output_min": float(np.nanmin(y)) if np.isfinite(y).any() else None,
            "output_max": float(np.nanmax(y)) if np.isfinite(y).any() else None,
        })
    return pd.DataFrame(rows)


def _run_batch_correction(input_dir, output_dir, metadata_csv, batch_column,
                          group_column, qc_column, injection_column, tool_name,
                          method_display, python_corrector, r_corrector, py_kwargs=None,
                          input_validator=None, allow_backend_fallback=True,
                          qc_validation="none", qc_evaluation_kwargs=None):
    """三个 _impl 共用的执行骨架：解析输入 → R 优先 → Python 算法等价 → 落盘 + 摘要。

    allow_backend_fallback=False 时 R 官方后端失败直接报错，不静默改用另一种实现；
    无论哪种后端都写 backend_audit.json 记录实际后端/参数/逐 feature 校正状态。
    """
    import json

    if qc_validation not in {"none", "leave_one_out"}:
        raise ValueError("qc_validation must be none or leave_one_out")
    os.makedirs(output_dir, exist_ok=True)
    result_file = os.path.join(output_dir, f"{tool_name}_result.csv")
    summary_file = os.path.join(output_dir, f"{tool_name}_summary.txt")
    input_file = _find_input_csv(input_dir)
    df, sample_cols = _load_feature_table(input_file)
    if metadata_csv:
        meta_info = _load_metadata(metadata_csv, sample_cols, batch_column,
                                   group_column, qc_column, injection_column,
                                   acquisition_csv=os.path.join(input_dir if os.path.isdir(input_dir)
                                                               else os.path.dirname(input_dir),
                                                               "_provenance", "acquisition_samples.csv"))
    else:
        meta_info = None
        print("  [WARN] 未提供 metadata_csv：无批次信息，将仅做漂移/不校正")
    samples = _annotate_samples(sample_cols, meta_info)
    from src.measurement_provenance import load_measurement_state
    extraction_states, state_metadata = load_measurement_state(input_dir, df.feature_id.tolist(), sample_cols)
    if input_validator is not None:
        input_validator(df, sample_cols, samples)
    before = _batch_metrics(df[sample_cols].to_numpy(dtype=float), samples)
    method = method_display
    notes = []
    r_attempted = r_corrector is not None
    r_error = None
    r_res = None
    if r_corrector is not None:
        try:
            r_res = r_corrector(df, sample_cols, samples, output_dir)
        except Exception as e:
            r_error = f"{type(e).__name__}: {e}"
            print(f"  [WARN] R 官方路径异常（后端策略 allow_backend_fallback={allow_backend_fallback}）: {e}")
            r_res = None
    if r_res is not None:
        corrected, r_notes, method = r_res
        backend_used = "r_official"
        notes.extend(r_notes)
        print(f"  使用 R 官方实现: {method}")
    else:
        if r_attempted and not allow_backend_fallback:
            raise RuntimeError(
                "严格模式（allow_backend_fallback=False）：R 官方后端未成功，"
                f"不静默回退 Python 等价实现。原因: {r_error or 'R path returned None'}"
            )
        corrected, p_notes = python_corrector(df, sample_cols, samples, **(py_kwargs or {}))
        backend_used = "python_variant"
        notes.extend(p_notes)
        notes.append(
            "实际后端: Python 变体/近似实现，不是官方 R 后端；不得把该路径称为官方独立评价"
        )
        print(f"  使用 Python 算法等价实现: {method_display}")
    after = _batch_metrics(corrected, samples)

    feature_audit = _per_feature_correction_audit(
        df, sample_cols, corrected, df["feature_id"].astype(str).tolist(),
        quantity_requires_positive=tool_name == "batch_effect_correction_metnormalizer",
    )
    feature_audit.to_csv(
        os.path.join(output_dir, f"{tool_name}_feature_correction_audit.csv"), index=False
    )
    backend_audit = {
        "tool": tool_name,
        "method_display": method_display,
        "method_reported": method,
        "requested_backend": "r_official_then_python" if r_attempted else "python_only",
        "backend_used": backend_used,
        "implementation_is_official": backend_used == "r_official",
        "r_attempted": r_attempted,
        "r_error": r_error,
        "allow_backend_fallback": bool(allow_backend_fallback),
        "params": _json_safe(py_kwargs or {}),
        "n_features": int(len(feature_audit)),
        "features_changed": int(feature_audit["changed"].sum()),
        "output_nonfinite_cells": int(feature_audit["output_nonfinite"].sum()),
        "invalid_output_features": int(feature_audit["correction_status"].eq("invalid_output").sum()),
        "positive_input_nonpositive_output_cells": int(feature_audit["positive_input_nonpositive_output"].sum()),
        "notes": notes,
    }
    with open(os.path.join(output_dir, f"{tool_name}_backend_audit.json"), "w",
              encoding="utf-8") as handle:
        json.dump(_json_safe(backend_audit), handle, ensure_ascii=False, indent=2)

    if qc_validation == "leave_one_out":
        evaluation = evaluate_qc_correction(
            df, sample_cols, samples, states=extraction_states,
            qc_measurement_basis="detected" if state_metadata.get("status") == "observed" else "legacy_finite",
            **dict(qc_evaluation_kwargs or {})
        )
        with open(os.path.join(output_dir, f"{tool_name}_qc_evaluation.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(_json_safe({k: v for k, v in evaluation.items()
                                  if k not in {"records", "per_feature", "per_qc"}}),
                      handle, ensure_ascii=False, indent=2)
        pd.DataFrame(evaluation["records"]).to_csv(
            os.path.join(output_dir, f"{tool_name}_qc_evaluation_records.csv"), index=False)
        evaluation["per_qc"].to_csv(
            os.path.join(output_dir, f"{tool_name}_qc_evaluation_per_qc.csv"), index=False)
        evaluation["per_feature"].to_csv(
            os.path.join(output_dir, f"{tool_name}_qc_evaluation_per_feature.csv"), index=False)
        merged = feature_audit.merge(evaluation["per_feature"], on="feature_id", how="left")
        merged.to_csv(os.path.join(output_dir, "qc_correction_feature_audit.csv"), index=False)
        overall = evaluation.get("overall", {})
        notes.append(
            f"QC leave-one-out 评价: status={evaluation['status']}; "
            f"backend={evaluation['backend']}（Python 变体，非官方 R 后端）; "
            f"valid_coverage={overall.get('valid_coverage')}; "
            f"median_abs_residual_baseline={overall.get('median_abs_residual_baseline')}; "
            f"median_abs_residual_correction={overall.get('median_abs_residual_correction')}"
        )
        notes.append("leave-one-out 不设每 QC 不恶化门槛；采用/拒绝由 A 依据完整事实决定")

    _write_outputs(df, sample_cols, corrected, result_file, summary_file,
                   method, notes, samples, input_file, before, after)
    from src.measurement_provenance import write_measurement_provenance
    corrected_frame = df.copy()
    corrected_frame[sample_cols] = corrected
    write_measurement_provenance(
        corrected_frame, sample_cols, output_dir, source_path=result_file,
        parent_dir=input_dir, states=extraction_states, kind="statistics_input",
        namespace=state_metadata.get("namespace"),
        operations={"op": "qc_or_batch_correction", "method": method,
                    "qc_validation": qc_validation, "quantity": "corrected intensity",
                    "intensity_scale": "backend output; see method audit"},
    )
    print(f"  ✅ {tool_name} 完成")
    print(f"     结果: {result_file}")
    print(f"     摘要: {summary_file}")
    return None


# ===================== 3 个工具的实现函数 =====================
def batch_effect_correction_waveica_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    batch_column: str | None = None,
    group_column: str | None = None,
    qc_column: str | None = None,
    injection_column: str | None = None,
    n_components: int = 10,
    batch_pvalue: float = 0.05,
    seed: int = 123,
):
    """批次效应校正（WaveICA）——官方 R 包优先，Python 近似实现回退。

    官方：dengkuistat/WaveICA 1.0（Analytica Chimica Acta 2019，需批次标签）与
    WaveICA2.0（Metabolomics 2021，无批次、需进样序）。本实现 R 官方路径优先：
    多批次且有 batch → WaveICA 1.0（modwt 小波 + JADE stICA，可选 group 保护）；
    无批次/单批次但有进样序 → WaveICA2.0（GAM 平滑 r.sq≥Cutoff 判进样序漂移成分）。
    两官方包已装于 rlib_B（调研已实测）。包不可用/数据不满足时回退 Python 近似实现
    （FastICA 一次性分解 + ANOVA 批次相关识别，无小波分解；log2 与 clip≥0 为非官方
    外围处理）。参数 n_components/batch_pvalue/seed 保留（Python 路径用）。

    输入：input_dir 下特征表（feature_id,mz,rt_med,<sample>...）；metadata_csv 至少含
    样本名 + 批次列（可选组 / is_qc / 进样序）。
    D16：本步真实效果需含 QC 样本数据验证，当前以 L1 验收。
    """
    return _run_batch_correction(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        batch_column=batch_column, group_column=group_column, qc_column=qc_column,
        injection_column=injection_column, tool_name="batch_effect_correction_waveica",
        method_display="WaveICA（R 官方 1.0/2.0 优先；Python 近似回退）",
        python_corrector=_waveica_python, r_corrector=_r_waveica,
        py_kwargs=dict(n_components=n_components, batch_pvalue=batch_pvalue, seed=seed),
    )


def batch_effect_correction_metnormalizer_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    batch_column: str | None = None,
    group_column: str | None = None,
    qc_column: str | None = None,
    injection_column: str | None = None,
    svr_c: float = 1.0,
    svr_gamma: float | None = None,
    seed: int = 123,
    multiple: int = 5,
    epsilon: float = 0.1,
    dimension1: bool = True,
    minfrac_qc: float = 0.0,
    minfrac_sample: float = 0.0,
    optimization: bool = True,
    threads: int = 3,
    qc_validation: str = "none",
    allow_backend_fallback: bool = True,
):
    """批次效应校正（MetNormalizer）——官方 R 包优先，Python 等价近似回退。

    官方（Shen et al. 2016，Metabolomics 12:89）R 包 metNor/SXTsvrNor 可无头调用且本机
    已装 rlib_B（最早版本错误称"官方为 R Shiny 应用、无可无头调用函数"，已更正）：
    有 QC 样本时优先走 metNor（原始强度除法 y'=y/ypredict；top-multiple 最相关峰或
    进样序为自变量；dimension1 默认乘原始 QC 中位数；非正值/NaN/Inf 置 0）。无 QC 时
    官方不做校正（报错），公共工具要求至少 3 个 QC 且输入已完成缺失值填补。
    Python 路径为 sklearn SVR 等价近似（求解器与 e1071 不同，数值非逐位一致）。

    参数：svr_c（默认 1.0）、svr_gamma（默认 None=按官方 1/n_predictors 自动取；显式传值
    时用传值）、multiple（默认 5；=1 用进样序）、epsilon（默认 0.1）、dimension1（默认 True）。
    SI 可配置参数（仅 R 官方 metNor 路径生效）：minfrac_qc=0.0、minfrac_sample=0.0、
    optimization=True、threads=3；论文 SI Section 4 使用 minfrac.qc=0、minfrac.sample=0、
    optimization=TRUE、multiple=5、threads=4。Python 回退路径不受这四项影响（在摘要注明）。
    输入：input_dir 下特征表；metadata_csv 必须覆盖全部样本且标明 QC；multiple=1
    必须提供真实进样序，multiple>=2 使用相关峰，无进样序时 R 输入仅补软件行索引。

    qc_validation : str
        "none"（默认，兼容旧调用）或 "leave_one_out"：后者对每个 QC 用其余 QC 重新训练
        并预测该 heldout QC（heldout 不参与筛选/predictor/median/尺度），输出残差/覆盖/
        失败/外推/实际后端审计，但不设“每 QC 不恶化”程序门槛。
    allow_backend_fallback : bool
        True（默认）时 R 官方后端失败回退 Python 变体并在审计标注；False 时严格失败，
        不静默用另一种实现冒称同一算法成功。
    D16：本步真实效果需含 QC 样本数据验证，当前以 L1 验收。
    """
    for name, value in (("minfrac_qc", minfrac_qc), ("minfrac_sample", minfrac_sample)):
        if not np.isfinite(value) or not (0.0 <= float(value) <= 1.0):
            raise ValueError(f"{name} 必须在 [0, 1] 内，got {value!r}")
    if not isinstance(optimization, bool):
        raise ValueError(f"optimization must be bool, got {optimization!r}")
    if not isinstance(threads, int) or threads < 1:
        raise ValueError(f"threads must be a positive integer, got {threads!r}")
    if qc_validation not in {"none", "leave_one_out"}:
        raise ValueError("qc_validation must be none or leave_one_out")
    if not isinstance(allow_backend_fallback, bool):
        raise ValueError("allow_backend_fallback must be bool")

    return _run_batch_correction(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        batch_column=batch_column, group_column=group_column, qc_column=qc_column,
        injection_column=injection_column, tool_name="batch_effect_correction_metnormalizer",
        method_display="MetNormalizer（官方除法校正：R metNor 优先 / Python 等价近似）",
        python_corrector=_metnormalizer_python,
        r_corrector=lambda df_, cols_, smp_, out_: _r_metnormalizer(
            df_, cols_, smp_, out_, multiple=multiple, threads=threads,
            minfrac_qc=minfrac_qc, minfrac_sample=minfrac_sample,
            optimization=optimization),
        py_kwargs=dict(svr_c=svr_c, svr_gamma=svr_gamma, seed=seed,
                       multiple=multiple, epsilon=epsilon, dimension1=dimension1),
        input_validator=lambda df_, cols_, smp_: _validate_metnormalizer_input(
            df_, cols_, smp_, multiple, require_nonconstant_qc=not allow_backend_fallback),
        allow_backend_fallback=allow_backend_fallback,
        qc_validation=qc_validation,
        qc_evaluation_kwargs=dict(
            predictor_count=multiple, svr_c=svr_c, svr_gamma=svr_gamma,
            epsilon=epsilon,
        ),
    )


def batch_effect_correction_metabogroups_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    batch_column: str | None = None,
    group_column: str | None = None,
    qc_column: str | None = None,
    injection_column: str | None = None,
    method: str = "auto",
    transform: str = "log2",
    feature_cv_threshold: float | None = None,
    knn_neighbors: int = 5,
    n_pcs: int = 2,
    bins: int | None = None,
    seed: int = 123,
):
    """批次效应校正（MetaboGroupS）——官方流程 Python 实现（7 归一化 + 组熵自动选优）。

    MetaboGroupS（Wang et al. 2018, Anal. Chem. 90:11124-11130）官方为评估 7 种归一化方法
    （median / standard / VSN / RUV-random / QC-SVR / EigenMS / QC-RLSC）的在线 Shiny 平台，
    基于组熵（PCA 分数欧氏距离分箱频率的 James–Stein 收缩熵，Eq.2/3）自动选优（QC 组熵
    相对其它组熵 CV 最小者；无 QC 时低组内熵+高组间熵综合评分），无可安装 R 包，本实现为
    官方流程的 Python 等价实现（详情见 _metabogroups_python docstring）。

    参数：method="auto"（评估选优；或直接指定 median/standard/vsn/ruv_random/qc_svr/eigenms/
    qc_rlsc 只跑该法）、transform="log2"（log2/log/log10/none）、feature_cv_threshold=None
    （论文病例数据用 CV>0.3 删特征，默认关闭）、knn_neighbors=5、n_pcs=2、bins=None（默认
    Sturges 规则）。QC 依赖方法（QC-SVR/QC-RLSC/EigenMS）无 QC 时跳过并在摘要注明；
    无 group 信息时明确降级（按 median 输出）并在摘要记录。

    输入：input_dir 下特征表；metadata_csv 含样本名 + group 列（组熵必需，建议含 is_qc）。
    D16：本步真实效果需含 QC 样本数据验证，当前以 L1 验收。
    """
    return _run_batch_correction(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        batch_column=batch_column, group_column=group_column, qc_column=qc_column,
        injection_column=injection_column, tool_name="batch_effect_correction_metabogroups",
        method_display="MetaboGroupS（官方流程：7 归一化 + 组熵选优，Python 实现）",
        python_corrector=_metabogroups_python, r_corrector=None,
        py_kwargs=dict(method=method, transform=transform,
                       feature_cv_threshold=feature_cv_threshold,
                       knn_neighbors=knn_neighbors, n_pcs=n_pcs, bins=bins, seed=seed,
                       entropy_csv=os.path.join(
                           output_dir, "batch_effect_correction_metabogroups_group_entropy.csv")),
    )
