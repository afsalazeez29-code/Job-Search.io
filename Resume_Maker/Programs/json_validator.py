"""Strict input contract; no job analysis or automatic skill inference."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

CATEGORIES = {
    "languages": "Languages", "frontend": "Frontend", "backend": "Backend",
    "databases_and_orm": "Databases & ORM", "cloud_and_devops": "Cloud & DevOps",
    "animation_and_3d": "Animation & 3D", "development_tools": "Development Tools",
}
PROJECT_IDS = ("recipe_io", "jailmeet_2", "hue_ai")


class ResumeError(ValueError):
    """An actionable validation or generation failure."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ResumeError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ResumeError(f"Cannot read JSON {path.name}: {exc}") from exc


def _keys(value, required, label, optional=()):
    if not isinstance(value, dict):
        raise ResumeError(f"{label} must be an object.")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ResumeError(f"{label}: missing fields {sorted(missing)}; unexpected fields {sorted(extra)}.")


def _text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ResumeError(f"{label} must be a nonempty string without outer whitespace.")
    if len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ResumeError(f"{label} is too long or contains control characters.")
    return value


def _array(value, label, minimum=1, maximum=30):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ResumeError(f"{label} must contain {minimum} to {maximum} values.")
    for item in value:
        _text(item, label, 80)
    if len({item.casefold() for item in value}) != len(value):
        raise ResumeError(f"Duplicate values in {label}.")
    return value


def validate_batch(name):
    if not isinstance(name, str) or not re.fullmatch(r"Batch[1-9][0-9]*-\d{2}-\d{2}-\d{4}", name):
        raise ResumeError("batch_name must use Batch{positive number}-{DD-MM-YYYY}.")
    try:
        datetime.strptime(name.split("-", 1)[1], "%d-%m-%Y")
    except ValueError as exc:
        raise ResumeError("batch_name contains an invalid calendar date.") from exc
    return name


def company_initials(company, override=None):
    if override is not None:
        if not isinstance(override, str) or not re.fullmatch(r"[A-Z][A-Z0-9]{0,15}", override):
            raise ResumeError("company_initials must be 1–16 uppercase letters/digits, starting with a letter.")
        return override
    _text(company, "company_name", 160)
    legal = {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "incorporated"}
    words = re.findall(r"[A-Za-z0-9]+", company)
    parts = []
    for word in words:
        if word.casefold() in legal:
            continue
        # Preserve all-capital abbreviations as a word; split iDatalytics and InfoTech.
        parts.extend(re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+", word))
    initials = "".join(part[0] for part in parts).upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,15}", initials):
        raise ResumeError("Cannot derive safe company initials; supply company_initials explicitly.")
    return initials


def validate_input(data, catalog):
    _keys(data, ("schema_version", "batch_name", "company_name", "resume"), "input", ("company_initials",))
    if data["schema_version"] != "1.0":
        raise ResumeError("Unsupported schema_version; expected 1.0.")
    validate_batch(data["batch_name"])
    _text(data["company_name"], "company_name", 160)
    company_initials(data["company_name"], data.get("company_initials"))
    resume = data["resume"]
    _keys(resume, ("role_headline", "headline_technologies", "summary", "technical_skills", "project_order"), "resume")
    _text(resume["role_headline"], "role_headline", 80)
    technologies = _array(resume["headline_technologies"], "headline_technologies", 2, 3)
    known = {skill for skills in catalog["categories"].values() for skill in skills}
    composites = catalog.get("headline_composites", {})
    allowed = known | {name for name, needs in composites.items() if set(needs) <= known}
    for technology in technologies:
        if technology not in allowed:
            raise ResumeError(f"Unverified headline technology: {technology}. Review the local skills catalog.")
    _text(resume["summary"], "summary", 1200)
    if not 45 <= len(resume["summary"].split()) <= 110:
        raise ResumeError("summary must contain 45–110 words, close to the original length.")
    _keys(resume["technical_skills"], CATEGORIES, "technical_skills")
    used = set()
    for category in CATEGORIES:
        skills = _array(resume["technical_skills"][category], category)
        for skill in skills:
            if skill.casefold() in used:
                raise ResumeError(f"Duplicate technical skill: {skill}.")
            if skill not in catalog["categories"][category]:
                raise ResumeError(f"Unverified skill or incorrect category: {category}: {skill}.")
            used.add(skill.casefold())
    order = _array(resume["project_order"], "project_order", 3, 3)
    if set(order) != set(PROJECT_IDS):
        raise ResumeError(f"project_order must contain each of {PROJECT_IDS} exactly once.")
    return data


def headline(resume):
    return f"{resume['role_headline']} ({' / '.join(resume['headline_technologies'])})"
