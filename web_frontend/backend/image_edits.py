"""Validate and publish a self-contained revision of a browser edit."""
import base64
import hashlib
import io
import json
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import HTTPException
from PIL import Image

from agent_c.report_edits import edit_digest


EDITABLE_VERSION = 2


def editable_json_path(image_path: str | Path) -> Path:
    """Return the canonical editable-record path for a PNG revision."""
    image = Path(image_path)
    return image.with_name(f"{image.stem}.editable.json")


def png_data_uri(image_path: str | Path) -> str:
    raw = Path(image_path).read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def decode_png(url):
    prefix = "data:image/png;base64,"
    if not isinstance(url, str) or not url.startswith(prefix):
        raise ValueError("缺少 PNG 数据")
    raw = base64.b64decode(url[len(prefix):], validate=True)
    if len(raw) > 50 * 1024 * 1024:
        raise HTTPException(413, "图片过大")
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            image.verify()
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            image.load()
            return raw, image.size
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("PNG 文件损坏") from exc


def validate_record(record, kind, size):
    if not isinstance(record, dict):
        raise ValueError("编辑记录格式错误")
    if kind == "plotly":
        if not isinstance(record.get("data"), list) or not isinstance(record.get("layout"), dict):
            raise ValueError("缺少 Plotly 数据或布局")
        return
    if kind != "editable":
        raise ValueError("请使用正式拼图入口")
    if record.get("version") != 2 or not isinstance(record.get("objects"), list):
        raise ValueError("请刷新页面，使用新版分层编辑器保存")
    if size != (record.get("width"), record.get("height")) or decode_png(record.get("base_png"))[1] != size:
        raise ValueError("底图、画布和成图尺寸不一致")
    from agent_c.plotting.annotations import validate_layers
    validate_layers(record["objects"])


def publish_edit(root, folder, source, stem, image_url, state, kind):
    if not folder.resolve().is_relative_to(root):
        raise HTTPException(400, "无效的保存位置")
    tag = uuid.uuid4().hex
    stem = re.sub(r"_edited_[0-9a-f]{10}_edited$", "_edited", stem)
    stem = stem.encode()[:180].decode(errors="ignore")
    target = folder / f"revision-{kind}-{tag}" / f"{stem}_{tag[:10]}.png"
    meta = target.with_suffix(f".{kind}.json")
    try:
        raw, size = decode_png(image_url)
        validate_record(state, kind, size)
        record = dict(state)
        record.pop("record_sha256", None)
        source_rel = source.relative_to(root).as_posix()
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        from .plot_versioning import _recorded_source, write_current_pointer, retry_io
        if source.is_relative_to(root / "edited_plots"):
            read_edit(root, source)
            record["previous_rel"] = source_rel
            original = _recorded_source(root, source_rel)
            if original:
                origin = root / original
                if not origin.resolve().is_relative_to(root) or not origin.is_file():
                    raise ValueError("原图无法核实")
                source_rel = original
                source_hash = hashlib.sha256(origin.read_bytes()).hexdigest()
        record.update(source_rel=source_rel, source_sha256=source_hash, image=target.name,
                      image_rel=target.relative_to(root).as_posix(),
                      image_sha256=hashlib.sha256(raw).hexdigest())
        record["record_sha256"] = edit_digest(record)
        content = json.dumps(record, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(400, f"无法保存改图，请检查图片和编辑记录。{exc}") from exc
    try:
        # The two files become visible together, even if the writer is interrupted.
        with tempfile.TemporaryDirectory(dir=folder, prefix=".draft-") as temp:
            draft = Path(temp) / "revision"
            draft.mkdir()
            img, side = draft / target.name, draft / meta.name
            retry_io(lambda: img.write_bytes(raw))
            retry_io(lambda: side.write_text(content, encoding="utf-8"))
            if img.read_bytes() != raw or side.read_text(encoding="utf-8") != content:
                raise OSError("保存核对失败")
            from .gallery import UnavailableImages, require_current_images
            try:
                require_current_images(root, [source.relative_to(root).as_posix()])
            except UnavailableImages as exc:
                raise HTTPException(409, str(exc)) from exc
            retry_io(lambda: draft.rename(target.parent))
            try:
                write_current_pointer(root, Path(source_rel).stem, record["image_rel"])
            except Exception:
                target.parent.rename(draft)
                raise
    except (OSError, UnicodeError) as exc:
        raise HTTPException(503, "保存失败，原版本已保留，请重试") from exc
    return target, meta


def read_edit(root, source):
    revision = re.fullmatch(r"revision-(editable|plotly)-[0-9a-f]{32}", source.parent.name)
    managed = bool(revision and source.parent.parent == root / "edited_plots")
    for kind in ([revision[1]] if managed else ["plotly", "editable"]):
        side = source.with_suffix(f".{kind}.json")
        if not side.resolve().is_relative_to(root) or side.is_symlink():
            raise HTTPException(409, "编辑记录位置不符")
        try:
            record = json.loads(side.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or record.get("image", source.name) != source.name:
                raise ValueError
            if managed or "record_sha256" in record or (kind == "editable" and record.get("version") == 2):
                expected = record.pop("record_sha256", None)
                if (expected != edit_digest(record) or record["image_rel"] != source.relative_to(root).as_posix()
                        or record["image_sha256"] != hashlib.sha256(source.read_bytes()).hexdigest()):
                    raise ValueError
                with Image.open(source) as image:
                    validate_record(record, kind, image.size)
            elif kind == "plotly":
                validate_record(record, kind, None)
            elif record.get("version", 1) != 1 or not isinstance(record.get("objects"), list):
                raise ValueError
            return {"kind": kind, "record": record, "managed": managed}
        except FileNotFoundError as exc:
            if managed:
                raise HTTPException(409, "缺少本版本的编辑记录，请重新读取或恢复记录") from exc
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(409, "编辑记录损坏或与图片不一致，请重新读取或恢复记录") from exc
        except OSError as exc:
            raise HTTPException(503, "暂时无法读取编辑记录，请重试") from exc
    return {"kind": None}
