"""轻量记忆系统：
- 短期：记录每次规划的 draft plan、用户修订意见、最终 plan 到 sessions.jsonl
- 长期：从多次反馈中提取用户的偏好(如"反感在线平台"、"偏好本地R包")，供后续规划引用
- 检索：按关键词返回相关历史经验，拼入 planner 上下文
"""
import json
import os
import time

# Explicit runtime isolation covers planner memory as well as outputs and workspaces.
_runtime_root = os.environ.get("MOA_RUNTIME_ROOT", "").strip()
MEMORY_DIR = (os.path.join(_runtime_root, "memory") if _runtime_root else
              os.path.join(os.path.dirname(__file__), "..", "data", "memory"))
SESSIONS = os.path.join(MEMORY_DIR, "sessions.jsonl")


def _load() -> list:
    if not os.path.exists(SESSIONS):
        return []
    lines = []
    with open(SESSIONS, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                try:
                    lines.append(json.loads(ln))
                except Exception:
                    pass
    return lines


def _append(record: dict):
    os.makedirs(MEMORY_DIR, exist_ok=True)
    with open(SESSIONS, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


class Memory:
    def __init__(self, *, isolated: bool = False):
        self.isolated = bool(isolated)
        # Isolated memory (generic_only/benchmark runs) never reads the shared
        # session log; it starts empty and keeps everything in-process.
        self.records = [] if self.isolated else _load()

    def preference_hints(self) -> str:
        """从历史反馈提取可复用的偏好提示(启发式)。"""
        hints = []
        for r in self.records:
            fb = (r.get("feedback") or "")
            for kw in ["不用", "不要", "改用", "使用本地", "不在线", "避免"]:
                if kw in fb:
                    hints.append(fb[:120])
                    break
        if not hints:
            return "（暂无历史偏好）"
        return "历史反馈提示：" + " | ".join(hints[-3:])

    # ---------- B1: 短期记忆 ----------
    def record_session(self, goal: str, draft: dict, feedback: str, final: dict):
        rec = {
            "ts": time.time(),
            "goal": goal,
            "draft_tools": [s.get("tools", []) for s in draft.get("steps", [])],
            "feedback": feedback,
            "final_tools": [s.get("tools", []) for s in final.get("steps", [])],
        }
        # Isolated memory must not write to the shared sessions.jsonl either;
        # the record stays in this instance's in-memory history.
        if not self.isolated:
            _append(rec)
        self.records.append(rec)

    def recent(self, n: int = 5) -> list:
        return self.records[-n:]

    # ---------- B3: 相关历史检索 ----------
    def similar_history(self, query: str, top_k: int = 3) -> str:
        """按关键词匹配历史记录中的 goal/feedback，返回相似经验。"""
        q = query.lower()
        scored = []
        for r in self.records:
            text = ((r.get("goal") or "") + " " + (r.get("feedback") or "")).lower()
            hits = sum(1 for w in q.split() if len(w) >= 2 and w in text)
            scored.append((hits, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        out = []
        for hits, r in scored[:top_k]:
            if hits == 0:
                continue
            out.append(
                f"- 历史目标: {r.get('goal','')[:60]} | 用户反馈: {r.get('feedback','')[:80]} "
                f"| 采纳工具: {r.get('final_tools','')}"
            )
        return "\n".join(out) or "（无相关历史）"
