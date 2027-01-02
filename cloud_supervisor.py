"""Optional isolated supervisor for the Render web service."""
import asyncio
import logging
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
from leadfinder import quota

def sync():
    from leadfinder import cloud_store
    with cloud_store.connect() as db:
        quota.sync(db)


async def watch(notify):
    while True:
        try:
            await asyncio.to_thread(quota.sample)
            info=quota.view()
            day=info["day"]
            level=quota.level(info)
            if level==100 or info["today"].get("rss",0)>=400000000 or info["today"].get("tmp",0)>=500000000:
                quota.marker("pause",day)
                if level!=100:
                    await notify(day+"memory","Поиск на паузе до завтра. Достигнут предел памяти или временных файлов.")
            if info["pause"]:
                await notify("neon"+info["until"],"Neon исчерпал месячную квоту. Запросы остановлены до сброса.")
            elif level:
                await notify(day+str(level),f"LeadFinder использовал {level}% бюджета или больше."+
                             (" Поиск приостановлен до завтра." if level==100 else ""))
            if quota.marker("stop")==day:
                await notify("stop"+day,"Воркер остановлен до завтра. Проверьте квоты и журнал перезапусков.")
            now=time.time()
            # Piggyback on a busy period. Never wake Postgres merely to send metrics.
            if not info["pause"] and now-float(quota.marker("connected") or 0)<90 and now-float(quota.marker("synced") or 0)>600:
                await asyncio.to_thread(sync)
        except Exception as exc:
            logging.warning("Budget watch: %s",type(exc).__name__)
        await asyncio.sleep(15)


def failed_attempt():
    day=quota.today()
    n=int(quota.marker("attempt") or 0) if quota.marker("started_day")==day else 0
    local=int(quota.marker("failures") or 0) if quota.marker("failed_day")==day else 0
    failures=max(n,local+1)
    quota.marker("failed_day",day)
    quota.marker("failures",failures)
    if failures>=6:
        quota.marker("stop",day)
    return quota.delay(failures)


async def supervise(workspace):
    mode=os.environ["LF_MODE"]
    logging.info("LF worker supervisor started (%s)", mode)
    reported_pause = None
    while True:
        child=None
        reason = "monthly quota" if quota.blocked() else ("daily restart cap" if quota.marker("stop")==quota.today() else None)
        if reason:
            if reason != reported_pause:
                logging.info("LF worker waiting: %s", reason)
                reported_pause = reason
            await asyncio.sleep(60)
            continue
        reported_pause = None
        await asyncio.sleep(max(0,float(quota.marker("defer") or 0)-time.time()))
        try:
            if mode=="live":
                # Allow Render's previous generation to drain before opening sessions.
                await asyncio.sleep(75)
            script=Path(__file__).resolve().parent/"leadfinder"/"cloud_store.py"
            env={k:v for k,v in os.environ.items() if k.startswith("LF_") or
                 k in {"TG_API_ID","TG_API_HASH","PATH","HOME","LANG","VIRTUAL_ENV","LD_LIBRARY_PATH"}}
            env["LF_SELF_BOT"]=os.environ.get("BOT_TOKEN","").partition(":")[0] if ":" in os.environ.get("BOT_TOKEN","") else ""
            env["TMPDIR"]=workspace
            env["LF_CACHE"]=str(Path(workspace)/"current")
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
        if mode=="verify":
            return
        if quota.blocked() or quota.marker("stop")==quota.today():
            continue
        if float(quota.marker("defer") or 0)<=time.time():
            delay=failed_attempt()
            if quota.marker("stop")!=quota.today():
                await asyncio.sleep(delay)


async def lifecycle(app):
    with tempfile.TemporaryDirectory(prefix="avenue-worker-",ignore_cleanup_errors=True) as workspace:
        os.environ["LF_RUNTIME"]=workspace
        task=asyncio.create_task(supervise(workspace))
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
