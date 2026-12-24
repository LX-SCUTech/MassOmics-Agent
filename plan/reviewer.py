from .schema import PlanDocument


class PlanReviewCancelled(Exception):
    """The interactive plan has not been confirmed."""


def review_loop(planner, plan: PlanDocument) -> tuple[PlanDocument, list[str]]:
    """展示计划(Markdown)，循环接收用户审查/修改意见，直到用户确认。返回 (最终plan, 反馈列表)。"""
    feedbacks = []
    while True:
        print("\n" + "=" * 60)
        print("=== 代谢组学分析计划（供审查）===")
        print(plan.to_markdown())
        print("=" * 60)
        try:
            feedback = input("\n[ok] 采纳计划 | 输入修改意见 | [回车] 取消 → ")
        except EOFError as exc:
            raise PlanReviewCancelled("输入已结束，计划未确认。") from exc
        choice = feedback.strip()
        if not choice:
            raise PlanReviewCancelled("计划未确认。")
        if choice.lower() in ("ok", "accept", "y", "yes", "采纳", "同意", "确认"):
            print("\n已采纳计划。")
            return plan, feedbacks
        print(f"收到修改意见: {feedback}")
        feedbacks.append(feedback)
        plan = planner.revise(plan, feedback, origin="user")
        print("\n--- 已根据意见修订计划 ---")
