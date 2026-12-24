"""Run a generated Matplotlib program with only published data mounted read-only."""
import os
import selectors
import shutil
import subprocess
import sys
import time
from pathlib import Path

TIMEOUT = 120
BOOTSTRAP = """
import json, os, runpy, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
matplotlib.rcParams["svg.fonttype"] = "none"
if os.environ.get("MOA_PLOT_FONT"):
    matplotlib.rcParams["font.sans-serif"] = [os.environ["MOA_PLOT_FONT"], *matplotlib.rcParams["font.sans-serif"]]
    matplotlib.rcParams["axes.unicode_minus"] = False

def observed_reads(event, args):
    if event == "open" and isinstance(args[0], str):
        path = os.path.realpath(args[0])
        if path.startswith("/input/"):
            print("MOA_READ", path, flush=True)

sys.addaudithook(observed_reads)
namespace = runpy.run_path("/program.py", run_name="__main__")
audit = namespace.get("MOA_PLOT_AUDIT")
if isinstance(audit, dict):
    with open("/out/moa_plot_audit.json", "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, allow_nan=False)
fig = plt.gcf()
if not any(ax.has_data() for ax in fig.axes):
    raise ValueError("plot contains no measured marks")
for ext in ("png","svg","pdf"):
    fig.savefig("/out/plot." + ext, dpi=200, bbox_inches="tight", pad_inches=0.22)
"""


def _run_program(cmd, env, work, tables):
    """Drain both pipes and keep only input IDs and a bounded diagnostic tail."""
    reads = set()
    tail = b""
    partial = b""
    deadline = time.monotonic() + TIMEOUT
    with subprocess.Popen(cmd, env=env, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            with selectors.DefaultSelector() as pipes:
                pipes.register(proc.stdout, selectors.EVENT_READ)
                pipes.register(proc.stderr, selectors.EVENT_READ)
                while pipes.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(cmd, TIMEOUT)
                    for key, _ in pipes.select(remaining):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            pipes.unregister(key.fileobj)
                        elif key.fileobj is proc.stderr:
                            tail = (tail + chunk)[-4096:]
                        else:
                            *lines, partial = (partial + chunk).split(b"\n")
                            partial = partial[:256]
                            for line in lines:
                                if line.startswith(b"MOA_READ /input/"):
                                    ref = line.rsplit(b"/", 1)[-1].decode("utf-8", "replace")
                                    if ref in tables:
                                        reads.add(ref)
            status = proc.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            if proc.poll() is None:
                proc.kill()
    if status:
        raise ValueError(tail.decode("utf-8", "replace")[-900:] or f"plot exit code {status}")
    return reads


def run_plot(work, source, tables, *, return_audit=False):
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=False)
    program = work / "program.py"
    program.write_text(source, encoding="utf-8")
    output = work / "output"
    output.mkdir()
    executable = shutil.which("bwrap")
    if not executable:
        raise RuntimeError("未找到 Bubblewrap，无法隔离运行作图脚本")
    cmd = [executable, "--unshare-all", "--new-session", "--die-with-parent",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib64", "/lib64",
           "--symlink", "usr/lib", "/lib", "--ro-bind", sys.prefix, "/opt/moa",
           "--ro-bind", "/etc/fonts", "/etc/fonts", "--dev", "/dev", "--proc", "/proc",
           "--tmpfs", "/tmp", "--dir", "/input", "--ro-bind", str(program), "/program.py",
           "--bind", str(output), "/out", "--chdir", "/out"]
    for ref, item in tables.items():
        if not ref.startswith("T") or not ref[1:].isdigit() or not item.get("columns"):
            raise ValueError("Expected a bound tabular input")
        cmd += ["--ro-bind", item["path"], "/input/" + ref]
    cmd += ["/opt/moa/bin/python", "-I", "-B", "-c", BOOTSTRAP]
    env = {"HOME": "/tmp", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PATH": "/usr/bin"}
    from agent_c.plotting.plot_fonts import configure_matplotlib_cjk

    env["MOA_PLOT_FONT"] = configure_matplotlib_cjk()
    reads = _run_program(cmd, env, work, tables)
    if not tables or reads != set(tables):
        raise ValueError("Script must read every declared input table")
    for ext in ("png", "pdf", "svg"):
        file = output / ("plot." + ext)
        if file.is_symlink() or not file.is_file() or not file.stat().st_size:
            raise ValueError("Invalid plot output")
    image = output / "plot.png"
    audit_path = output / "moa_plot_audit.json"
    if return_audit:
        if not audit_path.is_file():
            raise ValueError("Custom heatmap script did not record MOA_PLOT_AUDIT")
        import json

        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        if not isinstance(audit, dict):
            raise ValueError("Custom heatmap audit must be an object")
        return image, audit
    return image
