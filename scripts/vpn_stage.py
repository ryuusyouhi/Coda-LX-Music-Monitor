"""Immutable, private VPN checkpoints. No default cloud credentials or overwrite restore."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.wrangler/vpn-stage.sqlite'
KEY = re.compile(r'v4-\d{20}-([a-f0-9]{64})\.sqlite')


def inspect(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        db.execute('pragma trusted_schema=OFF')
        names = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        required = {'vpn_services','vpn_jobs','vpn_leads','vpn_runs','vpn_history','vpn_observations'}
        if not required <= names or any(not n.startswith(('vpn_', 'sqlite_')) for n in names):
            raise ValueError('unexpected staging schema')
        if db.execute('pragma integrity_check').fetchall()!=[('ok',)] or db.execute('pragma foreign_key_check').fetchone():
            raise ValueError('damaged checkpoint')
        if not db.execute('select 1 from vpn_services').fetchone():
            raise ValueError('empty service catalog')
        return {n:db.execute('select count(*) from '+n).fetchone()[0] for n in required}


class Local:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def keys(self):
        return [p.name for p in self.folder.glob('v4-*.sqlite')]

    def get(self, key, path):
        path.write_bytes((self.folder/key).read_bytes())

    def put(self, key, path):
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            copy = Path(tmp)/'copy'
            copy.write_bytes(path.read_bytes())
            os.link(copy, self.folder/key)


class TestBucket:
    """Dedicated test bucket only. Supply independent, bucket-scoped credentials to this step."""
    def __init__(self):
        self.endpoint = os.environ['VPN_TEST_ENDPOINT']
        self.bucket = os.environ['VPN_TEST_BUCKET']
        if not re.fullmatch(r'https://[a-f0-9]{32}\.r2\.cloudflarestorage\.com',self.endpoint) or not re.fullmatch(r'lumos-vpn-test-[a-z0-9-]{3,40}',self.bucket):
            raise ValueError('test storage only')
        self.env = {k:os.environ[k] for k in ('PATH','SYSTEMROOT') if k in os.environ}
        self.env.update(AWS_ACCESS_KEY_ID=os.environ['VPN_TEST_KEY'], AWS_SECRET_ACCESS_KEY=os.environ['VPN_TEST_SECRET'],
                        AWS_EC2_METADATA_DISABLED='true', AWS_DEFAULT_REGION='auto',
                        AWS_CONFIG_FILE=os.devnull, AWS_SHARED_CREDENTIALS_FILE=os.devnull)
        if not all(self.env.values()):
            raise ValueError('missing test credentials')

    def call(self, action, *args):
        return subprocess.check_output(['aws','--endpoint-url',self.endpoint,'s3api',action,
            '--bucket',self.bucket,'--output','json',*args],env=self.env,timeout=90,stderr=subprocess.DEVNULL)

    def keys(self):
        return [o['Key'] for o in json.loads(self.call('list-objects-v2','--prefix','v4-')).get('Contents',[])]

    def get(self,key,path):
        self.call('get-object','--key',key,str(path))

    def put(self,key,path):
        self.call('put-object','--if-none-match','*','--key',key,'--body',str(path))


def latest(store):
    keys = store.keys()
    if any(not KEY.fullmatch(k) for k in keys):
        raise ValueError('invalid checkpoint key')
    return max(keys,default='')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def restore(store, dest, bootstrap=False):
    key = latest(store)
    if any(Path(str(dest)+suffix).exists() for suffix in ('','-wal','-shm','-journal')):
        raise FileExistsError('restore requires a fresh workspace')
    if not key:
        if bootstrap:
            return ''
        raise ValueError('no checkpoint; explicit bootstrap required')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        copy = Path(tmp)/'restore'
        store.get(key,copy)
        if digest(copy)!=KEY.fullmatch(key)[1]:
            raise ValueError('checksum mismatch')
        inspect(copy)
        os.link(copy,dest)
    return key


def save(store, dbfile, base):
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp)/'snapshot'
        with closing(sqlite3.connect(dbfile.resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
        counts = inspect(copy)
        if base:
            previous = Path(tmp)/'previous'
            if restore(store,previous)!=base or any(counts[k]<v for k,v in inspect(previous).items()):
                raise ValueError('checkpoint regression')
        if latest(store)!=base:
            raise ValueError('stale writer')
        key = datetime.now(timezone.utc).strftime('v4-%Y%m%d%H%M%S%f-')+digest(copy)+'.sqlite'
        if key<=base:
            raise ValueError('clock regression')
        store.put(key,copy)
        return key


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=('restore','save'))
    args = parser.parse_args()
    store = TestBucket()
    marker = DB.with_suffix('.base')
    if args.action=='restore':
        DB.parent.mkdir(exist_ok=True)
        base = restore(store,DB,os.getenv('VPN_BOOTSTRAP')=='yes')
        marker.write_text(base)
        print('restored' if base else 'initialized')
    else:
        save(store,DB,marker.read_text())
        print('checkpoint verified and stored')
