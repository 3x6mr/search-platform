# ruff: noqa: E501, S311, S603, S607  (OOXML literals, test-data randomness, fixed say/ffmpeg commands)
"""Seed the demo account with 1,000+ generated documents, through the real pipeline.

Files are generated locally (no downloads), uploaded to R2 under the owner's prefix and
queued exactly like a browser upload; the normal worker then type-checks, extracts and
indexes them. Text follows a Zipf word distribution over the system dictionary plus
per-topic vocabulary, so term selectivity looks like real documents.

    cd api
    uv run python ../scripts/seed.py --pdf 800 --docx 150 --text 250 --audio 10
    uv run python -m app.worker   # run several in parallel to finish faster
    uv run python ../scripts/seed.py --purge   # remove everything this script created

Every created file id is recorded in scripts/.seed-manifest.json (gitignored).
"""

import argparse
import io
import json
import random
import subprocess
import sys
import tempfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

import psycopg  # noqa: E402
import pymupdf  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.storage import R2Storage, get_storage  # noqa: E402

MANIFEST = Path(__file__).with_name(".seed-manifest.json")
DICT = Path("/usr/share/dict/words")

COMMON = (
    "the of and to in a is that for it as was with be by on not he this are or his from at "
    "which but have an they you were her all she there would their we him been has when who "
    "will more no if out so said what up its about into than them can only other new some "
    "could time these two may then do first any my now such like our over man me even most "
    "made after also did many before must through back years where much your way well down "
    "should because each just those people how too little state good very make world still "
    "own see men work long get here between both life being under never day same another "
    "know while last might us great old year off come since against go came right used take"
).split()

TOPICS = [
    "Quarterly Revenue",
    "Board Minutes",
    "Clinical Trial",
    "Supply Chain",
    "Marketing Plan",
    "Security Audit",
    "Hiring Report",
    "Product Roadmap",
    "Customer Survey",
    "Legal Review",
    "Energy Usage",
    "Fleet Maintenance",
    "Research Grant",
    "Training Manual",
    "Field Notes",
    "Budget Forecast",
    "Incident Report",
    "Design Review",
    "Sales Playbook",
    "Lecture Notes",
    "Patent Draft",
    "Water Quality",
    "Retail Pricing",
    "Network Upgrade",
    "Museum Archive",
    "Climate Study",
    "Tenant Handbook",
    "Shipping Manifest",
    "Policy Brief",
    "Course Syllabus",
    "Vendor Contract",
    "Risk Register",
    "Annual Report",
    "Press Release",
    "Lab Protocol",
    "Insurance Claim",
    "Travel Policy",
    "Data Strategy",
    "Event Recap",
    "Grant Proposal",
]
ACCENTED = [
    "café",
    "résumé",
    "naïve",
    "São Paulo",
    "Zürich",
    "déjà vu",
    "coöperate",
    "Málaga",
    "jalapeño",
    "Ångström",
    "façade",
    "rôle",
    "entrée",
    "Kraków",
    "Besançon",
]
ARABIC = [
    "تقرير الأداء السنوي للشركة يوضح نمو الإيرادات في المنطقة الشمالية",
    "اجتمعت اللجنة لمراجعة الميزانية ومناقشة الجدول الزمني للمشروع الجديد",
    "يجب على الموظفين تقديم طلبات السفر قبل أسبوعين من موعد الرحلة",
]


class Corpus:
    def __init__(self, rng: random.Random) -> None:
        words = [
            w for w in DICT.read_text().split() if w.isalpha() and w.islower() and 3 <= len(w) <= 12
        ]
        rng.shuffle(words)
        self.rng = rng
        self.vocab = words[:40000]
        # Zipf weights: a few words are very common, most are rare.
        self.weights = [1 / (i + 1) ** 1.07 for i in range(len(self.vocab))]
        self.topic_words = {t: rng.sample(words[40000:], 30) for t in TOPICS}

    def sentence(self, topic: str) -> str:
        n = self.rng.randint(8, 22)
        out = []
        for _ in range(n):
            r = self.rng.random()
            if r < 0.45:
                out.append(self.rng.choice(COMMON))
            elif r < 0.60:
                out.append(self.rng.choice(self.topic_words[topic]))
            elif r < 0.6015:
                out.append(self.rng.choice(ACCENTED))
            else:
                out.append(self.rng.choices(self.vocab, self.weights)[0])
        if self.rng.random() < 0.12:
            out[self.rng.randrange(n)] = topic.lower()
        s = " ".join(out)
        return s[0].upper() + s[1:] + self.rng.choice([".", ".", ".", "?", "!"])

    def paragraph(self, topic: str, lo: int = 3, hi: int = 7) -> str:
        if self.rng.random() < 0.01:
            return self.rng.choice(ARABIC)
        return " ".join(self.sentence(topic) for _ in range(self.rng.randint(lo, hi)))


def make_pdf(c: Corpus, topic: str, title: str) -> bytes:
    pages = max(1, min(30, int(c.rng.lognormvariate(1.4, 0.8))))
    doc = pymupdf.open()
    for p in range(pages):
        page = doc.new_page()
        y = 60
        page.insert_text((60, y), f"{title} · Page {p + 1}", fontsize=13)
        y += 26
        for _ in range(c.rng.randint(3, 6)):
            text = c.paragraph(topic)
            rect = pymupdf.Rect(60, y, 552, 790)
            left = page.insert_textbox(rect, text, fontsize=10, fontname="helv")
            if left < 0:  # didn't fit: undo is not possible, so stop filling this page
                break
            y = 790 - left + 12
            if y > 740:
                break
    return doc.tobytes(garbage=3, deflate=True)


def make_docx(c: Corpus, topic: str, title: str) -> bytes:
    paras = [title] + [c.paragraph(topic) for _ in range(c.rng.randint(4, 18))]
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in paras
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>",
        )
    return buf.getvalue()


def make_text(c: Corpus, topic: str, title: str, md: bool) -> bytes:
    head = f"# {title}\n\n" if md else f"{title}\n\n"
    return (head + "\n\n".join(c.paragraph(topic) for _ in range(c.rng.randint(2, 14)))).encode()


def make_audio(c: Corpus, topic: str) -> bytes:
    script = " ".join(c.sentence(topic) for _ in range(c.rng.randint(4, 8)))
    with tempfile.TemporaryDirectory() as tmp:
        aiff, mp3 = Path(tmp) / "a.aiff", Path(tmp) / "a.mp3"
        subprocess.run(["say", "-o", str(aiff), script], check=True)  # noqa: S603, S607
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(aiff),  # noqa: S603, S607
                "-ac",
                "1",
                "-b:a",
                "48k",
                str(mp3),
            ],
            check=True,
        )
        return mp3.read_bytes()


TYPES = {
    "pdf": ("pdf", "application/pdf"),
    "docx": ("doc", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "txt": ("text", "text/plain"),
    "md": ("text", "text/markdown"),
    "mp3": ("audio", "audio/mpeg"),
}


def plan(args, c: Corpus) -> list[tuple[str, str, str]]:
    """(ext, topic, display name) for every file to create."""
    items = []
    counts = {
        "pdf": args.pdf,
        "docx": args.docx,
        "txt": args.text // 2,
        "md": args.text - args.text // 2,
        "mp3": args.audio,
    }
    for ext, n in counts.items():
        for _ in range(n):
            topic = c.rng.choice(TOPICS)
            year = c.rng.randint(2015, 2026)
            style = c.rng.random()
            if style < 0.4:
                name = f"{topic} {year}"
            elif style < 0.7:
                name = f"{topic} Q{c.rng.randint(1, 4)} {year}"
            else:
                name = f"{topic.lower().replace(' ', '-')}-{c.rng.randint(1, 999):03d}"
            items.append((ext, topic, f"{name}.{ext}"))
    c.rng.shuffle(items)
    return items


def owner_id(conn, email: str | None) -> uuid.UUID:
    if email:
        row = conn.execute("select id from auth.users where email = %s", (email,)).fetchone()
    else:
        rows = conn.execute("select id from auth.users").fetchall()
        if len(rows) != 1:
            sys.exit("Several users exist: pass --email to choose the demo account.")
        row = rows[0]
    if not row:
        sys.exit("No such user.")
    return row[0]


def seed(args) -> None:
    settings = get_settings()
    storage = get_storage()
    assert isinstance(storage, R2Storage)
    c = Corpus(random.Random(args.seed))
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else []

    with psycopg.connect(settings.database_url, prepare_threshold=None) as conn:
        owner = owner_id(conn, args.email)
    items = plan(args, c)
    print(f"Generating and uploading {len(items)} files for {owner} …")

    def build(item):
        ext, topic, name = item
        if ext == "pdf":
            data = make_pdf(c, topic, name.rsplit(".", 1)[0])
        elif ext == "docx":
            data = make_docx(c, topic, name.rsplit(".", 1)[0])
        elif ext in ("txt", "md"):
            data = make_text(c, topic, name.rsplit(".", 1)[0], md=ext == "md")
        else:
            data = make_audio(c, topic)
        return ext, name, data

    # Generation uses the shared RNG, so it stays sequential; uploads run in parallel.
    built = [build(i) for i in items]

    def upload(entry):
        ext, name, data = entry
        file_id = uuid.uuid4()
        key = f"users/{owner}/{file_id}/original.{ext}"
        storage.s3.put_object(Bucket=storage.bucket, Key=key, Body=data, ContentType=TYPES[ext][1])
        return file_id, name, ext, len(data), key

    with ThreadPoolExecutor(16) as pool:
        uploaded = list(pool.map(upload, built))

    with psycopg.connect(settings.database_url, prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """insert into files (id, owner_id, name, mime, size_bytes, storage_key, kind, status)
                   values (%s, %s, %s, %s, %s, %s, %s, 'queued')""",
                [
                    (fid, owner, name, TYPES[ext][1], size, key, TYPES[ext][0])
                    for fid, name, ext, size, key in uploaded
                ],
            )
            cur.executemany("insert into jobs (file_id) values (%s)", [(u[0],) for u in uploaded])
    manifest += [str(u[0]) for u in uploaded]
    MANIFEST.write_text(json.dumps(manifest))
    total = sum(u[3] for u in uploaded)
    print(f"Queued {len(uploaded)} files ({total / 1e6:.1f} MB). Start workers to process them.")


def purge(args) -> None:
    if not MANIFEST.exists():
        sys.exit("Nothing to purge.")
    ids = json.loads(MANIFEST.read_text())
    settings = get_settings()
    storage = get_storage()
    with psycopg.connect(settings.database_url, prepare_threshold=None) as conn:
        rows = conn.execute(
            "delete from files where id = any(%s::uuid[]) returning storage_key, viewer_key", (ids,)
        ).fetchall()
    keys = [k for row in rows for k in row if k]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(storage.delete_object, keys))
    MANIFEST.unlink()
    print(f"Removed {len(rows)} files and {len(keys)} objects.")


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--pdf", type=int, default=800)
    p.add_argument("--docx", type=int, default=150)
    p.add_argument("--text", type=int, default=250)
    p.add_argument("--audio", type=int, default=0)
    p.add_argument("--email", help="demo account email (default: the only user)")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--purge", action="store_true", help="delete everything this script created")
    args = p.parse_args()
    purge(args) if args.purge else seed(args)


if __name__ == "__main__":
    main()
