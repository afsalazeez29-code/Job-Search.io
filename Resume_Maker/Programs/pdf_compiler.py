"""Local pdfLaTeX only. Never invoke a shell or automatically switch engines."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from json_validator import ResumeError


def compile_pdf(build_dir: Path, timeout=120):
    executable = shutil.which("pdflatex")
    if not executable:
        raise ResumeError("pdfLaTeX was not found. Install MiKTeX or TeX Live, finish setup, then reopen your terminal.")
    command = [executable, "-interaction=nonstopmode", "-halt-on-error"]
    if "miktex" in executable.lower():
        command += ["--c-style-errors", "--disable-write18", "--disable-installer", "--dont-parse-first-line"]
    else:
        command += ["-file-line-error", "-no-shell-escape", "-no-parse-first-line"]
    command.append("main.tex")
    environment = os.environ.copy()
    environment.update({"openin_any": "p", "openout_any": "p"})
    transcripts = []
    try:
        for _ in range(2):
            result = subprocess.run(command, cwd=build_dir, env=environment, shell=False,
                                    capture_output=True, text=True, errors="replace", timeout=timeout)
            transcripts.append(result.stdout + "\n" + result.stderr)
            (build_dir / "compiler-output.log").write_text("\n".join(transcripts), encoding="utf-8")
            if result.returncode:
                raise ResumeError(f"pdfLaTeX failed (exit {result.returncode}). See {build_dir / 'compiler-output.log'}. "
                                  "Check LaTeX setup and packages in a normal terminal; do not change the resume design to hide an error.")
    except subprocess.TimeoutExpired as exc:
        raise ResumeError(f"pdfLaTeX exceeded {timeout}s. Build retained at {build_dir}.") from exc
    except OSError as exc:
        raise ResumeError(f"Cannot start pdfLaTeX: {exc}") from exc
    pdf = build_dir / "main.pdf"
    if not pdf.is_file():
        raise ResumeError("pdfLaTeX finished without producing main.pdf.")
    log = build_dir / "main.log"
    if not log.is_file():
        raise ResumeError("Compiler log is missing; overflow validation cannot run.")
    return pdf, log.read_text(encoding="utf-8", errors="replace")
