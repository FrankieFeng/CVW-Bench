"""Additional gates. Never deduplicate execution rows to qualify a measured TPS."""
import base64,yaml,csv, re, json, math, statistics
from collections import Counter,defaultdict

def lines(path):
    if not path.is_file():return []
    with path.open() as fh:return list(csv.DictReader(fh))

# v2.4.0 scheduler/run_vm.go adds two separately rounded charges after Invoke.
NATIVE_CONTRACTS={'DPOS_ERC20', 'CHAIN_CONFIG', 'CONTRACT_MANAGE', 'DPOS_STAKE', 'MULTI_SIGN', 'PUBKEY_MANAGE', 'CERT_MANAGE', 'ACCOUNT_MANAGER', 'SYNC_RULE', 'PRIVATE_COMPUTE', 'ARCHIVE_MANAGE', 'RELAY_CROSS', 'GOVERNANCE', 'TRANSACTION_MANAGER', 'CHAIN_QUERY', 'SUBSCRIBE_MANAGE', 'CROSS_TRANSACTION', 'T'}
def additional_gas(row):
    rw,events=0,0
    for section in ('tx_reads','tx_writes'):
        for x in row['rw_set'].get(section,[]):
            name=x.get('contract_name','')
            if name not in NATIVE_CONTRACTS:
                rw+=len(name.encode())+len(base64.b64decode(x.get('key','')).replace(b'#',b''))+len(base64.b64decode(x.get('value','')))
    for x in row['result'].get('contract_event',[]):
        if x.get('contract_name','') not in NATIVE_CONTRACTS:
            events+=sum(len(x.get(k,'').encode()) for k in ('contract_name','contract_version','topic'))+sum(len(v.encode()) for v in x.get('event_data',[]))
    return (rw+9)//10,(events+9)//10

def verify(d,plan,targets,submitted,observed,stats,rc,collect_rc,committed,commit_times,tps):
    n=plan['n']
    issues=[]
    def check(test,key):
        if not test: issues.append(key)
    check(not rc and not collect_rc,'DRIVER')
    check(set(submitted)==set(targets) and len(targets)==n and all(x['accepted'] for x in submitted.values()),'SUBMISSIONS')
    check(set(committed)==set(targets) and len(committed)==n,'LEDGER_OR_SEMANTICS')
    check(len(commit_times)==n and tps and tps>0,'COMMIT_WINDOW')
    check(not stats['gas_mismatch'],'GAS_REPLAY')
    gas=lines(d/'vm-gas.csv')
    vm=lines(d/'vm-execution.csv')
    want={(str(i),x) for i in range(1,5) for x in targets}
    calls=Counter((r['node'],r['tx_id']) for r in vm)
    extra=sum(c-1 for c in calls.values())
    pass
    check(set(calls)==want,'MISSING_EXECUTION')
    check(all(r['result_code']=='0' and int(r['elapsed_ns'])>=0 for r in vm),'VM_ERROR')
    check(Counter((r['node'],r['tx_id']) for r in gas)==calls,'GAS_COVERAGE')
    genesis=yaml.safe_load((d/'network/node1/config/wx-org1.chainmaker.org/chainconfig/bc1.yml').read_text())
    check(float(genesis['account_config']['default_gas_price'])==.1 and int(genesis['version'])==2040000,'GAS_CONFIG')
    bytx=defaultdict(set)
    gas_fail=0
    with (d/'gas-decomposition.csv').open('x',newline='') as out:
        w=csv.writer(out); w.writerow(['node','tx_id','vm','rw_charge','event_charge','committed','ok'])
        for r in gas:
            key=r['tx_id']
            vm_gas=int(r['gas_used'])
            bytx[key].add(vm_gas)
            rec=observed.get(key,{}).get(int(r['node']))
            if rec is None:
                gas_fail+=1;continue
            gr,ge=additional_gas(rec)
            final=rec['result'].get('gas_used',0)
            ok=vm_gas+gr+ge==final and r['result_code']=='0'
            gas_fail+=int(not ok)
            w.writerow([r['node'],key,vm_gas,gr,ge,final,ok])
    check(not gas_fail and all(len(v)==1 for v in bytx.values()),'VM_RECEIPT_GAS')
    toolkit=[];sources=[];drained=False
    with (d/'invoke.jsonl').open(errors='replace') as stream:
        for line in stream:
            if '交易池已清空，继续读日志统计' in line:drained=True
            if line.startswith('STEP54F_TOOLKIT '): toolkit.append(dict(k.split('=') for k in line.split()[1:]))
            if line.startswith('{'):
                row=json.loads(line)
                if row.get('kind')=='submission':sources.append(row['node'])
    check(Counter(sources)==Counter({1:n}),'SENDER_COVERAGE')
    check(all(x.endswith(' 0') for x in (d/'pool').read_text().splitlines()[-3:]),'DRAIN')
    unique_min=min((int(r['start_ns']) for r in vm),default=0)
    unique_max=max((int(r['end_ns']) for r in vm),default=0)
    span=unique_max-unique_min
    exact=(len(toolkit)==1 and span>0 and int(toolkit[0]['rows'])==len(vm) and int(toolkit[0]['min'])==unique_min and int(toolkit[0]['max'])==unique_max and math.isclose(float(toolkit[0]['tps']),len(vm)*1e9/span,rel_tol=1e-10))
    check(span>0,'VM_WINDOW')
    profile=json.loads((d/'identity.json').read_text())['profile']
    inventory=[]
    for node in range(1,5):
        pools=json.loads((d/f'node{node}.runtime.json').read_text())
        check(bool(pools),'NO_VM_POOL')
        for row in pools:
            if profile!='F6':
                check('events' not in row,'UNEXPECTED_READY')
                continue
            check((row.get('ready_cap'),row.get('retire_cap'))==(4,4),'WRONG_CAPACITY')
            check(not row.get('failed') and row.get('retire')==0 and row.get('taken')==row.get('closed') and row.get('created')==row.get('taken')+row.get('ready'),'INVENTORY_BALANCE')
            groups=defaultdict(list)
            peak=0
            for x in row.get('events',[]):
                groups[x.get('uuid','')].append(x['event']);peak=max(peak,x['pending_close'])
            initial=['create','ready']
            used=initial+['get','start','started','release','close_begin','close']
            check(len(groups)==row.get('created') and '' not in groups and all(v in (initial,used) for v in groups.values()) and sum(v==used for v in groups.values())==row.get('taken'),'UUID')
            check(len(row.get('waits',[]))==row.get('taken') and sum(row.get('waits',[]))==row.get('wait_ns'),'WAITS')
            inventory.append(dict(node=node,peak_observed_retire=peak,**{k:v for k,v in row.items() if k not in ('events','waits')}))
    if profile=='F6':
        check(sum(r.get('taken',0) for r in inventory)>=len(vm),'READY_PATH')
    return dict(ok=not issues,issues=sorted(set(issues)),toolkit=toolkit,toolkit_matched=exact,original_rows=len(vm),duplicate_vm_rows=extra,missing_vm_rows=len(want-set(calls)),failed_vm_rows=sum(x['result_code']!='0' for x in vm),window_ns=span,observed_txids=len(observed),gas_samples=len(gas),inventory=inventory)
