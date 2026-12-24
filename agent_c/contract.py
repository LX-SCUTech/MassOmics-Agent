"""Public description of the current Agent C handoff."""

CONTRACT_VERSION = "2.0"
CONTRACT_ID = "massagent.agent_c.v2"


def contract_document() -> dict:
    from plan.contract import contract_document as planning
    from agent_b.contract import contract_document as execution

    a, b = planning(), execution()
    role = "核对 B 的交接，生成共享科学事实、图件和报告"
    return {
        "role": role,
        "module": "agent_c",
        "input": b["output"],
        "output": ["<B运行目录>/agent_c_output/<C版本>/"],
        "must_not": ["修改上游数据或计划", "重新执行 B 的计算工具"],
        "contract_id": CONTRACT_ID,
        "contract_version": CONTRACT_VERSION,
        "roles": {"A": a["role"], "B": b["role"], "C": role},
        "inputs": {
            "results_dir": "本次 B 的时间戳运行目录",
            "required_files": {
                "plan_final.json": "最终计划、用户原始要求、各步骤与子任务的实际参数和状态",
                "artifact_manifest.json": "与最终记录属于同次运行的正式产物清单",
            },
            "options": {
                "output_dir": "默认使用本次 B 目录下的 agent_c_output。独立运行可指定绑定本次 B 的目录，网页会话固定使用默认目录",
                "language": "按用户设置或使用的语言生成报告",
                "goal_text": "补充本次的作图或报告要求",
                "report_only": "复用当前版本与本次交接一致且已审核的图件，生成新版本",
                "figure_edit": "网页重写时可明确选择一张本会话编辑图，核对版本、来源及内容后复审单图和相关组图",
                "use_literature": "是否读取和引用文献",
            },
        },
        "versions": {
            "layout": "每次生成或重写均保存到独立时间戳子目录，以下输出属于该版本",
            "current.json": "版本根目录记录当前版本、快照号和上次完整版本，失败不替换当前版本",
            "status": {"ok": "完整交付", "partial": "部分交付，缺失项见本版清单"},
            "latest_pdf.json": "当前版可按快照号从定稿与原图重新导出，另存副本并登记，保留原 PDF",
        },
        "outputs": {
            "report_facts.json": "共享科学事实",
            "results_inventory.json": "核对后使用的产物清单",
            "figures/": "正式图件及待审预览",
            "final_report.md": "报告定稿",
            "final_report.pdf": "从同一份定稿导出的 PDF",
            "agent_c_manifest.json": "交付状态及产物索引",
        },
        "python": "from agent_c import run_agent_c, inventory_results",
        "cli": "python -m agent_c --results-dir RUN_DIR",
        "history": "可查看完整及部分历史交付，历史版本只读，旧计划不能重跑新版 C",
    }
