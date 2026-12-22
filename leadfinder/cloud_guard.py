import os


def guard():
    if os.getenv("LF_EPOCH"):
        from cloud_store import check
        check()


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
            raise RuntimeError("Delivery already reserved; review Telegram before retrying")

