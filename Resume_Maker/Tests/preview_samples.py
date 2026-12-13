"""Generate internal review samples only; never publish an application batch."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Programs'))
from json_validator import ResumeError
from pdf_compiler import compile_pdf
from resume_maker import generate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview-engine', choices=['pdflatex', 'tectonic'], default='pdflatex',
                        help='Tectonic is an explicit preview-only alternative, not the normal compiler.')
    parser.add_argument('--bundle', type=Path, help='Optional local Tectonic support bundle for offline previews.')
    args = parser.parse_args()
    destination = ROOT / '_Internal/Samples'
    destination.mkdir(parents=True, exist_ok=True)
    results = []

    def compiler(build, timeout):
        if args.preview_engine == 'pdflatex':
            return compile_pdf(build, timeout)
        executable = shutil.which('tectonic')
        if not executable:
            raise ResumeError('Tectonic is unavailable for the explicitly requested test preview.')
        command = [executable, '--untrusted', '--keep-logs', '--keep-intermediates']
        if args.bundle:
            command += ['--bundle', args.bundle.resolve().as_uri()]
        command += ['main.tex']
        environment = os.environ.copy()
        environment['TECTONIC_CACHE_DIR'] = str(ROOT / '_Internal/PreviewCache')
        result = subprocess.run(command, cwd=build, capture_output=True, text=True, errors='replace',
                                env=environment, shell=False, timeout=timeout)
        (build / 'compiler-output.log').write_text(result.stdout + '\n' + result.stderr, encoding='utf-8')
        if result.returncode:
            raise ResumeError(f'Preview compiler failed (exit {result.returncode}); see {build / "compiler-output.log"}.')
        return build / 'main.pdf', (build / 'main.log').read_text(encoding='utf-8', errors='replace')

    for name, filename in [('frontend', 'sample_resume.json'), ('backend', 'sample_backend.json'), ('ai', 'sample_ai.json')]:
        before = set((ROOT / '_Internal/Build').glob('*'))
        try:
            report = generate(ROOT / 'Input/Examples' / filename, ROOT, compiler=compiler, publish=False)
            pdf = Path(report['output'])
            sample = destination / (name + '.pdf')
            shutil.copyfile(pdf, sample)
            report['sample'] = str(sample)
        except (ResumeError, OSError, subprocess.TimeoutExpired) as exc:
            report = {'status': 'failed', 'error': str(exc)}
            builds = set((ROOT / '_Internal/Build').glob('*')) - before
            pdfs = [path / 'main.pdf' for path in builds if (path / 'main.pdf').is_file()]
            pdf = pdfs[0] if len(pdfs) == 1 else None
            if pdf:
                sample = destination / (name + '-REJECTED.pdf')
                shutil.copyfile(pdf, sample)
                report['rejected_sample'] = str(sample)
        if pdf:
            import pymupdf
            with pymupdf.open(pdf) as document:
                report['actual_pages'] = len(document)
                for index, page in enumerate(document):
                    page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5)).save(destination / f'{name}-page{index + 1}.png')
        report.update({'name': name, 'preview_engine': args.preview_engine})
        results.append(report)
    (destination / 'validation-results.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(results, indent=2))
    return int(any(result['status'] == 'failed' for result in results))


if __name__ == '__main__':
    raise SystemExit(main())
