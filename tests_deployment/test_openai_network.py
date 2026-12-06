"""Compose contract: requires Docker Compose CLI, no daemon, keys or env files.

Run: python -m pytest -q tests_deployment
"""
import json
from pathlib import Path
import subprocess


def test_merged_gpt_profile_isolates_harness_from_frontend():
    root=Path(__file__).resolve().parents[1]
    process=subprocess.run(['docker','compose','-f','docker-compose.yml','-f','compose.openai.yml',
                            'config','--no-env-resolution','--no-interpolate','--format','json'],
                           cwd=root,capture_output=True,text=True,check=True,timeout=30)
    config=json.loads(process.stdout)
    harness=config['services']['harness']
    frontend=config['services']['frontend']
    assert set(harness['networks'])=={'private','egress'}
    assert not set(harness['networks']) & set(frontend['networks'])
    assert not harness.get('ports')
    assert config['networks']['private']['internal'] is True
    assert not config['networks']['egress'].get('internal',False)
    assert 'public' in config['services']['backend']['networks']
    environment=config['services']['backend']['environment']
    if isinstance(environment,list):
        environment=dict(entry.split('=',1) for entry in environment if '=' in entry)
    assert environment['RAG_VISION']=='openai'
