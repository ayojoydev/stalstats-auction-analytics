"""Read-only integration with StalStats exbo_accounts; refresh remains owned by StalStats."""
import os
import psycopg
from cryptography.fernet import Fernet

def load_tokens():
    config={}
    config_file=os.environ.get('STALSTATS_CONFIG_FILE')
    if config_file:
        from dotenv import dotenv_values
        config=dotenv_values(config_file,interpolate=False)
    key=(os.environ.get('EXBO_TOKEN_ENCRYPTION_KEY') or config.get('EXBO_TOKEN_ENCRYPTION_KEY') or '').strip()
    database_url=os.environ.get('STALSTATS_DATABASE_URL') or config.get('DATABASE_URL')
    if not database_url:
        raise ValueError('StalStats database URL is missing')
    if config_file and not os.environ.get('STALSTATS_DATABASE_URL'):
        from urllib.parse import urlsplit,urlunsplit
        url=urlsplit(database_url)
        credentials=url.netloc.rsplit('@',1)[0]
        if '@' not in url.netloc:
            raise ValueError('Expected authenticated StalStats database URL')
        database_url=urlunsplit((url.scheme,credentials+'@scstats_db:5432',url.path,url.query,url.fragment))
    if not key:
        raise ValueError('EXBO_TOKEN_ENCRYPTION_KEY is required for StalStats integration')
    cipher=Fernet(key.encode('ascii'))
    with psycopg.connect(database_url,connect_timeout=10,options='-c default_transaction_read_only=on -c statement_timeout=10000') as conn:
        rows=conn.execute('''SELECT access_token FROM exbo_accounts
          WHERE reauth_required_at IS NULL AND (expires_at IS NULL OR expires_at>now()+interval '30 seconds')
          ORDER BY id''').fetchall()
    result=[]
    for (stored,) in rows:
        if not stored:continue
        value=cipher.decrypt(stored[7:].encode('ascii')).decode('utf-8') if stored.startswith('enc:v1:') else stored
        if value.strip():result.append(value.strip())
    return list(dict.fromkeys(result))
