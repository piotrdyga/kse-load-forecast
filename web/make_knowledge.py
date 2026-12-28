"""Builds the assistant's document collection (web/kse_web/knowledge.json) from the project docs.

Run from the repo root after the docs change:  python web/make_knowledge.py
(plain standard library, no packages needed).

Why a committed JSON file instead of reading the docs at run time:
- the web image is built from web/ only, so it cannot see README.md or docs/,
- the file is exactly what the public assistant may read: it is reviewed in git like code.
  Only the sections listed below go in. Internal notes (CLAUDE.local.md, set-up details of the
  PC, cloud accounts, working rules) never do.

Each document is split into chunks of at most ~1,200 characters along headings and paragraphs,
so that a search returns a short, relevant piece instead of a whole file.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "kse_web" / "knowledge.json"
MAX_CHARS = 1200

# (file, sections to include by their heading text, title shown to the visitor).
# A section is a "## " heading with everything under it (its "### " subsections too, unless
# the subsection is listed in SKIP_SUBSECTIONS).
SOURCES = [
    ("docs/model_explained.md", [
        "Co prognozujemy", "Jakie informacje dostaje model (19 cech)",
        "Co najbardziej wpływa na prognozę", "Jaki to model", "Jak sprawdzaliśmy model",
        "Mocne i słabe strony", "Pojęcia",
    ], "Model prostymi słowami"),
    ("README.md", [
        "At a glance", "Architecture", "Problem", "Data", "Method", "Models",
        "Results (cross-validation, 14 folds, forecast weather)",
        "Final holdout test (1 Sep – 25 Dec 2026)", "Website (FastAPI)",
        "Daily pipeline in Google Cloud (Cloud Run)",
    ], "README"),
    ("docs/monitoring.md", [
        "1. Errors: `mon_forecast_error_rolling`", "2. Input drift: `mon_input_drift_daily`",
        "3. Current status: `mon_model_health`", "4. Rule for deciding on version 2",
    ], "Monitoring modelu"),
    ("CLAUDE.md", [
        "Cel projektu", "Dane", "Metodologia walidacji",
        "Aktualne wyniki CV (stan na 2026-12-02, notebook 02; pogoda = prognoza 48 h z 16 stolic "
        "województw, 19 cech, ziarno 42)",
        "Końcowy test na holdoucie (2026-12-26, wykonany raz, model zamrożony w commicie 9fb4fac)",
        "Kluczowe wnioski z EDA (notebook 01, dane deweloperskie, prognoza pogody)",
    ], "Notatki metodologiczne"),
]
# The compendium (docs/kompendium/, the project explained chapter by chapter): every "## " section
# of every chapter. The table of contents (00_) has no content of its own.
SOURCES += [
    (f"docs/kompendium/{path.name}", None, "Kompendium: " + path.read_text(encoding="utf-8")
     .splitlines()[0].lstrip("# ").split(". ", 1)[-1])
    for path in sorted((ROOT / "docs" / "kompendium").glob("[01][0-9]_*.md"))
    if not path.name.startswith("00_")
]
SKIP_SUBSECTIONS = {"Wizja końcowa (ustalenia z 2026-11-30)"}


def sections(text: str) -> dict[str, str]:
    """'## Heading' -> its body (up to the next '## ')."""
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts), 2)}


def clean(body: str) -> str:
    body = re.sub(r"```mermaid.*?```", "", body, flags=re.DOTALL)  # diagrams: not text
    body = re.sub(r"^!\[.*$", "", body, flags=re.MULTILINE)  # images
    # sentences about this PC's set-up (antivirus workarounds): of no use to a visitor
    body = re.sub(r"[^.\n]*(Avast|truststore)[^.\n]*\.\s*", "", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def split_subsections(heading: str, body: str) -> list[tuple[str, str]]:
    parts = re.split(r"^### (.+)$", body, flags=re.MULTILINE)
    out = [(heading, parts[0])]
    for i in range(1, len(parts), 2):
        sub = parts[i].strip()
        if sub not in SKIP_SUBSECTIONS:
            out.append((f"{heading} › {sub}", parts[i + 1]))
    return out


def chunk(text: str) -> list[str]:
    """Paragraphs (and list items) packed into pieces of at most MAX_CHARS."""
    pieces, current = [], ""
    for para in re.split(r"\n\s*\n|\n(?=- )", text):
        para = para.strip()
        if not para:
            continue
        while len(para) > MAX_CHARS:  # a very long paragraph: cut at a sentence end
            cut = para.rfind(". ", 0, MAX_CHARS)
            cut = cut + 1 if cut > 200 else MAX_CHARS
            pieces.append(para[:cut].strip())
            para = para[cut:].strip()
        if current and len(current) + len(para) + 2 > MAX_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current}\n\n{para}" if current else para
    if current:
        pieces.append(current)
    return pieces


def build() -> list[dict]:
    chunks = []
    for file, wanted, label in SOURCES:
        found = sections((ROOT / file).read_text(encoding="utf-8"))
        if wanted is None:  # the whole file
            wanted = list(found)
        missing = [w for w in wanted if w not in found]
        if missing:
            raise SystemExit(f"{file}: sections not found (renamed?): {missing}")
        for heading in wanted:
            for title, body in split_subsections(heading, found[heading]):
                for i, text in enumerate(chunk(clean(body))):
                    chunks.append({
                        "id": f"{file}#{len(chunks)}",
                        "source": label,
                        "file": file,
                        "title": title,
                        "part": i + 1,
                        "text": text,
                    })
    return chunks


if __name__ == "__main__":
    chunks = build()
    OUT.write_text(json.dumps({"chunks": chunks}, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(f"{len(chunks)} chunks, {sum(len(c['text']) for c in chunks):,} characters -> {OUT}")
