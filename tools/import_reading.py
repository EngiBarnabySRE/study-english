"""Offline build of the full reading catalogue. Never run on learner profiles."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
from urllib.request import urlopen

import duckdb

ROOT = Path(__file__).resolve().parent.parent
FILES = {
    "simple":"24a513732fd6c1158e33a6130e3977749ae13d583948e5a2198ed53235e29bec",
    "simplewiki":"31bded16768a47c286becd292079122f5d7d4397a17b87d4250a00ccd581e6f0",
}
DATA = {
    "simple":"SimpleStories/SimpleStories/resolve/main/data/test-00000-of-00001.parquet",
    "simplewiki":"wikimedia/wikipedia/resolve/main/20231101.simple/train-00000-of-00001.parquet",
}
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")

def fetch(directory,name):
    target=directory/(name+".parquet")
    if not target.exists():
        directory.mkdir(exist_ok=True,parents=True)
        with urlopen("https://huggingface.co/datasets/"+DATA[name]+"?download=true",timeout=160) as r:
            contents=r.read(210_000_000)
        if hashlib.sha256(contents).hexdigest()!=FILES[name]:
            raise ValueError("Unexpected upstream archive. Check the version: "+name)
        target.write_bytes(contents)
    if hashlib.sha256(target.read_bytes()).hexdigest()!=FILES[name]:
        raise ValueError("Use the reviewed snapshot for "+name)
    return str(target)


def build(directory,output):
    db=duckdb.connect()
    db.execute("set threads=2")
    result=[]
    for prefix,name,size in (("wiki","simplewiki",850),("ss","simple",697)):
        manifest=(Path(__file__).parent/f"{prefix}_index.tsv").read_text("utf8").splitlines()
        if len(manifest)!=size:
            raise ValueError("Incomplete selection")
        db.read_parquet(fetch(directory,name)).create_view(name)
        entries=[line.split("\t") for line in manifest]
        identifiers=[(entry[0].split("_",1)[1],) for entry in entries]
        db.execute("create or replace temp table selected (ident varchar primary key)")
        db.executemany("insert into selected values(?)",identifiers)
        if prefix=="wiki":
            data=dict(db.execute("select id,text from simplewiki join selected on id=ident").fetchall())
        else:
            data=dict(db.execute("select generation_id,story from simple join selected on generation_id=ident").fetchall())
        for key,title,topic,genre,level,lines,digest in entries:
            raw=data[key.split("_",1)[1]].splitlines()
            if prefix=="wiki":
                paragraphs=[" ".join(raw[int(n)].split()) for n in lines.split(",")]
            else:
                paragraphs=[p.strip() for p in raw if p.strip()]
            text="\n".join(paragraphs)
            if hashlib.sha256(text.encode()).hexdigest()[:16]!=digest:
                raise ValueError("Text changed: "+key)
            result.append(dict(key=key,title=title,topic=topic,genre=genre,level=level,
                               paragraphs=paragraphs,n=len(WORD.findall(text))))
        print(prefix, len(entries))
    db.close()
    packed=gzip.compress(json.dumps(result,ensure_ascii=False).encode(),mtime=0)
    tmp=output.with_suffix(".tmp")
    tmp.write_bytes(packed)
    tmp.replace(output)
    print(len(result),"imported texts")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--archives",type=Path,default=ROOT/"data"/"corpora")
    parser.add_argument("--output",type=Path,default=ROOT/"service"/"reader.json.gz")
    opts=parser.parse_args()
    build(opts.archives,opts.output)
