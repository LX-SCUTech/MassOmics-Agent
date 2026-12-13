"""Evidence-bound custom figure planning, code generation and isolated rendering."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from agent_c.plotting.json_parse import extract_first_json_object
from agent_c.report_skills import load_report_skills

_CHARTS = {"scatter", "line", "bar", "box", "violin", "heatmap", "bubble", "forest", "dumbbell", "stacked_bar"}
_MAX_FIGURES = 3
_MAX_PANELS = 4
_TIMEOUT_SECONDS = 90
_SLUG = re.compile(r"[^A-Za-z0-9_-]+")


def _table_catalog(results_root: Path, inventory: dict[str, Any]) -> list[dict[str, Any]]:
    import pandas as pd

    from agent_c.compat.active_artifacts import current_artifact_filter

    is_current = current_artifact_filter(results_root)
    catalog = []
    for record in inventory.get("files") or []:
        rel = str(record.get("rel") or "")
        if Path(rel).suffix.lower() != ".csv":
            continue
        path = (results_root / rel).resolve()
        if not path.is_relative_to(results_root.resolve()) or not path.is_file() or not is_current(path):
            continue
        if any(part in {"agent_c_output", "_failed_attempts", "_canonical_inputs", "_abc_handoff"}
               for part in Path(rel).parts):
            continue
        try:
            frame = pd.read_csv(path, nrows=10000)
        except (OSError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError):
            continue
        columns = []
        for name in frame.columns:
            series = frame[name]
            item = {"name": str(name), "dtype": str(series.dtype), "non_null": int(series.notna().sum())}
            if pd.api.types.is_numeric_dtype(series):
                numeric = pd.to_numeric(series, errors="coerce").dropna()
                if not numeric.empty:
                    item.update(min=float(numeric.min()), max=float(numeric.max()), unique=int(numeric.nunique()))
            else:
                item["unique_count"] = int(series.nunique(dropna=True))
            columns.append(item)
        catalog.append({"file": rel, "rows_observed": len(frame), "columns": columns})
        if len(catalog) >= 30:
            break
    return catalog


def _validate_spec(raw: dict[str, Any], *, tables: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("figure specification must be an object")
    file = str(raw.get("source_file") or "").strip()
    if (file not in tables or Path(file).is_absolute()
            or any(part in {"", ".", ".."} for part in Path(file).parts)):
        raise ValueError("source_file must identify one inventoried current-run CSV by relative path")
    columns = {str(item["name"]): item for item in tables[file]["columns"]}
    panels = raw.get("panels")
    if not isinstance(panels, list) or not 1 <= len(panels) <= _MAX_PANELS:
        raise ValueError(f"panels must contain 1 to {_MAX_PANELS} entries")
    validated = []
    for panel in panels:
        if not isinstance(panel, dict):
            raise ValueError("panel must be an object")
        chart = str(panel.get("chart_type") or "").casefold()
        if chart not in _CHARTS:
            raise ValueError(f"unsupported chart_type: {chart}")
        fields = {key: str(panel.get(key) or "").strip() for key in (
            "x", "y", "group", "value", "row", "column", "size", "lower", "upper", "label", "category")}
        required = {
            "scatter": {"x", "y"}, "line": {"x", "y"}, "bar": {"category", "value"},
            "box": {"category", "value"}, "violin": {"category", "value"},
            "heatmap": {"row", "column", "value"}, "bubble": {"x", "y", "size"},
            "forest": {"label", "x", "lower", "upper"}, "dumbbell": {"category", "x", "y"},
            "stacked_bar": {"category", "value", "group"},
        }[chart]
        missing = sorted(key for key in required if not fields[key])
        if missing:
            raise ValueError(f"{chart} panel is missing fields: {missing}")
        unknown = sorted({value for value in fields.values() if value and value not in columns})
        if unknown:
            raise ValueError(f"panel refers to columns absent from {file}: {unknown}")
        numeric_required = {fields[key] for key in required if key in {"x", "y", "value", "size", "lower", "upper"}}
        for name in numeric_required:
            if not pd_numeric_column(columns[name]):
                raise ValueError(f"numeric column required for {chart}: {name}")
        validated.append({"chart_type": chart, "title": str(panel.get("title") or ""), "fields": fields})
    fig_id = str(raw.get("figure_id") or "Custom figure").strip()[:80]
    title = str(raw.get("title") or fig_id).strip()[:160]
    caption = str(raw.get("caption") or "").strip()[:2000]
    claim = str(raw.get("claim") or "").strip()[:500]
    return {"figure_id": fig_id, "title": title, "caption": caption, "claim": claim,
            "source_file": file, "panels": validated, "evidence_refs": [file]}


def pd_numeric_column(column: dict[str, Any]) -> bool:
    return str(column.get("dtype") or "").startswith(("int", "float", "uint", "Int", "Float"))


def _compiled_script(spec: dict[str, Any], input_name: str, output_name: str) -> str:
    payload = json.dumps(spec, ensure_ascii=False)
    return f'''import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

spec = json.loads({payload!r})
frame = pd.read_csv(Path("/tmp/moa/input") / {input_name!r})
panels = spec["panels"]
cols = min(2, len(panels))
rows = (len(panels) + cols - 1) // cols
fig, axes = plt.subplots(rows, cols, figsize=(6.2 * cols, 4.6 * rows), squeeze=False)
palette = ["#31708E", "#D17A22", "#548C5A", "#A84A52", "#7768AE", "#3B8C89"]

for index, panel in enumerate(panels):
    ax = axes.flat[index]
    kind, fields = panel["chart_type"], panel["fields"]
    if kind in {{"scatter", "line", "bubble"}}:
        x = pd.to_numeric(frame[fields["x"]], errors="coerce")
        y = pd.to_numeric(frame[fields["y"]], errors="coerce")
        size = (pd.to_numeric(frame[fields["size"]], errors="coerce").clip(lower=0)
                if kind == "bubble" else 44)
        if fields.get("group"):
            for i, (group, part) in enumerate(frame.groupby(fields["group"], dropna=False, sort=True)):
                pos = part.index
                kwargs = {{"s": size.loc[pos] if hasattr(size, "loc") else size, "color": palette[i % len(palette)],
                          "alpha": .82, "label": str(group)}}
                if kind == "line":
                    order = x.loc[pos].sort_values().index
                    ax.plot(x.loc[order], y.loc[order], marker="o", color=palette[i % len(palette)], label=str(group))
                else:
                    ax.scatter(x.loc[pos], y.loc[pos], **kwargs)
            ax.legend(frameon=False)
        elif kind == "line":
            order = x.sort_values().index
            ax.plot(x.loc[order], y.loc[order], marker="o", color=palette[0])
        else:
            ax.scatter(x, y, s=size, color=palette[0], alpha=.82)
        ax.set_xlabel(fields["x"]); ax.set_ylabel(fields["y"])
    elif kind in {{"bar", "stacked_bar"}}:
        value = pd.to_numeric(frame[fields["value"]], errors="coerce")
        if kind == "stacked_bar":
            table = frame.assign(__value=value).pivot_table(index=fields["category"], columns=fields["group"],
                                                               values="__value", aggfunc="mean")
            table.plot(kind="bar", stacked=True, ax=ax, color=palette[:len(table.columns)])
        else:
            table = frame.assign(__value=value).groupby(fields["category"], dropna=False).__value.mean()
            ax.bar(table.index.astype(str), table.values, color=palette[0])
        ax.set_xlabel(fields["category"]); ax.set_ylabel(fields["value"]); ax.tick_params(axis="x", rotation=35)
    elif kind in {{"box", "violin"}}:
        groups = [(str(key), pd.to_numeric(part[fields["value"]], errors="coerce").dropna().to_numpy())
                  for key, part in frame.groupby(fields["category"], dropna=False, sort=True)]
        groups = [(key, values) for key, values in groups if len(values)]
        if kind == "box":
            ax.boxplot([values for _, values in groups], labels=[key for key, _ in groups], showfliers=True)
        else:
            ax.violinplot([values for _, values in groups], showmedians=True)
            ax.set_xticks(range(1, len(groups) + 1), [key for key, _ in groups])
        ax.set_xlabel(fields["category"]); ax.set_ylabel(fields["value"]); ax.tick_params(axis="x", rotation=30)
    elif kind == "heatmap":
        table = frame.pivot_table(index=fields["row"], columns=fields["column"],
                                  values=fields["value"], aggfunc="mean")
        image = ax.imshow(table.to_numpy(), aspect="auto", cmap="RdBu_r")
        ax.set_xticks(range(len(table.columns)), table.columns.astype(str), rotation=35, ha="right")
        ax.set_yticks(range(len(table.index)), table.index.astype(str)); fig.colorbar(image, ax=ax)
        ax.set_xlabel(fields["column"]); ax.set_ylabel(fields["row"])
    elif kind == "forest":
        estimate = pd.to_numeric(frame[fields["x"]], errors="coerce")
        low = pd.to_numeric(frame[fields["lower"]], errors="coerce")
        high = pd.to_numeric(frame[fields["upper"]], errors="coerce")
        labels = frame[fields["label"]].astype(str)
        valid = estimate.notna() & low.notna() & high.notna()
        y = np.arange(int(valid.sum()))
        ax.errorbar(estimate[valid], y, xerr=[estimate[valid] - low[valid], high[valid] - estimate[valid]],
                    fmt="o", color=palette[0], capsize=2)
        ax.set_yticks(y, labels[valid]); ax.set_xlabel(fields["x"])
    elif kind == "dumbbell":
        left = pd.to_numeric(frame[fields["x"]], errors="coerce")
        right = pd.to_numeric(frame[fields["y"]], errors="coerce")
        labels = frame[fields["category"]].astype(str)
        for y, (a, b) in enumerate(zip(left, right)):
            if np.isfinite(a) and np.isfinite(b):
                ax.plot([a, b], [y, y], color="#B8C2CC", linewidth=1.4)
                ax.scatter([a, b], [y, y], color=[palette[0], palette[1]], s=28, zorder=3)
        ax.set_yticks(range(len(labels)), labels); ax.set_xlabel(f"{{fields['x']}} / {{fields['y']}}")
    ax.set_title(panel.get("title") or spec["title"], loc="left", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)

for ax in list(axes.flat)[len(panels):]:
    ax.remove()
fig.suptitle(spec["title"], x=.02, ha="left", fontsize=13, fontweight="bold")
fig.tight_layout(rect=(0, 0, 1, .96))
out = Path("/tmp/moa/output") / {output_name!r}
fig.savefig(out, dpi=220, facecolor="white", bbox_inches="tight")
plt.close(fig)
'''


def _isolated_render(spec: dict[str, Any], source: Path, output_dir: Path) -> dict[str, Any]:
    executable = shutil.which("bwrap")
    if not executable:
        return {"status": "blocked", "reason": "bubblewrap_unavailable"}
    output_dir.mkdir(parents=True, exist_ok=True)
    slug = _SLUG.sub("_", spec["figure_id"]).strip("_") or "custom_figure"
    file_slug = _SLUG.sub("_", spec["source_file"]).strip("_") or "data"
    png_name = f"{slug}__{file_slug}.png"
    script_name = f"{slug}__render.py"
    python = Path(os.sys.executable).resolve()
    if python.parent.name == "python" and python.parent.parent.name.startswith("ipykernel"):
        python = python.parent.parent.parent / "bin" / "python"
    env_root = next((parent for parent in python.parents if (parent / "lib").is_dir() and (parent / "bin").is_dir()), None)
    if env_root is None:
        return {"status": "blocked", "reason": "python_environment_root_unresolved"}
    source = source.resolve()

    def limit_child() -> None:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (70, 70))
        resource.setrlimit(resource.RLIMIT_FSIZE, (100 * 1024 * 1024, 100 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))

    with tempfile.TemporaryDirectory(prefix="moa-c-figure-") as temporary:
        work = Path(temporary)
        (work / "input").mkdir()
        (work / script_name).write_text(_compiled_script(spec, "input.csv", png_name), encoding="utf-8")
        output = work / png_name
        command = [
            executable, "--die-with-parent", "--new-session", "--unshare-all", "--ro-bind", "/", "/",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home/luxiang",
            "--tmpfs", "/data2", "--tmpfs", "/data3", "--dir", "/tmp/moa",
            "--ro-bind", str(env_root), "/tmp/moa/python", "--dir", "/tmp/moa/input",
            "--ro-bind", str(source), "/tmp/moa/input/input.csv", "--bind", str(work), "/tmp/moa/output",
            "--unsetenv", "PYTHONPATH", "--unsetenv", "PYTHONHOME", "--unsetenv", "LD_PRELOAD",
            "--setenv", "PATH", "/tmp/moa/python/bin:/usr/bin:/bin",
            "--setenv", "LD_LIBRARY_PATH", "/tmp/moa/python/lib:/usr/lib/x86_64-linux-gnu",
            "--setenv", "HOME", "/tmp",
            "--setenv", "MPLCONFIGDIR", "/tmp/matplotlib", "--setenv", "MPLBACKEND", "Agg",
            "--setenv", "OMP_NUM_THREADS", "1", "--setenv", "OPENBLAS_NUM_THREADS", "1",
            "--chdir", "/tmp/moa/output", "/tmp/moa/python/bin/python", script_name,
        ]
        started = time.monotonic()
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=_TIMEOUT_SECONDS,
                                    check=False, env={}, preexec_fn=limit_child)
        except subprocess.TimeoutExpired:
            return {"status": "failed", "reason": "render_timeout", "timeout_seconds": _TIMEOUT_SECONDS}
        elapsed = time.monotonic() - started
        stdout_path = output_dir / f"{slug}.stdout.log"
        stderr_path = output_dir / f"{slug}.stderr.log"
        stdout_path.write_text(result.stdout[-20000:], encoding="utf-8")
        stderr_path.write_text(result.stderr[-20000:], encoding="utf-8")
        if result.returncode != 0 or not output.is_file():
            return {"status": "failed", "reason": "renderer_nonzero_or_missing_output", "exit_code": result.returncode,
                    "stderr": result.stderr[-4000:], "stdout_log": stdout_path.name, "stderr_log": stderr_path.name,
                    "elapsed_seconds": round(elapsed, 3)}
        try:
            from PIL import Image

            with Image.open(output) as image:
                image.verify()
            with Image.open(output) as image:
                if image.width < 240 or image.height < 180:
                    raise ValueError("rendered image is too small")
                if image.getbbox() is None:
                    raise ValueError("rendered image is blank")
        except Exception as exc:
            return {"status": "failed", "reason": f"image_validation_failed: {exc}"}
        final = output_dir / png_name
        final.write_bytes(output.read_bytes())
        final_script = output_dir / script_name
        final_script.write_text((work / script_name).read_text(encoding="utf-8"), encoding="utf-8")
        return {"status": "rendered", "png": str(final), "script": str(final_script),
                "stdout_log": str(stdout_path), "stderr_log": str(stderr_path),
                "elapsed_seconds": round(elapsed, 3), "exit_code": 0,
                "isolation": "bubblewrap-unshare-all-network-disabled-readonly-root-input"}


def plan_and_render_custom_figures(
    *,
    plan: dict[str, Any],
    inventory: dict[str, Any],
    results_dir: str | Path,
    output_dir: str | Path,
    existing_figures: list[dict[str, Any]],
    goal_text: str,
    knowledge_context: dict[str, Any] | None,
    enabled: bool,
    use_literature: bool = True,
) -> dict[str, Any]:
    """Ask for declarative evidence-linked panels, compile them, then render in bubblewrap."""
    root, out = Path(results_dir).resolve(), Path(output_dir).resolve()
    record: dict[str, Any] = {"schema_version": 1, "status": "disabled", "figures": [], "skills": []}
    if not enabled:
        record["reason"] = "language_model_figure_planning_disabled"
        (out / "figure_plan.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        record["path"] = str(out / "figure_plan.json")
        return {"figures": [], "plan": record}
    tables = _table_catalog(root, inventory)
    if not tables:
        record.update(status="insufficient_evidence", reason="no_current_csv_tables")
        (out / "figure_plan.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        record["path"] = str(out / "figure_plan.json")
        return {"figures": [], "plan": record}
    skills = load_report_skills("figure_planning")
    record["skills"] = [{key: item[key] for key in ("id", "source", "sha256")} for item in skills]
    literature = {"status": "disabled", "sources": [], "text": ""}
    if use_literature:
        try:
            from agent_c.plotting.literature_rag import retrieve_literature

            literature = retrieve_literature(goal_text, purpose="figure", top_k=4,
                                             results_dir=root, knowledge_context=knowledge_context)
        except Exception as exc:
            literature = {"status": "unavailable", "sources": [], "text": "", "error": type(exc).__name__}
    prompt = {
        "objective": str(plan.get("objective") or goal_text),
        "user_figure_intent": plan.get("user_figure_intent") or [],
        "completed_figures": [{"figure_id": item.get("figure_id"), "plot_type": item.get("plot_type"),
                               "title": item.get("title"), "status": item.get("status")}
                              for item in existing_figures],
        "current_result_tables": tables,
        "retrieved_literature": {"status": literature.get("status"), "text": literature.get("text"),
                                  "sources": literature.get("sources")},
        "skill_guidance": [item["text"] for item in skills],
        "requirements": [
            "Suggest at most three additional figures only when they answer an unaddressed part of the objective and current tables support them.",
            "Do not repeat a completed or planned figure; use only current_result_tables and exact existing column names.",
            "Output chart specifications, never Python/R code. Supported charts: scatter, line, bar, box, violin, heatmap, bubble, forest, dumbbell, stacked_bar.",
            "Do not request a statistical test, significance annotation, or transformation; this stage only visualizes already present values.",
            "A literature source can guide figure form but cannot supply this run's measurements. If paper identity or needed data are uncertain, return no figure for that claim.",
            "Return JSON only: {figures:[{figure_id,title,claim,source_file,caption,panels:[{chart_type,title,x,y,group,value,row,column,size,lower,upper,label,category}]}]}.",
        ],
    }
    try:
        from agent_c.plotting.web_llm import WebLLMClient

        client = WebLLMClient()
        raw = client.think_complete([
            {"role": "system", "content": "You design evidence-bound metabolomics figures. Do not invent data, result values, statistics, or mechanisms. Return only valid JSON matching the requested schema."},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ], temperature=0.1, max_tokens=6000)
        response = extract_first_json_object(str(raw or ""))
    except Exception as exc:
        record.update(status="unavailable", reason=f"figure_planner_error:{type(exc).__name__}")
        return {"figures": [], "plan": record}
    proposed = response.get("figures") or []
    if not isinstance(proposed, list):
        record.update(status="invalid_plan", reason="figures_not_a_list")
        return {"figures": [], "plan": record}
    record.update(status="planned", literature={"status": literature.get("status"), "sources": literature.get("sources") or []})
    table_index = {item["file"]: item for item in tables}
    rendered = []
    custom_dir = out / "custom_figures"
    for index, raw_spec in enumerate(proposed[:_MAX_FIGURES], start=1):
        item_record: dict[str, Any] = {"candidate_index": index}
        try:
            spec = _validate_spec(raw_spec, tables=table_index)
            src = (root / spec["source_file"]).resolve()
            if not src.is_relative_to(root) or not src.is_file():
                raise ValueError("source escaped current results directory")
            result = _isolated_render(spec, src, custom_dir)
            item_record.update(spec=spec, execution=result)
            record["figures"].append(item_record)
            if result.get("status") != "rendered":
                continue
            fig_id = f"Figure {len(existing_figures) + len(rendered) + 1}"
            item_record["figure_id"] = fig_id
            rendered.append({
                "figure_id": fig_id,
                "plan_figure_id": str(spec.get("figure_id") or fig_id),
                "title": spec["title"], "plot_type": "custom_figure", "status": "rendered",
                "png": result["png"], "custom_script": result["script"],
                "data_dir": str(src.parent), "data_path": str(src), "source_file": spec["source_file"],
                "source": "agent_c_custom_renderer",
                "facts": [f"图件由本次运行结果表 {spec['source_file']} 的已列字段绘制；没有重算统计检验。"],
                "caption": spec["caption"], "purpose": spec["claim"],
                "evidence_refs": spec["evidence_refs"],
                "data_narrative": {"bullets": [f"绘图数据来源：{spec['source_file']}。"],
                                   "stats": {"source_file": spec["source_file"]}},
                "quality": {"custom_renderer": result},
            })
        except (ValueError, TypeError, OSError) as exc:
            item_record["status"] = "rejected"
            item_record["reason"] = str(exc)
            record["figures"].append(item_record)
    plan_path = out / "figure_plan.json"
    plan_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    record["path"] = str(plan_path)
    return {"figures": rendered, "plan": record}


__all__ = ["plan_and_render_custom_figures"]
