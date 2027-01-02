"""Bound the resident size of channel messages in cloud subprocesses."""
import json
import tempfile
import zlib
import ijson
from decimal import Decimal

def native(x):
    if isinstance(x,Decimal):
        return float(x)
    if isinstance(x,list):
        return [native(v) for v in x]
    if isinstance(x,dict):
        return {k:native(v) for k,v in x.items()}
    return x

class Candidate(dict):
    def __init__(self, record, file):
        self.file=file
        self.offset=None
        if "msgs" in record:
            self["msgs"]=record.pop("msgs")
        super().__init__(record)

    def __setitem__(self,key,value):
        if key!="msgs":
            return super().__setitem__(key,value)
        buf=zlib.compress(json.dumps(value,ensure_ascii=False).encode(),1)
        self.file.seek(0,2)
        self.offset=(self.file.tell(),len(buf))
        self.file.write(buf)

    def get(self,key,default=None):
        if key!="msgs" or self.offset is None:
            return super().get(key,default)
        start,size=self.offset
        self.file.seek(start)
        return json.loads(zlib.decompress(self.file.read(size)))

    def materialize(self):
        row=dict(self)
        if self.offset is not None:
            row["msgs"]=self.get("msgs")
        return row

def load(state):
    state.spool=tempfile.TemporaryFile()
    with state.path.open("rb") as f:
        state.queries_done=set(ijson.items(f,"queries_done.item"))
        f.seek(0)
        state.daily=native(next(ijson.items(f,"daily"),None))
        f.seek(0)
        state.layer=next(ijson.items(f,"layer"),None)
        if state.layer:
            import hashlib
            f.seek(0)
            state.committed=hashlib.file_digest(f,"sha256").hexdigest()
        f.seek(0)
        for key,row in ijson.kvitems(f,"candidates"):
            state.candidates[key]=Candidate(native(row),state.spool)
    return state

def write(state,path):
    with path.open("w",encoding="utf8",newline="\n") as f:
        f.write('{"daily":')
        json.dump(getattr(state,"daily",None),f,ensure_ascii=False)
        f.write(',"queries_done":')
        json.dump(sorted(state.queries_done),f,ensure_ascii=False)
        if getattr(state,"layer",None):
            f.write(',"layer":')
            json.dump(state.layer,f)
        # Keep daily progress and each group of candidates in independent blocks.
        f.write(',"candidates":{\n')
        # Large files have fixed hash buckets. Removing an item must not shift
        # the remaining encrypted blocks. JSON whitespace represents empty buckets.
        count = 1024 if getattr(state,"layer",None) else (4096 if len(state.candidates)>128 else 1)
        groups = [[] for _ in range(count)]
        for key in state.candidates:
            groups[zlib.crc32(key.encode())%len(groups)].append(key)
        first=True
        for number,keys in enumerate(groups):
            if number:
                f.write("\n")
            for i,key in enumerate(sorted(keys) if len(groups)>1 else keys):
                if not first:
                    f.write(",\n" if len(groups)==1 and i%8==0 else ",")
                first=False
                row=state.candidates[key]
                f.write(json.dumps(key)+":")
                record=row.materialize() if isinstance(row,Candidate) else row
                f.write(json.dumps(record,ensure_ascii=False))
        f.write("}}")

