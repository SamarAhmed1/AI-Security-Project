"""Private local GPT configuration and a small, explicit paid connectivity check."""
import argparse
import getpass
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from digital_bazaar_harness.openai_client import ResponsesAPI, OpenAIError, DEFAULT_MODEL

CONFIG = ROOT / '.local' / 'compose' / 'openai.env'


def prepare():
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    if not CONFIG.exists():
        CONFIG.write_text(f'OPENAI_API_KEY=\nOPENAI_MODEL={DEFAULT_MODEL}\n'
                          'OPENAI_MAX_OUTPUT_TOKENS=2048\nOPENAI_REASONING_EFFORT=low\n', encoding='utf-8')


def load():
    values = {}
    for line in CONFIG.read_text(encoding='utf-8-sig').splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            if key.startswith('OPENAI_'):
                values[key] = value.strip()
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'configure', 'check'])
    args = parser.parse_args()
    from scripts.compose_secrets import main as prepare_services
    prepare_services()
    prepare()
    if args.action == 'prepare':
        print('Private config ready: .local/compose/openai.env (ignored by Git)')
        return 0
    if args.action == 'configure':
        key = getpass.getpass('OpenAI API key (hidden; saved locally): ')
        if not key or any(char.isspace() for char in key) or any(char in key for char in "'\"$#"):
            print('Invalid key; no changes saved.', file=sys.stderr)
            return 1
        lines = CONFIG.read_text(encoding='utf-8-sig').splitlines()
        lines = [line for line in lines if not line.startswith('OPENAI_API_KEY=')]
        CONFIG.write_text('OPENAI_API_KEY=' + key + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
        print('Key saved locally. It was not sent to the API or added to Git.')
        return 0
    os.environ.update(load())
    try:
        client = ResponsesAPI()
        client.max_output_tokens = 512
        result = client.structured([{'role':'user','content':'Return ready=true.'}],
                                   {'type':'object','properties':{'ready':{'type':'boolean'}},'required':['ready']},
                                   45, 'connection_check')
        if result != {'ready': True}:
            raise OpenAIError('GPT connection check returned an unexpected result')
        print(f'GPT connection successful: {client.model}')
        return 0
    except OpenAIError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
