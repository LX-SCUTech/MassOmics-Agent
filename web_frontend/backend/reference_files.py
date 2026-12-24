"""Keep uploaded papers separate from instrument files and user instructions."""
from pathlib import Path
import re
import shutil
import uuid

from plan.knowledge_service import ReferenceInput


def store_reference(root: Path, upload) -> str:
    name = upload.filename or ""
    if (Path(name).name != name or "\\" in name or "\n" in name or "\r" in name or
            Path(name).suffix.lower() not in {".md", ".markdown", ".txt", ".pdf", ".png", ".jpg", ".jpeg"}):
        raise ValueError("请选择 Markdown、TXT、PDF 或 PNG/JPG 参考资料")
    parent = root / "references"
    if parent.is_symlink():
        raise ValueError("无效的文献目录")
    directory = parent / uuid.uuid4().hex
    directory.mkdir(parents=True)
    with (directory / name).open("xb") as output:
        shutil.copyfileobj(upload.file, output)
    return directory.name


def session_references(root: Path, notes: str, ids: list[str]):
    files, warnings = [], []
    parent = root / "references"
    seen = set()
    for number, token in enumerate(ids, 1):
        if token in seen:
            continue
        seen.add(token)
        label = f"第 {number} 项"
        try:
            if not re.fullmatch("[0-9a-f]{32}", token):
                raise ValueError
            folder = parent / token
            if parent.is_symlink() or folder.is_symlink():
                raise ValueError
            source, = folder.iterdir()
            label += f"（{source.name}）"
            if source.is_symlink() or not source.is_file():
                raise ValueError
            files.append(source)
        except (ValueError, OSError):
            warnings.append(f"参考资料{label}无法读取，已跳过")
    return ReferenceInput(notes.strip(), tuple(files)), warnings
