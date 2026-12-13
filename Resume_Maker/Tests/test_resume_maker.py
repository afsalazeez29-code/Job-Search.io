import copy
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from json_validator import (CATEGORIES, PROJECT_IDS, ResumeError, company_initials,
                            headline, read_json, validate_batch, validate_input)
from latex_renderer import (TOKENS, brace_argument, escape_latex, initialize, links,
                            load_configuration, render)
from pdf_compiler import compile_pdf
from pdf_validator import normalize, validate_geometry, validate_log, validate_pdf
from resume_maker import contained, generate, process_files, publish_exclusive

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def data():
    return read_json(ROOT / 'Input/Examples/sample_resume.json')


@pytest.fixture
def catalog(data):
    return {'categories': copy.deepcopy(data['resume']['technical_skills']), 'headline_composites': {
        'MERN': ['MongoDB', 'Express.js', 'React.js', 'Node.js']}}


@pytest.fixture
def local_root(tmp_path, data):
    """A public-safe template with the same supported structure, no personal data."""
    (tmp_path / 'Templates').mkdir()
    skills = '\n'.join(escape_latex(label) + ' & ' + ', '.join(data['resume']['technical_skills'][key]) + r'\\'
                       for key, label in CATEGORIES.items())
    blocks = '\n'.join(r'\begin{rSubsection}{' + name + r'}{\href{https://example.org/' + key + r'}{Live Demo}}{Python}{}'
                       + '\n' + r'\item Original ' + key.replace('_', ' ') + ' project description.\n' + r'\end{rSubsection}'
                       for key, name in zip(PROJECT_IDS, ['Recipe example', 'Visit example', 'Styling example']))
    source = (r'\documentclass{resume}' + '\n' + r'\name{Example Candidate}' + '\n'
              + r'\subtitle{Original role}' + '\n' + r'\address{0000000000 $\vert$ \href{https://example.org}{Portfolio}}'
              + '\n' + r'\begin{document}\begin{rSection}{Summary}Original summary\end{rSection}'
              + '\n' + r'\begin{rSection}{Technical Skills}\small\begin{tabular}{ll}' + '\n' + skills
              + '\n' + r'\end{tabular}\normalsize\end{rSection}'
              + '\n' + r'\begin{rSection}{Projects}' + blocks + r'\end{rSection}'
              + '\n' + r'\begin{rSection}{Certifications}Original certificate\end{rSection}'
              + '\n' + r'\begin{rSection}{Education}Original education\end{rSection}\end{document}')
    (tmp_path / 'Templates/Latex.tex').write_text(source)
    (tmp_path / 'Templates/class.cls').write_text('% Copyright test fixture\n')
    initialize(tmp_path)
    return tmp_path


def test_valid_input(data, catalog):
    assert validate_input(data, catalog) == data


@pytest.mark.parametrize('company,expected', [
    ('Afsal Techs', 'AT'), ('Naga Info Solutions', 'NIS'), ('Rich Innovations', 'RI'),
    ('Animations Media', 'AM'), ('iDatalytics Pvt. Ltd.', 'ID'), ('Tata Consultancy Services', 'TCS'),
    ('Example Private Limited LLP LLC Inc.', 'E'), ('InfoTech Solutions', 'ITS')])
def test_initials(company, expected):
    assert company_initials(company) == expected


@pytest.mark.parametrize('override', ['../A', 'A/B', 'aB', '', 'CON.pdf', 'A:B', 'A' * 17, 123])
def test_invalid_initials(override):
    with pytest.raises(ResumeError):
        company_initials('Example Company', override)


def test_override():
    assert company_initials('Ambiguous Co', 'AC2') == 'AC2'


@pytest.mark.parametrize('batch', ['../Batch1-13-12-2026', 'Batch0-13-12-2026', 'Batch1-31-02-2026',
                                  'Batch1-1-12-2026', 'Batch01-13-12-2026', 'Batch1-13-12-2026/evil', 42])
def test_invalid_batch(batch):
    with pytest.raises(ResumeError):
        validate_batch(batch)


def test_leap_date():
    assert validate_batch('Batch7-29-02-2028')


@pytest.mark.parametrize('mutation', [
    lambda d: d.update(schema_version='2.0'), lambda d: d.pop('company_name'),
    lambda d: d.update(phone='000'), lambda d: d['resume'].update(education='invented'),
    lambda d: d['resume'].update(headline_technologies=['React.js']),
    lambda d: d['resume'].update(headline_technologies=['React.js', 'Rust']),
    lambda d: d['resume'].update(headline_technologies=['React.js', 'React.js']),
    lambda d: d['resume'].update(project_order=['recipe_io', 'recipe_io', 'hue_ai']),
    lambda d: d['resume'].update(project_order=['recipe_io', 'jailmeet_2', 'other']),
    lambda d: d['resume'].update(summary='too short'),
    lambda d: d['resume'].update(role_headline='bad\nrole'),
    lambda d: d['resume']['technical_skills'].update(languages=['Rust']),
    lambda d: d['resume']['technical_skills'].update(languages=['Python', 'python']),
    lambda d: d['resume']['technical_skills'].update(unknown=['Python']),
    lambda d: d['resume']['technical_skills'].pop('languages'),
    lambda d: d['resume']['technical_skills'].update(languages=[]),
])
def test_invalid_inputs(data, catalog, mutation):
    mutation(data)
    with pytest.raises(ResumeError):
        validate_input(data, catalog)


@pytest.mark.parametrize('technologies', [['React.js', 'Next.js'], ['Node.js', 'MERN', 'Next.js']])
def test_headline(data, catalog, technologies):
    data['resume']['headline_technologies'] = technologies
    validate_input(data, catalog)
    assert headline(data['resume']) == 'Frontend Developer (' + ' / '.join(technologies) + ')'


def test_duplicate_json_keys(tmp_path):
    file = tmp_path / 'bad.json'
    file.write_text('{"resume":1,"resume":2}')
    with pytest.raises(ResumeError, match='Duplicate JSON'):
        read_json(file)


def test_invalid_json(tmp_path):
    file = tmp_path / 'bad.json'
    file.write_text('{')
    with pytest.raises(ResumeError, match='Cannot read JSON'):
        read_json(file)


def test_escape():
    assert escape_latex('&%$#_{}~^\\') == r'\&\%\$\#\_\{\}\textasciitilde{}\textasciicircum{}\textbackslash{}'
    assert escape_latex(r'\input{secret}') == r'\textbackslash{}input\{secret\}'


def test_braces():
    assert brace_argument(r'{a{b}\{c\}}tail', 0)[0] == r'a{b}\{c\}'


def test_preservation(local_root, data):
    config = load_configuration(local_root)
    data['resume']['project_order'].reverse()
    data['resume']['technical_skills']['languages'].reverse()
    result = render(data, config)
    for project in config['projects'].values():
        assert result.count(project['latex']) == 1
    assert result.index('Styling example') < result.index('Visit example') < result.index('Recipe example')
    assert 'Python, TypeScript, JavaScript' in result
    assert r'\address{0000000000 $\vert$ \href{https://example.org}{Portfolio}}' in result
    assert 'Original education' in result and 'Original certificate' in result
    assert links(result) == links(config['template'].replace(TOKENS[3], '\n\n'.join(config['projects'][x]['latex'] for x in data['resume']['project_order'])))
    assert (local_root / 'Templates/class.cls').read_bytes() == (local_root / 'Templates/resume.cls').read_bytes()
    assert (local_root / 'Templates/Latex.tex').read_bytes() == (local_root / 'Templates/Original/Latex-.tex').read_bytes()
    spacing = config['profile']['project_spacing']
    expected_projects = spacing[0] + ''.join(config['projects'][key]['latex'] + spacing[i + 1]
                                           for i, key in enumerate(data['resume']['project_order']))
    assert expected_projects in result


def test_token_text_not_reexpanded(local_root, data):
    config = load_configuration(local_root)
    data['resume']['role_headline'] = '@@SUMMARY@@'
    rendered = render(data, config)
    assert r'\subtitle{@@SUMMARY@@ (' in rendered


def test_reinitialize_fails(local_root):
    with pytest.raises(ResumeError, match='will not overwrite'):
        initialize(local_root)


def test_constant_tampering(local_root):
    (local_root / 'Config/projects.json').write_text('{}')
    with pytest.raises(ResumeError, match='Protected content'):
        load_configuration(local_root)


def test_manifest_tampering(local_root):
    settings = read_json(local_root / 'Config/settings.json')
    settings['protected_sha256'] = {}
    (local_root / 'Config/settings.json').write_text(json.dumps(settings))
    with pytest.raises(ResumeError, match='incomplete'):
        load_configuration(local_root)


def test_catalog_edit_checked(local_root):
    catalog = read_json(local_root / 'Config/skills_catalog.json')
    catalog['categories']['languages'] = ['Python', 'python']
    (local_root / 'Config/skills_catalog.json').write_text(json.dumps(catalog))
    with pytest.raises(ResumeError, match='Duplicate approved skill'):
        load_configuration(local_root)


def test_no_overwrite(tmp_path):
    source = tmp_path / 'source.pdf'
    output = tmp_path / 'Batch1-01-01-2026' / 'Example_AT.pdf'
    source.write_bytes(b'valid example')
    publish_exclusive(source, output)
    source.write_bytes(b'replacement')
    with pytest.raises(ResumeError, match='Filename conflict'):
        publish_exclusive(source, output)
    assert output.read_bytes() == b'valid example'
    assert [p.suffix for p in output.parent.iterdir()] == ['.pdf']


def test_path_containment(tmp_path):
    with pytest.raises(ResumeError):
        contained(tmp_path, '../escape')


def test_multiple_continue(local_root, tmp_path, data):
    bad, good = tmp_path / 'bad.json', tmp_path / 'good.json'
    bad.write_text('{}')
    good.write_text(json.dumps(data))
    results = process_files([bad, good], local_root, validate_only=True)
    assert [x['status'] for x in results] == ['failed', 'input-valid']
    assert not (local_root / data['batch_name']).exists()


def test_compiler_missing(monkeypatch, tmp_path):
    monkeypatch.setattr('pdf_compiler.shutil.which', lambda _: None)
    with pytest.raises(ResumeError, match='not found'):
        compile_pdf(tmp_path)


@pytest.mark.parametrize('executable,disable_flag', [('C:/TeX/pdflatex.exe', '-no-shell-escape'),
                                                    ('C:/MiKTeX/bin/pdflatex.exe', '--disable-write18')])
def test_compiler_command(monkeypatch, tmp_path, executable, disable_flag):
    monkeypatch.setattr('pdf_compiler.shutil.which', lambda _: executable)
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        (tmp_path / 'main.pdf').write_bytes(b'%PDF')
        (tmp_path / 'main.log').write_text('No overflow')
        return SimpleNamespace(stdout='ok', stderr='', returncode=0)
    monkeypatch.setattr('pdf_compiler.subprocess.run', run)
    compile_pdf(tmp_path)
    assert len(calls) == 2
    assert all(disable_flag in command and kwargs['shell'] is False for command, kwargs in calls)
    assert all(kwargs['env']['openin_any'] == 'p' for _, kwargs in calls)


@pytest.mark.parametrize('log', [r'Overfull \hbox (2.0pt too wide)', r'Overfull \vbox (1.1pt too high)',
                                'Missing character: there is no x', '! fatal', ''])
def test_bad_log(log):
    with pytest.raises(ResumeError):
        validate_log(log)


def test_minor_log():
    validate_log(r'Overfull \hbox (0.1pt too wide)')


def test_normalize():
    assert normalize('ofﬁce — expe-\nrience') == 'office - experience'


def test_multipage_pdf(tmp_path):
    import pymupdf
    file = tmp_path / 'two.pdf'
    with pymupdf.open() as doc:
        doc.new_page()
        doc.new_page()
        doc.save(file)
    with pytest.raises(ResumeError, match='2 pages'):
        validate_pdf(file, {}, {'settings': {'max_overfull_pt': 0.5}}, 'clean log')


def pdf_fixture(tmp_path, data, missing_link=False):
    """Synthetic PDF validates the checker, not the user's resume design."""
    import pymupdf
    from pdf_validator import expected_text
    config = {'profile': {'name': 'EXAMPLE CANDIDATE', 'contact_text': '0000000000',
                         'links': ['https://example.org/'], 'certifications': 'Example certificate', 'education': 'Example education'},
              'projects': {key: {'title': key, 'stack': 'Python', 'bullets': ['Original description']} for key in PROJECT_IDS},
              'settings': {'max_overfull_pt': 0.5, 'page_width_pt': 612, 'page_height_pt': 792,
                           'margins_pt': {'left': 32.4, 'right': 32.4, 'top': 15.84, 'bottom': 7.2}}}
    # Short synthetic text avoids accidental line wrapping in the fixture.
    test_data = copy.deepcopy(data)
    test_data['resume']['summary'] = 'Example summary'
    test_data['resume']['technical_skills'] = {key: ['Python'] for key in CATEGORIES}
    ordered = expected_text(test_data, config)
    lines = []
    for label, value in ordered:
        if label == 'summary': lines.append('SUMMARY')
        if label == 'Languages': lines.append('TECHNICAL SKILLS')
        if label == 'recipe_io title': lines.append('PROJECTS')
        if label == 'certifications': lines.append('CERTIFICATIONS')
        if label == 'education': lines.append('EDUCATION')
        lines.append(value)
    file = tmp_path / 'synthetic.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page(width=612, height=792)
        page.insert_text((34, 30), '\n'.join(lines), fontsize=9)
        if not missing_link:
            page.insert_link({'kind': pymupdf.LINK_URI, 'from': pymupdf.Rect(34, 20, 150, 32), 'uri': 'https://example.org/'})
        doc.save(file)
    return file, test_data, config


def test_pdf_text_and_links(tmp_path, data):
    file, value, config = pdf_fixture(tmp_path, data)
    assert validate_pdf(file, value, config, 'clean log')['hyperlinks'] == 1


def test_missing_hyperlink(tmp_path, data):
    file, value, config = pdf_fixture(tmp_path, data, missing_link=True)
    with pytest.raises(ResumeError, match='hyperlink'):
        validate_pdf(file, value, config, 'clean log')


def test_changed_pdf_text(tmp_path, data):
    file, value, config = pdf_fixture(tmp_path, data)
    config['profile']['education'] = 'Changed education'
    with pytest.raises(ResumeError, match='education'):
        validate_pdf(file, value, config, 'clean log')


def test_clipped_text(tmp_path, data):
    import pymupdf
    file, _, config = pdf_fixture(tmp_path, data)
    with pymupdf.open(file) as doc:
        doc[0].insert_text((600, 700), 'Clipped word', fontsize=12)
        with pytest.raises(ResumeError, match='outside'):
            validate_geometry(doc[0], config['settings'])


def test_original_hanging_bullet_is_allowed(tmp_path, data):
    import pymupdf
    file, _, config = pdf_fixture(tmp_path, data)
    with pymupdf.open(file) as doc:
        doc[0].insert_text((24, 650), '·', fontsize=11)
        validate_geometry(doc[0], config['settings'])


def test_overlapping_text(tmp_path, data):
    import pymupdf
    file, _, config = pdf_fixture(tmp_path, data)
    with pymupdf.open(file) as doc:
        doc[0].insert_text((100, 650), 'Overlap', fontsize=12)
        doc[0].insert_text((100, 653), 'Overlap', fontsize=12)
        with pytest.raises(ResumeError, match='overlapping'):
            validate_geometry(doc[0], config['settings'])


def test_rejected_pdf_never_published(local_root, data, monkeypatch):
    file = local_root / 'input.json'
    file.write_text(json.dumps(data))
    def compiler(build, timeout):
        pdf = build / 'main.pdf'
        pdf.write_bytes(b'not valid')
        return pdf, r'Overfull \hbox (20.0pt too wide)'
    with pytest.raises(ResumeError, match='overflows'):
        generate(file, local_root, compiler=compiler)
    assert not (local_root / data['batch_name']).exists()
    assert len(list((local_root / '_Internal/Build').glob('*/validation.json'))) == 1


def test_compiler_failure_continues(local_root, data):
    files = []
    for index in range(2):
        file = local_root / f'input{index}.json'
        file.write_text(json.dumps(data))
        files.append(file)
    attempted = []
    def compiler(build, timeout):
        attempted.append(build)
        raise ResumeError('Example compiler failure')
    result = process_files(files, local_root, compiler=compiler)
    assert len(attempted) == 2
    assert all(item['status'] == 'failed' for item in result)
    assert not (local_root / data['batch_name']).exists()
