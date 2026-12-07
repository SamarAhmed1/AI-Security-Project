"""Pin every container image to an immutable digest (R11, brief section 5.5 Part B3).

A tag like `python:3.13-slim` can point to different contents tomorrow; a digest
(`python:3.13-slim@sha256:...`) always means exactly the same bytes. This script looks up the
current digest of each image the project uses and rewrites the references in place.

Run it on a machine with Docker (the lab PC); the registry must be reachable:

    python scripts/pin_images.py --ollama-tag 0.13.5          # dry run: shows what would change
    python scripts/pin_images.py --ollama-tag 0.13.5 --write  # rewrites the files
    python scripts/check_pins.py                               # PIN-IMG findings should be gone

`ollama/ollama:latest` is refused on purpose: choose a real release tag (check the Ollama
releases page, and that the version runs qwen3) and pass it with --ollama-tag.
Re-run the script whenever you deliberately upgrade a base image, and review the diff.
Existing digest pins are preserved. To upgrade one, first review/edit its tag and
remove its old digest; the tool never relabels an existing digest as a new version.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ['Dockerfile', 'mcp_server/Dockerfile', 'frontend/Dockerfile', 'digital_bazaar_harness/Dockerfile',
         'docker/Dockerfile.postgres', 'docker-compose.yml', '.github/workflows/security-ci.yml']
# Every third-party image we build from or run. Add new ones here (after the admission check).
IMAGE = re.compile(r'(?<![\w./-])((?:python|node|nginx|postgres|ollama/ollama):[A-Za-z0-9._-]+)(@sha256:[A-Za-z0-9_-]*)?(?![\w.@-])')
RELEASE = re.compile(r'\d+\.\d+\.\d+(?:[-.][A-Za-z0-9][A-Za-z0-9_.-]*)?')


def resolve(ref: str) -> str:
    """Digest of the multi-platform index (what `docker pull ref` would fetch)."""
    out = subprocess.run(['docker', 'buildx', 'imagetools', 'inspect', ref, '--format', '{{json .Manifest}}'],
                         check=True, capture_output=True, text=True, timeout=90).stdout
    digest = json.loads(out)['digest']
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError(f'unexpected digest for {ref}: {digest}')
    return digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true', help='rewrite files (default: dry run)')
    parser.add_argument('--ollama-tag', help='release tag to use instead of ollama/ollama:latest')
    options = parser.parse_args()

    if options.ollama_tag and not RELEASE.fullmatch(options.ollama_tag):
        print('--ollama-tag must be a fixed release version, not latest or a floating alias', file=sys.stderr)
        return 2

    texts = {name: (ROOT / name).read_text(encoding='utf-8') for name in FILES if (ROOT / name).exists()}
    for text in texts.values():
        if any(match.group(2) and not re.fullmatch(r'@sha256:[0-9a-f]{64}', match.group(2)) for match in IMAGE.finditer(text)):
            print('Malformed existing image digest; review the reference before pinning', file=sys.stderr)
            return 2
    if any(match.group(1) == 'ollama/ollama:latest' and not match.group(2)
           for text in texts.values() for match in IMAGE.finditer(text)):
        if not options.ollama_tag:
            print('ollama/ollama:latest is not pinnable: pass --ollama-tag <release>', file=sys.stderr)
            return 2
        texts = {name: IMAGE.sub(lambda match: f'ollama/ollama:{options.ollama_tag}'
                                 if match.group(1) == 'ollama/ollama:latest' and not match.group(2)
                                 else match.group(0), text) for name, text in texts.items()}

    refs = sorted({match.group(1) for text in texts.values() for match in IMAGE.finditer(text) if not match.group(2)})
    if not refs:
        print('Nothing to pin: every image already has a digest.')
        return 0
    pinned = {}
    for ref in refs:
        pinned[ref] = f'{ref}@{resolve(ref)}'
        print(f'{ref:32} -> {pinned[ref]}')

    for name, text in texts.items():
        new = IMAGE.sub(lambda match: match.group(0) if match.group(2) else pinned[match.group(1)], text)
        if new != (ROOT / name).read_text(encoding='utf-8'):
            print(f'{"rewrite" if options.write else "would rewrite"}: {name}')
            if options.write:
                (ROOT / name).write_text(new, encoding='utf-8')
    if not options.write:
        print('\nDry run. Re-run with --write to apply, then review `git diff`.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
