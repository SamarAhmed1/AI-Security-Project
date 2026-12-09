"""Read-only deployment verification, run inside the ingestion container."""
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ..database import engine

# Zero-row statements verify database enforcement without touching user data.
FORBIDDEN = {
    'read private seller rules': 'SELECT reserve_cents FROM public.seller_rules WHERE false',
    'read user credentials': 'SELECT password_hash FROM public.users WHERE false',
    'update listing stock': 'UPDATE public.listings SET stock=0 WHERE false',
    'update private reserve': 'UPDATE public.seller_rules SET reserve_cents=0 WHERE false',
    'alter audit history': "UPDATE public.events SET kind='replaced' WHERE false",
    'modify pause state': 'UPDATE public.settings SET agent_paused=true WHERE false',
}


def main():
    with engine.connect() as db:
        if db.scalar(text('SELECT current_user')) != 'bazaar_ingestion':
            raise RuntimeError('Verification requires the restricted ingestion login')
        db.execute(text('SELECT id FROM public.listing_public LIMIT 1'))
        db.execute(text('SELECT id FROM public.marketplace_policies LIMIT 1'))
        if not db.scalar(text("SELECT has_table_privilege(current_user, 'public.rag_chunks', 'INSERT')")):
            raise RuntimeError('Ingestion cannot write RAG chunks')
        print('Allowed: public listing and marketplace policy reads, RAG chunk insertion.')

    for name, statement in FORBIDDEN.items():
        with engine.connect() as db:
            try:
                db.execute(text(statement))
            except DBAPIError as exc:
                if getattr(exc.orig, 'sqlstate', None) != '42501':
                    raise
                print(f'Denied by PostgreSQL: {name}')
            else:
                raise RuntimeError(f'Unexpectedly permitted: {name}')


if __name__ == '__main__':
    main()
