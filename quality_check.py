"""Compare local FLEURS test snippets, without saving any captured speech."""
import re
import tarfile
import io
import unicodedata
from pathlib import Path
from faster_whisper.audio import decode_audio
from vad import Segmenter
from streaming import Engine, accept_language
import numpy as np
from time import perf_counter

root = Path(__file__).parent / "testdata"


def samples(code):
    with tarfile.open(root / (code+"-sample.gz"), "r|gz") as archive:
        for obj in archive:
            if not obj.name.endswith(".wav"):
                continue
            try:
                clip = decode_audio(io.BytesIO(archive.extractfile(obj).read()))
            except tarfile.ReadError:
                break
            yield Path(obj.name).name, clip


def normalize(text):
    text = ''.join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return re.sub(r"[^\w]", "", text)


def edits(ref, hyp):
    row = list(range(len(hyp)+1))
    for a in ref:
        current = [row[0]+1]
        for j, b in enumerate(hyp):
            current.append(min(row[j]+(a != b), current[-1]+1, row[j+1]+1))
        row = current
    return row[-1]


def compare():
    refs = {r[1]: normalize(r[2]) for r in (line.split("\t") for line in
            (root/"ar.tsv").read_text("utf8").splitlines())}
    reference = [refs[name] for name, clip in samples("ar")]
    for model in ["base", "medium"]:
        lines = (root/(model+".txt")).read_text("utf8").splitlines()
        hypotheses = [line.split("'")[3] for line in lines[:len(reference)]] if model == "base" else [
            line.split(" ", 2)[2].rsplit(" ", 1)[0] for line in lines[::2]]
        assert len(hypotheses) == len(reference)
        print(model, sum(edits(r,normalize(h)) for r,h in zip(reference,hypotheses)), "/", sum(map(len,reference)))


if __name__ == "__main__":
    compare()
    engine = Engine()
    for code in ("ru", "ar"):
        chunks = []
        for name, clip in samples(code):
            vad = Segmenter(chunks.append)
            for block in np.pad(clip,(0,16384-len(clip)%512)).reshape(-1,512):
                vad.feed(block)
        kept = 0
        start = perf_counter()
        for chunk in chunks:
            result = engine.process(chunk,None)
            if result:
                kept += 1
                print(result[0],result[2],flush=True)
        print(code, kept, "/", len(chunks), "elapsed", round(perf_counter()-start,1),flush=True)
