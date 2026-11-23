from .schema import PlanDocument


def review_loop(planner, plan: PlanDocument) -> PlanDocument:
    """展示计划(Markdown)，循环接收用户审查/修改意见，直到用户确认。返回 (最终plan, 反馈列表)。"""
    feedbacks = []
    while True:
        print("\n" + "=" * 60)
        print("=== 代谢组学分析计划（供审查）===")
        print(plan.to_markdown())
        print("=" * 60)
        try:
            choice = input("\n[ok] 采纳计划 | [x] 输入修改意见 → ").strip()
        except EOFError:
            choice = "ok"  # 非交互/管道输入结束视为采纳
        if not choice or choice.lower() in ("ok", "accept", "y", "yes", "采纳", "同意", "确认"):
            print("\n已采纳计划。")
            return plan, feedbacks
        print(f"收到修改意见: {choice}")
        feedbacks.append(choice)
        plan = planner.revise(plan, choice, origin="user")
        print("\n--- 已根据意见修订计划 ---")