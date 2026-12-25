"""ProteoWizard msconvert 和两种 RAW 转换器共用的批量检查。"""

import shutil  # 可执行文件探测：用于在 PATH 上定位本地 msconvert 二进制
import subprocess  # 子进程管理：用于调用外部命令行工具
from pathlib import Path

from src.tools.shared.conversion._mzml_validation import (
    MzmlValidationError,
    validate_mzml_details,
)

# ============================= Docker 镜像配置 =============================
# ProteoWizard msconvert 的 Docker 镜像，通过 Wine 在 Linux 上运行 Windows 版 msconvert.exe
_MSCONVERT_DOCKER_IMAGE = "chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest"
_docker_image_verified = False


def _verify_docker_image(image: str = _MSCONVERT_DOCKER_IMAGE) -> str:
    global _docker_image_verified
    if _docker_image_verified:
        return image
    """只在镜像缺失时拉取，本批运行始终使用同一个实际镜像 ID。"""
    def run(*args: str, timeout: int = 30) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Docker {args[0]} 超时（{timeout} 秒）") from exc

    inspect = ("image", "inspect", "--format", "{{.Id}}", image)
    result = run(*inspect)
    if result.returncode and "no such image" in result.stderr.lower():
        result = run("pull", image, timeout=600)
        if not result.returncode:
            result = run(*inspect)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError(f"Docker 镜像 {image} 核实失败: {result.stderr.strip()[-2000:]}")
    _docker_image_verified = True
    return result.stdout.strip()


def _resolve_msconvert_exec() -> tuple[str, str]:
    """优先使用所选环境的原生程序，缺失时尝试 Docker。"""
    from src.platform_utils import resolve_msconvert

    local_msconvert = resolve_msconvert()
    if local_msconvert:
        return "local", local_msconvert
    if shutil.which("docker"):
        return "docker", _verify_docker_image()
    return "", ""


def _build_msconvert_docker_cmd(raw: Path, output: Path, image_id: str, args: list[str]) -> list[str]:
    """按本次样本名只读挂载对应的真实文件，允许软链接指向目录外。"""
    return [
        "docker", "run", "--rm",
        "-v", f"{raw.resolve(strict=True)}:/data/{raw.name}:ro",
        "-v", f"{output}:/output",
        image_id, "wine", "msconvert.exe", *args,
    ]


# ============================= 批量转换共享失败处理 =============================
# 两个 RAW -> mzML 生产者（msconvert / ThermoRawFileParser）共用：
# 输入发现、既有输出保护、子进程执行与 mzML 输出校验。
# 原则：子进程失败、输出缺失/为空/截断/非法 mzML/零谱图都不得计为成功；
# 批次结束后汇总所有失败原因并抛出；不删除任何输入或（不完整的）输出。
_DEFAULT_CONVERT_TIMEOUT_SECONDS = 600


class RawConversionError(RuntimeError):
    """一次或多次 RAW -> mzML 转换失败；messages 汇总每个文件的失败原因。"""

    def __init__(self, converter: str, messages: list[str]):
        self.converter = converter
        self.messages = list(messages)
        detail = "\n  - ".join(self.messages)
        super().__init__(
            f"{converter} 转换失败 {len(self.messages)} 个文件（输出已保留以供诊断）:\n  - {detail}"
        )


def _guard_conversion_target(output_dir: Path, output_name: str) -> Path:
    """在启动转换器前确认目标文件尚不存在，保护此前的有效结果。

    msconvert/ThermoRawFileParser 会覆盖同名输出；若允许覆盖，旧运行的部分
    失败会把有效结果替换成不完整文件。因此一旦发现目标已存在即报错，且不删除。

    Raises:
        FileExistsError: 目标输出（或 indexed mzML 的 .idx 旁文件）已存在。
    """
    target = output_dir / output_name
    conflicts = [target]
    if output_name.lower().endswith(".mzml"):
        conflicts.append(output_dir / f"{output_name}.idx")
    existing = [p.name for p in conflicts if p.exists() or p.is_symlink()]
    if existing:
        raise FileExistsError(
            f"目标输出已存在，拒绝覆盖: {', '.join(existing)}（目录 {output_dir}）。"
            "请指定新的输出目录，或由用户确认后手动处理旧文件。"
        )
    return target


def _discover_raw_files(input_dir: str | Path) -> list[Path]:
    """大小写不敏感地收集 ``.raw`` 文件，并按文件名排序以保证确定性。

    保留样本软链接的名称。两种转换器在创建输出前统一检查批内重名。
    """
    from src.acquisition_inputs import acquisition_inputs

    source = Path(input_dir).resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"输入目录不存在或不是目录: {Path(input_dir)}")
    files = sorted(
        (p.resolve(strict=True) for p in acquisition_inputs(source)
         if p.suffix.lower() == ".raw" and p.is_file()),
        key=lambda p: p.name,
    )
    if not files:
        raise FileNotFoundError(f"输入目录 {source} 中未找到 .raw 文件（大小写不敏感匹配）")
    targets = {}
    for raw in files:
        name = f"{raw.stem}.mzML"
        key = name.casefold()
        if key in targets:
            raise ValueError(f"输入 {targets[key]} 与 {raw.name} 的转换目标重名: {name}")
        targets[key] = raw.name
    return files


def _describe_process_failure(returncode: int, stdout: str | bytes | None, stderr: str | bytes | None) -> str:
    """把非零退出码与截断后的 stderr/stdout 汇总成一行可读原因。"""
    def _text(stream: str | bytes | None) -> str:
        if not stream:
            return ""
        if isinstance(stream, bytes):
            stream = stream.decode("utf-8", errors="replace")
        return stream.strip()

    parts = [f"转换器退出码 {returncode}"]
    err = _text(stderr)
    out = _text(stdout)
    if err:
        parts.append(f"stderr: {err[-2000:]}")
    if out:
        parts.append(f"stdout: {out[-1000:]}")
    return " | ".join(parts)


def _run_conversion_and_validate(
    command: list[str],
    output_path: Path,
    *,
    timeout: int | None = _DEFAULT_CONVERT_TIMEOUT_SECONDS,
    return_details: bool = False,
    signal_retries: int = 1,
) -> int | dict:
    """顺序执行一个转换子进程，并校验其 mzML 输出；返回实际谱图数。

    任何失败（启动错误、超时、非零退出码、输出缺失/为空/截断/非法/零谱图）
    都以异常抛出，调用方汇总后统一报错。仅对外部强杀信号（负退出码或 137/143）
    在清理本次产生的半成品后自动重试最多 ``signal_retries`` 次。
    """
    partial_path = output_path.with_name(f"{output_path.name}.partial")
    for attempt in range(max(0, int(signal_retries)) + 1):
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"转换超时（{timeout} 秒）: {command[0]}") from exc
        except FileNotFoundError as exc:
            raise RuntimeError(f"无法启动转换器: {command[0]}（{exc}）") from exc
        except OSError as exc:
            raise RuntimeError(f"无法启动转换器: {command[0]}（{exc}）") from exc

        returncode = getattr(result, "returncode", None)
        if returncode is None:
            raise RuntimeError("转换器未返回退出码（子进程结果无效）")
        if returncode == 0:
            break
        is_signal_kill = isinstance(returncode, int) and (returncode < 0 or returncode in {137, 143})
        if is_signal_kill and attempt < max(0, int(signal_retries)):
            for leftover in (partial_path, output_path):
                try:
                    if leftover.is_file() or leftover.is_symlink():
                        leftover.unlink()
                except OSError:
                    pass
            print(f" ⚠️ 收到强杀信号（退出码 {returncode}），自动重试 1 次...", end="", flush=True)
            continue
        raise RuntimeError(
            _describe_process_failure(
                returncode,
                getattr(result, "stdout", None),
                getattr(result, "stderr", None),
            )
        )

    try:
        details = validate_mzml_details(output_path)
        return details if return_details else details["spectrum_count"]
    except MzmlValidationError as exc:
        raise RuntimeError(f"mzML 输出校验失败: {exc}") from exc


# ============================= msconvert 实现 =============================
# msconvert
def convert_raw_to_mzml_msconvert_impl(
    input_dir: str,
    output_dir: str,
    peak_picking: bool = True,
):
    """将 ``input_dir`` 下所有 ``.raw``（大小写不敏感）文件转换为 mzML。

    优先使用原生 msconvert，缺失时经 Docker（Wine）运行 msconvert.exe。
    文件按文件名顺序逐个转换；任何文件失败都会在批次结束后汇总抛出
    ``RawConversionError``，绝不把失败或无效输出计为成功。

    Args:
        input_dir: 含 ``.raw`` 文件的目录。
        output_dir: mzML 输出目录（不存在时创建）。
        peak_picking: 默认 True 执行厂商峰拾取（centroid，与既有行为一致）；
            False 时保留 profile 数据（OpenMS 管道需要）。
    """
    input_abs = Path(input_dir).resolve()
    output_abs = Path(output_dir).resolve()

    # 先确认输入与目标状态，失败时不启动转换器、不创建输出目录。
    raw_files = _discover_raw_files(input_abs)
    if output_abs.exists() and not output_abs.is_dir():
        raise NotADirectoryError(f"输出路径已存在且不是目录: {output_abs}")
    for raw in raw_files:
        _guard_conversion_target(output_abs, f"{raw.stem}.mzML")

    # 原生 msconvert 优先；缺少时尝试 Docker 镜像。
    msconvert_mode, msconvert_exec = _resolve_msconvert_exec()
    if not msconvert_mode:
        raise RuntimeError(
            f"原生 msconvert 与 Docker 镜像 {_MSCONVERT_DOCKER_IMAGE} 均不可用，无法执行转换。"
        )

    print("\nUsing data conversion tool: msconvert")
    if msconvert_mode == "docker":
        print(f"Docker image: {_MSCONVERT_DOCKER_IMAGE} ({msconvert_exec})")
    print("Input format: .raw     |     Output format: mzML")
    print(f"Peak picking: {'centroid (vendor peakPicking)' if peak_picking else 'profile (no peakPicking filter)'}")

    output_abs.mkdir(parents=True, exist_ok=True)

    success_count = 0
    failures: list[tuple[str, str]] = []
    converted_files = []

    for raw in raw_files:
        filename = raw.name
        output_name = f"{raw.stem}.mzML"
        print(f"Converting: {filename} -> {output_name}", end="")
        output_path = output_abs / output_name

        msconvert_args = [
            # Docker 内使用实际文件名（容器内路径坐标，保留大小写）。
            f"/data/{filename}" if msconvert_mode == "docker" else str(raw),
            "--mzML",
            "--64",
            "-o", "/output" if msconvert_mode == "docker" else str(output_abs),
            "--outfile", f"/output/{output_name}" if msconvert_mode == "docker" else output_name,
        ]
        if peak_picking:
            msconvert_args.extend(["--filter", "peakPicking vendor msLevel=1-"])

        if msconvert_mode == "docker":
            msconvert_cmd = _build_msconvert_docker_cmd(raw, output_abs, msconvert_exec, msconvert_args)
        else:
            msconvert_cmd = [msconvert_exec, *msconvert_args]

        try:
            details = _run_conversion_and_validate(msconvert_cmd, output_path, return_details=True)
        except RuntimeError as exc:
            print(f"     ❌ Failed: {exc}")
            failures.append((filename, str(exc)))
            continue

        print(f"     ✅ Success ({details['spectrum_count']} spectra)")
        converted_files.append({"path": str(output_path), **details})
        success_count += 1

    print(f"Conversion complete:     Success: {success_count}/{len(raw_files)}")
    print(f"Output directory: {output_abs}")
    if failures:
        print(f"  Failed files: {', '.join(name for name, _ in failures)}")
        raise RawConversionError(
            "msconvert", [f"{name}: {reason}" for name, reason in failures]
        )
    return {"converted_files": converted_files}
