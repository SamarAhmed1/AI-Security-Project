"""Supply-chain pinning gate (R11, brief section 5.5 Part B).

Fails when something we build or run is not pinned to an immutable reference:
  PIN-IMG    Dockerfile FROM / compose image without an @sha256 digest
  PIN-ARG    Dockerfile FROM ${ARG} whose ARG has no pinned default
  PIN-ACT    GitHub Action not pinned to a full 40-character commit SHA
  PIN-REQ    Python requirement not pinned with == (or URL/VCS dependency)
  PIN-HASH   Python requirements file installed in an image without --hash entries
  PIN-MODEL  Offline model missing version/hash; hosted model missing snapshot or approved exception

Usage: python scripts/check_pins.py [--json reports/pins.json]
Exit code 1 if any finding, so CI turns red until the finding is remediated.
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', '.local', 'dist', 'build'}
DIGEST = re.compile(r'@sha256:[0-9a-f]{64}\b')
SHA40 = re.compile(r'^[0-9a-f]{40}$')


def files(pattern):
    for path in sorted(ROOT.rglob(pattern)):
        if not SKIP_DIRS.intersection(path.relative_to(ROOT).parts):
            yield path


def rel(path):
    return path.relative_to(ROOT).as_posix()


def check_dockerfiles(findings):
    for path in files('Dockerfile*'):
        args = {}
        for number, raw in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            line = raw.strip()
            match = re.match(r'(?i)^ARG\s+([A-Za-z_][A-Za-z0-9_]*)(?:=(\S+))?', line)
            if match:
                args[match.group(1)] = match.group(2)
                continue
            match = re.match(r'(?i)^FROM\s+(?:--platform=\S+\s+)?(\S+)', line)
            if not match:
                continue
            image = match.group(1)
            ref = re.fullmatch(r'\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?', image)
            if ref:
                default = args.get(ref.group(1))
                if not default:
                    findings.append(('PIN-ARG', f'{rel(path)}:{number}', f'FROM ${{{ref.group(1)}}} has no default image'))
                    continue
                image = default
            if image.lower() == 'scratch' or re.fullmatch(r'[a-z0-9_-]+', image) and image in stage_names(path):
                continue
            if not DIGEST.search(image):
                findings.append(('PIN-IMG', f'{rel(path)}:{number}', f'base image not pinned by digest: {image}'))


def stage_names(path):
    return {m.group(1) for m in re.finditer(r'(?im)^FROM\s+\S+\s+AS\s+(\S+)', path.read_text(encoding='utf-8'))}


def check_compose(findings):
    for path in list(files('docker-compose*.yml')) + list(files('compose*.yml')):
        if path.name == 'docker-compose.override.yml':
            continue  # machine-local, never committed
        for number, raw in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            match = re.match(r'^\s*image:\s*["\']?([^"\'\s#]+)', raw)
            if match and not DIGEST.search(match.group(1)):
                findings.append(('PIN-IMG', f'{rel(path)}:{number}', f'compose image not pinned by digest: {match.group(1)}'))
            match = re.match(r'^\s*PYTHON_IMAGE:\s*["\']?([^"\'\s#]+)', raw)
            if match and not DIGEST.search(match.group(1)):
                findings.append(('PIN-IMG', f'{rel(path)}:{number}', f'build arg image not pinned by digest: {match.group(1)}'))


def check_actions(findings):
    for path in list(files('*.yml')) + list(files('*.yaml')):
        parts = path.relative_to(ROOT).parts
        if parts[:2] != ('.github', 'workflows'):
            continue
        for number, raw in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            match = re.match(r'^\s*-?\s*uses:\s*["\']?([^"\'\s#]+)', raw)
            if not match or match.group(1).startswith(('./', 'docker://')):
                continue
            ref = match.group(1).rsplit('@', 1)
            if len(ref) != 2 or not SHA40.match(ref[1]):
                findings.append(('PIN-ACT', f'{rel(path)}:{number}', f'action not pinned to a commit SHA: {match.group(1)}'))


def installed_requirement_files():
    """Requirement files that a Dockerfile installs (these must be hashed)."""
    found = set()
    for path in files('Dockerfile*'):
        text = path.read_text(encoding='utf-8')
        for name in re.findall(r'-r\s+([^\s;&|]+)', text):
            found.add(name)
    return found


def check_requirements(findings):
    installed = installed_requirement_files()
    for path in list(files('requirements*.txt')) + list(files('requirements*.lock')):
        lines = path.read_text(encoding='utf-8').splitlines()
        hashed = any('--hash=sha256:' in line for line in lines)
        for number, raw in enumerate(lines, 1):
            line = raw.split('#', 1)[0].strip().rstrip('\\').strip()
            if not line or line.startswith(('-', '--')):
                continue
            if '://' in line or line.startswith(('git+', '.', '/')):
                findings.append(('PIN-REQ', f'{rel(path)}:{number}', f'URL/VCS/path dependency: {line}'))
            elif '==' not in line:
                findings.append(('PIN-REQ', f'{rel(path)}:{number}', f'not pinned with ==: {line}'))
        if not hashed and (path.name in installed or rel(path) in installed):
            findings.append(('PIN-HASH', rel(path), 'installed in an image without --hash entries (pip --require-hashes)'))


def check_ai_bom(findings):
    path = ROOT / 'sbom' / 'ai-bom.cdx.json'
    if not path.exists():
        findings.append(('PIN-MODEL', 'sbom/ai-bom.cdx.json', 'AI-BOM missing'))
        return
    bom = json.loads(path.read_text(encoding='utf-8'))
    for component in bom.get('components', []):
        if component.get('type') != 'machine-learning-model':
            continue
        properties = {p['name']: p['value'] for p in component.get('properties', [])}
        if properties.get('deployment') == 'hosted':
            version = component.get('version', '')
            if re.fullmatch(r'.+-\d{4}-\d{2}-\d{2}', version):
                continue
            exception_path = ROOT / 'sbom' / 'model-pin-exceptions.json'
            exceptions = json.loads(exception_path.read_text()) if exception_path.exists() else []
            approved = any(e.get('id') == properties.get('pin:exception')
                and e.get('component') == component.get('bom-ref')
                and e.get('version') == version
                and e.get('provider') == component.get('supplier', {}).get('name')
                and e.get('reason') and e.get('source', '').startswith('https://developers.openai.com/')
                and e.get('approved_by') and date.fromisoformat(e['review_by']) >= date.today()
                for e in exceptions)
            if not approved:
                findings.append(('PIN-MODEL', f"sbom/ai-bom.cdx.json:{component.get('bom-ref')}",
                                 'hosted model needs a dated snapshot or an exact, unexpired approved exception'))
            else:
                print(f"PIN-EXEMPT {component['bom-ref']}: {properties['pin:exception']} (documented hosted alias; not immutable)")
            continue
        hashes = [h.get('content', '') for h in component.get('hashes', [])]
        if not component.get('version') or not any(re.fullmatch(r'[0-9a-f]{64}', h) for h in hashes):
            findings.append(('PIN-MODEL', f"sbom/ai-bom.cdx.json:{component.get('bom-ref')}",
                             f"model {component.get('name')} has no exact version + SHA-256"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--json', help='write findings to this file')
    options = parser.parse_args()
    findings = []
    for check in (check_dockerfiles, check_compose, check_actions, check_requirements, check_ai_bom):
        check(findings)
    for code, where, message in findings:
        print(f'{code:10} {where:55} {message}')
    print(f'\n{len(findings)} pinning finding(s)')
    if options.json:
        Path(options.json).parent.mkdir(parents=True, exist_ok=True)
        Path(options.json).write_text(json.dumps([{'check': c, 'where': w, 'message': m} for c, w, m in findings], indent=2))
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
