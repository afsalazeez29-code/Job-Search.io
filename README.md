# JoB-Weekly-Hunt

A local Python command-line tool for collecting job listings from Technopark and Infopark, tracking changes over time, applying the existing candidate matching rules, and producing portal-specific reports.

The main command is `Programs/jhlc.py run`. It scans both portals, updates the shared SQLite lifecycle database, reserves one shared batch number, and writes separate outputs under `Techno-Park/` and `Info-Park/`. The first run on a clean clone initializes an empty database and collects a baseline. Later runs compare against saved history.

## Project layout

```text
JoB-Weekly-Hunt/
├── Techno-Park/       Technopark batches and preserved portal history (local output)
├── Info-Park/         Infopark batches and preserved portal history (local output)
├── _Internal/         Shared database, backups, run state, and historical reports (local)
├── Programs/
│   ├── Collectors/    Portal collectors and shared HTTP helpers
│   ├── Lifecycle/     Combined scan, batch reservation, and change tracking
│   ├── Classification/Existing candidate matching rules and local profile loader
│   ├── Database/     SQLite storage, migrations, and locking
│   ├── Reports/      PDF, Excel, JSON, and CSV generation
│   ├── Review/       Manual review workflow
│   ├── Processing/   Fresh baseline workflow
│   ├── Validation/   Export and dataset checks
│   ├── Maintenance/  Explicit maintenance tools
│   ├── Legacy/       Earlier standalone workflows
│   ├── Tests/        Automated tests and public HTML fixtures
│   └── jhlc.py       Main command-line entry point
├── Packages/
│   ├── requirements.txt
│   ├── candidate_profile.example.json
│   └── .venv/         Local Python environment (created during setup)
├── Prompts/           Local instructions; excluded from the public repository
├── .gitignore
└── README.md
```

The output, state, environment, private profile, and prompt folders stay on the computer that runs the tool. Git tracks program source, the safe example profile, dependency declarations, tests, and documentation.

## Install and run

Python 3.10 or newer is required. On Windows, PDF rendering also needs the system Arial fonts used by the existing report design.

```powershell
py -m venv Packages/.venv
.\Packages\.venv\Scripts\python.exe -m pip install -r Packages/requirements.txt
.\Packages\.venv\Scripts\python.exe Programs/jhlc.py run
```

Optional collection settings:

```powershell
.\Packages\.venv\Scripts\python.exe Programs/jhlc.py run --delay 0.5 --recheck-days 7
.\Packages\.venv\Scripts\python.exe Programs/jhlc.py --help
```

`--delay` sets the minimum request pacing in seconds; `--recheck-days` controls when older job details are refreshed. The first run can take longer while it collects and records the baseline. A new clone has no historical jobs or private candidate profile. It uses the safe example profile until a local `Packages/candidate_profile.json` is supplied. That local file is ignored by Git and should remain private.

`pypdf` is pinned to 7.1.1 so PDF text extraction stays compatible with the embedded Unicode font maps used by report validation.

## Collection and lifecycle

- **Technopark** reconciles the public [job-search page](https://technopark.in/job-search), its paginated listing API, and the separate [job-crawl page](https://technopark.in/job-crawl). Records are matched by official job identity, with source coverage and conflicts reported.
- **Infopark** collects the paginated [companies-job listing](https://infopark.in/companies-job) and checks job detail pages independently. The current card layout uses slug URLs; a unique company-and-title match can reconnect it to a saved numeric ID, while ambiguous matches keep their separate identities.
- A failure at one portal does not prevent the other portal from being attempted. Incomplete scans do not mark missing records inactive.
- The existing categories remain `STRONG`, `POTENTIAL`, `RELATED`, and `EXCLUDED`. Lifecycle events remain `NEW`, `EXISTING`, `UPDATED`, `REPOSTED`, and `INACTIVE`.
- Expiry, closure, listing activity, and detail verification are tracked separately. A job with uncertain availability is labeled for verification rather than presented as confirmed open.
- The SQLite database retains job versions, classification and lifecycle history, manual review decisions, and report export records. It is not reset when a new batch is created.

## Batches and reports

The shared batch name is `Batch{Number}-{DD-MM-YYYY}`, using the Asia/Kolkata date. A process lock and persistent registry allocate the next number once for both portals. A new batch never replaces an earlier batch. Interrupted reservations are recorded as failed during recovery.

Each portal's batch has this structure:

```text
Batch{Number}-{DD-MM-YYYY}/
├── Documents/
│   ├── PDF/
│   └── Excel/
├── Data/
│   ├── JSON/
│   ├── CSV/
│   └── Raw/
├── Logs/
└── Batch-Summary.md
```

PDF and Excel reports are portal-specific. JSON and CSV include observed and current or `Last-Known` datasets. Last-known records are not counted as newly collected vacancies. `Logs/batch-summary.json` contains machine-readable source coverage, counts, errors, warnings, and document paths; `Batch-Summary.md` is the readable summary. Empty categories do not produce empty PDFs. Existing historical reports remain under `_Internal/Reports/` or the portal's `Previous-Batches/` folder.

The authoritative database and batch registry are stored under `_Internal/State/`. Do not delete this folder to start a new batch.

## Resume Maker

The independent [Resume Maker](Resume_Maker/README.md) generates company-specific resume PDFs from reviewed JSON using the existing local LaTeX template. It preserves permanent resume content, validates inputs and PDFs, and saves only accepted PDFs in its own batch folders. It does not modify JobHunt's scrapers, classification, batch registry, or lifecycle state. See its README for setup, commands, privacy rules, and verified test results.

## Private data and GitHub

The dedicated repository is [Job-Search.io](https://github.com/afsalazeez29-code/Job-Search.io). Generated batches, historical reports, JSON/CSV output, SQLite files, logs, raw snapshots, backups, the local virtual environment, local candidate profile, and `Prompts/` are excluded by `.gitignore`. JSON is not globally ignored, so safe JSON examples and test fixtures can be tracked.

The candidate-specific profile belongs in the ignored local file `Packages/candidate_profile.json`. `Packages/candidate_profile.example.json` is a portable, nonpersonal example. Review the staged file list before publishing changes.

## Tests and known limits

Run the full offline suite with:

```powershell
.\Packages\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
```

The final offline run on **13 December 2026** passed **194 tests**, including current Infopark cards, terminal-page detection, detail extraction, legacy identity reconciliation, and PDF handling. The checks use saved fixtures and do not establish that a future live portal is complete or that a listed vacancy remains open.

Live validation on **13 December 2026** preserved three combined batches. `Batch1-13-12-2026` and `Batch2-13-12-2026` remain `PARTIAL`: the first Infopark scan could not parse the redesigned page, and the second could not fetch details or publish its category PDFs. `Batch3-13-12-2026` completed both portals. Technopark returned 315 current listings with no changes and no new PDF. Infopark returned 385 listings; 222 unambiguous company-and-title matches reused saved numeric identities, and ambiguous matches remained separate. Infopark produced validated PDFs for 1 STRONG, 85 POTENTIAL, and 68 RELATED jobs. The POTENTIAL PDF was recovered from its saved manifest after removing a scraped byte-order mark from display text. Its 314 pages, the 247-page RELATED PDF, and the 4-page STRONG PDF all passed independent validation. The local batch summaries contain detailed coverage, counts, and document paths. Portal markup, network availability, detail-page access, and installed Windows fonts can affect later collection or report generation; check each batch summary before relying on its reports.
