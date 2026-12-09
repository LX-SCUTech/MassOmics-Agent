"""Contract tests for the two RAW -> mzML producers (msconvert / ThermoRawFileParser).

These tests never require an installed converter: the binary resolvers and
``subprocess.run`` are monkeypatched.  They pin the restored contract:

* ``.raw`` input is matched case-insensitively, files run in sorted order and
  missing input fails explicitly;
* Docker paths use the *actual* filename; ThermoRawFileParser uses ``-f 1``;
* ``peak_picking=False`` keeps profile data (no peakPicking filter /
  ``--noPeakPicking``), ``peak_picking=True`` keeps the old centroid behaviour
  and remains the default for the two positional arguments;
* an existing target output is refused before the converter launches;
* subprocess failure, nonzero exit, timeout, missing/empty/truncated/invalid
  mzML and zero spectra are never counted as success; failures are aggregated
  and raised after the batch while incomplete outputs are preserved.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import platform_utils
from src.tools.shared.conversion import _mzml_validation
from src.tools.shared.conversion import proteowizard as pw
from src.tools.shared.conversion import thermo_rawfile_parser as thermo


THERMO_BINARY = "/fixture/ThermoRawFileParser"


def make_mzml(spectra: int = 2, *, indexed: bool = False, declared: int | None = None) -> str:
    """Build a minimal mzML document that mirrors real converter output.

    ``indexed=False`` yields the plain ``<mzML>`` form; ``indexed=True`` yields
    the standard ``<indexedmzML><mzML>...</mzML><indexList/></indexedmzML>``
    wrapper that msconvert emits by default.  ``declared`` overrides
    ``spectrumList/@count`` to simulate a count that disagrees with reality.
    """
    count = spectra if declared is None else declared
    entries = "".join(
        f'        <spectrum id="scan={i + 1}" index="{i}" defaultArrayLength="1">'
        f'<binaryDataArrayList count="0"/></spectrum>\n'
        for i in range(spectra)
    )
    body = (
        '  <mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0" id="run1">\n'
        '    <cvList count="1"><cv id="MS" fullName="PSI-MS" URI="https://example.org/psi-ms.obo"/></cvList>\n'
        '    <run id="run1">\n'
        f'      <spectrumList count="{count}" defaultDataProcessingRef="dp1">\n'
        f"{entries}"
        "      </spectrumList>\n"
        "    </run>\n"
        "  </mzML>\n"
    )
    header = '<?xml version="1.0" encoding="utf-8"?>\n'
    if not indexed:
        return header + body
    return (
        header
        + '  <indexedmzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">\n'
        + body
        + '    <indexList count="1"><index name="spectrum"><offset idRef="scan=1">0</offset></index></indexList>\n'
        + "  </indexedmzML>\n"
    )


@pytest.fixture(autouse=True)
def _isolate_docker(monkeypatch):
    """Never probe Docker or native binaries from these tests."""
    monkeypatch.setattr(pw, "_docker_image_verified", False)
    monkeypatch.setattr(pw.shutil, "which", lambda _name: None)
    monkeypatch.delenv("MOA_MSCONVERT_PATH", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.delenv("MOA_THERMO_RAW_FILE_PARSER_PATH", raising=False)


@pytest.fixture
def raw_inputs(tmp_path):
    source = tmp_path / "raw_in"
    source.mkdir()
    (source / "Sample_B.RAW").write_bytes(b"thermo")
    (source / "sample_a.raw").write_bytes(b"thermo")
    return source


@pytest.fixture
def no_launch(monkeypatch):
    monkeypatch.setattr(pw.subprocess, "run", lambda *_a, **_k: pytest.fail("converter must not launch"))


def _local_msconvert(monkeypatch, binary="/fixture/msconvert"):
    monkeypatch.setattr(pw, "_resolve_msconvert_exec", lambda: ("local", binary))


def _thermo(monkeypatch, binary=THERMO_BINARY):
    monkeypatch.setattr(platform_utils, "resolve_thermo_rawfile_parser", lambda: binary)


def _output_path(command) -> Path:
    """Resolve where the converter was told to write (native vs Thermo layouts)."""
    if "--outfile" in command:
        outfile = command[command.index("--outfile") + 1]
        if Path(outfile).is_absolute():
            return Path(outfile)
        return Path(command[command.index("-o") + 1]) / outfile
    return Path(command[command.index("-o") + 1]) / f"{Path(command[command.index('-i') + 1]).stem}.mzML"


class FakeConverter:
    """Records every command and runs a scripted per-command behaviour."""

    def __init__(self, behavior):
        self.behavior = behavior
        self.commands: list[list[str]] = []

    def __call__(self, command, **_kwargs):
        self.commands.append(list(command))
        return self.behavior(command)


def write_mzml(command, spectra: int = 3) -> Path:
    target = _output_path(command)
    target.write_text(make_mzml(spectra), encoding="utf-8")
    return target


def ok(command):
    write_mzml(command)
    return SimpleNamespace(returncode=0, stdout="", stderr="")


# --------------------------------------------------------------------------- #
# mzML validator
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("indexed", [False, True], ids=["plain", "indexedmzML"])
@pytest.mark.parametrize("spectra", [1, 2, 7], ids=["one", "two", "seven"])
def test_validator_accepts_plain_and_indexed_mzml(tmp_path, indexed, spectra):
    """Regression: plain one-spectrum mzML must pass; indexedmzML root accepted."""
    target = tmp_path / "ok.mzML"
    target.write_text(make_mzml(spectra, indexed=indexed), encoding="utf-8")
    assert _mzml_validation.validate_mzml(target) == spectra


def test_validator_uses_declared_count_not_cleared_element(tmp_path):
    """Regression: attributes of spectrumList must be read before the element is cleared."""
    target = tmp_path / "attrs.mzML"
    target.write_text(make_mzml(3, indexed=True), encoding="utf-8")
    structure = _mzml_validation._parse_mzml_structure(target)
    assert structure.declared_count == "3"  # preserved despite elem.clear()
    assert structure.spectrum_list_paths == 1


@pytest.mark.parametrize("indexed", [False, True], ids=["plain", "indexedmzML"])
@pytest.mark.parametrize(
    ("spectra", "declared", "message"),
    [
        (1, 0, "声明 0 张谱图，实际解析到 1 张"),
        (2, 0, "声明 0 张谱图，实际解析到 2 张"),
        (0, 0, "谱图数为 0"),
        (1, 5, "声明 5 张谱图，实际解析到 1 张"),
        (2, 1, "声明 1 张谱图，实际解析到 2 张"),
    ],
)
def test_validator_rejects_declared_count_mismatch(tmp_path, indexed, spectra, declared, message):
    target = tmp_path / "mismatch.mzML"
    target.write_text(make_mzml(spectra, indexed=indexed, declared=declared), encoding="utf-8")
    with pytest.raises(_mzml_validation.MzmlValidationError, match=message):
        _mzml_validation.validate_mzml(target)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("<notmzML><run/></notmzML>", "根元素不是 mzML"),
        ('<mzML xmlns="http://psi.hupo.org/ms/mzml"><run/></mzML>', "缺少 mzML/run/spectrumList"),
        # spectrumList outside mzML/run must not be counted.
        (
            '<mzML xmlns="http://psi.hupo.org/ms/mzml">'
            '<spectrumList count="1"><spectrum index="0"/></spectrumList></mzML>',
            "缺少 mzML/run/spectrumList",
        ),
        (
            '<mzML xmlns="http://psi.hupo.org/ms/mzml"><run>'
            '<spectrumList defaultDataProcessingRef="x"/></run></mzML>',
            "缺少 count",
        ),
        (
            '<mzML xmlns="http://psi.hupo.org/ms/mzml"><run>'
            '<spectrumList count="many"/></run></mzML>',
            "不是整数",
        ),
        (
            '<mzML xmlns="http://psi.hupo.org/ms/mzml"><run>'
            '<spectrumList count="1"/><spectrumList count="1"/></run></mzML>',
            "只允许一个",
        ),
        (
            '<mzML xmlns="http://px.example/other"><run><spectrumList count="1"/></run></mzML>',
            "命名空间无法识别",
        ),
        ('<indexedmzML xmlns="http://psi.hupo.org/ms/mzml"><indexList/></indexedmzML>', "缺少 mzML/run/spectrumList"),
        ("<mzML xmlns=", "不是完整有效的 XML"),
    ],
)
def test_validator_rejects_invalid_mzml(tmp_path, content, message):
    target = tmp_path / "bad.mzML"
    target.write_text(content, encoding="utf-8")
    with pytest.raises(_mzml_validation.MzmlValidationError, match=message):
        _mzml_validation.validate_mzml(target)


def test_validator_rejects_truncated_mzml(tmp_path):
    target = tmp_path / "truncated.mzML"
    full = make_mzml(2)
    target.write_text(full[: full.index("<run")], encoding="utf-8")
    with pytest.raises(_mzml_validation.MzmlValidationError, match="截断"):
        _mzml_validation.validate_mzml(target)


def test_validator_rejects_truncated_indexed_mzml(tmp_path):
    """A complete inner mzML but unclosed indexedmzML wrapper is still truncated."""
    target = tmp_path / "truncated_indexed.mzML"
    full = make_mzml(2, indexed=True)
    target.write_text(full[: full.index("<indexList")], encoding="utf-8")
    with pytest.raises(_mzml_validation.MzmlValidationError, match="截断"):
        _mzml_validation.validate_mzml(target)


def test_validator_rejects_empty_and_missing_files(tmp_path):
    empty = tmp_path / "empty.mzML"
    empty.write_bytes(b"")
    with pytest.raises(_mzml_validation.MzmlValidationError, match="空"):
        _mzml_validation.validate_mzml(empty)
    with pytest.raises(_mzml_validation.MzmlValidationError, match="不存在"):
        _mzml_validation.validate_mzml(tmp_path / "missing.mzML")


# --------------------------------------------------------------------------- #
# msconvert producer
# --------------------------------------------------------------------------- #
def test_msconvert_matches_uppercase_raw_sorts_and_uses_actual_filename(monkeypatch, raw_inputs, tmp_path):
    _local_msconvert(monkeypatch)
    fake = FakeConverter(ok)
    monkeypatch.setattr(pw.subprocess, "run", fake)
    out = tmp_path / "out"

    pw.convert_raw_to_mzml_msconvert_impl(str(raw_inputs), str(out))

    assert [Path(c[1]).name for c in fake.commands] == ["Sample_B.RAW", "sample_a.raw"]
    first = fake.commands[0]
    assert first[0] == "/fixture/msconvert"
    assert first[1] == str(raw_inputs / "Sample_B.RAW")
    assert first[2:4] == ["--mzML", "--64"]
    assert first[first.index("--outfile") + 1] == "Sample_B.mzML"
    assert first[first.index("--filter") + 1] == "peakPicking vendor msLevel=1-"
    assert (out / "Sample_B.mzML").is_file()
    assert (out / "sample_a.mzML").is_file()


def test_msconvert_signature_keeps_two_required_args_and_defaults_to_centroid():
    import inspect

    parameters = inspect.signature(pw.convert_raw_to_mzml_msconvert_impl).parameters
    assert list(parameters)[:2] == ["input_dir", "output_dir"]
    assert parameters["peak_picking"].default is True

    thermo_parameters = inspect.signature(thermo.convert_raw_to_mzml_ThermoRawFileParser_impl).parameters
    assert list(thermo_parameters)[:2] == ["input_dir", "output_dir"]
    assert thermo_parameters["peak_picking"].default is True


def test_msconvert_docker_uses_actual_uppercase_filename(monkeypatch, tmp_path):
    monkeypatch.setattr(pw, "_resolve_msconvert_exec", lambda: ("docker", pw._MSCONVERT_DOCKER_IMAGE))
    source = tmp_path / "docker_in"
    source.mkdir()
    (source / "Run1.RAW").write_bytes(b"x")

    def fail(command):
        return SimpleNamespace(returncode=1, stdout="", stderr="boom")

    fake = FakeConverter(fail)
    monkeypatch.setattr(pw.subprocess, "run", fake)
    with pytest.raises(pw.RawConversionError):
        pw.convert_raw_to_mzml_msconvert_impl(str(source), str(tmp_path / "out"))

    command = fake.commands[0]
    assert command[:3] == ["docker", "run", "--rm"]
    assert command[command.index("wine") - 1] == pw._MSCONVERT_DOCKER_IMAGE
    assert "/data/Run1.RAW" in command  # actual case, not reconstructed lower-case
    assert "/output/Run1.mzML" in command


def test_msconvert_peak_picking_false_omits_filter(monkeypatch, raw_inputs, tmp_path):
    _local_msconvert(monkeypatch)
    fake = FakeConverter(ok)
    monkeypatch.setattr(pw.subprocess, "run", fake)

    pw.convert_raw_to_mzml_msconvert_impl(str(raw_inputs), str(tmp_path / "out"), peak_picking=False)

    assert len(fake.commands) == 2
    for command in fake.commands:
        assert "--filter" not in command
        assert not any("peakPicking" in arg for arg in command)
        assert "--mzML" in command  # scientific format/precision unchanged


def test_thermo_peak_picking_default_has_no_nopeakpicking_flag(monkeypatch, raw_inputs, tmp_path):
    _thermo(monkeypatch)
    fake = FakeConverter(ok)
    monkeypatch.setattr(pw.subprocess, "run", fake)

    thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(raw_inputs), str(tmp_path / "out"))

    assert len(fake.commands) == 2
    for command in fake.commands:
        assert "--noPeakPicking" not in command


def test_msconvert_empty_input_fails_before_launch(monkeypatch, tmp_path, no_launch):
    source = tmp_path / "empty_in"
    source.mkdir()
    (source / "notes.txt").write_text("no raw here", encoding="utf-8")
    _local_msconvert(monkeypatch)

    with pytest.raises(FileNotFoundError, match=r"未找到 \.raw"):
        pw.convert_raw_to_mzml_msconvert_impl(str(source), str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    ("behavior", "message"),
    [
        (lambda c: SimpleNamespace(returncode=1, stdout="", stderr="license error"), "退出码 1"),
        (lambda c: SimpleNamespace(returncode=0, stdout="", stderr=""), "不存在"),
        (lambda c: _touch_empty(c), "空"),
        (lambda c: _write_text(c, make_mzml(1)[:40]), "截断"),
        (lambda c: _write_text(c, "plain text fixture"), "XML"),
        (lambda c: _write_text(c, make_mzml(0)), "谱图数为 0"),
        (lambda c: _write_text(c, make_mzml(2).replace('count="2"', 'count="7"')), "声明 7"),
    ],
)
def test_msconvert_never_counts_bad_output_as_success(monkeypatch, tmp_path, behavior, message):
    source = tmp_path / "single_in"
    source.mkdir()
    (source / "one.raw").write_bytes(b"x")
    _local_msconvert(monkeypatch)
    monkeypatch.setattr(pw.subprocess, "run", FakeConverter(behavior))

    with pytest.raises(pw.RawConversionError, match=message):
        pw.convert_raw_to_mzml_msconvert_impl(str(source), str(tmp_path / "out"))


def _touch_empty(command):
    _output_path(command).write_bytes(b"")
    return SimpleNamespace(returncode=0, stdout="", stderr="")


def _write_text(command, content: str):
    _output_path(command).write_text(content, encoding="utf-8")
    return SimpleNamespace(returncode=0, stdout="", stderr="")


def test_msconvert_timeout_is_a_failure(monkeypatch, tmp_path):
    source = tmp_path / "slow_in"
    source.mkdir()
    (source / "one.raw").write_bytes(b"x")
    _local_msconvert(monkeypatch)

    def raise_timeout(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="msconvert", timeout=600)

    monkeypatch.setattr(pw.subprocess, "run", raise_timeout)
    with pytest.raises(pw.RawConversionError, match="超时"):
        pw.convert_raw_to_mzml_msconvert_impl(str(source), str(tmp_path / "out"))


def test_msconvert_aggregates_failures_after_batch_and_preserves_outputs(monkeypatch, tmp_path):
    source = tmp_path / "batch_in"
    source.mkdir()
    for name in ("b_bad.raw", "a_bad.raw", "c_good.raw"):
        (source / name).write_bytes(b"x")
    _local_msconvert(monkeypatch)
    def behavior(command):
        raw_name = Path(command[1]).name
        if raw_name == "c_good.raw":
            write_mzml(command, 2)
        elif raw_name == "a_bad.raw":
            # Incomplete output must be kept for diagnostics, never deleted.
            _write_text(command, make_mzml(2)[:60])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    fake = FakeConverter(behavior)
    monkeypatch.setattr(pw.subprocess, "run", fake)
    out = tmp_path / "out"

    with pytest.raises(pw.RawConversionError) as info:
        pw.convert_raw_to_mzml_msconvert_impl(str(source), str(out))

    error = info.value
    assert len(error.messages) == 2  # both failures aggregated; good file unaffected
    assert any("a_bad.raw" in m for m in error.messages)
    assert any("b_bad.raw" in m for m in error.messages)
    assert len(fake.commands) == 3  # every file was still attempted
    assert (out / "a_bad.mzML").is_file()  # truncated output preserved
    assert (out / "c_good.mzML").is_file()
    assert (source / "a_bad.raw").is_file()  # inputs untouched


def test_msconvert_refuses_existing_target_before_launch(monkeypatch, raw_inputs, tmp_path, no_launch):
    _local_msconvert(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    (out / "sample_a.mzML").write_text("previous valid result", encoding="utf-8")

    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        pw.convert_raw_to_mzml_msconvert_impl(str(raw_inputs), str(out))
    assert (out / "sample_a.mzML").read_text(encoding="utf-8") == "previous valid result"


# --------------------------------------------------------------------------- #
# ThermoRawFileParser producer
# --------------------------------------------------------------------------- #
def test_thermo_uses_numeric_format_one_and_resolved_binary(monkeypatch, raw_inputs, tmp_path):
    _thermo(monkeypatch)
    fake = FakeConverter(ok)
    monkeypatch.setattr(pw.subprocess, "run", fake)
    out = tmp_path / "out"

    thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(raw_inputs), str(out))

    assert len(fake.commands) == 2
    assert [Path(c[c.index("-i") + 1]).name for c in fake.commands] == ["Sample_B.RAW", "sample_a.raw"]
    command = fake.commands[0]
    assert command[0] == THERMO_BINARY  # resolved via src.platform_utils
    assert command[command.index("-f") + 1] == "1"  # numeric format code (1 = mzML), not "mzML"
    assert "mzML" not in command
    assert command[command.index("-o") + 1] == str(out)


def test_thermo_peak_picking_false_adds_no_peak_picking(monkeypatch, raw_inputs, tmp_path):
    _thermo(monkeypatch)
    fake = FakeConverter(ok)
    monkeypatch.setattr(pw.subprocess, "run", fake)

    thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(
        str(raw_inputs), str(tmp_path / "out"), peak_picking=False
    )

    assert len(fake.commands) == 2
    for command in fake.commands:
        assert "--noPeakPicking" in command
        assert command[command.index("-f") + 1] == "1"


def test_thermo_nonzero_exit_and_truncated_output_raise(monkeypatch, raw_inputs, tmp_path):
    _thermo(monkeypatch)

    def behavior(command):
        raw_name = Path(command[command.index("-i") + 1]).name
        if raw_name == "sample_a.raw":
            return SimpleNamespace(returncode=2, stdout="", stderr="cannot read RAW")
        _write_text(command, make_mzml(1)[:50])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pw.subprocess, "run", FakeConverter(behavior))
    with pytest.raises(pw.RawConversionError) as info:
        thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(raw_inputs), str(tmp_path / "out"))
    joined = "\n".join(info.value.messages)
    assert "Sample_B.RAW" in joined and "截断" in joined
    assert "sample_a.raw" in joined and "退出码 2" in joined


def test_thermo_empty_input_and_missing_binary(monkeypatch, tmp_path, no_launch):
    source = tmp_path / "thermo_in"
    source.mkdir()
    (source / "x.raw.bak").write_bytes(b"x")
    _thermo(monkeypatch)

    with pytest.raises(FileNotFoundError, match=r"未找到 \.raw"):
        thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(source), str(tmp_path / "out"))

    (source / "y.raw").write_bytes(b"x")
    monkeypatch.setattr(platform_utils, "resolve_thermo_rawfile_parser", lambda: None)
    with pytest.raises(FileNotFoundError, match="ThermoRawFileParser 不可用"):
        thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(source), str(tmp_path / "out2"))


def test_thermo_refuses_existing_target(monkeypatch, raw_inputs, tmp_path, no_launch):
    _thermo(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    (out / "Sample_B.mzML").write_text("earlier", encoding="utf-8")

    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(raw_inputs), str(out))


# --------------------------------------------------------------------------- #
# Converter outputs fed through the real validator
# --------------------------------------------------------------------------- #
class ScriptedOutputConverter:
    """Emits real mzML (plain or indexed) per file, like the actual tools do."""

    def __init__(self, *, indexed: bool, spectra: int, declared: int | None = None):
        self.indexed = indexed
        self.spectra = spectra
        self.declared = declared
        self.commands: list[list[str]] = []

    def __call__(self, command, **_kwargs):
        self.commands.append(list(command))
        target = _output_path(command)
        target.write_text(
            make_mzml(self.spectra, indexed=self.indexed, declared=self.declared),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")


@pytest.mark.parametrize("indexed", [False, True], ids=["plain", "indexedmzML"])
def test_msconvert_accepts_valid_plain_and_indexed_output(monkeypatch, raw_inputs, tmp_path, indexed):
    _local_msconvert(monkeypatch)
    fake = ScriptedOutputConverter(indexed=indexed, spectra=1)
    monkeypatch.setattr(pw.subprocess, "run", fake)
    out = tmp_path / "out"

    pw.convert_raw_to_mzml_msconvert_impl(str(raw_inputs), str(out))

    assert len(fake.commands) == 2
    for name in ("Sample_B.mzML", "sample_a.mzML"):
        assert _mzml_validation.validate_mzml(out / name) == 1


@pytest.mark.parametrize("indexed", [False, True], ids=["plain", "indexedmzML"])
def test_thermo_accepts_valid_plain_and_indexed_output(monkeypatch, raw_inputs, tmp_path, indexed):
    _thermo(monkeypatch)
    fake = ScriptedOutputConverter(indexed=indexed, spectra=1)
    monkeypatch.setattr(pw.subprocess, "run", fake)
    out = tmp_path / "out"

    thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(raw_inputs), str(out))

    assert len(fake.commands) == 2
    for name in ("Sample_B.mzML", "sample_a.mzML"):
        assert _mzml_validation.validate_mzml(out / name) == 1


@pytest.mark.parametrize("indexed", [False, True], ids=["plain", "indexedmzML"])
@pytest.mark.parametrize(("spectra", "declared"), [(0, 0), (2, 0), (2, 3)])
def test_converters_fail_on_declared_count_mismatch(
    monkeypatch, raw_inputs, tmp_path, indexed, spectra, declared
):
    """Exit code 0 with a count that misrepresents reality must not pass."""
    _local_msconvert(monkeypatch)
    _thermo(monkeypatch)
    fake = ScriptedOutputConverter(indexed=indexed, spectra=spectra, declared=declared)
    monkeypatch.setattr(pw.subprocess, "run", fake)

    with pytest.raises(pw.RawConversionError, match="mzML 输出校验失败"):
        pw.convert_raw_to_mzml_msconvert_impl(str(raw_inputs), str(tmp_path / "out_ms"))

    with pytest.raises(pw.RawConversionError, match="mzML 输出校验失败"):
        thermo.convert_raw_to_mzml_ThermoRawFileParser_impl(str(raw_inputs), str(tmp_path / "out_thermo"))


def test_msconvert_uses_resolved_absolute_path_for_symlinked_input(monkeypatch, tmp_path):
    """Preserves the old contract: a symlinked input dir yields the real absolute path."""
    _local_msconvert(monkeypatch)
    real = tmp_path / "real"
    real.mkdir()
    (real / "sample.raw").write_bytes(b"fixture")
    link = tmp_path / "input-link"
    link.mkdir()
    (link / "sample.raw").symlink_to(real / "sample.raw")

    seen: list[list[str]] = []

    def convert(command, **_kwargs):
        seen.append(list(command))
        ((Path(command[command.index("-o") + 1]) / command[command.index("--outfile") + 1])).write_text(
            make_mzml(1), encoding="utf-8"
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pw.subprocess, "run", convert)
    pw.convert_raw_to_mzml_msconvert_impl(str(link), str(tmp_path / "out"))

    assert seen[0][1] == str((real / "sample.raw").resolve())
    assert Path(seen[0][1]).is_absolute()
