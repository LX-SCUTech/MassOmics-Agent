"""Agent B 对外说明。"""


def contract_document():
    return {
        "role": "按实际数据选择参数，执行分析并登记实际结果",
        "module": "agent_b",
        "input": ["已确认的计划及版本和内容指纹", "本次数据及分析需要的样本信息"],
        "output": ["plan_final.json", "artifact_manifest.json"],
        "must_not": ["在重规划时修改已完成步骤", "编写报告"],
        "python": "from run_executor import run_execution",
        "canonical_files": {
            "b_output_layout": "outputspace/<会话目录>/<B 时间戳目录>/，具体文件见 artifact_manifest.json",
            "feature_table_directory": ["采用清单登记的特征表及其编号来源，区分测量数据和特征定义"],
            "imputed_feature_table_directory": ["使用清单登记的实际处理结果及处理记录"],
            "spectra_directory": ["按正式产物登记的谱图及对应特征编号取用"],
            "supervised_stats": ["按实际比较分别记录分组、模型、参数、状态和输出路径"],
        },
    }
