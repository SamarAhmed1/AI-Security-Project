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
    for name, network, url in (
        ('escrow', 'checkout', 'ESCROW_URL'),
        ('shipping', 'shipping', 'SHIPPING_URL'),
    ):
        service=config['services'][name]
        expected_networks = {network, 'checkout_portal'} if name == 'escrow' else {network}
        assert set(service['networks']) == expected_networks
        if name == 'escrow':
            assert len(service['ports']) == 1
            port = service['ports'][0]
            assert port['host_ip'] == '127.0.0.1'
            assert str(port['published']) == '8030' and port['target'] == 8080
        else:
            assert not service.get('ports')
        assert config['networks'][network]['internal'] is True
        assert {member for member, settings in config['services'].items()
                if network in settings.get('networks', {})} == {name, 'backend'}
        assert config['services']['backend']['environment'][url].startswith(f'http://{name}:')

    assert not ingestion.get('ports')
    assert ingestion['environment']['RAG_RESTRICTED_DB']=='1'
    ingestion_env = [entry['path'] for entry in ingestion['env_file']]
    assert any(path.endswith('ingestion-db.env') for path in ingestion_env)
    assert not any(path.endswith('backend.env') for path in ingestion_env)
    assert ingestion['depends_on']['ingestion-db-setup']['condition']=='service_completed_successfully'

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
