# ProteoWizard 软件脚本（M15 拆分）
# 收录工具（注册名）: convert_raw_to_mzml_msconvert / data_transformation_proteowizard /
#                    data_transformation_proteowizard_batch
# 原位置: src/tools/step1_format_conversion.py（本轮仅迁移实现，注册面不变，D-11）

import os  # 操作系统接口：用于创建目录、路径拼接等
import shutil  # 可执行文件探测：用于在 PATH 上定位本地 msconvert 二进制
import subprocess  # 子进程管理：用于调用外部命令行工具
from pathlib import Path

from src.tools.shared.conversion._mzml_validation import (
    MzmlValidationError,
    validate_mzml,
)

# ============================= Docker 镜像配置 =============================
# ProteoWizard msconvert 的 Docker 镜像，通过 Wine 在 Linux 上运行 Windows 版 msconvert.exe
# 使用显式 latest tag 并在首次使用前验证镜像存在，确保可复现性
_MSCONVERT_DOCKER_IMAGE = "chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest"

# 镜像验证缓存：同一进程内只检查一次
_docker_image_verified = False


def _verify_docker_image(image: str = _MSCONVERT_DOCKER_IMAGE) -> bool:
    """验证 Docker 镜像是否存在，不存在则尝试拉取。

    同一进程内只执行一次验证（通过 _docker_image_verified 缓存）。
    这是防御性检查：如果在新机器上首次运行且镜像未提前拉取，
    自动 docker pull 比让 docker run 隐式拉取更可控
    （能打印清晰的进度信息，而不是让首次转换超时）。

    Returns:
        bool: 镜像验证成功返回 True，失败返回 False。
    """
    global _docker_image_verified
    if _docker_image_verified:
        return True

    if not shutil.which("docker"):
        return False

    # 检查镜像是否已存在
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True, text=True
        )
    except OSError:
        return False
    if result.returncode == 0:
        _docker_image_verified = True
        return True

    # 镜像不存在，尝试拉取
    print(f"🐳 Docker 镜像 {image} 不存在，正在拉取...")
    try:
        subprocess.run(["docker", "pull", image], check=True)
        print(f"✅ Docker 镜像拉取成功: {image}")
        _docker_image_verified = True
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Docker 镜像拉取失败: {e}")
        print(f"   请手动执行: docker pull {image}")
        return False
    except FileNotFoundError:
        print("❌ 未找到 docker 命令，请确认 Docker 已安装并在 PATH 中。")
        return False


# ============================= 族内共享 msconvert 探测/调用封装（FR-S.5） =============================
# ProteoWizard 族的 3 个工具（convert_raw_to_mzml_msconvert /
# data_transformation_proteowizard / data_transformation_proteowizard_batch）共享本封装：
# 优先使用所选环境的原生 msconvert；缺少原生程序时尝试 Docker。
def _resolve_msconvert_exec() -> tuple[str, str]:
    """解析 msconvert 的调用方式（族内共享，FR-S.5）。

    依次探测：
      1) 原生程序：配置路径、所选 Python 环境及 PATH；
      2) Docker：验证镜像存在（进程内只验证一次）；
      3) 均不可用返回 ("", "")。

    Returns:
        tuple[str, str]: (mode, executable)。mode 为 "docker" 或 "local"，
        executable 为 Docker 镜像名或本地二进制路径。
    """
    from src.platform_utils import resolve_msconvert

    local_msconvert = resolve_msconvert()
    if local_msconvert:
        return "local", local_msconvert
    if _verify_docker_image():
        return "docker", _MSCONVERT_DOCKER_IMAGE
    return "", ""


def _build_msconvert_docker_cmd(input_abs: str, output_abs: str, msconvert_args: list[str]) -> list[str]:
    """构建经 Docker（Wine）运行 msconvert.exe 的完整 docker run 命令。

    ProteoWizard msconvert 在 Linux 上经 Docker 镜像（chambm/pwiz-skyline-...）
    通过 Wine 运行 Windows 版 msconvert.exe。输入/输出目录分别挂载到容器内
    /data 与 /output，msconvert_args 使用容器内路径坐标。

    Args:
        input_abs: 输入目录绝对路径（挂载到容器 /data）。
        output_abs: 输出目录绝对路径（挂载到容器 /output）。
        msconvert_args: msconvert.exe 的命令行参数（容器内路径坐标）。

    Returns:
        list[str]: 完整 docker run 命令列表。
    """
    return [
        "docker", "run", "--rm",
        "-v", f"{input_abs}:/data",
        "-v", f"{output_abs}:/output",
        _MSCONVERT_DOCKER_IMAGE,
        "wine", "msconvert.exe",
        *msconvert_args,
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

    每个路径都会 ``resolve()``（与原绝对路径行为一致：输入目录为软链接时，
    传给转换器的是真实的绝对目标路径）。跳过非普通文件（目录、FIFO、失效
    软链接等）。目录不存在或没有匹配文件时抛出 ``FileNotFoundError``，
    绝不静默返回空列表。
    """
    source = Path(input_dir).resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"输入目录不存在或不是目录: {Path(input_dir)}")
    files = sorted(
        (p.resolve() for p in source.iterdir() if p.name.lower().endswith(".raw") and p.is_file()),
        key=lambda p: p.name,
    )
    if not files:
        raise FileNotFoundError(f"输入目录 {source} 中未找到 .raw 文件（大小写不敏感匹配）")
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
) -> int:
    """顺序执行一个转换子进程，并校验其 mzML 输出；返回实际谱图数。

    任何失败（启动错误、超时、非零退出码、输出缺失/为空/截断/非法/零谱图）
    都以异常抛出，调用方汇总后统一报错。输出文件不会被删除或修改。
    """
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
    if returncode != 0:
        raise RuntimeError(
            _describe_process_failure(
                returncode,
                getattr(result, "stdout", None),
                getattr(result, "stderr", None),
            )
        )

    try:
        return validate_mzml(output_path)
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
    print("Input format: .raw     |     Output format: mzML")
    print(f"Peak picking: {'centroid (vendor peakPicking)' if peak_picking else 'profile (no peakPicking filter)'}")

    output_abs.mkdir(parents=True, exist_ok=True)

    success_count = 0
    failures: list[tuple[str, str]] = []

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
            msconvert_cmd = _build_msconvert_docker_cmd(str(input_abs), str(output_abs), msconvert_args)
        else:
            msconvert_cmd = [msconvert_exec, *msconvert_args]

        try:
            spectra = _run_conversion_and_validate(msconvert_cmd, output_path)
        except RuntimeError as exc:
            print(f"     ❌ Failed: {exc}")
            failures.append((filename, str(exc)))
            continue

        print(f"     ✅ Success ({spectra} spectra)")
        success_count += 1

    print(f"Conversion complete:     Success: {success_count}/{len(raw_files)}")
    print(f"Output directory: {output_abs}")
    if failures:
        print(f"  Failed files: {', '.join(name for name, _ in failures)}")
        raise RawConversionError(
            "msconvert", [f"{name}: {reason}" for name, reason in failures]
        )


# ============================= ProteoWizard 数据转换 =============================
# ProteoWizard 数据转换工具 —— 质谱原始数据 → 开放格式的完整转换管道
# 基于 ProteoWizard 套件（msconvert）实现：格式转换、峰拾取、谱图过滤、压缩优化
# 通过 Docker 容器运行（chambm/pwiz-skyline-i-agree-to-the-vendor-licenses）
def data_transformation_proteowizard_impl(
    input_dir: str,
    output_dir: str,
    input_format: str = ".raw",
    output_format: str = "mzML",
    peak_picking: bool = True,
    peak_picking_algorithm: str = "vendor",
    peak_picking_ms_level: str = "1-",
    ms_level: str | None = None,
    mz_range: str | None = None,
    compression: bool = False,
    zlib_compression: bool = False,
    precision_64: bool = True,
    combine_spectra: bool = False,
    scan_summing: bool = False,
    scan_summing_precursor_tol: float = 0.01,
    scan_summing_rt_tol: float = 1.0,
    sim_as_spectra: bool = True,
    srfilter: str | None = None,
    file_pattern: str = "*",
    parallel: bool = False,
    n_cores: int | None = None,
):
    """
    使用 ProteoWizard (msconvert) 对质谱原始数据进行完整的数据转换管道，
    支持格式转换、峰拾取（质心化）、谱图过滤和压缩优化。

    ProteoWizard 是代谢组学领域最通用的质谱数据转换工具，
    支持几乎所有主流质谱厂商的原始格式：Thermo (.raw)、Agilent (.d)、
    Bruker (.d)、AB Sciex (.wiff)、Waters (.raw) 等。

    Parameters
    ----------
    input_dir : str
        包含质谱原始文件的输入目录。
    output_dir : str
        转换后文件的输出目录。
    input_format : str, default=".raw"
        输入文件的扩展名（大小写不敏感），如 ".raw"、".d"、".wiff"。
    output_format : str, default="mzML"
        输出格式，可选: "mzML", "mzXML", "MGF", "mz5", "ms2", "ms1"。
    peak_picking : bool, default=True
        是否执行峰拾取（将 profile 模式转换为 centroid 模式）。
    peak_picking_algorithm : str, default="vendor"
        峰拾取算法: "vendor"（厂商算法，推荐）, "cwt"（连续小波变换）,
        "wavelet"（小波）, "sliding_window"（滑动窗口）。
    peak_picking_ms_level : str, default="1-"
        峰拾取的 MS 级别，默认 "1-" 表示 MS1 及以上。
        如只做 MS2 峰拾取: "2-"，MS1 和 MS2 都做: "1-2"。
    ms_level : str, optional
        保留的 MS 级别过滤，如 "1"（仅 MS1）、"1-2"（MS1 和 MS2）。
        不指定则保留全部。
    mz_range : str, optional
        m/z 范围过滤，格式为 "min-max"，如 "100-1500"。
    compression : bool, default=False
        是否使用二进制压缩减少输出文件大小（对 mzML/mzXML 有效）。
        注意：启用后部分下游工具可能无法直接读取。
    zlib_compression : bool, default=False
        是否使用 zlib 压缩（比 binary 压缩略大但兼容性更好）。
    precision_64 : bool, default=True
        是否使用 64 位精度存储 m/z 和强度值。
        False 则使用 32 位精度（文件更小但精度降低）。
    combine_spectra : bool, default=False
        是否将同一前体离子的多次扫描合并为一张谱图。
    scan_summing : bool, default=False
        是否对同一前体离子的 MS2 扫描进行加和（提高信噪比）。
    scan_summing_precursor_tol : float, default=0.01
        扫描加和的前体离子 m/z 容差（Da）。
    scan_summing_rt_tol : float, default=1.0
        扫描加和的保留时间容差（秒）。
    sim_as_spectra : bool, default=True
        是否将 SIM 扫描作为谱图而非色谱图输出。
    srfilter : str, optional
        谱图级别过滤器，如 "activation HCD"（仅保留 HCD 碎裂的谱图）、
        "positiveScan"（仅正离子模式）。
    file_pattern : str, default="*"
        文件名匹配模式，用于筛选输入文件。
    parallel : bool, default=False
        是否并行处理多个文件（实验性功能）。
    n_cores : int, optional
        并行处理时使用的 CPU 核心数。None 则使用所有可用核心。
    """

    print("\nUsing data conversion tool: ProteoWizard")
    print(f"Input format: {input_format}     |     Output format: {output_format}")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    # 验证 msconvert 可用（Docker 镜像首次调用时拉取；Docker 不可用时回退本地 msconvert）
    msconvert_mode, msconvert_exec = _resolve_msconvert_exec()
    if not msconvert_mode:
        raise RuntimeError(
            f"Docker 镜像 {_MSCONVERT_DOCKER_IMAGE} 不可用，无法执行 ProteoWizard 转换。"
        )

    # 收集所有匹配的输入文件
    input_files = []
    for f in os.listdir(input_dir):
        if f.lower().endswith(input_format.lower()):
            input_files.append(f)

    if not input_files:
        raise FileNotFoundError(
            f"输入目录 {input_dir} 中未找到 {input_format} 格式的文件"
        )

    if n_cores is None:
        n_cores = max(1, (os.cpu_count() or 1) - 1)

    # 构建 msconvert 通用过滤参数
    filters = []

    # 峰拾取过滤器
    if peak_picking:
        if peak_picking_algorithm == "vendor":
            filters.append(f"peakPicking vendor msLevel={peak_picking_ms_level}")
        elif peak_picking_algorithm == "cwt":
            filters.append(f"peakPicking cwt msLevel={peak_picking_ms_level}")
        else:
            filters.append(f"peakPicking {peak_picking_algorithm} msLevel={peak_picking_ms_level}")

    # MS 级别过滤
    if ms_level:
        filters.append(f"msLevel {ms_level}")

    # m/z 范围过滤
    if mz_range:
        filters.append(f"mzWindow [{mz_range}]")

    # 扫描加和
    if scan_summing:
        filters.append(
            f"scanSumming precursorTol={scan_summing_precursor_tol} "
            f"rtTol={scan_summing_rt_tol}"
        )

    # 谱图级别过滤
    if srfilter:
        filters.append(f"srfilter {srfilter}")

    # 构建输出格式参数列表
    format_args = []
    if output_format == "mzML":
        format_args = ["--mzML"]
    elif output_format == "mzXML":
        format_args = ["--mzXML"]
    elif output_format == "MGF":
        format_args = ["--mgf"]
    elif output_format == "mz5":
        format_args = ["--mz5"]
    elif output_format == "ms2":
        format_args = ["--ms2"]
    elif output_format == "ms1":
        format_args = ["--ms1"]

    # 精度和压缩选项（仅对 XML 格式有效）
    if precision_64 and output_format in ("mzML", "mzXML"):
        format_args.append("--64")
    else:
        format_args.append("--32")

    if compression and output_format in ("mzML", "mzXML"):
        format_args.append("--compress")
    if zlib_compression and output_format in ("mzML", "mzXML"):
        format_args.append("--zlib")

    # SIM 谱图处理
    if sim_as_spectra:
        format_args.append("--simAsSpectra")

    # 谱图合并
    if combine_spectra:
        format_args.append("--combineIonMobilitySpectra")

    # 逐文件转换
    success_count = 0
    failed_files = []

    for filename in input_files:
        name = os.path.splitext(filename)[0]
        output_file = f"{name}.{output_format if output_format != 'MGF' else 'mgf'}"

        print(f"Converting: {filename} -> {output_file}", end="")

        if msconvert_mode == "docker":
            # 构建完整的 Docker 命令
            msconvert_args = [
                f"/data/{filename}",
                "-o", "/output",
                "--outfile", f"/output/{output_file}",
            ]
            msconvert_args.extend(format_args)

            # 添加所有过滤器
            for f in filters:
                msconvert_args.extend(["--filter", f])

            msconvert_cmd = _build_msconvert_docker_cmd(input_abs, output_abs, msconvert_args)
        else:
            # 本地 msconvert 二进制（Docker 不可用时的回退路径）
            msconvert_cmd = [
                msconvert_exec,
                os.path.join(input_dir, filename),
                "-o", output_dir,
                "--outfile", os.path.join(output_dir, output_file),
            ]
            msconvert_cmd.extend(format_args)

            # 添加所有过滤器
            for f in filters:
                msconvert_cmd.extend(["--filter", f])

        try:
            result = subprocess.run(
                msconvert_cmd,
                capture_output=True,
                encoding='utf-8',
                timeout=600  # 大文件转换可能需要较长时间
            )

            if result.returncode == 0:
                print("     ✅ Success")
                success_count += 1
            else:
                print(f"     ❌ Failed: {result.stderr.strip()}")
                failed_files.append(filename)

        except subprocess.TimeoutExpired:
            print("     ⏱️ Timeout")
            failed_files.append(filename)
        except Exception as e:
            print(f"     ❌ Error: {str(e)}")
            failed_files.append(filename)

    # 汇总报告
    print(f"Conversion complete:     Success: {success_count}/{len(input_files)}")
    if failed_files:
        print(f"  Failed files: {', '.join(failed_files)}")
    print(f"Output directory: {output_abs}")


def data_transformation_proteowizard_batch_impl(
    input_dirs: list[str],
    output_base_dir: str,
    input_format: str = ".raw",
    output_format: str = "mzML",
    peak_picking: bool = True,
    peak_picking_algorithm: str = "vendor",
    peak_picking_ms_level: str = "1-",
    **kwargs,
):
    """
    批量数据转换：对多个输入目录分别执行 ProteoWizard 转换管道。

    每个输入目录的结果将保存在 output_base_dir 下同名的子目录中。

    Parameters
    ----------
    input_dirs : list of str
        多个输入目录的路径列表。
    output_base_dir : str
        输出根目录，每个输入目录的结果会保存在对应的子目录中。
    input_format : str, default=".raw"
        输入文件格式扩展名。
    output_format : str, default="mzML"
        输出格式。
    peak_picking : bool, default=True
        是否执行峰拾取。
    peak_picking_algorithm : str, default="vendor"
        峰拾取算法。
    peak_picking_ms_level : str, default="1-"
        峰拾取的 MS 级别。
    **kwargs
        传递给 data_transformation_proteowizard_impl 的其他参数。
    """

    print("\nUsing data conversion tool: ProteoWizard Batch")
    print(f"Input format: {input_format}     |     Output format: {output_format}")
    print(f"Batch converting {len(input_dirs)} directories")

    for i, input_dir in enumerate(input_dirs, 1):
        dir_name = os.path.basename(input_dir.rstrip('/')) or f"batch_{i}"
        output_dir = os.path.join(output_base_dir, dir_name)

        print(f"\n{'='*60}")
        print(f"[{i}/{len(input_dirs)}] 处理: {input_dir}")
        print(f"  输出: {output_dir}")
        print(f"{'='*60}")

        try:
            data_transformation_proteowizard_impl(
                input_dir=input_dir,
                output_dir=output_dir,
                input_format=input_format,
                output_format=output_format,
                peak_picking=peak_picking,
                peak_picking_algorithm=peak_picking_algorithm,
                peak_picking_ms_level=peak_picking_ms_level,
                **kwargs,
            )
        except Exception as e:
            print(f"  ❌ 目录处理失败: {str(e)}")

    print("\n批量转换完成")
