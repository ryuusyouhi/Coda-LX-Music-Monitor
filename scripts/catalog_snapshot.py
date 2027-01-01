"""Keep independent local snapshots. No cloud credentials or network access."""
import hashlib
import json
from datetime import datetime,timezone
from local_catalog import ROOT, catalog_path, copy, restore


def snapshot():
    state=ROOT/'.wrangler'
    target=ROOT/'backups'/datetime.now(timezone.utc).strftime('catalog-%Y%m%dT%H%M%S%fZ')
    target.mkdir(parents=True)
    copy(catalog_path(state/'v22/v3/d1'),target/'hub.sqlite')
    if (state/'vpn-stage.sqlite').exists():
        copy(state/'vpn-stage.sqlite',target/'vpn-stage.sqlite')
    checkpoint=state/'movie-discovery-state.json'
    if checkpoint.exists():
        body=checkpoint.read_bytes()
        json.loads(body)
        (target/checkpoint.name).write_bytes(body)
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in target.iterdir()}
    (target/'manifest.json').write_text(json.dumps(hashes),encoding='utf8')
    return target


if __name__=='__main__':
    print(snapshot().relative_to(ROOT))
