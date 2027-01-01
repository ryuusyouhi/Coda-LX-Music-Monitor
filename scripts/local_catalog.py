"""Local-only reproducible snapshots. Never replace an existing database."""
import argparse
import hashlib
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))


def catalog_path(root):
    found=[]
    for p in root.glob("*/*.sqlite"):
        db=sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True)
        try:
            if db.execute("select count(*) from sqlite_master where type='table' and name in ('movie_sources','vpn_services','ai_benefits')").fetchone()[0]==3:
                found.append(p)
        finally:
            db.close()
    if len(found)!=1:
        raise ValueError("expected exactly one Hub catalog")
    return found[0]


def check(db):
    if db.execute("pragma integrity_check").fetchone()!=("ok",) or db.execute("pragma foreign_key_check").fetchone():
        raise ValueError("database consistency check failed")


def fingerprints(db):
    result = {}
    for name, in db.execute("select name from sqlite_master where type='table' order by name"):
        if not name.isidentifier():
            raise ValueError("unsafe table name")
        rows = db.execute('select * from "' + name + '" order by rowid')
        digest = hashlib.sha256()
        for row in rows:
            digest.update(repr(row).encode())
        result[name] = digest.hexdigest()
    return result


def copy(source, target):
    if target.exists():
        raise FileExistsError("choose a fresh destination")
    target.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True) as src:
        src.execute("begin")
        check(src)
        expected = fingerprints(src)
        target.touch(exist_ok=False)
        dst=sqlite3.connect(target)
        try:
            src.backup(dst)
            check(dst)
            if fingerprints(dst)!=expected:
                raise ValueError("snapshot mismatch")
        finally:
            dst.close()
    src.close()
    return expected


def migrate(db, migrations=MIGRATIONS):
    db.execute("pragma foreign_keys=on")
    db.execute("create table if not exists d1_migrations(id integer primary key autoincrement,name text unique, applied_at text default current_timestamp)")
    for path in migrations:
        sql=path.read_text(encoding="utf8")
        if db.execute("select 1 from d1_migrations where name=?",(path.name,)).fetchone():
            continue
        db.executescript("begin;\n"+sql)
        with db:
            check(db)
            db.execute("insert into d1_migrations(name) values(?)",(path.name,))
    check(db)


def restore(source,target):
    """Normalize legacy schemas in a new file only. Never touch the original."""
    if target.exists():
        raise FileExistsError(target)
    src=sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)
    src.execute("begin")
    check(src)
    original=fingerprints(src)
    if not {"movie_sources","ai_benefits","vpn_services"} <= original.keys():
        raise ValueError("not a complete Hub database")
    target.touch(exist_ok=False)
    dst=sqlite3.connect(target)
    try:
        migrate(dst)
        tables=[k for k in original if k not in ("d1_migrations","sqlite_sequence")]
        with dst:
            dst.execute("begin")
            dst.execute("pragma defer_foreign_keys=on")
            for table in tables:
                columns=lambda conn:[x[1] for x in conn.execute("pragma table_info("+table+")")]
                if columns(src)!=columns(dst):
                    raise ValueError("schema mismatch: "+table)
                dst.execute("delete from "+table)
                args=",".join("?"*len(columns(src)))
                dst.executemany("insert into "+table+" values("+args+")",src.execute("select * from "+table+" order by rowid"))
            check(dst)
            after=fingerprints(dst)
            if any(after[k]!=original[k] for k in tables):
                raise ValueError("restore mismatch")
    finally:
        src.close()
        dst.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--from-db",type=Path)
    parser.add_argument("--migrate",action="store_true")
    args=parser.parse_args()
    target=args.output.resolve()
    if not any(target.is_relative_to((ROOT/p).resolve()) for p in ("backups",".wrangler")) or target.exists():
        parser.error("use a new path under backups or .wrangler")
    target.parent.mkdir(parents=True,exist_ok=True)
    if args.from_db:
        (restore if args.migrate else copy)(args.from_db,target)
    if args.migrate or not args.from_db:
        db=sqlite3.connect(target)
        migrate(db)
        db.close()
    print("verified local database")
