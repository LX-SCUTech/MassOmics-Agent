import os
import json
import datetime

from .schema import PlanDocument


def save_plan(plan: PlanDocument, plans_dir: str) -> str:
    os.makedirs(plans_dir, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = os.path.join(plans_dir, f"plan_{ts}")
    json_path = base + ".json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json.loads(plan.to_json()), f, ensure_ascii=False, indent=2)
    md_path = base + ".md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(plan.to_markdown())
    return json_path