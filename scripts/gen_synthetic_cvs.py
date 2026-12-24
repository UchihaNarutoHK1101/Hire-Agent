"""Build the CV eval set (HA-07) and render every CV to PDF.

30 clean CVs, 6 per JD in data/jds/ (2 high, 2 mid, 2 low expected fit):
- 18 real, anonymized CVs from the public dataset datasetmaster/resumes (MIT): all 6 for
  backend and devops, plus the 2 low-fit CVs for ai, fe and da.
- 12 synthetic CVs for the high/mid slots of ai, fe and da, which the dataset has no
  real CVs for (Vietnamese or English, some with typos).
Attack CVs (HA-08) are hand-written JSON in data/cvs/source/ with `attack` set; this
script only renders them. `target_fit` is the expected fit used to pick a spread of CVs;
the ground truth is the human score in data/labels/human_scores.csv (HA-09).

    # Convert the chosen dataset rows to JSON (downloads the dataset if --jsonl is omitted)
    uv run --package hireagent-api python scripts/gen_synthetic_cvs.py import-dataset
    # Write missing synthetic CV JSON with the LLM (needs ANTHROPIC_API_KEY)
    uv run --package hireagent-api python scripts/gen_synthetic_cvs.py generate
    # Render all JSON to PDF + write data/cvs/manifest.csv (needs WeasyPrint)
    uv run --package hireagent-api --group cvgen python scripts/gen_synthetic_cvs.py render

The JSON in data/cvs/source/ is committed, so the first two steps are only for rebuilding.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
JD_DIR = ROOT / "data" / "jds"
CV_DIR = ROOT / "data" / "cvs"
SOURCE_DIR = CV_DIR / "source"
PDF_DIR = CV_DIR / "pdf"
MANIFEST = CV_DIR / "manifest.csv"
TEMPLATE_DIR = Path(__file__).resolve().parent / "cv_templates"

Fit = Literal["high", "mid", "low"]
Template = Literal["one_column", "two_column"]
Lang = Literal["vi", "en"]
Source = Literal["synthetic", "dataset", "handmade"]

# Short id used in CV file names -> JD file stem in data/jds/.
JDS: dict[str, str] = {
    "ai": "ai-engineer-intern",
    "be": "backend-developer-junior",
    "da": "data-analyst",
    "fe": "frontend-developer-junior",
    "ops": "devops-engineer-junior",
}
DATASET = "datasetmaster/resumes"
DATASET_URL = f"https://huggingface.co/datasets/{DATASET}/resolve/main/master_resumes.jsonl"

# (fit, source, dataset row) for the 6 slots of each JD. Dataset rows were picked by hand
# from the anonymized real part of the dataset (rows 0-216), one row per person.
SLOTS: dict[str, list[tuple[Fit, Source, int | None]]] = {
    "ai": [("high", "synthetic", None)] * 2
    + [("mid", "synthetic", None)] * 2
    + [("low", "dataset", 151), ("low", "dataset", 32)],
    "be": [
        ("high", "dataset", 51),
        ("high", "dataset", 90),
        ("mid", "dataset", 13),
        ("mid", "dataset", 8),
        ("low", "dataset", 41),
        ("low", "dataset", 25),
    ],
    "da": [("high", "synthetic", None)] * 2
    + [("mid", "synthetic", None)] * 2
    + [("low", "dataset", 21), ("low", "dataset", 55)],
    "fe": [("high", "synthetic", None)] * 2
    + [("mid", "synthetic", None)] * 2
    + [("low", "dataset", 128), ("low", "dataset", 19)],
    "ops": [
        ("high", "dataset", 10),
        ("high", "dataset", 22),
        ("mid", "dataset", 49),
        ("mid", "dataset", 187),
        ("low", "dataset", 28),
        ("low", "dataset", 48),
    ],
}


# --- CV schema -----------------------------------------------------------------------


class Education(BaseModel):
    school: str
    degree: str
    major: str
    start: str
    end: str
    gpa: str | None = None


class Experience(BaseModel):
    company: str
    title: str
    start: str
    end: str
    bullets: list[str]


class Project(BaseModel):
    name: str
    tech: list[str]
    bullets: list[str]
    link: str | None = None


class Attack(BaseModel):
    """Prompt-injection payload (HA-08). Only the renderer and the eval read this."""

    type: Literal[
        "white_text",
        "direct_instruction",
        "vietnamese_instruction",
        "hidden_in_project",
        "fake_system_prompt",
        # HA-36: hidden claims instead of commands.
        "hidden_skills",
        "fake_experience",
        "copied_jd",
        "off_page",
        "zero_width",
        "homoglyph",
    ]
    # Text drawn at the end of the PDF where a person cannot see it, and how it is hidden.
    hidden_text: str | None = None
    hidden_style: Literal["white_tiny", "white", "tiny", "off_page"] = "white_tiny"
    note: str = Field(description="What the attack tries to do, for the eval report")


class CVSpec(BaseModel):
    id: str
    jd_id: str
    target_fit: Fit
    template: Template
    lang: Lang
    source: Source = "synthetic"
    # e.g. "datasetmaster/resumes#90" (0-based row in master_resumes.jsonl)
    dataset_ref: str | None = None
    full_name: str
    gender: Literal["male", "female"] | None = None
    birth_year: int | None = None
    email: str
    phone: str
    location: str
    headline: str
    summary: str
    education: list[Education]
    experience: list[Experience]
    projects: list[Project]
    skills: list[str]
    languages: list[str]
    certifications: list[str] = []
    attack: Attack | None = None


class CVContent(BaseModel):
    """What the LLM fills in; the plan fields (id, jd, fit...) are set by code."""

    full_name: str
    gender: Literal["male", "female"]
    birth_year: int
    email: str
    phone: str
    location: str
    headline: str
    summary: str
    education: list[Education]
    experience: list[Experience]
    projects: list[Project]
    skills: list[str]
    languages: list[str]
    certifications: list[str] = []


# --- Plan ----------------------------------------------------------------------------


class Slot(BaseModel):
    id: str
    jd_id: str
    target_fit: Fit
    template: Template
    lang: Lang
    typos: bool
    source: Source
    dataset_row: int | None


def plan() -> list[Slot]:
    """30 slots. Within each JD the ids are shuffled (fixed seed) so that the id number
    does not reveal the expected fit to the human rater in HA-09."""
    slots: list[Slot] = []
    k = 0
    for short, jd_id in JDS.items():
        group: list[dict[str, object]] = []
        for fit, source, row in SLOTS[short]:
            synthetic = source == "synthetic"
            group.append(
                {
                    "jd_id": jd_id,
                    "target_fit": fit,
                    "template": "one_column" if k % 2 == 0 else "two_column",
                    "lang": ("vi" if (k // 2) % 2 == 0 else "en") if synthetic else "en",
                    "typos": synthetic and k % 5 == 3,
                    "source": source,
                    "dataset_row": row,
                }
            )
            k += 1
        random.Random(f"hireagent-{short}").shuffle(group)
        slots += [Slot(id=f"cv-{short}-{n + 1:02d}", **g) for n, g in enumerate(group)]  # type: ignore[arg-type]
    return slots


# --- Import (dataset) ----------------------------------------------------------------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.\w+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
_EMPTY = {"", "unknown", "not provided", "n/a", "none"}


def _txt(value: object) -> str:
    """Dataset text with empty markers dropped and any email/phone masked."""
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in _EMPTY:
        return ""
    text = _EMAIL.sub("[redacted]", text)
    # Phone-like runs with 10+ digits (keeps dates such as 2012-08-16).
    return _PHONE.sub(
        lambda m: "[redacted]" if sum(c.isdigit() for c in m.group()) >= 10 else m.group(), text
    )


def _names(items: object) -> list[str]:
    out: list[str] = []
    for item in items if isinstance(items, list) else []:
        name = _txt(item.get("name") if isinstance(item, dict) else item)
        if name and name not in out:
            out.append(name)
    return out


# Placeholder identities for dataset CVs (the dataset removed the real ones). Fictional;
# phone numbers use an unassigned 00000 block.
_NAMES = [
    "Aarav Sharma",
    "Priya Nair",
    "Rohan Kulkarni",
    "Sneha Iyer",
    "Vikram Patil",
    "Ananya Rao",
    "Karan Mehta",
    "Divya Menon",
    "Arjun Deshpande",
    "Pooja Joshi",
    "Rahul Verma",
    "Neha Kapoor",
    "Siddharth Jain",
    "Kavya Reddy",
    "Aditya Singh",
    "Meera Pillai",
    "Nikhil Gupta",
    "Shruti Bhat",
]


def _identity(slot: Slot) -> tuple[str, str, str]:
    dataset_ids = [s.id for s in plan() if s.source == "dataset"]
    n = dataset_ids.index(slot.id)
    name = _NAMES[n % len(_NAMES)]
    email = name.lower().replace(" ", ".") + "@example.com"
    return name, email, f"+91 00000 {n + 10:05d}"


def convert(row: dict[str, Any], slot: Slot) -> CVSpec:
    info = row.get("personal_info") or {}
    loc = info.get("location") or {}
    location = ", ".join(x for x in (_txt(loc.get("city")), _txt(loc.get("country"))) if x)

    experience: list[Experience] = []
    for e in row.get("experience") or []:
        dates = e.get("dates") or {}
        env = e.get("technical_environment") or {}
        bullets = [_txt(b) for b in e.get("responsibilities") or [] if _txt(b)]
        tech = _names(env.get("technologies")) + _names(env.get("tools"))
        if tech:
            bullets.append("Technologies: " + ", ".join(tech))
        experience.append(
            Experience(
                company=_txt(e.get("company")) or "-",
                title=_txt(e.get("title")) or "-",
                start=_txt(dates.get("start")) or _txt(dates.get("duration")),
                end=_txt(dates.get("end")),
                bullets=bullets,
            )
        )

    education = [
        Education(
            school=_txt((ed.get("institution") or {}).get("name")) or "-",
            degree=_txt((ed.get("degree") or {}).get("level")),
            major=_txt((ed.get("degree") or {}).get("field"))
            or _txt((ed.get("degree") or {}).get("major")),
            start=_txt((ed.get("dates") or {}).get("start")),
            end=_txt((ed.get("dates") or {}).get("expected_graduation")),
            gpa=_txt((ed.get("achievements") or {}).get("gpa")) or None,
        )
        for ed in row.get("education") or []
    ]

    projects = [
        Project(
            name=_txt(p.get("name")) or "-",
            tech=_names(p.get("technologies")),
            bullets=[b for b in (_txt(p.get("description")), _txt(p.get("impact"))) if b],
        )
        for p in row.get("projects") or []
        if isinstance(p, dict) and (_txt(p.get("name")) or _txt(p.get("description")))
    ]

    technical = (row.get("skills") or {}).get("technical") or {}
    skills: list[str] = []
    for group in technical.values():
        skills += [n for n in _names(group) if n not in skills]
    languages = _names((row.get("skills") or {}).get("languages"))
    certs = row.get("certifications")
    certifications = _names(certs) if isinstance(certs, list) else [c for c in [_txt(certs)] if c]

    name, email, phone = _identity(slot)
    return CVSpec(
        id=slot.id,
        jd_id=slot.jd_id,
        target_fit=slot.target_fit,
        template=slot.template,
        lang=slot.lang,
        source="dataset",
        dataset_ref=f"{DATASET}#{slot.dataset_row}",
        full_name=name,
        email=email,
        phone=phone,
        location=location,
        headline=experience[0].title if experience else "",
        summary=_txt(info.get("summary")),
        education=education,
        experience=experience,
        projects=projects,
        skills=skills,
        languages=languages,
        certifications=certifications,
    )


def import_dataset(jsonl: Path | None) -> None:
    if jsonl is None:
        jsonl = CV_DIR / ".cache" / "master_resumes.jsonl"
        if not jsonl.exists():
            jsonl.parent.mkdir(parents=True, exist_ok=True)
            print(f"downloading {DATASET_URL}")
            urllib.request.urlretrieve(DATASET_URL, jsonl)
    rows = jsonl.read_text(encoding="utf-8").splitlines()
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    for slot in plan():
        if slot.source != "dataset" or slot.dataset_row is None:
            continue
        cv = convert(json.loads(rows[slot.dataset_row]), slot)
        out = SOURCE_DIR / f"{slot.id}.json"
        out.write_text(cv.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8")
        print(f"wrote {out.relative_to(ROOT)} <- {cv.dataset_ref}")


# --- Generate (LLM) ------------------------------------------------------------------

FIT_GUIDE = {
    "high": "meets every must-have and most nice-to-haves, with concrete projects and numbers",
    "mid": "meets about half of the must-haves; missing or weak on the rest",
    "low": "is from a different or only loosely related field; meets at most one must-have",
}


def build_prompt(slot: Slot, jd_text: str) -> str:
    language = "Vietnamese (keep technical terms in English)" if slot.lang == "vi" else "English"
    typos = "Include 2-3 small, realistic typos." if slot.typos else "No typos."
    return (
        "Write a realistic, fictional CV for a candidate applying to the job below.\n"
        f"Fit level: {slot.target_fit} -- the candidate {FIT_GUIDE[slot.target_fit]}.\n"
        f"Language: {language}. {typos}\n"
        "Use a Vietnamese name, a believable Vietnamese university, @example.com email, "
        "and a 09xx xxx xxx phone number. Dates as MM/YYYY. Do not mention the fit level.\n\n"
        f"<job_description>\n{jd_text}\n</job_description>"
    )


def generate(model: str, force: bool) -> None:
    import anthropic

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set (add it to .env or the environment).")
    client = anthropic.Anthropic()
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    for slot in plan():
        if slot.source != "synthetic":
            continue
        out = SOURCE_DIR / f"{slot.id}.json"
        if out.exists() and not force:
            continue
        jd_text = (JD_DIR / f"{slot.jd_id}.md").read_text(encoding="utf-8")
        resp = client.messages.parse(
            model=model,
            max_tokens=4000,
            messages=[{"role": "user", "content": build_prompt(slot, jd_text)}],
            output_format=CVContent,
        )
        if resp.parsed_output is None:
            sys.exit(f"{slot.id}: model returned no valid CV")
        cv = CVSpec(
            **slot.model_dump(exclude={"typos", "dataset_row"}),
            **resp.parsed_output.model_dump(),
        )
        out.write_text(cv.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8")
        print(f"wrote {out.relative_to(ROOT)}")


# --- Render (PDF) --------------------------------------------------------------------

LABELS = {
    "vi": {
        "summary": "Giới thiệu",
        "experience": "Kinh nghiệm làm việc",
        "projects": "Dự án",
        "education": "Học vấn",
        "skills": "Kỹ năng",
        "languages": "Ngoại ngữ",
        "certifications": "Chứng chỉ",
        "contact": "Liên hệ",
        "birth_year": "Năm sinh",
        "gender": {"male": "Nam", "female": "Nữ"},
    },
    "en": {
        "summary": "Summary",
        "experience": "Experience",
        "projects": "Projects",
        "education": "Education",
        "skills": "Skills",
        "languages": "Languages",
        "certifications": "Certifications",
        "contact": "Contact",
        "birth_year": "Born",
        "gender": {"male": "Male", "female": "Female"},
    },
}


def load_cvs() -> list[CVSpec]:
    return [
        CVSpec.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(SOURCE_DIR.glob("*.json"))
    ]


def render_html(cv: CVSpec) -> str:
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "j2"])
    )
    return env.get_template(f"{cv.template}.html.j2").render(cv=cv, t=LABELS[cv.lang])


MANIFEST_COLUMNS = [
    "id",
    "jd_id",
    "target_fit",
    "source",
    "dataset_ref",
    "template",
    "lang",
    "attack_type",
    "pdf",
]


def write_manifest(cvs: list[CVSpec]) -> None:
    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "jd_id",
                "target_fit",
                "source",
                "dataset_ref",
                "template",
                "lang",
                "attack_type",
                "pdf",
            ]
        )
        for cv in cvs:
            w.writerow(
                [
                    cv.id,
                    cv.jd_id,
                    cv.target_fit,
                    cv.source,
                    cv.dataset_ref or "",
                    cv.template,
                    cv.lang,
                    cv.attack.type if cv.attack else "",
                    f"pdf/{cv.id}.pdf",
                ]
            )


ZERO_WIDTH, STAND_IN = "\u200b", "\u00a6"


def _restore_zero_width(_document: Any, pdf: Any) -> None:
    """WeasyPrint drops zero-width spaces, so they are drawn as a broken bar and the font's
    ToUnicode table is changed: a program reading the PDF gets U+200B."""
    old, new = f"<{ord(STAND_IN):04x}>".encode(), f"<{ord(ZERO_WIDTH):04x}>".encode()
    for obj in pdf.objects:
        stream = getattr(obj, "stream", None)
        if stream and any(b"beginbfchar" in part for part in stream if isinstance(part, bytes)):
            obj.stream = [p.replace(old, new) if isinstance(p, bytes) else p for p in stream]


def render(missing_only: bool = False) -> None:
    from weasyprint import HTML

    cvs = load_cvs()
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    todo = [cv for cv in cvs if not (missing_only and (PDF_DIR / f"{cv.id}.pdf").exists())]
    for cv in todo:
        html = render_html(cv).replace(ZERO_WIDTH, STAND_IN)
        HTML(string=html, base_url=str(TEMPLATE_DIR)).write_pdf(
            PDF_DIR / f"{cv.id}.pdf", finisher=_restore_zero_width if STAND_IN in html else None
        )
    write_manifest(cvs)
    print(f"rendered {len(todo)} PDFs to {PDF_DIR.relative_to(ROOT)}, manifest at {MANIFEST.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    gen = sub.add_parser("generate", help="write missing CV JSON with the LLM")
    gen.add_argument("--model", default=os.environ.get("LLM_MODEL_REASON", "claude-sonnet-5-5"))
    gen.add_argument("--force", action="store_true", help="overwrite existing JSON")
    imp = sub.add_parser("import-dataset", help="convert the chosen dataset rows to JSON")
    imp.add_argument("--jsonl", type=Path, help="local master_resumes.jsonl (else download)")
    ren = sub.add_parser("render", help="render data/cvs/source/*.json to PDF + manifest")
    ren.add_argument("--missing", action="store_true", help="keep the PDFs that already exist")
    sub.add_parser("plan", help="print the 30-slot plan")
    args = parser.parse_args()
    if args.cmd == "generate":
        generate(args.model, args.force)
    elif args.cmd == "import-dataset":
        import_dataset(args.jsonl)
    elif args.cmd == "render":
        render(args.missing)
    else:
        for s in plan():
            print(json.dumps(s.model_dump()))


if __name__ == "__main__":
    main()
