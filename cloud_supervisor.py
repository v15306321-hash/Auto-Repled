"""Optional isolated supervisor for the Render web service."""
import asyncio
import logging
import os
from pathlib import Path
import signal
import sys
import tempfile

async def supervise():
    mode=os.environ["LF_MODE"]
    while True:
        child=None
        # The child execs autopilot and cannot run its original Python finalizers.
        workspace=tempfile.TemporaryDirectory(prefix="avenue-worker-",ignore_cleanup_errors=True)
        try:
            if mode=="live":
                # Allow Render's previous generation to drain before opening sessions.
                await asyncio.sleep(75)
            script=Path(__file__).resolve().parent/"leadfinder"/"cloud_store.py"
            env={k:v for k,v in os.environ.items() if k.startswith("LF_") or
                 k in {"TG_API_ID","TG_API_HASH","PATH","HOME","LANG","VIRTUAL_ENV","LD_LIBRARY_PATH"}}
            env["TMPDIR"]=workspace.name
            child=await asyncio.create_subprocess_exec(sys.executable,"-u",str(script),"worker",
                env=env,start_new_session=True)
            code=await child.wait()
            logging.info("LF worker exited %s (%s)",code,mode)
            if mode=="verify" and code==0:
                return
        except Exception:
            logging.exception("LF worker failed to start")
        finally:
            if child:
                try:
                    os.killpg(child.pid,signal.SIGTERM)
                except ProcessLookupError:
                    pass
                if child.returncode is None:
                    try:
                        await asyncio.wait_for(child.wait(),10)
                    except asyncio.TimeoutError:
                        os.killpg(child.pid,signal.SIGKILL)
                        await child.wait()
            workspace.cleanup()
        if mode=="verify":
            return
        await asyncio.sleep(600)

async def lifecycle(app):
    task=asyncio.create_task(supervise())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)

