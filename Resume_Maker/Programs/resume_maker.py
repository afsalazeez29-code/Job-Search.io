"""One entry point for JSON validation and independent resume generation."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import uuid
from pathlib import Path

from json_validator import ResumeError, company_initials, read_json, validate_input
from latex_renderer import initialize, load_configuration, render
from pdf_compiler import compile_pdf
from pdf_validator import validate_pdf

ROOT = Path(__file__).resolve().parents[1]


def contained(root, relative):
    root = root.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ResumeError("Output path leaves Resume_Maker; check for directory junctions or symlinks.")
    return path


def output_path(root, data, config):
    prefix = config["profile"]["filename_prefix"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", prefix):
        raise ResumeError("Local filename_prefix is unsafe.")
    initials = company_initials(data["company_name"], data.get("company_initials"))
    return contained(root, f"{data['batch_name']}/{prefix}_{initials}.pdf")


def publish_exclusive(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Exclusive creation protects existing files even when two processes race.
        handle = destination.open("xb")
    except FileExistsError as exc:
        raise ResumeError(f"Filename conflict: {destination.name}. Supply an explicit company_initials override; existing PDF retained.") from exc
    try:
        with handle, source.open("rb") as original:
            shutil.copyfileobj(original, handle)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def generate(input_path, root=ROOT, validate_only=False, *, compiler=compile_pdf, publish=True):
    config = load_configuration(root)
    data = validate_input(read_json(Path(input_path)), config["catalog"])
    destination = output_path(root, data, config)
    if destination.exists() and publish and not validate_only:
        raise ResumeError(f"Filename conflict: {destination.name}. Use an explicit company_initials override.")
    source = render(data, config)
    if validate_only:
        return {"status": "input-valid", "output": str(destination), "note": "PDF layout is checked only during compilation."}
    build = contained(root, "_Internal/Build/" + uuid.uuid4().hex)
    build.mkdir(parents=True)
    (build / "main.tex").write_text(source, encoding="utf-8")
    shutil.copyfile(root / "Templates/resume.cls", build / "resume.cls")
    report = {"input": str(Path(input_path).resolve()), "build": str(build)}
    try:
        pdf, log = compiler(build, config["settings"]["compile_timeout_seconds"])
        report["validation"] = validate_pdf(pdf, data, config, log)
        if publish:
            # Resolve once again immediately before publication.
            destination = output_path(root, data, config)
            publish_exclusive(pdf, destination)
        report.update({"status": "generated" if publish else "internal-preview", "output": str(destination if publish else pdf)})
        return report
    except (ResumeError, OSError) as exc:
        report.update({"status": "failed", "error": str(exc)})
        raise ResumeError(f"{exc} Build files: {build}") from exc
    finally:
        (build / "validation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def process_files(files, root=ROOT, validate_only=False, **kwargs):
    results = []
    for file in files:
        try:
            results.append({"input": str(file), **generate(file, root, validate_only, **kwargs)})
        except (ResumeError, OSError) as exc:
            results.append({"input": str(file), "status": "failed", "error": str(exc)})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render reviewed JSON with your unchanged local resume design.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", type=Path)
    group.add_argument("--input-dir", type=Path)
    group.add_argument("--initialize-templates", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.initialize_templates:
            if args.validate_only:
                parser.error("--validate-only requires --input or --input-dir")
            initialize(ROOT)
            print("Local templates/configuration initialized. Review skills_catalog.json before use.")
            return 0
        if args.input_dir and not args.input_dir.is_dir():
            raise ResumeError("Input directory does not exist.")
        files = [args.input] if args.input else sorted(args.input_dir.glob("*.json"))
        if not files:
            raise ResumeError("No .json input files found; subdirectories are not scanned.")
        results = process_files(files, validate_only=args.validate_only)
        print(json.dumps(results, indent=2, ensure_ascii=True))
        return int(any(item["status"] == "failed" for item in results))
    except (ResumeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
