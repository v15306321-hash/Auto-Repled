import os


def guard():
    if os.getenv("LF_EPOCH"):
        from cloud_store import check
        check()


class AlreadyReserved(RuntimeError):
    pass


def reserve(kind, *args):
    if not os.getenv("LF_EPOCH"):
        return
    import hmac
    from cloud_store import identity, connect, active
    sid,epoch=identity()
    tag=hmac.digest(bytes.fromhex(os.environ["LF_KEY"]),repr((kind,*args)).encode(),"sha256")
    with connect() as db:
        active(db,sid,epoch)
        if not db.execute("INSERT INTO lf_reserved(tag) VALUES (%s) ON CONFLICT DO NOTHING RETURNING tag",
                          (tag,)).fetchone():
            raise AlreadyReserved("Delivery already reserved; review Telegram before retrying")


async def preflight():
    """Verify the restored keys without sending messages or requesting login codes."""
    import asyncio
    import finder
    import cloud_store
    guard()
    accounts = {}
    for name in ("leadfinder","acc2","acc3","acc4","outreach"):
        client=finder.make_client(name)
        try:
            await asyncio.wait_for(client.connect(),25)
            if not await asyncio.wait_for(client.is_user_authorized(),10):
                raise RuntimeError("Authorization unavailable for "+name)
            accounts[str((await asyncio.wait_for(client.get_me(),10)).id)] = name
            print("LF authorized",name,flush=True)
            if name == "outreach":
                import channel_report
                try:
                    await asyncio.wait_for(channel_report.destination(client),15)
                    print("LF channel posting allowed",flush=True)
                except Exception as exc:
                    reason = str(exc) if isinstance(exc,(PermissionError,ValueError)) else type(exc).__name__
                    print("LF channel check failed",reason,flush=True)
        finally:
            await client.disconnect()
    path=cloud_store.ROOT/"startup.json"
    import json
    (cloud_store.ROOT.parent / "account_map.json").write_text(json.dumps(accounts), encoding="utf8")
    from datetime import datetime,timezone
    path.write_text(json.dumps({"at":datetime.now(timezone.utc).isoformat()}),encoding="utf8")
    cloud_store.checkpoint(path)
    print("LF startup checkpoint OK",flush=True)


if __name__=="__main__":
    import asyncio
    asyncio.run(preflight())
