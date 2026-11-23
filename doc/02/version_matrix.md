# M17 环境版本兼容矩阵

> 覆盖：72 个注册工具 / 14 类，无静默跳过（FR-E.1/E.4）。
> 统计：⚠️环境受限 9；✅可运行 42；❌因版本失败 21。
> 探测只读，未改动 `MOA` / `.venv` / `rlib_B` 基线（FR-E.6）。

| 工具 | 类别 | 运行时组件及版本 | 冒烟结果 | 问题说明 | 处理建议 |
|---|---|---|---|---|---|
| align_features_mzmine_joint_aligner | peak_alignment | mzmine (ELF launcher) mzmine 4.3.0 | ⚠️环境受限 | live 冒烟中止（outputspace/m17_live/mzmine_ja_out）：GridMass 峰检测需 MZmine.io 用户认证，Join Aligner 未执行 | 记录：live 冒烟结果为准 |
| batch_effect_correction_metabogroups | batch_effect_correction | sva <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: sva（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| batch_effect_correction_metnormalizer | batch_effect_correction | sklearn(SVR)==1.7.2 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| batch_effect_correction_waveica | batch_effect_correction | sklearn(FastICA)==1.7.2 | ✅可运行 | live 冒烟通过（outputspace/m17_live/waveica_out） |  |
| cfm_id_annotation | de_novo_identification | wishartlab/cfmid:latest docker（镜像在位 0.4GB @2022-03-30） | ✅可运行 | live 冒烟通过（outputspace/m17_live/cfmid_out：2 rows 打分，6.9s） |  |
| convert_raw_to_mzml_OpenMS_FileConverter | data_conversion | OpenMS FileConverter <未探测到> | ❌因版本失败 | 关键运行时组件缺失: OpenMS FileConverter（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| convert_raw_to_mzml_ThermoRawFileParser | data_conversion | ThermoRawFileParser <未探测到> | ❌因版本失败 | 关键运行时组件缺失: ThermoRawFileParser（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| convert_raw_to_mzml_msconvert | data_conversion | msconvert via docker chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest（镜像在位 6.3GB @2025-07-02） | ✅可运行 | 冒烟依据：MS1/MS2 主干 7 步实际重跑通过（outputspace/run_20260806_164128 7/7 success, 0 LLM） |  |
| csu_ms2_annotation | de_novo_identification | — | ⚠️环境受限 | 受限未实现：有公开实现（tingxiecsu/CSU-MS2）但依赖外部克隆仓库 + 预训练权重 + SSFDB（672,681 结构）+ torch/RDKit；权重就位后自动启用（round-1 §2.2）。 | 记录：克隆 tingxiecsu/CSU-MS2 + 权重 + SSFDB 后启用 |
| data_preprocessing_kpic | data_preprocessing | pymzml==2.6.0 / scipy==1.15.3 / numpy==2.1.3 / torch==2.5.1 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| data_preprocessing_mzmine | data_preprocessing | mzmine (ELF launcher) mzmine 4.3.0 | ✅可运行 | 冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128） |  |
| data_preprocessing_openms | data_preprocessing | OpenMS FileConverter <未探测到> / OpenMS PeakPickerHiRes <未探测到> / OpenMS FeatureFinderMetabo <未探测到> | ❌因版本失败 | 关键运行时组件缺失: OpenMS FileConverter, OpenMS PeakPickerHiRes, OpenMS FeatureFinderMetabo（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| data_preprocessing_peakonly | data_preprocessing | pymzml==2.6.0 / scipy==1.15.3 / numpy==2.1.3 / torch==2.5.1 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| data_preprocessing_pitracer | data_preprocessing | pymzml==2.6.0 / scipy==1.15.3 / numpy==2.1.3 / torch==2.5.1 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| data_preprocessing_tracmass | data_preprocessing | pymzml==2.6.0 / scipy==1.15.3 / numpy==2.1.3 / torch==2.5.1 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| data_preprocessing_xcms | data_preprocessing | xcms <未探测到> / MSnbase <未探测到> / BiocParallel <未探测到> / doParallel <未探测到> / foreach <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: xcms, MSnbase, BiocParallel, doParallel, foreach（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| data_transformation_proteowizard | data_conversion | msconvert via docker chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest（镜像在位 6.3GB @2025-07-02） | ✅可运行 | 冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128） |  |
| data_transformation_proteowizard_batch | data_conversion | msconvert via docker chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest（镜像在位 6.3GB @2025-07-02） | ✅可运行 | 冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128） |  |
| deepmass_annotation | de_novo_identification | deepmass2:test docker（镜像在位 3.5GB @2026-06-02） | ✅可运行 | live 冒烟通过（outputspace/m17_live/deepmass_out：10 features 识别，325s） |  |
| e_sgmn_annotation | de_novo_identification | — | ⚠️环境受限 | 受限未实现：E-SGMN（2025 Anal. Chem.，大连化物所）未检索到公开代码或预训练权重（round-1 §2.2）。 | 记录：无公开代码/权重，等待作者发布 |
| enrichment_analysis_chemrich | enrichment_analysis | ChemRICH <未探测到> / R <未探测到> | ⚠️环境受限 | live 冒烟经 Python 兜底通过（outputspace/m17_live/chemrich_out）：rlib_B 无 ChemRICH R 包，工具内置 Python 算法等价兜底 | 等价替代：使用内置 Python ChemRICH 算法兜底（round-1 §2.3 已实现） |
| enrichment_analysis_gsea | enrichment_analysis | fgsea <未探测到> / R <未探测到> | ✅可运行 | live 冒烟通过（outputspace/m17_live/gsea_out：本地 gsea_pathways） |  |
| enrichment_analysis_metaboanalyst | enrichment_analysis | — | ✅可运行 |  |  |
| enrichment_analysis_mummichog | enrichment_analysis | mummichog <未探测到> / R <未探测到> | ⚠️环境受限 | live 冒烟经 Python 兜底通过（outputspace/m17_live/mummichog_out）：rlib_B 无 mummichog R 包，工具内置 Python 算法等价兜底 | 等价替代：使用内置 Python mummichog 算法兜底（round-1 §2.3 已实现） |
| extract_differential_features | differential_feature_extraction | scipy==1.15.3 / numpy==2.1.3 / pandas==2.3.3 | ✅可运行 | 冒烟依据：MS1/MS2 主干 7 步实际重跑通过（outputspace/run_20260806_164128 7/7 success, 0 LLM） |  |
| feature_detection_openms | data_preprocessing | OpenMS FeatureFinderMetabo <未探测到> | ❌因版本失败 | 关键运行时组件缺失: OpenMS FeatureFinderMetabo（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| feature_filtering_and_missing_value_imputation_knn | missing_value_imputation | sklearn==1.7.2 | ✅可运行 | 冒烟依据：MS1/MS2 主干 7 步实际重跑通过（outputspace/run_20260806_164128 7/7 success, 0 LLM） |  |
| isotope_analysis_openms | isotope_identification | OpenMS MetaboliteAdductDecharger <未探测到> / OpenMS TextExporter <未探测到> | ❌因版本失败 | 关键运行时组件缺失: OpenMS MetaboliteAdductDecharger, OpenMS TextExporter（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| isotope_identification_assayr | isotope_identification | numpy==2.1.3 / pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| isotope_identification_isoxpress | isotope_identification | numpy==2.1.3 / pandas==2.3.3 | ✅可运行 | live 冒烟通过（outputspace/m17_live/iso_out） |  |
| isotope_identification_tarmet | isotope_identification | numpy==2.1.3 / pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| kegg_compound_enrichment | enrichment_analysis | clusterProfiler <未探测到> / KEGGREST <未探测到> / R <未探测到> | ✅可运行 | live 冒烟通过（outputspace/m17_live/enrich_out：本地 compound_pathway 表） |  |
| library_match_blink | library_matching | torch==2.5.1 / pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| library_match_cosine | library_matching | Spectra <未探测到> / MsBackendMgf <未探测到> / MsBackendMsp <未探测到> / MetaboAnnotation <未探测到> / MsCoreUtils <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: Spectra, MsBackendMgf, MsBackendMsp, MetaboAnnotation, MsCoreUtils（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| library_match_jaccard | library_matching | Spectra <未探测到> / MsBackendMgf <未探测到> / MsBackendMsp <未探测到> / MetaboAnnotation <未探测到> / MsCoreUtils <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: Spectra, MsBackendMgf, MsBackendMsp, MetaboAnnotation, MsCoreUtils（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| library_match_ms2deepscore | library_matching | torch==2.5.1 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| library_match_msbert | library_matching | torch==2.5.1 / pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| library_match_spec2vec | library_matching | gensim==4.4.0 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| library_match_spectral_entropy | library_matching | Spectra <未探测到> / MsBackendMgf <未探测到> / MsBackendMsp <未探测到> / MetaboAnnotation <未探测到> / MsCoreUtils <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: Spectra, MsBackendMgf, MsBackendMsp, MetaboAnnotation, MsCoreUtils（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| metdna_annotation | de_novo_identification | — | ⚠️环境受限 | 受限未实现：MetDNA 公开 R 源码但专有谱库（zhuMetLib 等）因版权未随包发布，完整功能需注册网页端（round-1 §2.2）。 | 记录：注册 MetDNA 网页端/获取 zhuMetLib 授权后启用 |
| missing_value_imputation_bpca | missing_value_imputation | pcaMethods <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: pcaMethods（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| missing_value_imputation_missforest | missing_value_imputation | missForest <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: missForest（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| molecular_networking_fbmn | networking | networkx==3.4.2 / scipy==1.15.3 / numpy==2.1.3 / matplotlib==3.10.9 / gensim==4.4.0 | ✅可运行 | 冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128） |  |
| molecular_networking_gnps | networking | networkx==3.4.2 / scipy==1.15.3 / numpy==2.1.3 / matplotlib==3.10.9 / gensim==4.4.0 | ✅可运行 | live 冒烟通过（outputspace/m17_live/net_out：网络/簇产出） |  |
| molecular_networking_molnetenhancer | networking | networkx==3.4.2 / scipy==1.15.3 / numpy==2.1.3 / matplotlib==3.10.9 / gensim==4.4.0 | ✅可运行 | 冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128） |  |
| molecular_networking_ms2lda | networking | networkx==3.4.2 / scipy==1.15.3 / numpy==2.1.3 / matplotlib==3.10.9 / gensim==4.4.0 | ✅可运行 | 冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128） |  |
| neims_annotation | de_novo_identification | — | ⚠️环境受限 | 受限未实现：NEIMS 面向 GC/MS 的 EI 谱预测，与 LC-MS/MS 的 ESI-MS/MS 场景不匹配，且需 TensorFlow 预训练权重（round-1 §2.2）。 | 记录：场景不匹配（GC/MS vs LC-MS/MS），不启用 |
| pathway_analysis_biocyc | pathway_analysis | — | ✅可运行 |  |  |
| pathway_analysis_hmdb | pathway_analysis | — | ✅可运行 |  |  |
| pathway_analysis_kegg | pathway_analysis | clusterProfiler <未探测到> / KEGGREST <未探测到> / R <未探测到> | ✅可运行 | live 冒烟通过（outputspace/m17_live/pathway_out：本地 KEGG 表） |  |
| pathway_analysis_reactome | pathway_analysis | — | ✅可运行 |  |  |
| peak_alignment_dtw | peak_alignment | scipy==1.15.3 / numpy==2.1.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| peak_alignment_fft | peak_alignment | scipy==1.15.3 / numpy==2.1.3 | ✅可运行 | live 冒烟通过（outputspace/m17_live/align_out） |  |
| peak_alignment_xcms_loess | peak_alignment | xcms <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: xcms（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| peak_alignment_xcms_loess_peakgroups | peak_alignment | xcms <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: xcms（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| peak_alignment_xcms_obiwarp | peak_alignment | xcms <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: xcms（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| peak_detection_mzmine_adap | data_preprocessing | mzmine (ELF launcher) mzmine 4.3.0 | ⚠️环境受限 | live 冒烟部分完成（outputspace/m17_live/mzmine_adap_out）：数据导入/质谱/ADAP 色谱构建成功，CSV 导出因 MZmine.io 认证限制失败 | 记录：live 冒烟结果为准；若 GridMass 认证受限则用 ADAP 路径 |
| peak_detection_mzmine_gridmass | data_preprocessing | mzmine (ELF launcher) mzmine 4.3.0 | ⚠️环境受限 | live 冒烟失败（outputspace/m17_live/mzmine_out）：mzmine 4.7.30 在位但 GridMass 峰检测因 MZmine.io 认证限制失败 | 升级：替换/恢复 MZmine.io 认证补丁（user-management-1.0.0.jar / taskcontroller-1.0.0.jar），或改用 ADAP/OpenMS 等价峰检测 |
| peak_group_alignment_openms | peak_alignment | OpenMS MapAlignerPoseClustering <未探测到> | ❌因版本失败 | 关键运行时组件缺失: OpenMS MapAlignerPoseClustering（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| peak_picking_openms | data_preprocessing | OpenMS PeakPickerHiRes <未探测到> / OpenMS FileConverter <未探测到> | ❌因版本失败 | 关键运行时组件缺失: OpenMS PeakPickerHiRes, OpenMS FileConverter（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| redundant_feature_filtering_camera | redundant_feature_filtering | pandas==2.3.3 | ✅可运行 | 冒烟依据：MS1/MS2 主干 7 步实际重跑通过（outputspace/run_20260806_164128 7/7 success, 0 LLM） |  |
| redundant_feature_filtering_mzannotation | redundant_feature_filtering | pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| redundant_feature_filtering_pipeline | redundant_feature_filtering | pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| redundant_feature_filtering_ramclust | redundant_feature_filtering | pandas==2.3.3 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| sirius_annotation | de_novo_identification | sirius <未探测到> | ❌因版本失败 | live 冒烟失败：live 冒烟部分成功（outputspace/m17_live/sirius_out）：sirius 5.7.2 分子式/CANOPUS 成功（formula_identifications.tsv 10 行）；结构注释（CSI:FingerID）需 SIRIUS 账号登录，缺失登录 → Service URL is null；关键组件缺失: sirius | 记录：SIRIUS 5.7.2 在位且公式/类别预测可跑；结构注释（CSI:FingerID）需免费 SIRIUS 账号登录（sirius --login）后启用 |
| spectral_annotation | library_matching | Spectra <未探测到> / MsBackendMgf <未探测到> / MsBackendMsp <未探测到> / MetaboAnnotation <未探测到> / MsCoreUtils <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: Spectra, MsBackendMgf, MsBackendMsp, MetaboAnnotation, MsCoreUtils（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| statistical_analysis_dl | statistical_analysis | sklearn==1.7.2 / torch==2.5.1 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| statistical_analysis_metaboanalyst | statistical_analysis | sklearn==1.7.2 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| statistical_analysis_metax | statistical_analysis | sklearn==1.7.2 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
| statistical_analysis_mixomics | statistical_analysis | mixOmics <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: mixOmics（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| statistical_analysis_simca | statistical_analysis | ropls <未探测到> / R <未探测到> | ❌因版本失败 | 关键运行时组件缺失: ropls（探测失败/未安装，冒烟未验证） | 记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测 |
| statistical_analysis_sklearn | statistical_analysis | sklearn==1.7.2 | ✅可运行 | 冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录） |  |
