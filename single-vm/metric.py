import json

def measure(folder, count):
    rows = [json.loads(x) for x in (folder/'receipts.jsonl').read_text().splitlines()]
    ns = [x['invoke_ns'] for x in rows]
    if len(ns) != count or min(ns) <= 0:
        raise ValueError('invalid Invoke receipts')
    return dict(invoke_tps=count * 1e9 / sum(ns), invoke_ns=sum(ns))
