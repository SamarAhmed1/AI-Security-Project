"""R11: image admission is explicit and hashed installation cannot be hidden."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

import pytest

from scripts import check_pins, pin_images


def setup_images(tmp_path, monkeypatch, text):
    path = tmp_path / 'Dockerfile'
    path.write_text(text)
    monkeypatch.setattr(pin_images, 'ROOT', tmp_path)
    monkeypatch.setattr(pin_images, 'FILES', ['Dockerfile'])
    return path


@pytest.mark.parametrize('tag', ['latest', 'stable', '0.1;echo unexpected', '0.1\nFROM other'])
def test_image_pinning_refuses_non_release_tags(tmp_path, monkeypatch, tag):
    path = setup_images(tmp_path, monkeypatch, 'FROM ollama/ollama:latest\n')
    monkeypatch.setattr(sys, 'argv', ['pin_images.py', '--ollama-tag', tag, '--write'])
    monkeypatch.setattr(pin_images, 'resolve', lambda ref: pytest.fail('Rejected tags must not reach a registry'))
    assert pin_images.main() == 2
    assert path.read_text() == 'FROM ollama/ollama:latest\n'


def test_image_pinning_preserves_existing_digest(tmp_path, monkeypatch):
    original = 'FROM ollama/ollama:latest@sha256:' + 'a' * 64 + '\n'
    path = setup_images(tmp_path, monkeypatch, original)
    monkeypatch.setattr(sys, 'argv', ['pin_images.py', '--ollama-tag', '0.13.5', '--write'])
    monkeypatch.setattr(pin_images, 'resolve', lambda ref: pytest.fail('Existing pins must not be relabelled'))
    assert pin_images.main() == 0
    assert path.read_text() == original


def test_image_pinning_dry_run_and_write(tmp_path, monkeypatch):
    original = 'FROM ollama/ollama:latest\nFROM python:3.13-slim\n'
    path = setup_images(tmp_path, monkeypatch, original)
    monkeypatch.setattr(pin_images, 'resolve', lambda ref: 'sha256:' + 'b' * 64)
    monkeypatch.setattr(sys, 'argv', ['pin_images.py', '--ollama-tag', '0.13.5'])
    assert pin_images.main() == 0 and path.read_text() == original
    monkeypatch.setattr(sys, 'argv', ['pin_images.py', '--ollama-tag', '0.13.5', '--write'])
    assert pin_images.main() == 0
    assert 'ollama/ollama:0.13.5@sha256:' in path.read_text()
    assert path.read_text().count('@sha256:') == 2


@pytest.mark.parametrize('digest', ['', 'a' * 12, 'a-' * 32])
def test_image_pinning_rejects_malformed_existing_digest(tmp_path, monkeypatch, digest):
    original = 'FROM python:3.13-slim@sha256:' + digest + '\n'
    path = setup_images(tmp_path, monkeypatch, original)
    monkeypatch.setattr(sys, 'argv', ['pin_images.py', '--write'])
    assert pin_images.main() == 2
    assert path.read_text() == original


def test_registry_failure_does_not_partially_rewrite_files(tmp_path, monkeypatch):
    original = 'FROM node:22-slim\nFROM python:3.13-slim\n'
    path = setup_images(tmp_path, monkeypatch, original)
    def resolve(ref):
        if ref.startswith('python:'):
            raise subprocess.CalledProcessError(1, ['docker'])
        return 'sha256:' + 'b' * 64
    monkeypatch.setattr(pin_images, 'resolve', resolve)
    monkeypatch.setattr(sys, 'argv', ['pin_images.py', '--write'])
    with pytest.raises(subprocess.CalledProcessError):
        pin_images.main()
    assert path.read_text() == original


def test_backend_lockfiles_remain_visible_to_pinning_gate():
    installed = check_pins.installed_requirement_files()
    assert {'requirements.lock', 'requirements-rag.lock', 'mcp_server/requirements.lock'} <= installed
    assert not any('$' in value for value in installed)


@pytest.mark.parametrize('listing,expected_model,expected_id,pull_status,success', [
    ('qwen3:8b 500a1f067a9f 5GB', 'qwen3:8b', '500a1f067a9f', '0', True),
    ('qwen3:8b wrong 5GB', 'qwen3:8b', '500a1f067a9f', '0', False),
    ('other 500a1f067a9f 5GB', 'qwen3:8b|other', '500a1f067a9f', '0', False),
    ('qwen3:8b 500a1f067a9f 5GB', 'qwen3:8b', '500a1f067a9f', '1', False),
])
def test_compose_model_guard_uses_literal_identity(listing, expected_model, expected_id, pull_status, success):
    shell = shutil.which('sh')
    if shell is None:
        candidate = Path('C:/Program Files/Git/bin/bash.exe')
        shell = str(candidate) if candidate.exists() else None
    if shell is None:
        pytest.skip('POSIX shell required for the Compose init command')
    source = (Path(__file__).resolve().parents[1] / 'docker-compose.yml').read_text()
    block = source.split('  ollama-pull:', 1)[1].split('\n  frontend:', 1)[0]
    # Compose's >- scalar folds these equally indented lines into one command.
    command = ' '.join(textwrap.dedent(block.split('    command:\n      - >-\n', 1)[1]).splitlines()).replace('$$', '$')
    stub = '''
ollama() {
    case "$1" in
        serve) return 0 ;;
        pull) return "$PULL_STATUS" ;;
        list) printf '%s\\n' "$MODEL_LIST" ;;
    esac
}
sleep() { :; }
'''
    environment = {**os.environ, 'MODEL_LIST': listing, 'EXPECTED_OLLAMA_MODEL': expected_model,
                   'EXPECTED_OLLAMA_MODEL_ID': expected_id, 'PULL_STATUS': pull_status}
    result = subprocess.run([shell, '-c', stub + command], env=environment, capture_output=True, timeout=10)
    assert result.returncode == (0 if success else 1), result.stderr.decode(errors='replace')
