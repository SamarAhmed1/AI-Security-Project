"""Create service keys and env files for docker compose (run once, any Python 3).

Writes into .local/compose/ (git-ignored):
  agent-secrets.json  backend's own key file (harness_key, mcp_key, signing_key, confirmation_key)
  db.env, backend.env, mcp.env, harness.env   each service gets only the keys it needs

Key separation (M1 R6 / C-12):
  harness -> backend   harness_key         (harness.env, backend)
  MCP     -> backend   mcp_key             (mcp.env, backend)
  harness -> MCP       a third, separate key (harness.env + mcp.env), never known to the backend
  signing / confirmation keys never leave the backend.

Existing files are kept, so re-running is safe. Delete .local/compose/ to rotate everything.
"""
import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / '.local' / 'compose'


def write_once(name, text):
    path = OUT / name
    if path.exists():
        return False
    path.write_text(text, encoding='utf-8')
    return True


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    keys_path = OUT / 'agent-secrets.json'
    if not keys_path.exists():
        keys_path.write_text(json.dumps({
            **{name: secrets.token_urlsafe(48) for name in ('harness_key', 'mcp_key', 'signing_key', 'confirmation_key')},
            'created_at': datetime.now(timezone.utc).isoformat()}, indent=2), encoding='utf-8')
    keys = json.loads(keys_path.read_text(encoding='utf-8'))
    db_password = secrets.token_hex(24)
    harness_to_mcp = secrets.token_urlsafe(48)
    existing = OUT / 'mcp.env'
    if existing.exists():  # keep harness->MCP key consistent between the two files
        for line in existing.read_text(encoding='utf-8').splitlines():
            if line.startswith('MCP_SERVICE_KEY='):
                harness_to_mcp = line.split('=', 1)[1]
    db_env = OUT / 'db.env'
    if db_env.exists():
        for line in db_env.read_text(encoding='utf-8').splitlines():
            if line.startswith('POSTGRES_PASSWORD='):
                db_password = line.split('=', 1)[1]

    write_once('db.env', f'POSTGRES_USER=bazaar_app\nPOSTGRES_PASSWORD={db_password}\nPOSTGRES_DB=digital_bazaar\n')
    ingestion_password = secrets.token_hex(24)
    write_once('ingestion-db.env',
               f'RAG_INGESTION_DB_PASSWORD={ingestion_password}\n'
               f'DATABASE_URL=postgresql+psycopg://bazaar_ingestion:{ingestion_password}@db:5432/digital_bazaar\n')
    write_once('checkout.env', f'CHECKOUT_SERVICE_KEY={secrets.token_urlsafe(48)}\n')
    write_once('rag-worker.env', f'RAG_WORKER_KEY={secrets.token_urlsafe(48)}\n')
    write_once('backend.env', f'DATABASE_URL=postgresql+psycopg://bazaar_app:{db_password}@db:5432/digital_bazaar\n')
    write_once('mcp.env', f"MCP_SERVICE_KEY={harness_to_mcp}\nBACKEND_MCP_KEY={keys['mcp_key']}\n")
    write_once('harness.env', f"HARNESS_SERVICE_KEY={keys['harness_key']}\nMCP_SERVICE_KEY={harness_to_mcp}\n")
    print(f'Compose secrets ready in {OUT.relative_to(ROOT)} (git-ignored). Next: docker compose up --build')


if __name__ == '__main__':
    main()
