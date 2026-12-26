from io import BytesIO
from types import SimpleNamespace

import pytest

from web_frontend.backend.reference_files import store_reference
from web_frontend.backend.reference_files import session_references


@pytest.mark.parametrize("suffix", [".md", ".markdown", ".txt", ".pdf", ".png", ".jpg", ".jpeg"])
def test_store_reference_accepts_supported_reference_types(tmp_path, suffix):
    payload = b"reference bytes"
    upload = SimpleNamespace(filename=f"paper{suffix}", file=BytesIO(payload))

    folder = store_reference(tmp_path, upload)

    assert (tmp_path / "references" / folder / f"paper{suffix}").read_bytes() == payload


@pytest.mark.parametrize("filename", [
    "paper.docx",
    "nested/paper.pdf",
    r"nested\\paper.pdf",
    "paper\n.pdf",
])
def test_store_reference_rejects_unsafe_or_unsupported_names(tmp_path, filename):
    with pytest.raises(ValueError, match="Markdown、TXT、PDF 或 PNG/JPG"):
        store_reference(tmp_path, SimpleNamespace(filename=filename, file=BytesIO(b"data")))


def test_store_reference_rejects_symlinked_reference_directory(tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    (tmp_path / "references").symlink_to(target, target_is_directory=True)

    with pytest.raises(ValueError, match="无效的文献目录"):
        store_reference(tmp_path, SimpleNamespace(filename="paper.pdf", file=BytesIO(b"data")))


def test_session_references_deduplicates_ids_and_reports_invalid_entries(tmp_path):
    folder = tmp_path / "references" / ("a" * 32)
    folder.mkdir(parents=True)
    source = folder / "paper.pdf"
    source.write_bytes(b"pdf")

    material, warnings = session_references(
        tmp_path,
        " notes ",
        ["a" * 32, "a" * 32, "not-an-id"],
    )

    assert material.notes == "notes"
    assert material.files == (source,)
    assert warnings == ["参考资料第 3 项无法读取，已跳过"]


def test_session_references_rejects_symlink_and_multiple_files(tmp_path):
    references = tmp_path / "references"
    good = references / ("b" * 32)
    good.mkdir(parents=True)
    (good / "paper.pdf").write_bytes(b"pdf")
    linked = references / ("c" * 32)
    linked.symlink_to(good, target_is_directory=True)
    multiple = references / ("d" * 32)
    multiple.mkdir()
    (multiple / "one.pdf").write_bytes(b"1")
    (multiple / "two.pdf").write_bytes(b"2")

    material, warnings = session_references(
        tmp_path,
        "",
        ["b" * 32, "c" * 32, "d" * 32],
    )

    assert material.files == (good / "paper.pdf",)
    assert warnings == [
        "参考资料第 2 项无法读取，已跳过",
        "参考资料第 3 项无法读取，已跳过",
    ]
