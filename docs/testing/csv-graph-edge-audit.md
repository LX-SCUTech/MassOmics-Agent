# CSV 约束图逐边验证清单

本文件由本轮 audit_graph.py 从当前目录生成。全部边已枚举，但不是全部工具的真实端到端通过报告。

节点 61/66 可规划；按生成条件和输入端口计 578 条边（包含自连接）。

| 验证状态 | 数量 |
|---|---:|
| external_or_edge_not_run | 68 |
| reader_verified | 375 |
| local_consumer_verified | 37 |
| shared_parser_verified | 13 |
| handoff_verified_model_unrun | 33 |
| mapping_condition_verified | 52 |

reader_verified 为真实读取器消费生产格式夹具；local_consumer_verified 还执行下游本地算法；mapping_condition_verified 依赖显式附加映射，R/在线数据库仍未实跑；其余状态不能作为完整链路通过。

完整端口清单及前置条件见 [JSON](csv-graph-edge-audit.json)。

| 生产者 | 消费者 | 参数 | 条件 | 证据状态 |
|---|---|---|---|---|
| ProteoWizard | OpenMS FileConverter | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | XCMS-Centwave | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | MZMine-GirdMass | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | MZMine-ADAP | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | OpenMS-PeakPicking | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | OpenMS-FeatureFinderMetabo | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | KPIC | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | PITracer | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | TracMass | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | PeakOnly | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | XCMS-Obiwarp | input_dir | 常规输出 | external_or_edge_not_run |
| ProteoWizard | MZMine-JointAligner | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | OpenMS FileConverter | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | XCMS-Centwave | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | MZMine-GirdMass | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | MZMine-ADAP | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | OpenMS-PeakPicking | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | OpenMS-FeatureFinderMetabo | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | KPIC | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | PITracer | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | TracMass | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | PeakOnly | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | XCMS-Obiwarp | input_dir | 常规输出 | external_or_edge_not_run |
| ThermoRawFileParser | MZMine-JointAligner | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | OpenMS FileConverter | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | XCMS-Centwave | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | MZMine-GirdMass | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | MZMine-ADAP | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | OpenMS-PeakPicking | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | OpenMS-FeatureFinderMetabo | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | KPIC | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | PITracer | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | TracMass | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | PeakOnly | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | XCMS-Obiwarp | input_dir | 常规输出 | external_or_edge_not_run |
| msconvert | MZMine-JointAligner | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS FileConverter | OpenMS FileConverter | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | XCMS-Centwave | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | MZMine-GirdMass | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | MZMine-ADAP | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | OpenMS-PeakPicking | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | OpenMS-FeatureFinderMetabo | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | KPIC | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | PITracer | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | TracMass | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | PeakOnly | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | XCMS-Obiwarp | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | MZMine-JointAligner | input_dir | {"parameters": {"output_format": "mzML"}} | external_or_edge_not_run |
| OpenMS FileConverter | OpenMS FileConverter | input_dir | {"parameters": {"output_format": "mzXML"}} | external_or_edge_not_run |
| XCMS-Centwave | CAMERA | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | RAMClust | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | mzAnnotation | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | IsoXpress | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | TarMet | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | AssayR | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | FFT-based | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | DTW-based | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | kNN | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | MissForest | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | WaveICA | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | MetNormalizer | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | metaX | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | mixOmics | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | scikit-learn | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | SIMCA | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| XCMS-Centwave | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| XCMS-Centwave | extract_differential_features | input_mgf | {"parameters": {"extract_ms2": true}} | shared_parser_verified |
| XCMS-Centwave | Jaccard | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | Cosine | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | Spectral entropy | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | Spec2Vec | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | MS2DeepScore | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | BLINK | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | MS-BERT | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | CFM-ID | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | SIRIUS | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | DeepMASS | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | CSU-MS2 | input_dir | {"parameters": {"extract_ms2": true}} | handoff_verified_model_unrun |
| XCMS-Centwave | GNPS | input_mgf | {"parameters": {"extract_ms2": true}} | shared_parser_verified |
| XCMS-Centwave | FBMN | input_mgf | {"parameters": {"extract_ms2": true}} | shared_parser_verified |
| XCMS-Centwave | MS2LDA | input_mgf | {"parameters": {"extract_ms2": true}} | shared_parser_verified |
| MZMine-GirdMass | CAMERA | input_dir | 常规输出 | reader_verified |
| MZMine-GirdMass | mzAnnotation | input_dir | 常规输出 | reader_verified |
| MZMine-GirdMass | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| MZMine-GirdMass | FFT-based | input_dir | 常规输出 | reader_verified |
| MZMine-GirdMass | DTW-based | input_dir | 常规输出 | reader_verified |
| MZMine-ADAP | CAMERA | input_dir | 常规输出 | reader_verified |
| MZMine-ADAP | mzAnnotation | input_dir | 常规输出 | reader_verified |
| MZMine-ADAP | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| MZMine-ADAP | FFT-based | input_dir | 常规输出 | reader_verified |
| MZMine-ADAP | DTW-based | input_dir | 常规输出 | reader_verified |
| MZMine-ADAP | extract_differential_features | input_mgf | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | shared_parser_verified |
| MZMine-ADAP | Jaccard | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | Cosine | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | Spectral entropy | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | Spec2Vec | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | MS2DeepScore | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | BLINK | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | MS-BERT | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | CFM-ID | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | SIRIUS | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | DeepMASS | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | CSU-MS2 | input_dir | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | handoff_verified_model_unrun |
| MZMine-ADAP | GNPS | input_mgf | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | shared_parser_verified |
| MZMine-ADAP | FBMN | input_mgf | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | shared_parser_verified |
| MZMine-ADAP | MS2LDA | input_mgf | {"parameters": {"export_ms2": true, "skip_resolver": false, "export_ms2_format": "mgf"}} | shared_parser_verified |
| OpenMS-PeakPicking | OpenMS FileConverter | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | XCMS-Centwave | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | MZMine-GirdMass | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | MZMine-ADAP | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | OpenMS-PeakPicking | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | OpenMS-FeatureFinderMetabo | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | KPIC | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | PITracer | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | TracMass | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | PeakOnly | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | XCMS-Obiwarp | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-PeakPicking | MZMine-JointAligner | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-FeatureFinderMetabo | OpenMS-IsotopeTools | input_dir | 常规输出 | external_or_edge_not_run |
| OpenMS-FeatureFinderMetabo | OpenMS-PeakGroup | input_dir | 常规输出 | external_or_edge_not_run |
| KPIC | CAMERA | input_dir | 常规输出 | reader_verified |
| KPIC | mzAnnotation | input_dir | 常规输出 | reader_verified |
| KPIC | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| KPIC | FFT-based | input_dir | 常规输出 | reader_verified |
| KPIC | DTW-based | input_dir | 常规输出 | reader_verified |
| PITracer | CAMERA | input_dir | 常规输出 | reader_verified |
| PITracer | mzAnnotation | input_dir | 常规输出 | reader_verified |
| PITracer | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| PITracer | FFT-based | input_dir | 常规输出 | reader_verified |
| PITracer | DTW-based | input_dir | 常规输出 | reader_verified |
| TracMass | CAMERA | input_dir | 常规输出 | reader_verified |
| TracMass | mzAnnotation | input_dir | 常规输出 | reader_verified |
| TracMass | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| TracMass | FFT-based | input_dir | 常规输出 | reader_verified |
| TracMass | DTW-based | input_dir | 常规输出 | reader_verified |
| PeakOnly | CAMERA | input_dir | 常规输出 | reader_verified |
| PeakOnly | mzAnnotation | input_dir | 常规输出 | reader_verified |
| PeakOnly | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| PeakOnly | FFT-based | input_dir | 常规输出 | reader_verified |
| PeakOnly | DTW-based | input_dir | 常规输出 | reader_verified |
| CAMERA | CAMERA | input_dir | 常规输出 | reader_verified |
| CAMERA | mzAnnotation | input_dir | 常规输出 | reader_verified |
| CAMERA | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| CAMERA | FFT-based | input_dir | 常规输出 | reader_verified |
| CAMERA | DTW-based | input_dir | 常规输出 | reader_verified |
| CAMERA | CAMERA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | RAMClust | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | mzAnnotation | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | IsoXpress | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | TarMet | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | AssayR | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | XCMS-LOESS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | FFT-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | DTW-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | kNN | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | MissForest | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | Bayesian PCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | WaveICA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | MetNormalizer | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | MetaboGroupS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | metaX | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | mixOmics | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | scikit-learn | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | SIMCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | DeepLearning-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| CAMERA | FBMN | input_feature_table | {"input_artifact_type": "feature_table_directory"} | local_consumer_verified |
| RAMClust | CAMERA | input_dir | 常规输出 | reader_verified |
| RAMClust | RAMClust | input_dir | 常规输出 | reader_verified |
| RAMClust | mzAnnotation | input_dir | 常规输出 | reader_verified |
| RAMClust | IsoXpress | input_dir | 常规输出 | reader_verified |
| RAMClust | TarMet | input_dir | 常规输出 | reader_verified |
| RAMClust | AssayR | input_dir | 常规输出 | reader_verified |
| RAMClust | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| RAMClust | FFT-based | input_dir | 常规输出 | reader_verified |
| RAMClust | DTW-based | input_dir | 常规输出 | reader_verified |
| RAMClust | kNN | input_dir | 常规输出 | reader_verified |
| RAMClust | MissForest | input_dir | 常规输出 | reader_verified |
| RAMClust | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| RAMClust | WaveICA | input_dir | 常规输出 | reader_verified |
| RAMClust | MetNormalizer | input_dir | 常规输出 | reader_verified |
| RAMClust | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| RAMClust | metaX | input_dir | 常规输出 | reader_verified |
| RAMClust | mixOmics | input_dir | 常规输出 | reader_verified |
| RAMClust | scikit-learn | input_dir | 常规输出 | reader_verified |
| RAMClust | SIMCA | input_dir | 常规输出 | reader_verified |
| RAMClust | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| RAMClust | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| mzAnnotation | CAMERA | input_dir | 常规输出 | reader_verified |
| mzAnnotation | mzAnnotation | input_dir | 常规输出 | reader_verified |
| mzAnnotation | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| mzAnnotation | FFT-based | input_dir | 常规输出 | reader_verified |
| mzAnnotation | DTW-based | input_dir | 常规输出 | reader_verified |
| mzAnnotation | CAMERA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | RAMClust | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | mzAnnotation | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | IsoXpress | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | TarMet | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | AssayR | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | XCMS-LOESS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | FFT-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | DTW-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | kNN | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | MissForest | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | Bayesian PCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | WaveICA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | MetNormalizer | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | MetaboGroupS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | metaX | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | mixOmics | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | scikit-learn | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | SIMCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | DeepLearning-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| mzAnnotation | FBMN | input_feature_table | {"input_artifact_type": "feature_table_directory"} | local_consumer_verified |
| XCMS-Obiwarp | CAMERA | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | RAMClust | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | mzAnnotation | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | IsoXpress | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | TarMet | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | AssayR | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | FFT-based | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | DTW-based | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | kNN | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | MissForest | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | WaveICA | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | MetNormalizer | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | metaX | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | mixOmics | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | scikit-learn | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | SIMCA | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| XCMS-Obiwarp | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| XCMS-LOESS | CAMERA | input_dir | 常规输出 | reader_verified |
| XCMS-LOESS | mzAnnotation | input_dir | 常规输出 | reader_verified |
| XCMS-LOESS | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| XCMS-LOESS | FFT-based | input_dir | 常规输出 | reader_verified |
| XCMS-LOESS | DTW-based | input_dir | 常规输出 | reader_verified |
| XCMS-LOESS | CAMERA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | RAMClust | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | mzAnnotation | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | IsoXpress | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | TarMet | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | AssayR | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | XCMS-LOESS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | FFT-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | DTW-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | kNN | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | MissForest | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | Bayesian PCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | WaveICA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | MetNormalizer | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | MetaboGroupS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | metaX | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | mixOmics | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | scikit-learn | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | SIMCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | DeepLearning-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| XCMS-LOESS | FBMN | input_feature_table | {"input_artifact_type": "feature_table_directory"} | local_consumer_verified |
| MZMine-JointAligner | CAMERA | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | RAMClust | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | mzAnnotation | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | IsoXpress | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | TarMet | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | AssayR | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | FFT-based | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | DTW-based | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | kNN | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | MissForest | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | WaveICA | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | MetNormalizer | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | metaX | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | mixOmics | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | scikit-learn | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | SIMCA | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| MZMine-JointAligner | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| OpenMS-PeakGroup | CAMERA | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | RAMClust | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | mzAnnotation | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | IsoXpress | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | TarMet | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | AssayR | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | FFT-based | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | DTW-based | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | kNN | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | MissForest | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | WaveICA | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | MetNormalizer | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | metaX | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | mixOmics | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | scikit-learn | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | SIMCA | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| OpenMS-PeakGroup | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| FFT-based | CAMERA | input_dir | 常规输出 | reader_verified |
| FFT-based | mzAnnotation | input_dir | 常规输出 | reader_verified |
| FFT-based | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| FFT-based | FFT-based | input_dir | 常规输出 | reader_verified |
| FFT-based | DTW-based | input_dir | 常规输出 | reader_verified |
| FFT-based | CAMERA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | RAMClust | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | mzAnnotation | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | IsoXpress | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | TarMet | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | AssayR | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | XCMS-LOESS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | FFT-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | DTW-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | kNN | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | MissForest | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | Bayesian PCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | WaveICA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | MetNormalizer | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | MetaboGroupS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | metaX | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | mixOmics | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | scikit-learn | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | SIMCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | DeepLearning-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| FFT-based | FBMN | input_feature_table | {"input_artifact_type": "feature_table_directory"} | local_consumer_verified |
| DTW-based | CAMERA | input_dir | 常规输出 | reader_verified |
| DTW-based | mzAnnotation | input_dir | 常规输出 | reader_verified |
| DTW-based | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| DTW-based | FFT-based | input_dir | 常规输出 | reader_verified |
| DTW-based | DTW-based | input_dir | 常规输出 | reader_verified |
| DTW-based | CAMERA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | RAMClust | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | mzAnnotation | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | IsoXpress | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | TarMet | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | AssayR | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | XCMS-LOESS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | FFT-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | DTW-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | kNN | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | MissForest | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | Bayesian PCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | WaveICA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | MetNormalizer | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | MetaboGroupS | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | metaX | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | mixOmics | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | scikit-learn | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | SIMCA | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | DeepLearning-based | input_dir | {"input_artifact_type": "feature_table_directory"} | reader_verified |
| DTW-based | FBMN | input_feature_table | {"input_artifact_type": "feature_table_directory"} | local_consumer_verified |
| kNN | CAMERA | input_dir | 常规输出 | reader_verified |
| kNN | RAMClust | input_dir | 常规输出 | reader_verified |
| kNN | mzAnnotation | input_dir | 常规输出 | reader_verified |
| kNN | IsoXpress | input_dir | 常规输出 | reader_verified |
| kNN | TarMet | input_dir | 常规输出 | reader_verified |
| kNN | AssayR | input_dir | 常规输出 | reader_verified |
| kNN | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| kNN | FFT-based | input_dir | 常规输出 | reader_verified |
| kNN | DTW-based | input_dir | 常规输出 | reader_verified |
| kNN | kNN | input_dir | 常规输出 | reader_verified |
| kNN | MissForest | input_dir | 常规输出 | reader_verified |
| kNN | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| kNN | WaveICA | input_dir | 常规输出 | reader_verified |
| kNN | MetNormalizer | input_dir | 常规输出 | reader_verified |
| kNN | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| kNN | metaX | input_dir | 常规输出 | reader_verified |
| kNN | mixOmics | input_dir | 常规输出 | reader_verified |
| kNN | scikit-learn | input_dir | 常规输出 | reader_verified |
| kNN | SIMCA | input_dir | 常规输出 | reader_verified |
| kNN | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| kNN | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| MissForest | CAMERA | input_dir | 常规输出 | reader_verified |
| MissForest | RAMClust | input_dir | 常规输出 | reader_verified |
| MissForest | mzAnnotation | input_dir | 常规输出 | reader_verified |
| MissForest | IsoXpress | input_dir | 常规输出 | reader_verified |
| MissForest | TarMet | input_dir | 常规输出 | reader_verified |
| MissForest | AssayR | input_dir | 常规输出 | reader_verified |
| MissForest | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| MissForest | FFT-based | input_dir | 常规输出 | reader_verified |
| MissForest | DTW-based | input_dir | 常规输出 | reader_verified |
| MissForest | kNN | input_dir | 常规输出 | reader_verified |
| MissForest | MissForest | input_dir | 常规输出 | reader_verified |
| MissForest | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| MissForest | WaveICA | input_dir | 常规输出 | reader_verified |
| MissForest | MetNormalizer | input_dir | 常规输出 | reader_verified |
| MissForest | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| MissForest | metaX | input_dir | 常规输出 | reader_verified |
| MissForest | mixOmics | input_dir | 常规输出 | reader_verified |
| MissForest | scikit-learn | input_dir | 常规输出 | reader_verified |
| MissForest | SIMCA | input_dir | 常规输出 | reader_verified |
| MissForest | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| MissForest | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| Bayesian PCA | CAMERA | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | RAMClust | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | mzAnnotation | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | IsoXpress | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | TarMet | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | AssayR | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | FFT-based | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | DTW-based | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | kNN | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | MissForest | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | WaveICA | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | MetNormalizer | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | metaX | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | mixOmics | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | scikit-learn | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | SIMCA | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| Bayesian PCA | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| WaveICA | CAMERA | input_dir | 常规输出 | reader_verified |
| WaveICA | RAMClust | input_dir | 常规输出 | reader_verified |
| WaveICA | mzAnnotation | input_dir | 常规输出 | reader_verified |
| WaveICA | IsoXpress | input_dir | 常规输出 | reader_verified |
| WaveICA | TarMet | input_dir | 常规输出 | reader_verified |
| WaveICA | AssayR | input_dir | 常规输出 | reader_verified |
| WaveICA | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| WaveICA | FFT-based | input_dir | 常规输出 | reader_verified |
| WaveICA | DTW-based | input_dir | 常规输出 | reader_verified |
| WaveICA | kNN | input_dir | 常规输出 | reader_verified |
| WaveICA | MissForest | input_dir | 常规输出 | reader_verified |
| WaveICA | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| WaveICA | WaveICA | input_dir | 常规输出 | reader_verified |
| WaveICA | MetNormalizer | input_dir | 常规输出 | reader_verified |
| WaveICA | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| WaveICA | metaX | input_dir | 常规输出 | reader_verified |
| WaveICA | mixOmics | input_dir | 常规输出 | reader_verified |
| WaveICA | scikit-learn | input_dir | 常规输出 | reader_verified |
| WaveICA | SIMCA | input_dir | 常规输出 | reader_verified |
| WaveICA | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| WaveICA | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| MetNormalizer | CAMERA | input_dir | 常规输出 | reader_verified |
| MetNormalizer | RAMClust | input_dir | 常规输出 | reader_verified |
| MetNormalizer | mzAnnotation | input_dir | 常规输出 | reader_verified |
| MetNormalizer | IsoXpress | input_dir | 常规输出 | reader_verified |
| MetNormalizer | TarMet | input_dir | 常规输出 | reader_verified |
| MetNormalizer | AssayR | input_dir | 常规输出 | reader_verified |
| MetNormalizer | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| MetNormalizer | FFT-based | input_dir | 常规输出 | reader_verified |
| MetNormalizer | DTW-based | input_dir | 常规输出 | reader_verified |
| MetNormalizer | kNN | input_dir | 常规输出 | reader_verified |
| MetNormalizer | MissForest | input_dir | 常规输出 | reader_verified |
| MetNormalizer | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| MetNormalizer | WaveICA | input_dir | 常规输出 | reader_verified |
| MetNormalizer | MetNormalizer | input_dir | 常规输出 | reader_verified |
| MetNormalizer | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| MetNormalizer | metaX | input_dir | 常规输出 | reader_verified |
| MetNormalizer | mixOmics | input_dir | 常规输出 | reader_verified |
| MetNormalizer | scikit-learn | input_dir | 常规输出 | reader_verified |
| MetNormalizer | SIMCA | input_dir | 常规输出 | reader_verified |
| MetNormalizer | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| MetNormalizer | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| MetaboGroupS | CAMERA | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | RAMClust | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | mzAnnotation | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | IsoXpress | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | TarMet | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | AssayR | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | XCMS-LOESS | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | FFT-based | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | DTW-based | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | kNN | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | MissForest | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | Bayesian PCA | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | WaveICA | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | MetNormalizer | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | MetaboGroupS | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | metaX | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | mixOmics | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | scikit-learn | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | SIMCA | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | DeepLearning-based | input_dir | 常规输出 | reader_verified |
| MetaboGroupS | FBMN | input_feature_table | 常规输出 | local_consumer_verified |
| metaX | extract_differential_features | differential_csv | 常规输出 | local_consumer_verified |
| metaX | MetaboAnalyst | input_dir | 常规输出 | mapping_condition_verified |
| metaX | mummichog | input_dir | 常规输出 | mapping_condition_verified |
| metaX | GSEA | input_dir | 常规输出 | mapping_condition_verified |
| mixOmics | extract_differential_features | differential_csv | 常规输出 | local_consumer_verified |
| mixOmics | MetaboAnalyst | input_dir | 常规输出 | mapping_condition_verified |
| mixOmics | mummichog | input_dir | 常规输出 | mapping_condition_verified |
| mixOmics | GSEA | input_dir | 常规输出 | mapping_condition_verified |
| scikit-learn | extract_differential_features | differential_csv | 常规输出 | local_consumer_verified |
| scikit-learn | MetaboAnalyst | input_dir | 常规输出 | mapping_condition_verified |
| scikit-learn | mummichog | input_dir | 常规输出 | mapping_condition_verified |
| scikit-learn | GSEA | input_dir | 常规输出 | mapping_condition_verified |
| SIMCA | extract_differential_features | differential_csv | 常规输出 | local_consumer_verified |
| SIMCA | MetaboAnalyst | input_dir | 常规输出 | mapping_condition_verified |
| SIMCA | mummichog | input_dir | 常规输出 | mapping_condition_verified |
| SIMCA | GSEA | input_dir | 常规输出 | mapping_condition_verified |
| DeepLearning-based | extract_differential_features | differential_csv | 常规输出 | local_consumer_verified |
| extract_differential_features | extract_differential_features | differential_csv | 常规输出 | shared_parser_verified |
| extract_differential_features | extract_differential_features | input_mgf | 常规输出 | shared_parser_verified |
| extract_differential_features | Jaccard | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | Cosine | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | Spectral entropy | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | Spec2Vec | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | MS2DeepScore | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | BLINK | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | MS-BERT | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | CFM-ID | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | SIRIUS | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | DeepMASS | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | CSU-MS2 | input_dir | 常规输出 | handoff_verified_model_unrun |
| extract_differential_features | GNPS | input_mgf | 常规输出 | shared_parser_verified |
| extract_differential_features | FBMN | input_mgf | 常规输出 | shared_parser_verified |
| extract_differential_features | MS2LDA | input_mgf | 常规输出 | shared_parser_verified |
| Jaccard | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| Jaccard | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| Jaccard | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| Jaccard | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| Jaccard | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| Cosine | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| Cosine | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| Cosine | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| Cosine | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| Cosine | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| Spectral entropy | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| Spectral entropy | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| Spectral entropy | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| Spectral entropy | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| Spectral entropy | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| Spec2Vec | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| Spec2Vec | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| Spec2Vec | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| Spec2Vec | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| Spec2Vec | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| MS2DeepScore | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| MS2DeepScore | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| MS2DeepScore | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| MS2DeepScore | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| MS2DeepScore | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| BLINK | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| BLINK | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| BLINK | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| BLINK | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| BLINK | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| MS-BERT | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| MS-BERT | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| MS-BERT | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| MS-BERT | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| MS-BERT | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| CFM-ID | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| CFM-ID | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| CFM-ID | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| CFM-ID | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| CFM-ID | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| SIRIUS | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| SIRIUS | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| SIRIUS | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| SIRIUS | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| SIRIUS | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| DeepMASS | MolNetEnhancer | annotation_csv | 常规输出 | local_consumer_verified |
| DeepMASS | HMDB | input_dir | 常规输出 | mapping_condition_verified |
| DeepMASS | KEGG | input_dir | 常规输出 | mapping_condition_verified |
| DeepMASS | Reactome | input_dir | 常规输出 | mapping_condition_verified |
| DeepMASS | BioCyc | input_dir | 常规输出 | mapping_condition_verified |
| CSU-MS2 | MolNetEnhancer | annotation_csv | 常规输出 | external_or_edge_not_run |
| CSU-MS2 | HMDB | input_dir | 常规输出 | external_or_edge_not_run |
| CSU-MS2 | KEGG | input_dir | 常规输出 | external_or_edge_not_run |
| CSU-MS2 | Reactome | input_dir | 常规输出 | external_or_edge_not_run |
| CSU-MS2 | BioCyc | input_dir | 常规输出 | external_or_edge_not_run |
| GNPS | MolNetEnhancer | network_edges_csv | 常规输出 | local_consumer_verified |
| GNPS | MolNetEnhancer | network_nodes_csv | 常规输出 | local_consumer_verified |
| FBMN | MolNetEnhancer | network_edges_csv | 常规输出 | local_consumer_verified |
| FBMN | MolNetEnhancer | network_nodes_csv | 常规输出 | local_consumer_verified |
| MolNetEnhancer | MolNetEnhancer | network_edges_csv | 常规输出 | local_consumer_verified |
| MolNetEnhancer | MolNetEnhancer | network_nodes_csv | 常规输出 | local_consumer_verified |
