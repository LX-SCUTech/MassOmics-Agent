"""One immutable output directory per C attempt. Only usable reports become current."""
import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path

from agent_b.plan_facts import _atomic_json
from src.active_artifacts import is_invalidated_artifact
from src.run_directories import TIMESTAMP_PATTERN, existing_run_directory


@contextmanager
def generation_lock(run: Path):
    """Hold the B directory for the whole C task, across CLI and web processes."""
    fd = os.open(run, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("本次分析正在生成报告，请等待当前任务结束") from exc
        yield
    finally:
        os.close(fd)


def _document(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} 缺失或路径异常")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 格式异常")
    return value


def run_identity(run: Path) -> str:
    return hashlib.sha256(str(run).encode()).hexdigest()


def bind_custom_output(run: Path, base: Path):
    """Reserve a standalone CLI output for one B run, including failed first attempts."""
    if base == run / "agent_c_output":
        return
    if any((parent / "plan_final.json").exists() and parent != run
           for parent in (base, *base.parents)):
        raise ValueError("自定义输出目录不能位于其他分析的运行目录内")
    base.mkdir(parents=True, exist_ok=True)
    with generation_lock(base):
        path = base / ".b_run.json"
        owner = run_identity(run)
        if path.exists() or path.is_symlink():
            if _document(path).get("b_run_id") != owner:
                raise ValueError("自定义报告目录已属于其他 B 运行")
            return
        current = current_delivery(base)
        if current and _document(current / "agent_c_manifest.json").get("b_run_id") != owner:
            raise ValueError("无法核实原报告归属，请指定新的输出目录")
        _atomic_json(path, {"b_run_id": owner})


def handoff_digests(run: Path) -> dict[str, str]:
    result = {}
    for name in ("plan_final.json", "artifact_manifest.json"):
        path = run / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"B 交接文件缺失或路径异常：{name}")
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def checked_facts(out: Path, manifest: dict) -> dict:
    try:
        path = out / "report_facts.json"
        if path.is_symlink() or not path.is_file():
            raise ValueError("文件缺失或路径异常")
        raw = path.read_bytes()
        facts = json.loads(raw.decode("utf-8"))
        if not isinstance(facts, dict) or facts.get("schema_version") != 2:
            raise ValueError("格式异常")
        if facts.get("snapshot_stage") != "complete" or not isinstance(facts.get("figures"), list):
            raise ValueError("记录不完整")
        if not facts.get("snapshot_id") or facts["snapshot_id"] != manifest.get("snapshot_id"):
            raise ValueError("版本编号缺失或不匹配")
        digest = manifest.get("facts_sha256")
        if digest and digest != hashlib.sha256(raw).hexdigest():
            raise ValueError("内容与交付时不一致")
        return facts
    except (OSError, ValueError) as exc:
        raise ValueError(f"本版科学事实文件异常，不能据此重写报告（{exc}）") from exc


def delivery_record(base: Path, version: str):
    if base.is_symlink() or not TIMESTAMP_PATTERN.fullmatch(version):
        raise ValueError("报告版本路径异常")
    out = existing_run_directory(base, base / version, read_only=True)
    manifest = _document(out / "agent_c_manifest.json")
    draft = out / "final_report.md"
    if (manifest.get("status") not in ("ok", "partial")
            or not isinstance(manifest.get("snapshot_id"), str) or not manifest["snapshot_id"]
            or draft.is_symlink() or not draft.is_file() or is_invalidated_artifact(draft)):
        raise ValueError("报告未交付或已失效")
    return out, manifest


def list_deliveries(base: Path) -> list[dict]:
    """Only direct version directories for this B run, never other runs or flat reports."""
    if base.is_symlink() or not base.is_dir():
        return []
    items = []
    for path in sorted(base.iterdir(), reverse=True):
        if not TIMESTAMP_PATTERN.fullmatch(path.name):
            continue
        try:
            _, record = delivery_record(base, path.name)
        except (ValueError, OSError):
            # Unfinished attempts have no usable delivery. Explicit opens still report errors.
            continue
        items.append({"version": path.name, "snapshot_id": record["snapshot_id"], "status": record["status"]})
    return items


def _pointer(base):
    path = base / "current.json"
    if not path.exists() and not path.is_symlink():
        return {}
    value = _document(path)
    if not isinstance(value.get("version"), str):
        raise ValueError("Invalid C delivery pointer")
    return value


def current_delivery(base: Path) -> Path | None:
    pointer = _pointer(base)
    if not pointer:
        return None
    version, manifest = delivery_record(base, pointer["version"])
    if manifest["snapshot_id"] != pointer.get("snapshot_id"):
        raise ValueError("Invalid C delivery version")
    return version


def report_source(base, root, handoff):
    """A failed writing attempt is a figure source only, never a delivery."""
    current = current_delivery(base)
    if current or not base.is_dir():
        return current
    for path in sorted(base.iterdir(), reverse=True):
        if not TIMESTAMP_PATTERN.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
            continue
        record = _document(path / "agent_c_manifest.json")
        if record.get("status") != "failed" or not record.get("figures"):
            continue
        facts = checked_facts(path, record)
        if record.get("facts_sha256"):
            if record.get("b_run_id") != run_identity(root) or record.get("handoff_sha256") != handoff:
                raise ValueError("报告恢复来源与 B 版本不一致")
        else:
            # Early failures predate the manifest digest. Require the independent frozen copies.
            audit = path / "audit_report.md"
            if (not (path / "report_review.json").is_file() or audit.is_symlink()
                    or audit.read_text(encoding="utf-8") != "# Agent C evidence\n\n```json\n" + json.dumps(
                        facts, ensure_ascii=False, indent=2) + "\n```\n"
                    or _document(path / "figure_checklist.json").get("rendered") != facts["figures"]):
                raise ValueError("失败版本缺少一致的事实及图件审核记录")
        return path
    return None


def publish(out: Path, manifest: dict):
    if manifest["status"] not in ("ok", "partial"):
        return
    base = out.parent
    with (base / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prior = _pointer(base)
        if prior.get("version", "") > out.name:
            return
        _atomic_json(base / "current.json", {
            "version": out.name, "status": manifest["status"], "snapshot_id": manifest["snapshot_id"],
            "last_ok": out.name if manifest["status"] == "ok" else prior.get("last_ok"),
        })


def active_results_root(output_root: Path) -> Path:
    """Read the session's published result, never a merely started B attempt."""
    receipt_path = output_root / "agent_b_receipt.json"
    pointer = output_root / "agent_b_current.json"
    if receipt_path.is_symlink() or pointer.is_symlink():
        raise ValueError("会话回执路径异常")
    receipt = {}
    if receipt_path.is_file():
        try:
            receipt = _document(receipt_path)
        except (OSError, ValueError):
            if not pointer.is_file():
                raise ValueError("无法读取当前会话的 Agent B 回执")
    if pointer.is_file():
        try:
            current = _document(pointer)
        except (OSError, ValueError):
            if not receipt.get("run_dir"):
                raise
        else:
            # A completed publication also stores the last good location independently.
            # The ordinary receipt may be missing, damaged, or from a previous attempt.
            published = current.get("last_valid")
            if (isinstance(published, dict) and isinstance(published.get("run_dir"), str)
                    and (not receipt.get("run_dir") or receipt.get("attempt_id") != current.get("attempt_id"))):
                return existing_run_directory(output_root, published["run_dir"], read_only=True)
    if not receipt and not receipt_path.exists():
        return output_root
    if not isinstance(receipt.get("run_dir"), str) or not receipt["run_dir"]:
        raise ValueError("当前会话的 Agent B 回执缺少运行目录")
    run_dir = Path(receipt["run_dir"])
    if not run_dir.is_absolute():
        run_dir = output_root / run_dir
    if not run_dir.is_dir():
        raise FileNotFoundError("Agent B 回执指向的运行目录不存在")
    if not run_dir.resolve().is_relative_to(output_root.resolve()):
        raise ValueError("Agent B 回执指向当前会话以外的目录")
    return run_dir.resolve()


def prepare_reexport(run: Path, snapshot_id: str | None, *, base: Path | None = None):
    """Resolve the current version and check the exact draft and figures, without writing."""
    from agent_c.pdf_export import PdfExportError, _checked_images

    try:
        run = existing_run_directory(run.parent, run)
        base = base or run / "agent_c_output"
        if base.is_symlink():
            raise ValueError("报告目录指向其他位置")
        out = current_delivery(base)
        if not out:
            raise ValueError("没有可重新导出的当前报告")
        manifest = _document(out / "agent_c_manifest.json")
        if snapshot_id is not None and (not snapshot_id or snapshot_id != manifest["snapshot_id"]):
            raise ValueError("报告版本已变化，请重新打开当前报告")
        owner = manifest.get("b_run_id")
        if (owner or base != run / "agent_c_output") and owner != run_identity(run):
            raise ValueError("无法确认报告属于本次 B 运行")
        if "handoff_sha256" in manifest and manifest["handoff_sha256"] != handoff_digests(run):
            raise ValueError("B 交接文件与交付时不一致")
        plan = _document(run / "plan_final.json")
        artifacts = _document(run / "artifact_manifest.json")
        if (not isinstance(plan.get("steps"), list) or not plan["steps"]
                or not isinstance(artifacts.get("artifacts"), list)
                or not isinstance(artifacts.get("feature_views"), list)):
            raise ValueError("B 交接文件结构不完整")
        figures = manifest.get("figures")
        if not isinstance(figures, list) or not figures:
            raise ValueError("本版缺少图件清单")
        raw = (out / "final_report.md").read_bytes()
        report = manifest.get("report", {})
        if report.get("markdown_sha256") and report["markdown_sha256"] != hashlib.sha256(raw).hexdigest():
            raise ValueError("报告正文与交付时不一致")
        markdown = raw.decode("utf-8")
        _checked_images(markdown, out, figures)
        return out, manifest, markdown
    except (OSError, KeyError, AttributeError, TypeError, PdfExportError, ValueError) as exc:
        raise ValueError(f"无法重新导出 PDF：{exc}") from exc


def regenerate_pdf(run: Path, snapshot_id: str | None, *, base: Path | None = None) -> Path:
    """Web supplies the open snapshot. A standalone CLI can select current at command start."""
    from uuid import uuid4
    from agent_c.pdf_export import markdown_to_pdf

    out, manifest, markdown = prepare_reexport(run, snapshot_id, base=base)
    copy = markdown_to_pdf(
        markdown, out / f"report_{uuid4().hex}.pdf", resource_dir=out, results_dir=out,
        use_sidecars=False, manuscript_style=True, language=manifest.get("report", {}).get("language"),
        figures=manifest["figures"])
    if not copy.is_file() or not copy.stat().st_size:
        raise ValueError("未生成有效的 PDF 副本")
    _atomic_json(out / "latest_pdf.json", {
        "snapshot_id": manifest["snapshot_id"], "file": copy.name,
        "sha256": hashlib.sha256(copy.read_bytes()).hexdigest(),
    })
    return copy


def latest_pdf(out: Path, snapshot_id: str):
    import re

    path = out / "latest_pdf.json"
    if not path.exists() and not path.is_symlink():
        return None
    saved = _document(path)
    name = saved.get("file")
    if (saved.get("snapshot_id") != snapshot_id or not isinstance(name, str)
            or not re.fullmatch(r"report_[0-9a-f]{32}\.pdf", name)):
        raise ValueError("PDF 副本记录与本版不符")
    copy = out / name
    if (copy.is_symlink() or not copy.is_file()
            or hashlib.sha256(copy.read_bytes()).hexdigest() != saved.get("sha256")):
        raise ValueError("本版 PDF 副本缺失或内容异常")
    return copy
