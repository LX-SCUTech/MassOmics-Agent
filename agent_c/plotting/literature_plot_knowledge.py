"""Shared Skill helpers with purpose-scoped standalone C retrieval."""
from web_frontend.backend.literature_plot_knowledge import *  # noqa: F403
from web_frontend.backend.literature_plot_knowledge import __all__  # noqa: F401

from web_frontend.backend.literature_plot_knowledge import build_plot_literature_query, plot_rag_enabled


def supplement_plot_literature_rag(
    *, plot_type, goal_text="", instruction="", project_root=None, top_k=3, max_chars=2200, knowledge_context=None,
):
    if not plot_type or not plot_rag_enabled():
        return {"text": "", "mode": "disabled", "sources": [], "error": None}
    from agent_c.plotting.literature_rag import retrieve_literature

    payload = retrieve_literature(
        build_plot_literature_query(plot_type=plot_type, goal_text=goal_text, instruction=instruction),
        purpose="figure",
        top_k=top_k,
        knowledge_context=knowledge_context,
    )
    return {**payload, "text": str(payload.get("text") or "")[:max(0, max_chars)]}
