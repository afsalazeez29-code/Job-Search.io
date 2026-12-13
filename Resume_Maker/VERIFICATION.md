# Resume Maker — implementation and verification

Verified on **13 December 2026 (India time)**. MiKTeX pdfLaTeX and `parskip.sty` are available. Three internal previews and three normal CLI outputs compiled with pdfLaTeX; all six PDFs passed the recorded one-page, text, hyperlink, overflow, and geometry checks.

## Scope and files

Only `Resume_Maker/` was implemented. The main project `README.md` received a four-line reference to it. The scrapers, classification, lifecycle database, batch registry, repository remote, and existing JobHunt results were not modified. A local sample batch was created at `Resume_Maker/Batch3-13-12-2026/`; no JobHunt batch was created and no changes were committed or pushed.

| Created files | Purpose |
|---|---|
| `Programs/resume_maker.py` | Main CLI, directory processing, isolated builds, exclusive final PDF creation |
| `Programs/json_validator.py` | Contract, catalog, headline, initials, dates, duplicate checks |
| `Programs/latex_renderer.py` | One-time local extraction, protected-file checks, four-region rendering |
| `Programs/pdf_compiler.py` | Local pdfLaTeX, disabled shell execution, timeout, error reporting |
| `Programs/pdf_validator.py` | One-page, text/order, links, overflow, dimensions, geometry |
| `Input/resume_input_schema.json` | Reusable external-AI JSON contract |
| `Input/Examples/sample_resume.json` | Frontend example |
| `Input/Examples/sample_backend.json` | Backend example |
| `Input/Examples/sample_ai.json` | AI-related example with learning interests explicitly labelled |
| `Config/*.json` | Four private local configuration files extracted from the original |
| `Templates/Original/*`, `Templates/resume.cls`, `Templates/resume_template.tex` | Preserved originals and working template/class |
| `Packages/requirements*.txt` | PDF validation and test dependencies |
| `Tests/conftest.py`, `Tests/test_resume_maker.py` | Portable automated tests with nonpersonal fixtures |
| `Tests/preview_samples.py` | Explicit internal preview generation and page rendering |
| `.gitignore`, `README.md`, `Config/README.md`, `Templates/README.md`, `VERIFICATION.md` | Privacy, setup, operation, and actual results |

The full folder structure and complete example JSON are in `README.md`. Internal build sources, logs, sample PDFs/images, and verification records are under `_Internal/` and excluded from Git.

## Template preservation

- `Templates/Latex.tex` is byte-identical to `Templates/Original/Latex-.tex`.
- `Templates/class.cls`, `Templates/Original/class_R&N&M.cls`, and `Templates/resume.cls` are byte-identical; the original copyright and license notice remain intact.
- The local protected-file SHA-256 manifest passes.
- Every generated sample contains the exact original three project blocks, their original bullet text and links, and unchanged personal details, certification, and education.
- Only the headline, summary, skills rows, and project order are replaced. Project-slot whitespace, class rules, font commands, margins, and layout instructions remain unchanged.
- The three previews have the same page dimensions and font/size set. Their reviewed page images show the same centered header, section rules, skill table, bullet formatting, certification, and education layout.

The untouched original also compiled to one page with the preview compiler, but its full frontend skills row produced a **15.7576 pt horizontal overflow** beyond the body margin. The three examples select shorter approved skill lists and pass the strict overflow check. The original file was not changed to hide that issue.

## Automated tests

From the repository root:

```powershell
.\Packages\.venv\Scripts\python.exe -B -m pytest Resume_Maker/Tests -q -p no:cacheprovider
```

**76 passed in 3.99 seconds.** Coverage includes valid/invalid JSON, repeated JSON keys, two/three headline technologies, unsupported skills, duplicate skills, catalog edits, dates and path traversal, initials and legal suffixes, escaping, skill/project ordering, exact constants and class preservation, changed protected files, no-overwrite behavior, continued directory processing, failed-build isolation, compiler availability/flags, one-page checks, extraction, missing text/links, clipping, overlaps, and intentional hanging bullets.

Compiler-command unit tests use a stub; synthetic PDF tests exercise the validator. Real LaTeX compilation is recorded separately below, so these 76 tests are not presented as 76 successful real compiler runs.

## Real PDF preview results

MiKTeX was updated locally to provide `parskip.sty`. Both checks below now succeed:

```powershell
pdflatex --version
kpsewhich parskip.sty
```

The internal preview command uses pdfLaTeX by default and does not publish into a batch folder:

```powershell
.\Packages\.venv\Scripts\python.exe -B Resume_Maker/Tests/preview_samples.py
```

| Preview | Pages | Extractable characters | Original hyperlinks | Content, order, geometry, overflow |
|---|---:|---:|---:|---|
| `_Internal/Samples/frontend.pdf` | 1 | 3,049 | 11 | Passed |
| `_Internal/Samples/backend.pdf` | 1 | 3,076 | 11 | Passed |
| `_Internal/Samples/ai.pdf` | 1 | 3,061 | 11 | Passed |

The normal CLI was also run on all three examples:

```powershell
..\Packages\.venv\Scripts\python.exe -B Programs/resume_maker.py --input-dir Input/Examples
```

It created three validated PDFs in `Batch3-13-12-2026/`. The filenames used the private configured prefix and distinct company initials (`EF`, `EB`, `EA`). Each is one page, contains all 11 original hyperlinks, matches its dynamic headline/summary/skills and requested project order, and passed text, overflow, geometry, and protected-template checks. Each published PDF was byte-compared with its validated build PDF. The batch folder contains exactly those three PDFs.

An intentional repeat of the frontend command was rejected with a filename-conflict error. The original PDF remained byte-identical and no extra file appeared in the batch folder. `validation-results.json`, the build-local `validation.json` records, and the sample PDFs/images under `_Internal/Samples/` provide the detailed checks. The previews were rendered at 1.5× resolution and visually inspected; no clipping or overlapping text was observed. Older `-REJECTED.pdf` files are diagnostic artifacts from the earlier Tectonic preview attempts and are not current deliverables.

## Privacy verification

`git check-ignore` confirmed exclusion of personal candidate and project configuration, original/personalized templates, private application JSON, batch PDFs, and internal previews. The Git-visible new files were checked for the candidate's actual email, phone, certificate identifier, and private project link destinations; none were found. The schema, example JSON, code, safe fixtures, generic class, and documentation remain Git-visible. No personal inputs were staged or published.

The original two supplied files were already untracked at the start of this phase and remain ignored. Gitignore cannot remove content already tracked in some other checkout; future publication still needs the staged-file review described in the README.

## Installation and ordinary execution

From `Resume_Maker`, install Python dependencies in the chosen environment:

```powershell
python -m pip install -r Packages/requirements.txt
```

The repository environment already has the required PDF libraries. The current MiKTeX installation includes `parskip`; a fresh MiKTeX installation must include the required packages before generation. If `parskip.sty` is missing, run `miktex packages install parskip`, then confirm `kpsewhich parskip.sty` returns a path. Use:

```powershell
..\Packages\.venv\Scripts\python.exe Programs/resume_maker.py --input Input/company.json --validate-only
..\Packages\.venv\Scripts\python.exe Programs/resume_maker.py --input Input/company.json
..\Packages\.venv\Scripts\python.exe Programs/resume_maker.py --input-dir Input/Examples
```

For a future application, replace `Input/company.json` or the sample directory with your reviewed JSON and its date-labelled batch. Each accepted output is saved as the configured constant name prefix plus company initials in that batch. The actual run above created only the three requested sample PDFs; no further application data was invented. No temporary files are saved in batch folders. The exact commands from the JobHunt repository root are also listed in `Resume_Maker/README.md`.

## Remaining limits

1. No required dependency is currently missing. Other TeX installations must have the supplied class dependencies installed before use.
2. This renderer supports the supplied template structure, not arbitrary resumes. Changes to permanent content require a separate reviewed update.
3. Free-text claims and job relevance require human review. Catalog membership does not establish proficiency, and PDF checks do not guarantee ATS acceptance.
4. Long headlines, summaries, or single-line skill rows can fail layout validation. The system rejects them without changing the design or removing permanent text.
