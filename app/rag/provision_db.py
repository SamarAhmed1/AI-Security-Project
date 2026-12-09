"""Provision the restricted ingestion login on the migrated Compose database."""
from os import environ
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ..database import engine


def main():
    password = environ['RAG_INGESTION_DB_PASSWORD']
    if not re.fullmatch(r'[a-f0-9]{48}', password):
        raise RuntimeError('Invalid ingestion database password format')
    with engine.begin() as db:
        if db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='bazaar_ingestion'")) is None:
            db.execute(text('CREATE ROLE bazaar_ingestion'))
        # The bootstrap input is generated hex and validated above. PostgreSQL
        # role DDL does not accept server-side bind parameters for passwords.
        try:
            db.exec_driver_sql(
                "ALTER ROLE bazaar_ingestion LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                f"NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD '{password}'",
            )
        except SQLAlchemyError:
            raise RuntimeError('Could not set restricted ingestion credentials') from None
        for statement in (
            'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bazaar_ingestion',
            'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM bazaar_ingestion',
            'GRANT USAGE ON SCHEMA public TO bazaar_ingestion',
            'GRANT SELECT ON public.listing_public, public.marketplace_policies TO bazaar_ingestion',
            'GRANT SELECT, INSERT, DELETE ON public.rag_chunks TO bazaar_ingestion',
            'GRANT USAGE ON SEQUENCE public.rag_chunks_id_seq TO bazaar_ingestion',
            'GRANT SELECT, DELETE ON public.rag_ingestion_jobs TO bazaar_ingestion',
            'GRANT UPDATE (attempts, available_at) ON public.rag_ingestion_jobs TO bazaar_ingestion',
        ):
            db.execute(text(statement))

        db.execute(text("""
            CREATE OR REPLACE FUNCTION public.bazaar_ingestion_lock() RETURNS void
            LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
            AS $$ SELECT 1 FROM public.settings WHERE id=1 FOR UPDATE $$;
        """))
        db.execute(text("""
            CREATE OR REPLACE FUNCTION public.bazaar_ingestion_event(kind text, details jsonb) RETURNS void
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
            AS $$
            BEGIN
              IF kind IS NULL OR kind NOT IN ('rag_chunk_flagged', 'rag_listing_removed',
                  'rag_listing_ingested', 'rag_photo_ingested', 'rag_policy_ingested') THEN
                RAISE EXCEPTION 'Invalid ingestion audit event';
              END IF;
              PERFORM public.bazaar_append_audit(kind,
                  details || jsonb_build_object('actor', jsonb_build_object('kind', 'ingestion_worker')));
            END $$;
        """))
        db.execute(text("""
            CREATE OR REPLACE FUNCTION public.bazaar_ingestion_notice(target_listing integer) RETURNS void
            LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
            AS $$
              INSERT INTO public.security_notices(user_id,listing_id,message,created_at)
              SELECT seller_id,id,'Part of your listing was held for review and is not shown to the negotiation agent.',
                     CURRENT_TIMESTAMP
              FROM public.listing_public WHERE id=target_listing
            $$;
        """))
        for signature in (
            'bazaar_ingestion_lock()', 'bazaar_ingestion_event(text,jsonb)', 'bazaar_ingestion_notice(integer)',
        ):
            db.execute(text(f'REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC'))
            db.execute(text(f'GRANT EXECUTE ON FUNCTION public.{signature} TO bazaar_ingestion'))
    print('Restricted ingestion database role provisioned.')


if __name__ == '__main__':
    main()
