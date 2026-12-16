"""Build the optional local reading cache from upstream Standard Ebooks archives."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from urllib.request import urlopen
from xml.etree import ElementTree as ET
import zipfile

# Level is a suggested starting shelf, not a claim of CEFR adaptation.
EDITIONS = [
    ("railway", "B1", "rail", "The Railway Children", "E. Nesbit", "e-nesbit_the-railway-children"),
    ("oz", "B1", "travel", "The Wonderful Wizard of Oz", "L. Frank Baum", "l-frank-baum_the-wonderful-wizard-of-oz"),
    ("garden", "B1", "gardens", "The Secret Garden", "Frances Hodgson Burnett", "frances-hodgson-burnett_the-secret-garden"),
    ("pony", "B1", "animals", "Black Beauty", "Anna Sewell", "anna-sewell_black-beauty"),
    ("polly", "B1", "life", "Pollyanna", "Eleanor H. Porter", "eleanor-h-porter_pollyanna"),
    ("wish", "B1", "outdoors", "Five Children and It", "E. Nesbit", "e-nesbit_five-children-and-it"),
    ("sara", "B1", "family", "A Little Princess", "Frances Hodgson Burnett", "frances-hodgson-burnett_a-little-princess"),
    ("hound", "B2", "mystery", "The Hound of the Baskervilles", "Arthur Conan Doyle", "arthur-conan-doyle_the-hound-of-the-baskervilles"),
    ("boat", "B2", "travel", "Three Men in a Boat", "Jerome K. Jerome", "jerome-k-jerome_three-men-in-a-boat"),
    ("island", "B2", "sea", "Treasure Island", "Robert Louis Stevenson", "robert-louis-stevenson_treasure-island"),
    ("buck", "B2", "nature", "The Call of the Wild", "Jack London", "jack-london_the-call-of-the-wild"),
    ("pride", "B2", "family", "Pride and Prejudice", "Jane Austen", "jane-austen_pride-and-prejudice"),
]
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


def chapters(archive):
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        license_path = next(k for k in z.namelist() if k.endswith("/LICENSE.md"))
        if "CC0" not in z.read(license_path).decode():
            raise ValueError("Check the edition licence")
        files = {int(m[1]): f for f in z.namelist()
                 if (m := re.search(r"/src/epub/text/chapter-(\d+)\.xhtml$", f))}
        if sorted(files) != list(range(1, len(files)+1)) or not files:
            raise ValueError("Unexpected chapter numbers")
        for i in sorted(files):
            chapter = ET.fromstring(z.read(files[i]))
            for p in chapter.findall(".//{*}p"):
                for ref in p.findall(".//{*}a"):
                    if "endnotes.xhtml" in ref.get("href",""):
                        ref.text = ""
                text = " ".join("".join(p.itertext()).replace("\u00ad","").split())
                if WORD.search(text):
                    yield i, text


def divide(chunks):
    # Prefer paragraph boundaries, then complete sentences. Optimize the entire
    # book so that the last day is a normal length too. Never duplicate a line.
    units, costs, offsets = [], [(0,None)], [0]
    for ch, paragraph in chunks:
        sentences = re.split(r'(?<=[.?!])\s+(?=[A-Z“‘])|(?<=[.?!][”’])\s+(?=[A-Z“‘])', paragraph)
        for j, text in enumerate(sentences):
            count = len(WORD.findall(text))
            if not count:
                continue
            units.append((ch,text,j==0))
            end = offsets[-1] + count
            offsets.append(end)
            best = (float("inf"),None)
            for start in range(len(units)-1,-1,-1):
                size = end-offsets[start]
                if size > 900:
                    break
                if size < 700 or costs[start][1] is None and start:
                    continue
                cost = costs[start][0] + (size-795)**2 + (0 if units[start][2] else 6500)
                if cost < best[0]:
                    best = cost,start
            costs.append(best)
    end = len(units)
    pages = []
    while end:
        start = costs[end][1]
        if start is None:
            raise ValueError("No safe chapter split")
        sections = []
        for ch, text, first in units[start:end]:
            if first or not sections:
                sections.append([ch,text])
            else:
                sections[-1][1] += " " + text
        pages.append(sections)
        end = start
    return list(reversed(pages))


def build(directory, dest):
    catalog = {}
    for code, level, topic, title, author, slug in EDITIONS:
        url = "https://github.com/standardebooks/" + slug
        source = directory / (slug+".zip")
        if not source.exists():
            directory.mkdir(exist_ok=True, parents=True)
            with urlopen("https://codeload.github.com/standardebooks/"+slug+"/zip/refs/heads/master",timeout=90) as r:
                contents = r.read(40000000)
            zipfile.ZipFile(io.BytesIO(contents))
            source.write_bytes(contents)
        raw = source.read_bytes()
        pages = divide(chapters(raw))
        catalog[code] = dict(key=code, level=level, topic=topic, title=title, author=author, url=url,
                             pages=pages, edition=hashlib.sha256(raw).hexdigest())
        print(code,len(pages))
    for level in ["B1","B2"]:
        n = sum(len(book["pages"]) for book in catalog.values() if book["level"] == level)
        print(level,n)
        if n < 365:
            raise ValueError("Insufficient reading material")
    packed = gzip.compress(json.dumps(catalog,ensure_ascii=False).encode(),mtime=0)
    dest.with_suffix(".tmp").write_bytes(packed)
    dest.with_suffix(".tmp").replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archives",type=Path,default=Path("data/editions"))
    parser.add_argument("--output",type=Path,default=Path("service/books.json.gz"))
    args = parser.parse_args()
    build(args.archives, args.output)
