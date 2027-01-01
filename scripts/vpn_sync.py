"""Generate parameterized, replay-safe batches for a private D1 binding. No network."""
import json,sqlite3
from pathlib import Path

TABLES='services profiles plans benefits evidence compat origin_dates requirements rates history'.split()

def batches(db):
    if db.execute('pragma integrity_check').fetchone()[0]!='ok' or db.execute('pragma foreign_key_check').fetchone():
        raise ValueError('invalid staging database')
    if not db.execute('select 1 from vpn_services where archived_at is null').fetchone():
        raise ValueError('empty catalog')
    for t in TABLES:
        table='vpn_'+t
        schema=list(db.execute('pragma table_info('+table+')'))
        keys=[r[1] for r in schema if r[5]]
        cols=[r[1] for r in schema if r[1]!='seq']
        if not schema or not keys or any(not c.isidentifier() for c in cols):
            raise ValueError('invalid schema')
        fields=','.join(cols)
        args=','.join('?' for _ in cols)
        sql=f'insert into {table}({fields}) '
        if t=='history':
            sql+=f'select {args} where not exists(select 1 from vpn_history where entity=? and kind=? and snapshot=? and recorded_at=?)'
        else:
            sql+=f"values({args}) on conflict({','.join(keys)}) do "
            changes=[c for c in cols if c not in keys and c!='first_seen']
            stamp=next((x for x in ('checked_at','modified','fetched_at') if x in cols),None)
            if stamp:
                sql+='update set '+','.join(f'{c}=excluded.{c}' for c in changes)
                sql+=f' where excluded.{stamp}>={table}.{stamp} and ('+' or '.join(f'excluded.{c} is not {table}.{c}' for c in changes)+')'
            else:
                sql+='nothing'
        batch=[]
        for row in db.execute(f'select {fields} from {table}'):
            values=list(row)
            if t=='history':
                values.extend(row[cols.index(c)] for c in ('entity','kind','snapshot','recorded_at'))
            batch.append(dict(sql=sql,params=values))
            if len(batch)==20:
                yield batch
                batch=[]
        if batch:
            yield batch

if __name__=='__main__':
    db=sqlite3.connect('file:.wrangler/vpn-stage.sqlite?mode=ro',uri=True)
    Path('.wrangler/vpn-sync.json').write_text(json.dumps(list(batches(db))),encoding='utf8')
