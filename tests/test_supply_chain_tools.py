"""R11: image admission is explicit and hashed installation cannot be hidden."""
from pathlib import Path
import subprocess
import sys

import pytest
import json
from datetime import date, timedelta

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


@pytest.mark.parametrize('change,allowed', [
    ({}, True),
    ({'version': 'another-model'}, False),
    ({'component': 'another-component'}, False),
    ({'provider': 'another-provider'}, False),
    ({'review_by': '2000-01-01'}, False),
])
def test_hosted_exception_is_exact_and_expires(tmp_path, monkeypatch, change, allowed):
    folder = tmp_path / 'sbom'
    folder.mkdir()
    component = {'type': 'machine-learning-model', 'bom-ref': 'model-gpt-6-luna',
        'name': 'gpt-6-luna', 'version': 'gpt-6-luna', 'supplier': {'name': 'OpenAI'},
        'properties': [{'name': 'deployment', 'value': 'hosted'}, {'name': 'pin:exception', 'value': 'HOSTED-001'}]}
    exception = {'id': 'HOSTED-001', 'component': 'model-gpt-6-luna', 'provider': 'OpenAI',
        'version': 'gpt-6-luna', 'reason': 'No published dated snapshot',
        'source': 'https://developers.openai.com/api/docs/models/gpt-6-luna',
        'approved_by': 'test owner', 'review_by': (date.today() + timedelta(days=1)).isoformat(), **change}
    (folder / 'ai-bom.cdx.json').write_text(json.dumps({'components': [component]}))
    (folder / 'model-pin-exceptions.json').write_text(json.dumps([exception]))
    monkeypatch.setattr(check_pins, 'ROOT', tmp_path)
    findings = []
    check_pins.check_ai_bom(findings)
    assert bool(findings) is not allowed


def test_hosted_alias_without_exception_is_rejected(tmp_path, monkeypatch):
    folder = tmp_path / 'sbom'
    folder.mkdir()
    (folder / 'ai-bom.cdx.json').write_text(json.dumps({'components': [
        {'type': 'machine-learning-model', 'bom-ref': 'hosted', 'name': 'alias', 'version': 'alias',
         'properties': [{'name': 'deployment', 'value': 'hosted'}]}]}))
    monkeypatch.setattr(check_pins, 'ROOT', tmp_path)
    findings = []
    check_pins.check_ai_bom(findings)
    assert len(findings) == 1
