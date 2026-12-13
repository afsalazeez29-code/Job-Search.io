"""Extract four replacement regions; keep the supplied design and projects intact."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from json_validator import CATEGORIES, PROJECT_IDS, ResumeError, headline, read_json

TOKENS = ("@@ROLE_HEADLINE@@", "@@SUMMARY@@", "@@SKILL_ROWS@@", "@@PROJECT_BLOCKS@@")
ESCAPES = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
           "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
           "\\": r"\textbackslash{}"}


def escape_latex(text):
    return "".join(ESCAPES.get(char, char) for char in text)


def brace_argument(text, start):
    """Return a balanced argument and its end; escaped braces do not nest."""
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "{":
        raise ResumeError("Unsupported template: expected a brace argument.")
    depth, index = 1, start + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
        index += 1
    raise ResumeError("Unsupported template: unbalanced braces.")


def command_arg(text, command):
    marker = "\\" + command + "{"
    start = text.index(marker) + len(marker) - 1
    return brace_argument(text, start)[0]


def section_body(text, name):
    marker = r"\begin{rSection}{" + name + "}"
    start = text.index(marker) + len(marker)
    end = text.index(r"\end{rSection}", start)
    return text[start:end], start, end


def plain_latex(text):
    """Decode only the small trusted formatting vocabulary in this resume."""
    while r"\href{" in text:
        start = text.index(r"\href{")
        _, end = brace_argument(text, start + len(r"\href"))
        label, final = brace_argument(text, end)
        text = text[:start] + label + text[final:]
    text = text.replace(r"$\vert$", "|").replace("---", "—").replace("--", "–")
    for char, escaped in ESCAPES.items():
        text = text.replace(escaped, char)
    text = text.replace(r"\\", " ")
    text = re.sub(r"\\(?:bf|em|hfill|item)\b", " ", text)
    text = text.replace("{", "").replace("}", "")
    return " ".join(text.split())


def links(text):
    found = []
    for match in re.finditer(re.escape(r"\href{"), text):
        value, _ = brace_argument(text, match.end() - 1)
        found.append(value.replace(r"\%", "%").replace(r"\&", "&").replace(r"\_", "_"))
    return found


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def initialize(root):
    """Explicit, one-time extraction from the user's local authoritative files."""
    root = Path(root)
    source = root / "Templates/Latex.tex"
    cls = root / "Templates/class.cls"
    targets = [root / "Config" / (name + ".json") for name in ("candidate_profile", "projects", "skills_catalog", "settings")]
    targets.append(root / "Templates/resume_template.tex")
    if any(path.exists() for path in targets):
        raise ResumeError("Local configuration already exists. Initialization will not overwrite it.")
    if not source.is_file() or not cls.is_file():
        raise ResumeError("Add your trusted Templates/Latex.tex and Templates/class.cls before initialization.")
    text = source.read_text(encoding="utf-8-sig")
    if any(token in text for token in TOKENS):
        raise ResumeError("Original template already contains replacement tokens.")
    for folder in ("Config", "Templates/Original"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    for old, new in ((source, root / "Templates/Original/Latex-.tex"),
                     (cls, root / "Templates/Original/class_R&N&M.cls"),
                     (cls, root / "Templates/resume.cls")):
        if new.exists() and new.read_bytes() != old.read_bytes():
            raise ResumeError(f"Preserved template differs: {new.name}. Review it manually.")
        if not new.exists():
            shutil.copyfile(old, new)
    summary, ss, se = section_body(text, "Summary")
    project_body, ps, pe = section_body(text, "Projects")
    matches = list(re.finditer(r"\\begin\{rSubsection\}.*?\\end\{rSubsection\}", project_body, re.S))
    blocks = [match.group() for match in matches]
    if len(blocks) != 3:
        raise ResumeError("Expected exactly three existing project blocks.")
    projects = {}
    for project_id, block in zip(PROJECT_IDS, blocks):
        offset = len(r"\begin{rSubsection}")
        args = []
        for _ in range(4):
            value, offset = brace_argument(block, offset)
            args.append(value)
        bullets = [plain_latex(item) for item in block[offset:].split(r"\end{rSubsection}")[0].split(r"\item")[1:]]
        projects[project_id] = {"latex": block, "title": plain_latex(args[0]),
                                "stack": plain_latex(args[2]), "bullets": bullets}
    skills_body, _, _ = section_body(text, "Technical Skills")
    table = skills_body.index(r"\begin{tabular}") + len(r"\begin{tabular}")
    _, rows_start = brace_argument(skills_body, table)
    rows_end = skills_body.index(r"\end{tabular}", rows_start)
    rows = skills_body[rows_start:rows_end]
    catalog = {}
    parsed = [row.strip() for row in rows.split(r"\\") if row.strip()]
    if len(parsed) != len(CATEGORIES):
        raise ResumeError("Expected the seven original skills categories.")
    for (key, label), row in zip(CATEGORIES.items(), parsed):
        pieces = re.split(r"(?<!\\)&", row, maxsplit=1)
        if len(pieces) != 2 or plain_latex(pieces[0]) != label:
            raise ResumeError(f"Unexpected skills category; expected {label}.")
        catalog[key] = [item.strip() for item in pieces[1].split(",")]
    role_marker = r"\subtitle{"
    rs = text.index(role_marker) + len(role_marker) - 1
    _, re_ = brace_argument(text, rs)
    absolute_rows_start = text.index(skills_body) + rows_start
    absolute_rows_end = text.index(skills_body) + rows_end
    replacements = [(rs + 1, re_ - 1, TOKENS[0]), (ss, se, "\n" + TOKENS[1] + "\n"),
                    (absolute_rows_start, absolute_rows_end, "\n" + TOKENS[2] + "\n"),
                    (ps, pe, TOKENS[3])]
    template = text
    for start, end, value in sorted(replacements, reverse=True):
        template = template[:start] + value + template[end:]
    name = command_arg(text, "name")
    address = plain_latex(command_arg(text, "address"))
    spacing = [project_body[:matches[0].start()]]
    spacing.extend(project_body[a.end():b.start()] for a, b in zip(matches, matches[1:]))
    spacing.append(project_body[matches[-1].end():])
    profile = {"name": name.upper(), "filename_prefix": "_".join(name.split()), "project_spacing": spacing,
               "contact_text": address, "links": links(text),
               "certifications": plain_latex(section_body(text, "Certifications")[0]),
               "education": plain_latex(section_body(text, "Education")[0])}
    _write_json(targets[0], profile)
    _write_json(targets[1], projects)
    _write_json(targets[2], {"categories": catalog, "headline_composites": {"MERN": ["MongoDB", "Express.js", "React.js", "Node.js"]}})
    targets[4].write_text(template, encoding="utf-8")
    protected = ["Templates/Latex.tex", "Templates/class.cls", "Templates/Original/Latex-.tex",
                 "Templates/Original/class_R&N&M.cls", "Templates/resume.cls", "Templates/resume_template.tex",
                 "Config/candidate_profile.json", "Config/projects.json"]
    settings = {"schema_version": "1.0", "protected_sha256": {p: digest(root / p) for p in protected},
                "page_width_pt": 612, "page_height_pt": 792,
                "margins_pt": {"left": 32.4, "right": 32.4, "top": 15.84, "bottom": 7.2},
                "max_overfull_pt": 0.5, "compile_timeout_seconds": 120}
    _write_json(targets[3], settings)
    return profile


def load_configuration(root):
    root = Path(root)
    settings = read_json(root / "Config/settings.json")
    if not isinstance(settings, dict):
        raise ResumeError("settings.json must be a local configuration object.")
    required = {"Templates/Latex.tex", "Templates/class.cls", "Templates/Original/Latex-.tex",
                "Templates/Original/class_R&N&M.cls", "Templates/resume.cls", "Templates/resume_template.tex",
                "Config/candidate_profile.json", "Config/projects.json"}
    if set(settings.get("protected_sha256", {})) != required:
        raise ResumeError("The protected-template manifest is incomplete. Restore the reviewed local settings.")
    for relative, expected in settings["protected_sha256"].items():
        path = root / relative
        if not path.is_file() or digest(path) != expected:
            raise ResumeError(f"Protected content changed or is missing: {relative}. Restore it before generating resumes.")
    catalog = read_json(root / "Config/skills_catalog.json")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("categories"), dict) or set(catalog["categories"]) != set(CATEGORIES):
        raise ResumeError("skills_catalog.json must contain the seven original categories.")
    seen = set()
    for key, items in catalog["categories"].items():
        if not isinstance(items, list) or not items or any(not isinstance(x, str) or not x.strip() or x != x.strip() for x in items):
            raise ResumeError(f"Invalid approved skill list in local catalog: {key}.")
        for item in items:
            if item.casefold() in seen:
                raise ResumeError(f"Duplicate approved skill in local catalog: {item}.")
            seen.add(item.casefold())
    composites = catalog.get("headline_composites", {})
    if not isinstance(composites, dict) or any(not isinstance(key, str) or not isinstance(value, list)
                                             or not value or any(not isinstance(x, str) for x in value)
                                             for key, value in composites.items()):
        raise ResumeError("Invalid headline_composites in local skills catalog.")
    return {"settings": settings, "profile": read_json(root / "Config/candidate_profile.json"),
            "projects": read_json(root / "Config/projects.json"),
            "catalog": catalog,
            "template": (root / "Templates/resume_template.tex").read_text(encoding="utf-8")}


def render(data, config):
    resume = data["resume"]
    rows = [escape_latex(label) + " & " + escape_latex(", ".join(resume["technical_skills"][key])) + r"\\"
            for key, label in CATEGORIES.items()]
    spacing = config["profile"]["project_spacing"]
    project_text = spacing[0] + "".join(config["projects"][key]["latex"] + spacing[index + 1]
                                      for index, key in enumerate(resume["project_order"]))
    values = [escape_latex(headline(resume)), escape_latex(resume["summary"]), "\n".join(rows), project_text]
    template = config["template"]
    if any(template.count(token) != 1 for token in TOKENS):
        raise ResumeError("Template must contain each of its four replacement tokens exactly once.")
    # A single substitution pass prevents user text resembling a token from being re-expanded.
    mapping = dict(zip(TOKENS, values))
    return re.sub("|".join(map(re.escape, TOKENS)), lambda match: mapping[match.group()], template)
