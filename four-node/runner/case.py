from pathlib import Path
import sys,json,types
sys.path.insert(0,str(Path(__file__).parent/'payload-plain/adapters-v2'))
layer,m,out=sys.argv[1:]
d=Path.cwd()
args=types.SimpleNamespace(node_gib=18,vm_gib=3,floor_gib=20)
if layer=='four-node':
 import adapter
 row=adapter.node_case(args,d,m,'formal','node')
 v=json.loads(Path('verification.json').read_text())
 a=json.loads(Path('admission.json').read_text())
 row.update(tps=v['vm_log_tps'] if row['status']=='PASS' else 'NA',commit=v['committed_tps'],extra=a['duplicate_vm_rows'],window_ns=a['window_ns'],logs=a['original_rows'],issues=a['issues'],e2e_p95=v['e2e_p95_ms'])
else:
 import run_series
 row=run_series.vm_case(args,d,m,'formal','verifier')
 receipts=list(map(json.loads,open('receipts.jsonl')))
 assert len(set(x['tx_id'] for x in receipts))==len(receipts)==100 and run_series.vm_drained(d/'raw.log')
 sig=[[x[k] for k in ['tx_id','gas','result','rwset','before_hash','after_hash']] for x in receipts]
 ref=Path(out)/m/'signature.json'
 if ref.exists():assert json.loads(ref.read_text())==sig
 elif row['status']=='PASS':ref.write_text(json.dumps(sig))
Path('result.json').write_text(json.dumps(row))
