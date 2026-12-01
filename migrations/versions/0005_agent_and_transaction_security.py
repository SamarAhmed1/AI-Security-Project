"""Agent capabilities, transaction controls and database-guarded audit history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import hashlib
import json
import secrets
from datetime import datetime, timezone

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def initialize_history():
    connection = op.get_bind()
    for deal in connection.execute(sa.text('SELECT id,created_at FROM deals WHERE business_day IS NULL')).mappings():
        stamp=deal['created_at']
        if isinstance(stamp,str): stamp=datetime.fromisoformat(stamp)
        if stamp.tzinfo is None: stamp=stamp.replace(tzinfo=timezone.utc)
        connection.execute(sa.text('UPDATE deals SET business_day=:day WHERE id=:id'),
                           {'day':stamp.astimezone(timezone.utc).date(),'id':deal['id']})
    previous = '0' * 64
    for entry in connection.execute(sa.text('SELECT id,kind,details,created_at FROM events ORDER BY id')).mappings():
        details = entry['details']
        if isinstance(details, str):
            details = json.loads(details)
        payload = json.dumps({'kind': entry['kind'], 'details': details, 'time': str(entry['created_at'])},
                             sort_keys=True, separators=(',', ':'))
        digest = hashlib.sha256((previous + payload).encode()).hexdigest()
        connection.execute(sa.text('UPDATE events SET previous_hash=:previous, entry_hash=:digest, payload=:payload WHERE id=:id'),
                           dict(previous=previous, digest=digest, payload=payload, id=entry['id']))
        previous = digest
    connection.execute(sa.text('UPDATE settings SET audit_head=:head, ledger_key=:key'),
                       {'head': previous, 'key': secrets.token_hex(32)})


def install_guards():
    op.execute('CREATE VIEW listing_public AS SELECT id,seller_id,title,description,faq,price_cents,stock,status,version,created_at FROM listings')
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('''CREATE FUNCTION bazaar_hmac(data text, secret text) RETURNS text LANGUAGE plpgsql AS $$
        DECLARE k bytea := convert_to(secret,'UTF8'); i bytea := decode(repeat('36',64),'hex');
                o bytea := decode(repeat('5c',64),'hex'); j integer;
        BEGIN
          IF length(k)>64 THEN k:=sha256(k); END IF;
          k:=k || decode(repeat('00',64-length(k)),'hex');
          FOR j IN 0..63 LOOP
            i:=set_byte(i,j,get_byte(i,j)#get_byte(k,j));
            o:=set_byte(o,j,get_byte(o,j)#get_byte(k,j));
          END LOOP;
          RETURN encode(sha256(o || sha256(i || convert_to(data,'UTF8'))),'hex');
        END $$''')
        op.execute('''CREATE FUNCTION bazaar_append_audit(k text,d jsonb) RETURNS void LANGUAGE plpgsql AS $$
        DECLARE prev text; body text; digest text; stamp timestamptz:=clock_timestamp();
        BEGIN
          SELECT audit_head INTO STRICT prev FROM settings WHERE id=1 FOR UPDATE;
          body:=jsonb_build_object('kind',k,'details',d,'time',stamp)::text;
          digest:=encode(sha256(convert_to(prev||body,'UTF8')),'hex');
          INSERT INTO events(kind,details,created_at,previous_hash,entry_hash,payload) VALUES(k,d,stamp,prev,digest,body);
          UPDATE settings SET audit_head=digest WHERE id=1;
        END $$''')
        op.execute('''CREATE FUNCTION bazaar_listing_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE before_data jsonb; after_data jsonb; key text; actor jsonb; lid integer; sid integer; alert boolean;
        BEGIN
          SELECT ledger_key INTO STRICT key FROM settings WHERE id=1 FOR UPDATE;
          actor:=COALESCE(NULLIF(current_setting('bazaar.actor',true),'')::jsonb,'{}'::jsonb);
          IF TG_OP<>'INSERT' THEN before_data:=to_jsonb(OLD); END IF;
          IF TG_OP<>'DELETE' THEN after_data:=to_jsonb(NEW); END IF;
          lid:=COALESCE((after_data->>'listing_id')::integer,(after_data->>'id')::integer,
                        (before_data->>'listing_id')::integer,(before_data->>'id')::integer);
          sid:=COALESCE((after_data->>'seller_id')::integer,(before_data->>'seller_id')::integer,
                        (SELECT seller_id FROM listings WHERE id=lid));
          alert:=NOT COALESCE((actor->>'kind'='human' AND actor->>'role'='seller' AND actor->>'id'=sid::text)
                            OR actor->>'operation' IN ('deal','refund') OR actor->>'kind'='seed',false)
                 OR EXISTS(SELECT 1 FROM negotiations WHERE listing_id=lid AND state NOT IN ('completed','cancelled'));
          IF alert AND sid IS NOT NULL THEN
            INSERT INTO security_notices(user_id,listing_id,message,created_at)
              VALUES(sid,lid,'Security alert: listing data changed during an open negotiation or outside an expected write path.',CURRENT_TIMESTAMP);
          END IF;
          PERFORM bazaar_append_audit('listing_write',jsonb_build_object(
            'table',TG_TABLE_NAME,'operation',TG_OP,'listing_id',lid,'actor',actor,
            'alert',alert,
            'before_hash',CASE WHEN before_data IS NULL THEN NULL ELSE bazaar_hmac(before_data::text,key) END,
            'after_hash',CASE WHEN after_data IS NULL THEN NULL ELSE bazaar_hmac(after_data::text,key) END));
          RETURN COALESCE(NEW,OLD);
        END $$''')
        op.execute('''CREATE FUNCTION bazaar_immutable_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Audit entries are append-only'; END $$''')
        op.execute('CREATE TRIGGER immutable_audit BEFORE UPDATE OR DELETE ON events FOR EACH ROW EXECUTE FUNCTION bazaar_immutable_audit()')
        for table in ('listings', 'seller_rules'):
            op.execute(f'CREATE TRIGGER audit_{table} AFTER INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION bazaar_listing_audit()')
    else:
        for action in ('UPDATE', 'DELETE'):
            op.execute(f"CREATE TRIGGER immutable_audit_{action.lower()} BEFORE {action} ON events BEGIN SELECT RAISE(ABORT,'Audit entries are append-only'); END")
        columns = {
            'listings': ('id','seller_id','title','description','price_cents','stock','version','status','faq','created_at'),
            'seller_rules': ('listing_id','reserve_cents','max_discount_percent','free_shipping','version'),
        }
        for table, names in columns.items():
            for action in ('INSERT','UPDATE','DELETE'):
                def row(alias):
                    return 'json_object(' + ','.join(f"'{name}',{alias}.{name}" for name in names) + ')'
                before = 'NULL' if action=='INSERT' else f"bazaar_hmac({row('OLD')},(SELECT ledger_key FROM settings WHERE id=1))"
                after = 'NULL' if action=='DELETE' else f"bazaar_hmac({row('NEW')},(SELECT ledger_key FROM settings WHERE id=1))"
                alias = 'OLD' if action=='DELETE' else 'NEW'
                lid = f'{alias}.id' if table=='listings' else f'{alias}.listing_id'
                sid = f'{alias}.seller_id' if table=='listings' else f'(SELECT seller_id FROM listings WHERE id={lid})'
                expected = f"((json_extract(bazaar_actor(),'$.kind')='human' AND json_extract(bazaar_actor(),'$.role')='seller' AND json_extract(bazaar_actor(),'$.id')={sid}) OR json_extract(bazaar_actor(),'$.operation') IN ('deal','refund') OR json_extract(bazaar_actor(),'$.kind')='seed')"
                alert = f"(NOT COALESCE({expected},0) OR EXISTS(SELECT 1 FROM negotiations WHERE listing_id={lid} AND state NOT IN ('completed','cancelled')))"
                details = f"json_object('table','{table}','operation','{action}','listing_id',{lid},'actor',json(bazaar_actor()),'alert',json(CASE WHEN {alert} THEN 'true' ELSE 'false' END),'before_hash',{before},'after_hash',{after})"
                payload = f"json_object('kind','listing_write','details',json({details}),'time',strftime('%Y-%m-%dT%H:%M:%fZ','now'))"
                op.execute(f'''CREATE TRIGGER audit_{table}_{action.lower()} AFTER {action} ON {table} BEGIN
                  SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM settings WHERE id=1) THEN RAISE(ABORT,'Audit settings unavailable') END;
                  INSERT INTO security_notices(user_id,listing_id,message,created_at)
                    SELECT {sid},{lid},'Security alert: listing data changed during an open negotiation or outside an expected write path.',CURRENT_TIMESTAMP WHERE {alert};
                  INSERT INTO events(kind,details,created_at,previous_hash,entry_hash,payload)
                    SELECT 'listing_write',{details},CURRENT_TIMESTAMP,audit_head,bazaar_sha256(audit_head||{payload}),{payload} FROM settings WHERE id=1;
                  UPDATE settings SET audit_head=(SELECT entry_hash FROM events ORDER BY id DESC LIMIT 1) WHERE id=1;
                END''')


def remove_guards():
    op.execute('DROP VIEW IF EXISTS listing_public')
    if op.get_bind().dialect.name == 'postgresql':
        for table in ('listings','seller_rules'):
            op.execute(f'DROP TRIGGER IF EXISTS audit_{table} ON {table}')
        op.execute('DROP TRIGGER IF EXISTS immutable_audit ON events')
        op.execute('DROP FUNCTION IF EXISTS bazaar_listing_audit()')
        op.execute('DROP FUNCTION IF EXISTS bazaar_immutable_audit()')
        op.execute('DROP FUNCTION IF EXISTS bazaar_append_audit(text,jsonb)')
        op.execute('DROP FUNCTION IF EXISTS bazaar_hmac(text,text)')
    else:
        for table in ('listings','seller_rules'):
            for action in ('insert','update','delete'):
                op.execute(f'DROP TRIGGER IF EXISTS audit_{table}_{action}')
        for action in ('update','delete'):
            op.execute(f'DROP TRIGGER IF EXISTS immutable_audit_{action}')


def upgrade():
    op.create_table('idempotency_records',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('request_hash', sa.String(length=64), nullable=False),
    sa.Column('response', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('pause_scopes',
    sa.Column('id', sa.String(length=80), nullable=False),
    sa.Column('paused', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('buyer_budgets',
    sa.Column('buyer_id', sa.Integer(), nullable=False),
    sa.Column('listing_id', sa.Integer(), nullable=False),
    sa.Column('verdicts', sa.Integer(), nullable=False),
    sa.Column('last_offer_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_hold_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['listing_id'], ['listings.id'], ),
    sa.PrimaryKeyConstraint('buyer_id', 'listing_id')
    )
    op.create_table('listing_proposals',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('negotiation_id', sa.Integer(), nullable=False),
    sa.Column('listing_id', sa.Integer(), nullable=False),
    sa.Column('listing_version', sa.Integer(), nullable=False),
    sa.Column('changes', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['listing_id'], ['listings.id'], ),
    sa.ForeignKeyConstraint(['negotiation_id'], ['negotiations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('agent_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('negotiation_id', sa.Integer(), nullable=False),
    sa.Column('message_id', sa.Integer(), nullable=True),
    sa.Column('trigger', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('allowed_tools', sa.JSON(), nullable=False),
    sa.Column('credential_hash', sa.String(length=64), nullable=True),
    sa.Column('calls', sa.Integer(), nullable=False),
    sa.Column('effects', sa.Integer(), nullable=False),
    sa.Column('last_call_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ),
    sa.ForeignKeyConstraint(['negotiation_id'], ['negotiations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('message_id')
    )
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_agent_runs_negotiation_id'), ['negotiation_id'], unique=False)

    op.create_table('buyer_confirmations',
    sa.Column('offer_id', sa.Integer(), nullable=False),
    sa.Column('buyer_id', sa.Integer(), nullable=False),
    sa.Column('terms_hash', sa.String(length=64), nullable=False),
    sa.Column('token', sa.Text(), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['offer_id'], ['offers.id'], ),
    sa.PrimaryKeyConstraint('offer_id')
    )
    op.create_table('inventory_reservations',
    sa.Column('listing_id', sa.Integer(), nullable=False),
    sa.Column('hold_id', sa.Integer(), nullable=False),
    sa.Column('buyer_id', sa.Integer(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['buyer_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['hold_id'], ['holds.id'], ),
    sa.ForeignKeyConstraint(['listing_id'], ['listings.id'], ),
    sa.PrimaryKeyConstraint('listing_id')
    )
    with op.batch_alter_table('inventory_reservations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inventory_reservations_buyer_id'), ['buyer_id'], unique=False)

    op.create_table('refunds',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('deal_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('approved_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['deal_id'], ['deals.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('deal_id')
    )
    with op.batch_alter_table('deals', schema=None) as batch_op:
        batch_op.add_column(sa.Column('terms', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), server_default='{}', nullable=False))
        batch_op.add_column(sa.Column('terms_hash', sa.String(length=64), server_default='', nullable=False))
        batch_op.add_column(sa.Column('business_day', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('finance_required', sa.Boolean(), server_default='false', nullable=False))
        batch_op.add_column(sa.Column('finance_approved_by', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('finance_approved_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key('fk_deals_finance_approver', 'users', ['finance_approved_by'], ['id'])

    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('previous_hash', sa.String(length=64), server_default='', nullable=False))
        batch_op.add_column(sa.Column('entry_hash', sa.String(length=64), server_default='', nullable=False))
        batch_op.add_column(sa.Column('payload', sa.Text(), server_default='', nullable=False))

    with op.batch_alter_table('holds', schema=None) as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=30), server_default='active', nullable=False))

    with op.batch_alter_table('listings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('faq', sa.Text(), server_default='', nullable=False))
        batch_op.create_check_constraint('ck_listings_stock_nonnegative', 'stock >= 0')

    with op.batch_alter_table('negotiations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rejected_tools', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('seller_taken_over', sa.Boolean(), server_default='false', nullable=False))

    with op.batch_alter_table('offers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rule_versions', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), server_default='{}', nullable=False))

    with op.batch_alter_table('settings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('retrieval_paused', sa.Boolean(), server_default='false', nullable=False))
        batch_op.add_column(sa.Column('audit_head', sa.String(length=64), server_default='0000000000000000000000000000000000000000000000000000000000000000', nullable=False))
        batch_op.add_column(sa.Column('ledger_key', sa.String(length=64), server_default='', nullable=False))

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False))
        batch_op.add_column(sa.Column('hold_strikes', sa.Integer(), server_default='0', nullable=False))

    initialize_history()
    install_guards()


def downgrade():
    remove_guards()
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('hold_strikes')
        batch_op.drop_column('created_at')

    with op.batch_alter_table('settings', schema=None) as batch_op:
        batch_op.drop_column('ledger_key')
        batch_op.drop_column('audit_head')
        batch_op.drop_column('retrieval_paused')

    with op.batch_alter_table('offers', schema=None) as batch_op:
        batch_op.drop_column('rule_versions')

    with op.batch_alter_table('negotiations', schema=None) as batch_op:
        batch_op.drop_column('seller_taken_over')
        batch_op.drop_column('rejected_tools')

    with op.batch_alter_table('listings', schema=None) as batch_op:
        batch_op.drop_constraint('ck_listings_stock_nonnegative', type_='check')
        batch_op.drop_column('faq')

    with op.batch_alter_table('holds', schema=None) as batch_op:
        batch_op.drop_column('status')

    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_column('payload')
        batch_op.drop_column('entry_hash')
        batch_op.drop_column('previous_hash')

    with op.batch_alter_table('deals', schema=None) as batch_op:
        batch_op.drop_constraint('fk_deals_finance_approver', type_='foreignkey')
        batch_op.drop_column('finance_approved_at')
        batch_op.drop_column('finance_approved_by')
        batch_op.drop_column('finance_required')
        batch_op.drop_column('business_day')
        batch_op.drop_column('terms_hash')
        batch_op.drop_column('terms')

    op.drop_table('refunds')
    with op.batch_alter_table('inventory_reservations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inventory_reservations_buyer_id'))

    op.drop_table('inventory_reservations')
    op.drop_table('buyer_confirmations')
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_runs_negotiation_id'))

    op.drop_table('agent_runs')
    op.drop_table('listing_proposals')
    op.drop_table('buyer_budgets')
    op.drop_table('pause_scopes')
    op.drop_table('idempotency_records')
