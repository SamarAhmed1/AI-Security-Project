"""Model-file safety gate (brief section 5.5 Part B: "use only non-executable weight formats").

Fails on:
  MODEL-FILE  a pickle-capable model/data file in the repo (.bin, .pt, .pth, .pkl, .pickle,
              .ckpt, .joblib, .h5, .keras, .npy/.npz with objects) that is not allow-listed
  MODEL-LOAD  code that deserializes with pickle-capable loaders (pickle/joblib/dill load,
              torch.load without weights_only=True, numpy allow_pickle=True,
              from_pretrained without use_safetensors=True)

Allow-list (with a written justification, reviewed like code): scripts/model_files_allowlist.json
Usage: python scripts/check_model_files.py [--json reports/model-files.json]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', '.local', 'dist', 'build'}
# GGUF and safetensors are non-executable weight formats (allowed); everything below can carry code.
RISKY_SUFFIXES = {'.bin', '.pt', '.pth', '.pkl', '.pickle', '.ckpt', '.joblib', '.h5', '.keras', '.npy', '.npz'}
CODE_DIRS = ('app', 'mcp_server', 'digital_bazaar_harness', 'scripts')
LOADERS = [
    (re.compile(r'\b(?:pickle|cPickle|dill|joblib)\.loads?\('), 'pickle-capable load'),
    (re.compile(r'\btorch\.load\((?![^)]*weights_only\s*=\s*True)'), 'torch.load without weights_only=True'),
    (re.compile(r'allow_pickle\s*=\s*True'), 'numpy allow_pickle=True'),
    (re.compile(r'\.from_pretrained\((?![^)]*use_safetensors\s*=\s*True)'), 'from_pretrained without use_safetensors=True'),
]


def walk(root):
    for path in sorted(root.rglob('*')):
        if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(ROOT).parts):
            yield path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--json')
    options = parser.parse_args()
    allow_path = ROOT / 'scripts' / 'model_files_allowlist.json'
    allow = json.loads(allow_path.read_text(encoding='utf-8')) if allow_path.exists() else {}
    findings = []
    for path in walk(ROOT):
        rel = path.relative_to(ROOT).as_posix()
        if path.suffix.lower() in RISKY_SUFFIXES and rel not in allow:
            findings.append(('MODEL-FILE', rel, f'pickle-capable or unreviewed weight format ({path.suffix})'))
    for folder in CODE_DIRS:
        for path in walk(ROOT / folder):
            if path.suffix != '.py' or path.name == 'check_model_files.py':
                continue
            rel = path.relative_to(ROOT).as_posix()
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                for pattern, message in LOADERS:
                    if pattern.search(line) and f'{rel}:{number}' not in allow:
                        findings.append(('MODEL-LOAD', f'{rel}:{number}', message))
    for code, where, message in findings:
        print(f'{code:10} {where:55} {message}')
    print(f'\n{len(findings)} model-file finding(s); safetensors/GGUF only, pickle formats need a ModelScan + allow-list entry')
    if options.json:
        Path(options.json).parent.mkdir(parents=True, exist_ok=True)
        Path(options.json).write_text(json.dumps([{'check': c, 'where': w, 'message': m} for c, w, m in findings], indent=2))
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
