"""Run a generated Matplotlib program with only published data mounted read-only."""
import os
import subprocess
import sys
from pathlib import Path

TIMEOUT = 120
BOOTSTRAP = """
import os, runpy, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def observed_reads(event, args):
    if event == "open" and isinstance(args[0], str):
        path = os.path.realpath(args[0])
        if path.startswith("/input/"):
            print("MOA_READ", path, flush=True)

sys.addaudithook(observed_reads)
runpy.run_path("/program.py", run_name="__main__")
fig = plt.gcf()
if not any(ax.has_data() for ax in fig.axes):
    raise ValueError("plot contains no measured marks")
for ext in ("png","svg","pdf"):
    fig.savefig("/out/plot." + ext, dpi=200, bbox_inches="tight", pad_inches=0.22)
"""


def run_plot(work, source, tables):
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=False)
    program = work / "program.py"
    program.write_text(source, encoding="utf-8")
    output = work / "output"
    output.mkdir()
    cmd = ["/usr/bin/bwrap", "--unshare-all", "--new-session", "--die-with-parent",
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
    proc = subprocess.run(cmd, env=env, cwd=work, capture_output=True, timeout=TIMEOUT, text=True)
    if proc.returncode:
        raise ValueError(proc.stderr[-900:] or f"plot exit code {proc.returncode}")
    reads = {line.split("/")[-1] for line in proc.stdout.splitlines() if line.startswith("MOA_READ /input/")}
    if not tables or reads != set(tables):
        raise ValueError("Script must read every declared input table")
    for ext in ("png", "pdf", "svg"):
        file = output / ("plot." + ext)
        if file.is_symlink() or not file.is_file() or not file.stat().st_size:
            raise ValueError("Invalid plot output")
    return output / "plot.png"
