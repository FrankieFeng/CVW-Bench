"""Classify historical Step54 profiles from recorded executable identity and environment."""
import json
from pathlib import Path

REG = json.loads(Path(__file__).with_name('registry.json').read_text())

def classify(layer, elf, native, env):
    key = {'single-vm':'vm','four-node':'node'}[layer]
    for label, r in REG.items():
        if (r[key],r['native']) != (elf,native):
            continue
        if env.get('STEP54B_MODE') != r['mode']:
            continue
        if env.get('F7_K') != (str(r['K']) if r['K'] else None):
            continue
        group = r['group']
        if key == 'node' and group == 'F7':
            group = None
        if env.get('GROUP') != group:
            continue
        expected = '0' if label == 'R0' else '1'
        if env.get('CM_WASMER_FORCE_NO_REUSE') != expected:
            continue
        flag = '1' if r['mode']=='F6' else '0'
        if all(env.get(k)==flag for k in ('CM_CVW_COPY','CM_CVW_COW','CM_STEP53_BULK_COPY')):
            return label
    return 'UNKNOWN'

if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser(description='Offline Step54 identity audit')
    p.add_argument('layer',choices=['single-vm','four-node'])
    p.add_argument('record',type=Path,help='JSON with elf, native, env, version')
    a=p.parse_args()
    x=json.loads(a.record.read_text())
    env=x['env']
    v=classify(a.layer,x['elf'],x['native'],json.loads(env) if isinstance(env,str) else env)
    print(v)
    if v=='UNKNOWN' or v!={'F8':'F8-COW'}.get(x['version'],x['version']):
        raise SystemExit(1)
