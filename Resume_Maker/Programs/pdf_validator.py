"""Fail-closed PDF content, link, page, overflow and geometric checks."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from json_validator import CATEGORIES, ResumeError, headline


def normalize(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    text = text.translate(str.maketrans({"—": "-", "–": "-", "−": "-", "’": "'", "‘": "'", "“": '"', "”": '"'}))
    return " ".join(text.split())


def validate_log(log, max_overfull=0.5):
    if not log.strip():
        raise ResumeError("Empty compiler log; cannot check overflow or missing characters.")
    if re.search(r"Missing character:|^!|Fatal error", log, re.M | re.I):
        raise ResumeError("Compiler reported an error or missing characters. See the build log.")
    overflow = [float(value) for value in re.findall(r"Overfull \\[hv]box\s*\(([\d.]+)pt", log)]
    if any(value > max_overfull for value in overflow):
        raise ResumeError(f"Content overflows the unchanged layout by up to {max(overflow):.2f}pt. "
                          "Shorten the supplied summary/skill lists/headline; fonts and margins were not changed.")


def expected_text(data, config):
    resume = data["resume"]
    profile = config["profile"]
    expected = [("name", profile["name"]), ("headline", headline(resume)),
                ("contacts", profile["contact_text"]), ("summary", resume["summary"])]
    for category, label in CATEGORIES.items():
        expected.append((label, label + " " + ", ".join(resume["technical_skills"][category])))
    for key in resume["project_order"]:
        project = config["projects"][key]
        expected.extend([(key + " title", project["title"]), (key + " stack", project["stack"])])
        expected.extend((key + " bullet", item) for item in project["bullets"])
    expected.extend([("certifications", profile["certifications"]), ("education", profile["education"])])
    return expected


def validate_geometry(page, settings):
    width, height = page.rect.width, page.rect.height
    if abs(width - settings["page_width_pt"]) > 1 or abs(height - settings["page_height_pt"]) > 1:
        raise ResumeError("PDF page dimensions differ from the original Letter design.")
    margins = settings["margins_pt"]
    words = page.get_text("words", sort=False)
    if not words:
        raise ResumeError("PDF has no selectable words.")
    # Glyph bounds can extend a little beyond TeX's baseline-based box edges.
    tolerance = 2
    for x0, y0, x1, y1, word, *_ in words:
        # The unchanged class deliberately hangs its dot labels to the left of
        # the body margin. Permit only those labels, still fully on the page.
        left_limit = max(0, margins["left"] - 12) if word == "·" else margins["left"] - tolerance
        if x0 < left_limit or x1 > width - margins["right"] + tolerance or y0 < 0 or y1 > height - margins["bottom"] + tolerance:
            raise ResumeError(f"Text extends outside the permitted page area near {word!r}.")
    for index, a in enumerate(words):
        for b in words[index + 1:]:
            if (a[5], a[6]) == (b[5], b[6]):
                continue
            dx = min(a[2], b[2]) - max(a[0], b[0])
            dy = min(a[3], b[3]) - max(a[1], b[1])
            if dx > 0.35 * min(a[2] - a[0], b[2] - b[0]) and dy > 0.4 * min(a[3] - a[1], b[3] - b[1]):
                raise ResumeError(f"Potential overlapping text near {a[4]!r} and {b[4]!r}; review the internal PDF.")


def validate_pdf(path: Path, data, config, compiler_log):
    validate_log(compiler_log, config["settings"]["max_overfull_pt"])
    try:
        from pypdf import PdfReader
        import pymupdf
    except ImportError as exc:
        raise ResumeError("Install Packages/requirements.txt before PDF validation.") from exc
    if not path.is_file() or path.stat().st_size == 0:
        raise ResumeError("Generated PDF is missing or empty.")
    try:
        reader = PdfReader(path)
        if len(reader.pages) != 1:
            raise ResumeError(f"Resume has {len(reader.pages)} pages; exactly one is required. "
                              "Reduce only the supplied dynamic content, then retry.")
        raw = reader.pages[0].extract_text(extraction_mode="plain") or ""
        text = normalize(raw)
        if not text or "\ufffd" in text:
            raise ResumeError("PDF text is missing or contains replacement characters.")
        for label, required in expected_text(data, config):
            if normalize(required) not in text:
                raise ResumeError(f"PDF text is missing, changed, or unreadable: {label}.")
        ordered = ["SUMMARY", "TECHNICAL SKILLS", "PROJECTS"]
        ordered += [config["projects"][key]["title"] for key in data["resume"]["project_order"]]
        ordered += ["CERTIFICATIONS", "EDUCATION"]
        cursor = 0
        for value in ordered:
            index = text.find(normalize(value), cursor)
            if index < 0:
                raise ResumeError(f"Incorrect text reading order at {value}.")
            cursor = index + len(normalize(value))
        uris = []
        for annotation in reader.pages[0].get("/Annots", []):
            action = annotation.get_object().get("/A", {})
            if action.get("/URI"):
                uris.append(str(action["/URI"]))
        if sorted(uris) != sorted(config["profile"]["links"]):
            raise ResumeError("Existing hyperlink destinations are missing, changed, or duplicated.")
        with pymupdf.open(path) as document:
            validate_geometry(document[0], config["settings"])
        return {"pages": 1, "extractable_characters": len(text), "hyperlinks": len(uris),
                "content_integrity": "passed", "geometry": "passed", "overflow": "passed"}
    except ResumeError:
        raise
    except Exception as exc:
        raise ResumeError(f"Cannot validate generated PDF: {exc}") from exc
