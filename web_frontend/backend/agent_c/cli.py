"""Agent C 命令行：手动跑 ``run_agent_c``，便于本地调试与回归。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


from agent_c.cli import build_arg_parser as shared_arg_parser, default_project_root, resolve_path, run_from_args
from agent_c.delivery_history import active_results_root
from web_frontend.backend.session_storage import (
    inputspace_root,
    outputspace_root,
    session_work_dir,
)


def resolve_session_slug(project_root: Path, hint: str) -> str:
    """用 storage_slug、短 session id（如 ``0de4a588``）或目录名片段定位会话。"""
    text = (hint or "").strip()
    if not text:
        raise ValueError("session hint 不能为空")

    if Path(text).name != text or text in {".", ".."}:
        raise ValueError("会话标识不能包含路径")
    for root_fn in (outputspace_root, inputspace_root):
        direct = root_fn(project_root) / text
        if direct.is_dir() and not direct.is_symlink():
            return text

    matches: list[str] = []
    seen: set[str] = set()
    for root_fn in (outputspace_root, inputspace_root):
        root = root_fn(project_root)
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.is_symlink():
                continue
            name = child.name
            if name in seen:
                continue
            if name == text or name.endswith(f"_{text}") or text in name:
                matches.append(name)
                seen.add(name)

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        preview = "\n  - ".join(matches[:8])
        extra = f"\n  …共 {len(matches)} 个" if len(matches) > 8 else ""
        raise ValueError(f"session 提示词 {text!r} 匹配到多个目录，请改用完整 slug：\n  - {preview}{extra}")
    raise FileNotFoundError(
        f"未在 inputspace/outputspace 找到 session {text!r}；"
        f"请改用 --results-dir 传入完整路径。"
    )


def _session_results(root, session, results_dir, output_dir):
    slug = resolve_session_slug(root, session)
    workspace = session_work_dir(root, slug)
    results = active_results_root(workspace).resolve()
    if results_dir and resolve_path(results_dir, project_root=root) != results:
        raise ValueError("指定的结果目录与当前会话回执不符")
    if output_dir and resolve_path(output_dir, project_root=root) != results / "agent_c_output":
        raise ValueError("会话报告只能写入本次分析的报告目录")
    return slug, results


def build_arg_parser() -> argparse.ArgumentParser:
    parser = shared_arg_parser()
    parser.prog = "python -m web_frontend.backend.agent_c"
    parser.add_argument("--session", default="", help="会话目录名或短 ID")
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    parser = build_arg_parser()
    args = parser.parse_args(args_list)
    if not args.session:
        return run_from_args(args, parser)

    root = resolve_path(args.project_root, project_root=Path.cwd()) if args.project_root else default_project_root()
    try:
        _, results = _session_results(root, args.session, args.results_dir, args.output_dir)
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    args.results_dir = str(results)
    return run_from_args(args, parser)


if __name__ == "__main__":
    sys.exit(main())
