# Resume Maker

Generate a company-specific resume from reviewed JSON using the existing local LaTeX design. This is independent of JobHunt: it does not scrape jobs, call an AI API, analyze job descriptions, extract keywords, score resumes, or read/write the job lifecycle database or batch registry.

The normal command uses **pdfLaTeX**. A PDF reaches a batch folder only after page, text, hyperlink, overflow, and geometry checks pass. No existing final PDF is overwritten.

## Local status

The supplied templates have been initialized locally. Their originals, working class, permanent text, and hyperlinks are protected by SHA-256 checks. MiKTeX pdfLaTeX and `parskip.sty` are verified locally. All three samples compiled through pdfLaTeX, passed PDF validation, and were generated into a local sample batch. See `VERIFICATION.md` for results. Input-only validation does not establish that a PDF fits.

## Folder structure

```text
Resume_Maker/
  Programs/
    resume_maker.py
    json_validator.py
    latex_renderer.py
    pdf_compiler.py
    pdf_validator.py
  Templates/
    Original/                 # private byte-for-byte copies
    Latex.tex                 # supplied private source
    class.cls                 # supplied class
    resume_template.tex       # private four-region template
    resume.cls                # unchanged class, copyright retained
  Config/
    candidate_profile.json    # private, generated locally
    projects.json             # private exact project blocks
    skills_catalog.json       # private approved skill catalog
    settings.json             # private hashes and layout settings
  Input/
    resume_input_schema.json
    Examples/
      sample_resume.json
      sample_backend.json
      sample_ai.json
  Packages/
    requirements.txt
    requirements-dev.txt
  Tests/
  _Internal/
    Build/                    # unique build per attempt; source/logs/results
    Logs/
    Samples/                  # review PDFs and page images only
  Batch{Number}-{DD-MM-YYYY}/  # created only for validated final PDFs
  .gitignore
  README.md
  VERIFICATION.md
```

`resume_maker.py` coordinates input processing, build isolation, validation, and exclusive output creation. `json_validator.py` checks the contract and catalog; `latex_renderer.py` replaces only permitted regions; `pdf_compiler.py` runs local pdfLaTeX without a shell; `pdf_validator.py` checks the produced PDF before publication. There is no additional AI or network dependency.

## Installation

Use Python 3.10 or newer. From `Resume_Maker`, create a dedicated environment if the repository environment is unavailable:

```powershell
python -m venv Packages/.venv
.\Packages\.venv\Scripts\python.exe -m pip install -r Packages/requirements.txt
```

This workspace already has the dependencies in `..\Packages\.venv`. Its commands below need no new environment. For automated tests, install `Packages/requirements-dev.txt` into the environment you choose.

Install [MiKTeX](https://miktex.org/download) or [TeX Live](https://www.tug.org/texlive/). Finish the distribution's setup, install/update the required packages, reopen your terminal, and confirm `pdflatex --version` works. The supplied source uses standard LaTeX classes plus `geometry`, `parskip`, `array`, `ifthen`, and `hyperref`. MiKTeX's automatic package installer is disabled during generation so missing dependencies produce an actionable failure instead of an unattended prompt; use [MiKTeX Console](https://miktex.org/howto/miktex-console) to install them beforehand. For MiKTeX, run `miktex packages install parskip` and confirm with `kpsewhich parskip.sty`.

On a fresh clone, personal files are intentionally absent. Supply your trusted `Templates/Latex.tex` and `Templates/class.cls`, then run:

```powershell
python Programs/resume_maker.py --initialize-templates
```

Do not run initialization again in this already initialized workspace. It refuses to replace existing configuration. It supports this supplied document structure, not arbitrary LaTeX resumes. See `Templates/README.md` and `Config/README.md`.

## Manual application workflow

1. Give your chosen external AI the job description, `Input/resume_input_schema.json`, and the confirmed skills you want it to use.
2. Review its JSON for truthful claims, relevant skills, and appropriate project order. The local program cannot judge the truth of a free-text summary.
3. Save the reviewed JSON under `Input/` in a private file, outside `Input/Examples/`.
4. Validate the input, generate the PDF, and inspect it before applying.

## Constant and dynamic fields

| Content | Allowed behavior |
|---|---|
| Name, phone, email, profile links | Preserve original text and link destinations |
| Role headline | Supplied role plus two or three catalog-supported technologies |
| Summary | Insert supplied plain text unchanged; 45–110 words, up to 1,200 characters |
| Technical skills | Keep seven category headings and order; select/reorder catalog skills within each |
| Projects | Exactly `recipe_io`, `jailmeet_2`, `hue_ai`, each once; reorder only |
| Project titles, stacks, bullets, links | Preserve every original block |
| Certifications and education | Preserve original text, status, and links |
| Typography, margins, spacing, section rules | Preserve supplied template/class |

Skills are case-sensitive catalog values. Duplicate skills, including case-only duplicates, are rejected. Each of the seven categories requires at least one approved skill. `MERN` is an allowed headline composite only while all four constituent technologies are in the catalog. Learning interests in the AI sample are described as interests, not established AI skills. The initial catalog reflects the supplied template; review it before changing or extending it.

Recommended project orders are examples for preparing JSON, not rules in the program:

| Target | Explicit order |
|---|---|
| Frontend / React | `recipe_io`, `jailmeet_2`, `hue_ai` |
| Backend / Full stack / Next.js | `jailmeet_2`, `recipe_io`, `hue_ai` |
| AI related | `hue_ai`, `jailmeet_2`, `recipe_io` |
| UI/UX | `hue_ai`, `recipe_io`, `jailmeet_2` |

## Commands

Execute from `Resume_Maker`. Use your own application JSON for generation:

```powershell
# Input checks only: no compiler, no PDF, no batch writes.
..\Packages\.venv\Scripts\python.exe Programs/resume_maker.py --input Input/Examples/sample_resume.json --validate-only

# One reviewed application.
..\Packages\.venv\Scripts\python.exe Programs/resume_maker.py --input Input/company.json

# All immediate *.json files in one input directory (not recursive).
..\Packages\.venv\Scripts\python.exe Programs/resume_maker.py --input-dir Input/Batch3-13-12-2026
```

With an activated environment, the equivalent entry point is `python Programs/resume_maker.py`. Program resource paths are resolved relative to the program, so moving the project does not break configuration lookup. Input paths are relative to your current terminal directory.

From the JobHunt repository root, use these commands for future resumes:

```powershell
# One reviewed application JSON.
.\Packages\.venv\Scripts\python.exe -B Resume_Maker/Programs/resume_maker.py --input Resume_Maker/Input/company.json

# All immediate JSON files in a directory.
.\Packages\.venv\Scripts\python.exe -B Resume_Maker/Programs/resume_maker.py --input-dir Resume_Maker/Input/Batch4-14-12-2026

# Validate inputs without compiling or writing PDFs.
.\Packages\.venv\Scripts\python.exe -B Resume_Maker/Programs/resume_maker.py --input Resume_Maker/Input/company.json --validate-only
```

Each input supplies `Batch{positive number}-{DD-MM-YYYY}` with a real calendar date. No batch is inferred, registered, or created in JobHunt. Final filenames use the local constant name prefix followed by company initials, for example `Example_Candidate_AT.pdf` in a sanitized setup. For this candidate, initialization derives the required prefix directly from the original name.

Initials use meaningful word initials, excluding Pvt, Private, Ltd, Limited, LLP, LLC, Inc, and Incorporated. Camel-case names such as `iDatalytics` split into `i` and `Datalytics`. Examples: `Afsal Techs` → `AT`, `Naga Info Solutions` → `NIS`, `Rich Innovations` → `RI`, `Animations Media` → `AM`, `iDatalytics Pvt. Ltd.` → `ID`, and `Tata Consultancy Services` → `TCS`. For ambiguous names or collisions, review and explicitly add `"company_initials": "AC2"`. Overrides must be 1–16 uppercase letters/digits, beginning with a letter. There are no automatic numeric suffixes or silent replacements.

## Failure handling and validation

Invalid JSON, repeated JSON keys, missing/unexpected fields, unsupported versions, invalid dates, unknown/duplicate skills, and missing/repeated projects fail before compilation. Inputs cannot override personal data, project text, settings, templates, output paths, or the compiler. LaTeX metacharacters are escaped; shell escape is disabled. Trusted local TeX/configuration remains separate from application JSON.

The unchanged skill table does not wrap long rows. Excessively long skill lists or headlines can overflow even when the JSON is valid. The PDF validator rejects more than one page, missing or reordered expected text, changed/missing hyperlinks, missing characters, overfull boxes above 0.5 pt, changed page dimensions, detected text overlap, and out-of-bounds text. Shorten only the supplied dynamic content and retry. The program does not reduce fonts, alter margins, remove projects, or truncate text.

Each build has a unique `_Internal/Build/<id>/` directory containing `main.tex`, `resume.cls`, compiler files, and `validation.json`. A failed build remains there for diagnosis. Batch folders contain final PDFs only. Existing filenames are checked before compiling and again using exclusive creation when saving. A failed file does not stop other directory inputs; the final JSON console report records each result, and any failure returns exit code 1. Successful processing returns 0.

Text extraction and geometric checks are practical safeguards, not a claim of guaranteed ATS acceptance or perfect visual detection. Inspect every final PDF. Different TeX engines/package versions can affect line breaks; Tectonic test previews do not establish pdfLaTeX results.

## Tests and internal previews

```powershell
..\Packages\.venv\Scripts\python.exe -B -m pytest Tests -q -p no:cacheprovider
..\Packages\.venv\Scripts\python.exe -B Tests/preview_samples.py
```

The preview script uses pdfLaTeX by default and keeps frontend, backend, and AI-related samples under `_Internal/Samples/`. It never creates application batches. When explicitly choosing an alternative for testing, `--preview-engine tectonic` uses a separately installed Tectonic executable; it is not an automatic fallback in the normal program. A local support bundle can be passed with `--bundle PATH`. Failed but readable preview PDFs are marked `-REJECTED.pdf` and must not be used for applications. Rendered page images and `validation-results.json` support visual review. Actual verification results are in `VERIFICATION.md`.

## Privacy and Git

The nested `.gitignore` excludes local candidate configuration, project metadata, personalized `.tex` sources, originals, private input JSON, PDFs, batches, internal files, logs, LaTeX auxiliaries, caches, environments, and common credential files. Only sanitized JSON under `Input/Examples/`, the schema, reusable code, tests, documentation, and the unchanged nonpersonal class are intended for Git. Do not put real application JSON in the public example directory. `.gitignore` does not remove already tracked files; review `git status` and staged content before publishing. Nothing is automatically committed or pushed.

## Complete JSON example

The full frontend example below is also available at `Input/Examples/sample_resume.json`. Backend and AI-related examples use the same schema. Do not repeat permanent contact/project/education information in application JSON.

```json
{
  "schema_version": "1.0",
  "batch_name": "Batch3-13-12-2026",
  "company_name": "Example Frontend",
  "resume": {
    "role_headline": "Frontend Developer",
    "headline_technologies": [
      "React.js",
      "Next.js"
    ],
    "summary": "Frontend Developer with hands-on project experience building and deploying web applications using React.js, Next.js, JavaScript, and TypeScript. Practical experience with responsive interfaces, REST APIs, authentication, and role-based access control. Familiar with PostgreSQL, MongoDB, Prisma, and Mongoose, with experience deploying applications on AWS EC2 and Vercel. A proactive learner who enjoys solving technical problems, collaborating with teammates, and developing practical software solutions.",
    "technical_skills": {
      "languages": [
        "JavaScript",
        "TypeScript",
        "Python"
      ],
      "frontend": [
        "React.js",
        "Next.js",
        "HTML",
        "CSS",
        "Tailwind CSS",
        "Vite"
      ],
      "backend": [
        "Node.js",
        "Express.js",
        "REST API",
        "JWT Authentication",
        "RBAC",
        "Zod"
      ],
      "databases_and_orm": [
        "PostgreSQL",
        "Prisma",
        "MongoDB",
        "Mongoose"
      ],
      "cloud_and_devops": [
        "AWS EC2",
        "Vercel",
        "Cloudinary",
        "PM2",
        "Nginx"
      ],
      "animation_and_3d": [
        "Three.js",
        "Framer Motion"
      ],
      "development_tools": [
        "Git",
        "npm",
        "Postman",
        "Chrome DevTools",
        "SSH"
      ]
    },
    "project_order": [
      "recipe_io",
      "jailmeet_2",
      "hue_ai"
    ]
  }
}
```
