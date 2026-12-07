"""Compose contract: requires Docker Compose CLI, no daemon, keys or env files.

Run: python -m pytest -q tests_deployment
"""
import json
from pathlib import Path
import subprocess


def test_default_gpt_stack_isolates_harness_from_frontend():
    root=Path(__file__).resolve().parents[1]
    process=subprocess.run(['docker','compose','-f','docker-compose.yml',
                            'config','--no-env-resolution','--no-interpolate','--format','json'],
                           cwd=root,capture_output=True,text=True,check=True,timeout=30)
    config=json.loads(process.stdout)
    harness=config['services']['harness']
    frontend=config['services']['frontend']
    ingestion=config['services']['ingestion']
    assert not ingestion.get('ports')
    assert not set(ingestion['networks']) & set(frontend['networks'])
    assert config['networks']['rag_ingress']['internal'] is True
    assert config['networks']['rag_db']['internal'] is True
    assert ingestion['environment']['RAG_EXTRACTOR']=='openai'
    assert ingestion['environment']['RAG_VISION']=='openai'
    assert config['services']['backend']['environment']['RAG_WORKER_URL']=='http://ingestion:8000'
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
    assert environment['RAG_EXTRACTOR']=='openai'
    assert harness['environment']['MODEL_PROVIDER']=='openai'
    assert 'ollama' not in config['services']
    assert 'ollama-pull' not in config['services']
    for name in ('backend','harness','ingestion'):
        assert any(entry['path'].endswith('openai.env') for entry in config['services'][name]['env_file'])
    for name in ('frontend','mcp','db'):
        assert not any(entry['path'].endswith('openai.env') for entry in config['services'][name].get('env_file',[]))
