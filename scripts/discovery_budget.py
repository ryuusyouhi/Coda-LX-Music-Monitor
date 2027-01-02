"""One UTC ledger for the local collectors; a sealed grant for a single CI run."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / '.wrangler/discovery-budget.sqlite'
REQUESTS = '.github/discovery-requests'
BRANCH = 'test/vpn-cloud-v3'
CAP = {'ai': 60, 'vpn': 80}
TRIAL = {'ai': 30, 'vpn': 40}


class Stop(SystemExit):
    """Do not let per-source error handlers retry a budget or accounting fault."""


def require(ok):
    if not ok:
        raise Stop('Discovery authorization or daily budget rejected')


def today():
    return datetime.now(timezone.utc).date().isoformat()


def amounts(values, limits):
    require(type(values) is dict and values.keys() == limits.keys())
    for k, maximum in limits.items():
        require(type(values[k]) is int and 0 <= values[k] <= maximum)


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def check(grant, day):
    require(type(grant) is dict and set(grant) == {'id', 'day', 'spent', 'reserve'})
    require(day == today() == grant['day'] and grant['id'] == 'joint-'+day)
    amounts(grant['spent'], CAP)
    amounts(grant['reserve'], TRIAL)
    require(any(grant['reserve'].values()))
    for k in CAP:
        require(grant['spent'][k]+grant['reserve'][k] <= CAP[k])


def open_day(spent, path=LEDGER):
    # Explicit reconciliation of ALL previous runners. Never reset an existing day.
    amounts(spent, CAP)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('create table if not exists budgets(day text primary key, ai integer, vpn integer, sealed integer)')
        db.execute('insert into budgets values(?,?,?,0)', (today(), spent['ai'], spent['vpn']))


def transaction(path, day, *, reserve=None, kind=None, minimum=0):
    require(day == today())
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw', uri=True)) as db, db:
        db.execute('begin immediate')
        row = db.execute('select ai,vpn,sealed from budgets where day=?', (day,)).fetchone()
        require(row and row[2] == 0 and today() == day)
        used = dict(zip(CAP, row[:2]))
        amounts(used, CAP)
        if reserve is not None:
            grant = dict(id='joint-'+day, day=day, spent=used, reserve=reserve)
            check(grant, day)
            db.execute('update budgets set sealed=1,ai=ai+?,vpn=vpn+? where day=?',
                       (reserve['ai'], reserve['vpn'], day))
            return grant
        require(kind in CAP and type(minimum) is int and 0 <= minimum < CAP[kind])
        used[kind] = max(used[kind], minimum)+1
        amounts(used, CAP)
        db.execute('update budgets set ai=?,vpn=? where day=?', (used['ai'], used['vpn'], day))


def preflight(day, limits, path=LEDGER):
    # No DNS preflight without an open ledger; debit still checks under lock.
    amounts(limits, CAP)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        row = db.execute('select ai,vpn,sealed from budgets where day=?', (day,)).fetchone()
        require(row and row[2] == 0 and day == today())
        used = dict(zip(CAP, row[:2]))
        amounts(used, CAP)
        require(all(used[k]+limits[k] <= CAP[k] for k in CAP))


class Meter:
    def __init__(self, day, grant=None, path=LEDGER):
        self.day, self.grant, self.path = day, grant, path
        self.counts = dict.fromkeys(CAP, 0)
        if grant is not None:
            check(grant, day)

    def debit(self, kind, minimum):
        require(self.day == today())
        if self.grant is None:
            require(not os.getenv('GITHUB_ACTIONS'))
            try:
                transaction(self.path, self.day, kind=kind, minimum=minimum)
            except (OSError, sqlite3.Error):
                raise Stop('Local daily ledger unavailable') from None
        else:
            require(self.counts[kind] < self.grant['reserve'][kind])
        self.counts[kind] += 1
        if self.grant:
            print('reserved request', kind, self.counts[kind], flush=True)


def bind(client, kind, day, spent):
    # Attach only to the discovery clients. The transport calls this before DNS.
    meter = getattr(client, 'meter', None) or Meter(day)
    require(meter.day == day)
    client.before_request = lambda: meter.debit(kind, spent + client.used)


def authorize(env):
    day = today()
    require(env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_EVENT_NAME') == 'push')
    require(env.get('GITHUB_REF') == 'refs/heads/'+BRANCH and env.get('GITHUB_RUN_ATTEMPT') == '1')
    require(env.get('GITHUB_REPOSITORY') == 'ryuusyouhi/Coda-LX-Music-Monitor')
    require(env.get('PUSH_FORCED') == 'false' and env.get('PUSH_CREATED') == 'false')
    require(git('rev-parse','--is-shallow-repository') == 'false')
    head = git('rev-parse','HEAD')
    require(head == env.get('GITHUB_SHA'))
    require(git('show','-s','--format=%P','HEAD') == env.get('PREVIOUS_SHA'))
    file = f'{REQUESTS}/{day}.json'
    require(git('diff','--name-status','--no-renames','HEAD^','HEAD') == 'A\t'+file)
    require(not git('log','--full-history','-1','--format=%H','HEAD^','--',file))
    require(git('ls-tree','HEAD','--',file).startswith('100644 blob '))
    raw = git('show','HEAD:'+file)
    grant = json.loads(raw)
    check(grant, day)
    require(raw == json.dumps(grant, sort_keys=True))
    return grant


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['open','seal'])
    for label in CAP:
        parser.add_argument('--'+label, type=int, required=True)
    args = parser.parse_args()
    require(not os.getenv('GITHUB_ACTIONS') and git('branch','--show-current') == BRANCH)
    values = dict(ai=args.ai, vpn=args.vpn)
    day = today()
    dest = ROOT / REQUESTS / (day+'.json')
    require(not dest.exists() and not git('log','-1','--format=%H','--',dest.relative_to(ROOT).as_posix()))
    if args.action == 'open':
        open_day(values)
    else:
        require(not git('status','--porcelain'))
        grant = transaction(LEDGER, day, reserve=values)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open('x', encoding='utf8', newline='\n') as out:
            out.write(json.dumps(grant, sort_keys=True)+'\n')
