"""New Web review API over the unchanged target planner and executor."""
import hashlib
import json
from pathlib import Path
from web_frontend.backend.agent_b.plan_locate import find_massomics_plan_json, load_plan_document

class ReviewedPlanError(ValueError):
    pass

def resolve_reviewed_plan(output_dir):
    root = Path(output_dir).resolve()
    review_file = root / "analysis_plan.json"
    try:
        review = json.loads(review_file.read_text(encoding="utf-8")) if review_file.is_file() else {}
    except (OSError, ValueError) as exc:
        raise ReviewedPlanError("无法读取当前计划，请重新规划") from exc
    binding = review.get("massomics_plan") if isinstance(review, dict) else None
    if isinstance(binding, dict):
        name = binding.get("path")
        if not isinstance(name, str) or Path(name).name != name or not name.startswith("plan_"):
            raise ReviewedPlanError("审阅计划绑定无效")
        target = (root / name).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise ReviewedPlanError("已审阅计划不存在")
        if hashlib.sha256(target.read_bytes()).hexdigest() != binding.get("sha256"):
            raise ReviewedPlanError("审阅后的计划已变化，请重新规划并确认")
    else:
        # The target A does not write source-version binding fields. Follow its
        # existing plan locator; do not replace its planner/execution semantics.
        target = find_massomics_plan_json(root)
        if target is None:
            raise ReviewedPlanError("当前没有有效分析计划，请先生成并确认计划")
    try:
        load_plan_document(target)
    except (OSError, ValueError) as exc:
        raise ReviewedPlanError("分析计划内容无效") from exc
    return target
