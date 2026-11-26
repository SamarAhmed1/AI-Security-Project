"""Manage only this project's local PostgreSQL cluster, not the Windows service."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / '.local' / 'postgres'
DATA = LOCAL / 'data'
PORT = 55432


def executable(name):
    found = shutil.which(name)
    if found:
        return found
    candidates = sorted(Path('C:/Program Files/PostgreSQL').glob(f'*/bin/{name}.exe'))
    if not candidates:
        raise RuntimeError('Install PostgreSQL and add its bin directory to PATH.')
    return str(candidates[-1])


def run(name, *args, check=True):
    # On Windows a detached server may retain inherited pipe handles, keeping
    # communicate() blocked after pg_ctl exits. The server has its own log.
    starting = name == 'pg_ctl' and 'start' in args
    result = subprocess.run(
        [executable(name), *map(str, args)],
        stdout=subprocess.DEVNULL if starting else subprocess.PIPE,
        stderr=subprocess.DEVNULL if starting else subprocess.PIPE,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if check and result.returncode:
        raise RuntimeError(f'{name} failed:\n{result.stdout or ""}\n{result.stderr or "See .local/postgres/server.log"}')
    return result


def start():
    if not (DATA / 'PG_VERSION').exists():
        raise RuntimeError('Run .\\scripts\\postgres.ps1 setup first.')
    if run('pg_ctl', '-D', DATA, 'status', check=False).returncode:
        run('pg_ctl', '-D', DATA, '-l', LOCAL / 'server.log',
            '-o', f'-h 127.0.0.1 -p {PORT}', '-w', 'start')
    print(f'Project PostgreSQL is running on 127.0.0.1:{PORT}.')


def setup():
    LOCAL.mkdir(parents=True, exist_ok=True)
    credentials_file = LOCAL / 'credentials.json'
    if credentials_file.exists():
        credentials = json.loads(credentials_file.read_text())
    else:
        credentials = {'admin_password': secrets.token_hex(24),
                       'app_password': secrets.token_hex(24)}
        credentials_file.write_text(json.dumps(credentials), encoding='utf-8')
    if not (DATA / 'PG_VERSION').exists():
        password_file = LOCAL / '.init-password'
        try:
            password_file.write_text(credentials['admin_password'] + '\n', encoding='utf-8')
            run('initdb', '-D', DATA, '-U', 'bazaar_admin', '-A', 'scram-sha-256',
                '--pwfile', password_file, '--encoding=UTF8', '--locale=C')
        finally:
            password_file.unlink(missing_ok=True)
    start()
    with psycopg.connect(host='127.0.0.1', port=PORT, dbname='postgres',
                         user='bazaar_admin', password=credentials['admin_password'],
                         autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'bazaar_app'").fetchone():
            conn.execute(sql.SQL('CREATE ROLE bazaar_app LOGIN PASSWORD {}').format(
                sql.Literal(credentials['app_password'])))
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'digital_bazaar'").fetchone():
            conn.execute('CREATE DATABASE digital_bazaar OWNER bazaar_app')
    env_file = ROOT / '.env'
    url = f"postgresql+psycopg://bazaar_app:{credentials['app_password']}@127.0.0.1:{PORT}/digital_bazaar"
    if not env_file.exists():
        env_file.write_text(f'# Generated local development database\nDATABASE_URL={url}\n', encoding='utf-8')
    else:
        from dotenv import dotenv_values
        if dotenv_values(env_file).get('DATABASE_URL') != url:
            raise RuntimeError('Existing .env was preserved. Configure DATABASE_URL for the project cluster before starting the API.')
    print('Database digital_bazaar is ready. The API loads its connection from .env.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['setup', 'start', 'stop', 'status'])
    action = parser.parse_args().action
    try:
        if action == 'setup':
            setup()
        elif action == 'start':
            start()
        elif action == 'stop':
            run('pg_ctl', '-D', DATA, '-m', 'fast', '-w', 'stop')
            print('Project PostgreSQL stopped.')
        else:
            result = run('pg_ctl', '-D', DATA, 'status', check=False)
            print(result.stdout or 'Project PostgreSQL is not running.')
            sys.exit(result.returncode)
    except (RuntimeError, psycopg.Error) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
