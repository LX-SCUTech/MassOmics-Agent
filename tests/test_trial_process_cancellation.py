import asyncio
import sys

import pytest

from src.trial_process import run_process_group


@pytest.mark.parametrize("ignore_term", [False, True])
def test_timeout_terminates_candidate_and_descendant(tmp_path, ignore_term):
    pid = tmp_path / "child.pid"
    marker = tmp_path / "leaked"
    child = ("import time,pathlib,signal; " +
             ("signal.signal(signal.SIGTERM,signal.SIG_IGN); " if ignore_term else "") +
             "time.sleep(2); pathlib.Path(" + repr(str(marker)) + ").write_text('leak')")
    parent = ("import subprocess,sys,time,pathlib; p=subprocess.Popen([sys.executable,'-c'," + repr(child) + "]); "
              "pathlib.Path(" + repr(str(pid)) + ").write_text(str(p.pid)); time.sleep(10)")
    async def scenario():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(run_process_group([sys.executable, "-c", parent], b""), .3)
        await asyncio.sleep(2.1)
    asyncio.run(scenario())
    assert pid.exists()
    assert not marker.exists(), "candidate descendant survived cancellation"
