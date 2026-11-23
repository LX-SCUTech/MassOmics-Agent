# step9 差异特征提取
import os

from src.annotation_contracts import normalize_annotations
from src.table_contracts import read_table
from src.tools._shared import _find_file_in_run


def extract_differential_features_impl(
    differential_csv: str,
    input_mgf: str,
    output_dir: str,
):
    """
    Extract differential metabolite spectra and feature table.

    Parameters
    ----------
    differential_csv : str
        differential_metabolites.csv which is the output of statistical analysis step.

    input_mgf : str
        input MGF file which is the output of data preprocessing step.

    output_dir : str
        directory to save extracted differential features files
    """

    import pandas as pd

    print("\nExtracting differential features...")

    # ============= 输入前置校验（V3.7）=============
    # 先确认输入真实存在再创建 output_dir——此前 makedirs 先执行，失败尝试会留下
    # 空壳/残缺幽灵目录（112648 的 extract_differential_features/extract_differential_features/），
    # 后续阶段的 os.path.exists() 校验会误判路径有效。
    if not os.path.isfile(differential_csv):
        raise FileNotFoundError(f"differential_csv not found: {differential_csv}")
    if not os.path.isfile(input_mgf):
        raise FileNotFoundError(f"input_mgf not found: {input_mgf}")

    os.makedirs(output_dir, exist_ok=True)


    # ============= read differential metabolites ==================
    diff_df = normalize_annotations(read_table(differential_csv))
    comparison_columns = [c for c in diff_df if str(c).casefold() in {"comparison", "contrast", "comparison_id"}]
    if any(diff_df[c].nunique(dropna=False) > 1 for c in comparison_columns):
        raise ValueError("差异表包含多个比较，请选择单个比较结果，不能混合不同检验")
    if diff_df["feature_id"].duplicated().any():
        raise ValueError("差异表包含重复 feature_id，请选择单个比较结果，不能混合不同检验")
    significance = next((c for c in diff_df if str(c).casefold() == "significant"), None)
    if significance is not None:
        values = diff_df[significance].astype(str).str.strip().str.casefold()
        if not values.isin({"true", "false", "1", "0", "1.0", "0.0"}).all():
            raise ValueError("significant 必须为明确的布尔值，不能猜测差异筛选条件")
        diff_df = diff_df[values.isin({"true", "1", "1.0"})].copy()

    feature_column = next(
        (column for column in ("Feature", "feature_id") if column in diff_df.columns),
        None,
    )
    if feature_column is None:
        raise ValueError(
            "Differential table must contain 'Feature' or 'feature_id' column"
        )

    target_features = set(
        diff_df[feature_column].astype(str)
    )

    print(
        f"Target differential features: "
        f"{len(target_features)}"
    )

    # ============ ID mapping: compound → XCMS feature ============
    # Stage 5 differential_metabolites.csv uses RAMClust compound IDs (C0201),
    # but Stage 2 spectra.mgf uses XCMS feature IDs (FT00033).
    # ramclust_clusters.csv maps: feature_id → cluster (compound number).
    # Compound ID format: C + zero-padded 4-digit cluster number.
    # 有界上溯探测 ramclust_clusters.csv（V3.7）。
    # 此前硬编码 3 层 dirname 反推 outputspace_root + 专名 redundant_feature_filtering，
    # 目录嵌套一不同即反推错层并遍历整棵树。此处与目录名/层数解耦。
    clusters_csv = _find_file_in_run(
        os.path.dirname(differential_csv), "ramclust_clusters.csv"
    )

    if clusters_csv is not None:
        print(f"  Found cluster mapping: {clusters_csv}")
        clusters_df = read_table(clusters_csv)
        # Build reverse mapping: compound ID → set of XCMS feature IDs
        compound_to_features: dict[str, set[str]] = {}
        for _, row in clusters_df.iterrows():
            cluster_num = row.get("cluster", -1)
            if pd.notna(cluster_num) and int(cluster_num) >= 0:
                cid = f"C{int(cluster_num):04d}"
                compound_to_features.setdefault(cid, set()).add(
                    str(row["feature_id"])
                )
        # Expand target_features to include underlying XCMS feature IDs
        expanded = set(target_features)
        mapped_count = 0
        for cid in target_features:
            if cid in compound_to_features:
                expanded.update(compound_to_features[cid])
                mapped_count += 1
        print(
            f"  ID mapping: {mapped_count}/{len(target_features)} "
            f"compounds mapped to {len(expanded)} total feature IDs"
        )
        target_features = expanded
    else:
        print(
            "  WARNING: ramclust_clusters.csv not found — "
            "compound-to-feature ID mapping skipped. "
            "Spectra may not match if IDs differ between stages."
        )


    # ==================== copy feature table =================
    diff_df.to_csv(
        os.path.join(output_dir, "differential_feature_table.csv"),
        index=False
    )


    # ==================== extract MGF spectra ====================
    extracted_blocks = []

    with open(input_mgf) as f:

        current_block = []
        current_title = None
        current_feature_id = None
        current_scans = None
        inside_block = False

        for line in f:

            line_strip = line.strip()

            # BEGIN
            if line_strip == "BEGIN IONS":

                inside_block = True
                current_block = [line]
                current_title = None
                current_feature_id = None
                current_scans = None
                continue

            # END
            if line_strip == "END IONS":

                current_block.append(line)

                if (
                    (current_feature_id or current_title or current_scans) in target_features
                ):
                    extracted_blocks.append(
                        "".join(current_block)
                    )

                inside_block = False
                current_block = []
                current_title = None
                current_feature_id = None
                current_scans = None

                continue

            # inside block
            if inside_block:

                current_block.append(line)

                if line_strip.startswith("TITLE="):

                    current_title = (
                        line_strip
                        .replace("TITLE=", "")
                        .strip()
                    )
                elif line_strip.upper().startswith("FEATURE_ID="):
                    current_feature_id = line_strip.split("=", 1)[1].strip()
                elif line_strip.upper().startswith("SCANS="):
                    current_scans = line_strip.split("=", 1)[1].strip()


    # ============================= save mgf =============================
    if target_features and not extracted_blocks:
        raise ValueError("差异特征 ID 与 MGF 全部不匹配，请检查生产者及 feature/compound ID 映射")
    with open(os.path.join(output_dir, "differential_spectra.mgf"), "w") as f:

        for block in extracted_blocks:

            f.write(block)

            if not block.endswith("\n"):
                f.write("\n")

    print(
        f"✅ Extracted spectra: "
        f"{len(extracted_blocks)}"
    )

    print(
        f"\nOutput files:\n"
        f"MGF: {os.path.join(output_dir, 'differential_spectra.mgf')}\n"
        f"Feature table: {os.path.join(output_dir, 'differential_feature_table.csv')}"
    )
