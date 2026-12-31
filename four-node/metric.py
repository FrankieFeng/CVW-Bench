import json

def measure(folder, count):
    v = json.loads((folder/'verification.json').read_text())
    if any(v[k] != count for k in ('planned','submitted','accepted','committed_success')) or v['missing_tx_ids'] or v['failed'] or v['vm_invocations'] < 4*count or not v['vm_log_tps']:
        raise ValueError('incomplete node verification')
    return {k:v[k] for k in ('vm_log_tps','vm_invocations','committed_tps','e2e_p95_ms')}
