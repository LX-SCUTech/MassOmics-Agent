"""Agent C 从 B 的最终执行记录和产物总清单整理事实、作图并交付报告。"""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from src.run_directories import create_run_directory, existing_run_directory
from agent_c.delivery_history import (
    bind_custom_output, checked_facts, current_delivery, generation_lock,
    handoff_digests, publish, report_source, run_identity,
)
from agent_c.b_handoff import read_document
from agent_c.results_inventory import add_external_tables, inventory_results
from agent_c.analysis_facts import build_facts, write_snapshot


def _load_final_execution_plan(results_dir: Path) -> dict[str, Any]:
    """Read-only CLI view. Keep the actual B fields, including all receipts."""
    from agent_c.report_manuscript import sanitize_user_text

    payload = read_document(results_dir, "plan_final.json")
    if not isinstance(payload.get("steps"), list):
        raise ValueError("Missing final steps")
    workflow = []
    for step in payload["steps"]:
        execution = step["execution"]
        workflow.append({**execution, "step_id": step["step_number"],
                         "operations": execution.get("method_identity") or execution.get("tool_name", ""),
                         "execution_status": execution["status"],
                         "output": ", ".join(map(str, execution.get("output_paths") or [])),
                         "invocations": list(step.get("invocations", {}).values())
                                        or execution.get("invocations", [])})
    return {**payload, "objective": payload.get("goal", ""), "workflow": workflow,
            "required_visualization": payload.get("figure_hints", []),
            "user_figure_intent": [dict(row, text=sanitize_user_text(row["text"]))
                                   for row in payload.get("user_figure_intent", [])]}


def _restrict_inventory_to_successful_outputs(inventory: dict[str, Any], plan: dict[str, Any]) -> None:
    """Keep C's candidate plots inside paths recorded by successful B calls."""
    workflow = plan.get("workflow") or []
    if not workflow or not any(item.get("execution_status") for item in workflow):
        return
    roots: list[Path] = []
    for item in workflow:
        invocations = item.get("invocations") or []
        if invocations:
            outputs = [path for call in invocations if call.get("status") == "success"
                       for path in call.get("output_paths") or []]
        elif item.get("execution_status") == "success":
            outputs = item.get("output_paths") or []
        else:
            continue
        for raw in outputs:
            path = Path(str(raw))
            if path.is_file():
                roots.append(path.resolve().parent)
            elif path.is_dir():
                roots.append(path.resolve())

    def allowed(raw: str) -> bool:
        directory = Path(raw).resolve()
        return any(directory == root or root in directory.parents for root in roots)
    inventory["plottable"] = [item for item in inventory.get("plottable") or []
                              if allowed(item.get("data_dir") or "")]


def _record_supplied_references(results_dir: Path, goal: str, *, enabled: bool,
                                indexed_hashes=None, documents=None) -> list[str]:
    from agent_c.report_manuscript import research_context, supplied_documents
    from plan.knowledge_service import record_background, reference_paths

    if not enabled:
        return []
    paths = ([Path(raw) for raw in indexed_hashes if Path(raw).suffix.lower() in {".md", ".markdown", ".txt", ".pdf"}]
             if indexed_hashes is not None
             else reference_paths(research_context(goal)["references"]))
    paths = [path for path in paths if path.suffix.lower() in {".md", ".markdown", ".txt", ".pdf"}]
    warnings, errors = [], []
    for path, doc in supplied_documents(paths, errors, indexed_hashes):
        if documents is not None:
            documents[path] = doc
        if not doc["passage"]:
            warnings.append("参考资料没有可核验的引言或背景段落")
            continue
        try:
            record_background(results_dir, path, doc["digest"], doc["title"], doc["passage"], doc["span"])
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            warnings.append(f"登记参考资料失败（{type(exc).__name__}），继续核对已有账本")
    warnings.extend(f"参考资料无法读取或与本次登记不一致（{e['reason']}）" for e in errors)
    return warnings


def _report_references(root: Path, warnings: list[str], query: str = "") -> list[dict]:
    from plan.knowledge_service import INDEX_FILE, query_run_knowledge, verified_passages
    from agent_c.report_manuscript import sanitize_user_text

    documents, hashes = {}, {}
    indexed = None
    if (root / INDEX_FILE).is_file():
        indexed = hashes
        try:
            sources = read_document(root, INDEX_FILE).get("user_reference_sources", [])
            if not isinstance(sources, list):
                raise ValueError("Invalid source list")
        except (OSError, ValueError) as exc:
            warnings.append(f"无法读取参考资料索引（{type(exc).__name__}）")
            sources = []
        for item in sources:
            try:
                path = Path(item["path"])
                if item.get("media_type") == "image":
                    continue
                digest = item["sha256"]
                if (not path.is_absolute() or "\n" in str(path)
                        or path.suffix.lower() not in {".md", ".markdown", ".txt", ".pdf"}
                        or not isinstance(digest, str) or len(digest) != 64):
                    raise ValueError("Invalid reference")
                key = str(path.resolve())
                if hashes.setdefault(key, digest) != digest:
                    hashes[key] = ""
                    raise ValueError("Conflicting reference")
            except (OSError, RuntimeError, KeyError, TypeError, ValueError):
                warnings.append("本次登记的参考资料路径或内容校验值无效")
        warnings.extend(_record_supplied_references(root, "", enabled=True,
                                                   indexed_hashes=hashes, documents=documents))
        if query.strip():
            try:
                query_run_knowledge(root, query)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                warnings.append("按报告主题检索本次论文失败，继续使用已登记的参考段落。")
    references = []
    from itertools import chain
    from src.paper_search import report_abstracts
    for passage in chain(verified_passages(root, warnings, documents, indexed=indexed),
                         report_abstracts(root, query, warnings)):
        label = sanitize_user_text(" ".join(passage["title"].split()))
        if not label or label == "[path]":
            warnings.append("文献标题无法核验，已跳过")
            continue
        references.append(dict(passage, id=f"L{len(references) + 1}", title=label,
                               excerpt=sanitize_user_text(passage["excerpt"])))
    return references


def _digest(path):
    with path.open("rb") as handle:
        digest = hashlib.sha256()
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def _check_bundle(source, manifest):
    publication = manifest.get("publication") or {}
    directory = source / "publication"
    if not publication.get("zip"):
        return "上次图册没有可用的下载包，本次根据已审核原图重新导出。"
    archive = directory / "publication_figures.zip"
    try:
        with zipfile.ZipFile(archive) as reader:
            entries = [item["dest"] for item in publication["zip_entries"]]
            if (entries != reader.namelist() or reader.testzip()
                    or json.loads(reader.read("publication_manifest.json")) != publication
                    or read_document(directory, "publication_manifest.json") != publication):
                raise ValueError("ZIP manifest mismatch")
            for name in entries:
                path = (directory / name).resolve()
                if (not path.is_relative_to(directory.resolve()) or not path.is_relative_to(source)
                        or _digest(path) != hashlib.sha256(reader.read(name)).hexdigest()):
                    raise ValueError("archived item mismatch")
    except (OSError, KeyError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        return f"上次图册核对未通过（{type(exc).__name__}），本次根据已审核原图重新导出。"


def _record_figures(figures, out, facts):
    for row in figures:
        row["pdf"] = str(Path(row["png"]).with_suffix(".pdf"))
        row["sha256"] = {ext: _digest(Path(row[ext])) for ext in ("png", "svg", "pdf")}
        row["png_sha256"] = row["sha256"]["png"]
        for page in row.get("pages", []):
            image = out / page["rel"]
            if image.parent != out / "figures" or image.is_symlink():
                raise ValueError("分页文件不属于当前交付目录")
            page["sha256"] = {ext: _digest(image.with_suffix("." + ext)) for ext in ("png", "svg", "pdf")}
    facts["figures"] = [{k: v for k, v in row.items()
                         if k not in ("png", "svg", "pdf", "quality", "page_reviews", "gallery")} for row in figures]


def _reuse_figures(source, out, facts, previous):
    from agent_c.evidence_figures import visual_passed
    from agent_c.runtime_publication import checked_evidence_data, checked_pages

    manifest = read_document(source, "agent_c_manifest.json")
    if (previous.get("snapshot_stage") != "complete"
            or previous.get("handoff_hash") != facts["handoff_hash"]
            or manifest.get("snapshot_id") != previous.get("snapshot_id")):
        raise ValueError("已有图件与本次数据不一致或作图未完成，请重新作图")
    figures = manifest.get("figures")
    if not figures or len(figures) != len(previous["figures"]):
        raise ValueError("没有完整的已审核图件，不能只重写报告")
    for row, saved in zip(figures, previous["figures"]):
        quality = row.get("quality") or {}
        geometry = quality.get("geometry") or {}
        if (any(row.get(k) != v for k, v in saved.items())
                or not visual_passed(quality.get("visual"))
                or geometry.get("auditable") is not True or geometry.get("fail") != 0):
            raise ValueError("图片记录已变更或未通过审核，请重新作图")
        if row.get("pages") != saved.get("pages"):
            raise ValueError("热图分页与原事实记录不一致，请重新作图")
        pages = checked_pages(row, source)
        data = checked_evidence_data(row, source)
        path = (source / saved["rel"]).resolve()
        if not path.is_relative_to(source / "figures") or Path(row["png"]).resolve() != path:
            raise ValueError("图片路径不属于原交付目录")
        target = out / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        for ext in ("png", "svg", "pdf"):
            src, dst = path.with_suffix("." + ext), target.with_suffix("." + ext)
            if src.is_symlink() or not src.is_file():
                raise ValueError(f"缺少原图 {ext}，请重新作图")
            shutil.copyfile(src, dst)
            if _digest(dst) != saved.get("sha256", {}).get(ext):
                raise ValueError(f"原图 {ext} 已被修改，请重新作图")
            row[ext] = str(dst)
        if data:
            shutil.copyfile(data, target.with_suffix(".csv"))
            checked_evidence_data(row, out)
        for page in pages[1:]:
            for ext, filename in page["formats"].items():
                dst = out / Path(page["rel"]).with_suffix("." + ext)
                shutil.copyfile(filename, dst)
                if _digest(dst) != page["sha256"][ext]:
                    raise ValueError(f"热图第 {page['page']} 页在复制时发生变化")
        row.pop("caption", None)
        row.setdefault("reused_from", source.name)
    for key in ("failed", "omitted", "composition", "review_required", "figure_warnings"):
        if key in previous:
            facts[key] = previous[key]
    for preview in facts.get("review_required", []):
        for ext in ("png", "svg"):
            path = Path(preview[ext]).resolve()
            if not path.is_relative_to(source / "figures" / "needs_review"):
                raise ValueError("待审图不属于上次交付")
            dst = out / path.relative_to(source)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dst)
            preview[ext] = str(dst)
    facts["reused_version"] = source.name
    warning = _check_bundle(source, manifest)
    if warning:
        facts.setdefault("figure_warnings", []).append(warning)
    return figures


def _rebind_external_figure_inputs(figures, inventory):
    """Map saved C-upload references to this rewrite's immutable staging copy."""
    external = {
        (item.get("name"), item.get("sha256")): item
        for item in inventory.get("files", [])
        if item.get("id") in set(inventory.get("external_files", ()))
    }
    if not external:
        return
    for row in figures:
        replacements = {}
        for source in row.get("input_sources") or []:
            if source.get("owner") != "external_upload":
                continue
            item = external.get((source.get("name"), source.get("sha256")))
            if not item:
                raise ValueError(f"报告引用的外部表已变化：{source.get('name')}")
            replacements[source["id"]] = item["id"]
        if replacements:
            row["inputs"] = [replacements.get(ref, ref) for ref in row.get("inputs", [])]
            if row.get("renderer") != "evidence":
                continue
            for source in row["transform"]["sources"]:
                if source.get("id") in replacements:
                    source["id"] = replacements[source["id"]]


def run_agent_c(
    *,
    results_dir: str | Path,
    output_dir: str | Path | None = None,
    language: str | None = None,
    goal_text: str = "",
    original_goal: str | None = None,
    user_description: str = "",
    use_literature: bool = True,
    report_only: bool = False,
    figure_edit: dict | None = None,
    external_table_dirs: list[str | Path] | None = None,
    cancelled=None,
) -> dict[str, Any]:
    """Only new executions require a timestamp. Viewing existing reports is independent."""
    requested = Path(results_dir).expanduser().absolute()
    root = existing_run_directory(requested.parent, requested)
    with generation_lock(root):
        return _generate(root, output_dir=output_dir, language=language, goal_text=goal_text,
                         original_goal=original_goal, user_description=user_description,
                         use_literature=use_literature, report_only=report_only, figure_edit=figure_edit,
                         external_table_dirs=external_table_dirs, cancelled=cancelled)


def _generate(root, *, output_dir, language, goal_text, original_goal, user_description,
              use_literature, report_only, figure_edit, external_table_dirs=None, cancelled=None):
    def check_cancelled():
        if cancelled and cancelled():
            raise InterruptedError("用户已取消本次报告生成")

    check_cancelled()
    from uuid import uuid4
    from agent_c.plotting.web_llm import WebLLMClient
    from agent_c.report_language import normalize_language
    from agent_b.preflight import require_current_route
    from plan.confirmation import CONFIRMED_PLAN, LEGACY_PLAN_FILES

    language = normalize_language(language)
    if not (root / CONFIRMED_PLAN).is_file() and any((root / name).exists() for name in LEGACY_PLAN_FILES):
        raise ValueError("旧计划只读，不能重跑 Agent C")
    handoff = handoff_digests(root)
    inventory = inventory_results(root)
    require_current_route(inventory["plan"])
    if not inventory["files"]:
        raise ValueError("本次分析没有可核验的成功产物，无法生成报告")
    requested = Path(output_dir) if output_dir else root / "agent_c_output"
    if requested.is_symlink():
        raise ValueError("报告目录不能指向其他位置")
    out = requested.resolve()
    if out == root or any(Path(item["path"]).is_relative_to(out) for item in inventory["files"]):
        raise ValueError("C output must be separate from the input artifacts")
    base = out
    source = report_source(base, root, handoff) if report_only else None
    if figure_edit is not None and (not source or current_delivery(base) != source):
        raise ValueError("采用编辑图需要指定当前版本并选择重写报告")
    if report_only and not source:
        raise ValueError("没有可复用的新版交付，请先重新作图")
    previous = checked_facts(source, read_document(source, "agent_c_manifest.json")) if source else {}
    if report_only and not external_table_dirs:
        prior_dirs = {
            root / Path(item["relative_path"]).parent
            for item in previous.get("figure_tables", ())
            if isinstance(item, dict) and isinstance(item.get("relative_path"), str)
        }
        external_table_dirs = [path for path in prior_dirs if path.is_dir()]
    bind_custom_output(root, base)
    out = create_run_directory(base)
    from agent_b.plan_facts import _atomic_json
    manifest_file = out / "agent_c_manifest.json"
    skills = []
    _atomic_json(manifest_file, {"status": "running", "report_only": report_only})
    try:
        facts = build_facts(inventory, goal_text=goal_text, original_goal=previous.get("objective") or original_goal,
                            user_description=user_description, prior_intent=previous.get("user_figure_intent", ()))
        digest = hashlib.sha256(str(root).encode())
        for checksum in handoff.values():
            digest.update(checksum.encode())
        for item in inventory["files"]:
            if "columns" in item or item["name"].lower().endswith(".json"):
                digest.update((item.get("sha256") or _digest(Path(item["path"]))).encode())
        facts.update(handoff_hash=digest.hexdigest(), snapshot_id=uuid4().hex, snapshot_stage="preparing_figures")
        add_external_tables(inventory, external_table_dirs, root, staging_id=facts["snapshot_id"])
        if inventory.get("external_files"):
            for item in inventory["files"]:
                if item["id"] in inventory["external_files"]:
                    digest.update(item["sha256"].encode())
            facts["handoff_hash"] = digest.hexdigest()
            facts["figure_tables"] = [
                {"id": item["id"], "name": item["name"], "owner": item["owner"],
                 "relative_path": Path(item["path"]).relative_to(root).as_posix(),
                 "sha256": item.get("sha256"), "origin": item.get("origin", "user_upload")}
                for item in inventory["files"] if item["id"] in inventory["external_files"]
            ]
        # Register the shared reference ledger before the biological evidence
        # pack so that biological interpretation can reuse the same passages.
        warnings = []
        reference_query = " ".join(str(value) for value in (
            facts.get("objective"), facts.get("plan_goal"), facts.get("user_description")) if value)
        references = _report_references(root, warnings, reference_query) if use_literature else []
        write_snapshot(out, facts)
        bio_pack = None
        try:
            from web_frontend.backend.agent_c.bio_literature import build_bio_evidence

            external_ids = set(inventory.get("external_files") or ())
            metadata_item = next(
                (item for item in inventory.get("files", [])
                 if item.get("name") == "metadata.csv" and item.get("id") in external_ids),
                None,
            ) or next(
                (item for item in inventory.get("files", []) if item.get("name") == "metadata.csv"),
                None,
            )
            metadata_path = metadata_item["path"] if metadata_item and Path(metadata_item["path"]).is_file() else None
            bio_pack = build_bio_evidence(
                root,
                out,
                plan=inventory.get("plan"),
                goal_text=goal_text,
                metadata_csv=metadata_path,
                mode=None if use_literature else "off",
                snapshot=facts,
                reference_records=references,
                inventory=inventory,
            )
            facts["biological_evidence"] = bio_pack
        except Exception as exc:  # noqa: BLE001 - biological enhancement must not kill C
            facts.setdefault("validation_warnings", []).append(
                f"生物学证据增强未完成（{type(exc).__name__}），主报告继续使用核心事实"
            )
        write_snapshot(out, facts)
        _atomic_json(out / "results_inventory.json", {"files": inventory["files"],
                                                        "external_files": inventory.get("external_files", [])})
        check_cancelled()
        if source:
            from agent_c.report_edits import refresh_score_inputs

            figures = _reuse_figures(source, out, facts, previous)
            _rebind_external_figure_inputs(figures, inventory)
            refresh_score_inputs(figures, inventory, facts)
            if figure_edit is not None:
                from agent_c.plotting.web_llm import _vision_model
                from agent_c.report_edits import apply_report_edit

                if figure_edit["snapshot_id"] != previous["snapshot_id"]:
                    raise ValueError("报告版本已变化，请重新打开报告选择编辑图")
                apply_report_edit(figure_edit, figures, inventory, facts, out,
                                  WebLLMClient(model=_vision_model()))
            client = WebLLMClient()
        else:
            from agent_c.evidence_figures import produce_figures
            from agent_c.plotting.web_llm import _vision_model

            client = WebLLMClient()
            figures = produce_figures(client, WebLLMClient(model=_vision_model()), inventory, facts, out,
                                      skill_log=skills, literature_root=root if use_literature else None,
                                      check_cancelled=check_cancelled)
        from agent_c.report_execution_facts import bind_report_figures

        check_cancelled()
        bind_report_figures(figures, inventory, facts)
        _record_figures(figures, out, facts)
        if bio_pack is not None:
            try:
                from web_frontend.backend.agent_c.bio_interpretation import generate_bio_interpretation

                bio_interp = generate_bio_interpretation(
                    bio_pack,
                    out,
                    use_llm=True,
                    llm_client=client,
                    language=language,
                )
                facts["biological_interpretation"] = bio_interp
                src_state = bio_interp.get("source")
                fb_reason = bio_interp.get("fallback_reason")
                if fb_reason == "request_failed":
                    detail = f"（{fb_reason}: {bio_interp['error']}）" if bio_interp.get("error") else f"（{fb_reason}）"
                    facts.setdefault("validation_warnings", []).append(
                        f"生物学解释已回退（source={src_state}）{detail}"
                    )
            except Exception as exc:  # noqa: BLE001 - preserve core report delivery except budget overflow
                from src.llm_security import ContextBudgetError

                if isinstance(exc, ContextBudgetError):
                    raise
                facts.setdefault("validation_warnings", []).append(
                    f"生物学解释生成未完成（{type(exc).__name__}），主报告继续使用核心事实"
                )
        facts["snapshot_stage"] = "complete"
        if references:
            facts["references"] = references
        if warnings:
            facts["literature_warnings"] = list(dict.fromkeys(warnings))
        facts_digest = _digest(write_snapshot(out, facts))
        from agent_c.scientific_manuscript import deliver

        prior_report = read_document(source, "agent_c_manifest.json").get("report", {}) if source else {}
        # Reuse checks above bind the previous snapshot to the same B handoff.
        prior_count = len(previous.get("user_figure_intent", ()))
        check_cancelled()
        manifest = deliver(client, facts, figures, out, language, report_only=report_only,
                           previous_language=prior_report.get("language"), skill_log=skills,
                           current_instructions=facts["user_figure_intent"][prior_count:] if source else ())
        if figure_edit is not None and current_delivery(base) != source:
            raise ValueError("报告已更新，本次改图未发布，请核对当前版本")
        manifest.update(facts_sha256=facts_digest, b_run_id=run_identity(root), handoff_sha256=handoff)
        bio_interp_doc = facts.get("biological_interpretation")
        if isinstance(bio_interp_doc, dict):
            manifest["bio_interpretation"] = {
                k: bio_interp_doc[k]
                for k in ("source", "fallback_reason", "error")
                if bio_interp_doc.get(k)
            }
            if bio_interp_doc.get("source") != "llm" and bio_interp_doc.get("fallback_reason") != "disabled":
                detail = f"（{bio_interp_doc['fallback_reason']}: {bio_interp_doc['error']}）" if bio_interp_doc.get("error") else f"（{bio_interp_doc.get('fallback_reason')}）"
                manifest.setdefault("warnings", []).append(
                    f"生物学解释已回退（source={bio_interp_doc.get('source')}）{detail}"
                )
        checked_facts(out, manifest)
        if handoff_digests(root) != handoff:
            raise ValueError("生成报告期间 B 交接文件发生变化，本版未发布")
        for item in inventory["files"]:
            if item.get("sha256") and _digest(Path(item["path"])) != item["sha256"]:
                raise ValueError(f"生成报告期间 B 结果发生变化，本版未发布 {item['name']}")
        _atomic_json(manifest_file, manifest)
        check_cancelled()
        publish(out, manifest)
        return manifest
    except Exception as exc:
        manifest = read_document(out, manifest_file.name)
        if manifest.get("snapshot_id") and manifest.get("status") == "failed" and "facts_digest" in locals():
            manifest.update(facts_sha256=facts_digest, b_run_id=run_identity(root), handoff_sha256=handoff)
        manifest.update(status="cancelled" if cancelled and cancelled() else "failed", error=str(exc), skills=skills)
        _atomic_json(manifest_file, manifest)
        raise
