import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback
from statistics import median

from fixture import fixture
from support import METHODS

PACK = Path(__file__).resolve().parents[1]
METHOD_LIST = [f'{r["contract"]}.{r["method"]}' for r in METHODS]
assert len(METHOD_LIST) == len(set(METHOD_LIST)) == 37
SHA = '63a8cc8072503cff8ab469b4f8d3a7fa6a207e3d658d5bdf33a74c420341b50c'
NATIVE = PACK/'native/libwasmer.so'
ENV = dict(os.environ,TZ='Asia/Shanghai',LD_LIBRARY_PATH=str(NATIVE.parent),GOMAXPROCS='4',GODEBUG='gctrace=1',GOTRACEBACK='all')
for option in ('CM_WASMER_FORCE_NO_REUSE','CHAINMAKER_WASMER_PROCESS_ISOLATION','CM_CVW_COPY'):
    ENV.pop(option,None)
VARIANT = os.environ['STEP51_VARIANT']
assert VARIANT in ('F2', 'F3', 'F4')
ENV.update(CM_WASMER_FORCE_NO_REUSE='0' if VARIANT == 'R0' else '1',
           CHAINMAKER_WASMER_PROCESS_ISOLATION='0',
           CM_CVW_COPY='1' if VARIANT in ('F1','F3','F4') else '0',
           CM_CVW_COW='1' if VARIANT == 'F4' else '0',
           CM_CVW_STEP51_PROPOSER_REUSE='1' if VARIANT == 'R0' else '0')
GIB = 1024*1024
STAT = ('mode','method','phase','batch','role','status','sent','committed','tps','p50_ms','p95_ms','gas_values','peak_rss_kib','reason','raw_path')

def write(path, value):
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False)+'\n')
    tmp.replace(path)

def iso():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def available():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1])
    raise RuntimeError('MemAvailable missing')

def procrss(pid):
    status = Path(f'/proc/{pid}/status').read_text()
    vals = {line.split(':')[0]:int(line.split()[1]) for line in status.splitlines()
            if line.startswith(('VmRSS:','VmHWM:','Threads:'))}
    return vals

def command(binary,*args):
    return [str(PACK/'bin'/binary),*map(str,args)]

def rows_of(path):
    return list(csv.DictReader(path.open())) if path.exists() else []

def append(path,fields,row):
    new = not path.exists()
    with path.open('a',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        if new: writer.writeheader()
        writer.writerow(row)

def percentile(numbers):
    return sorted(numbers)[math.ceil(.95*len(numbers))-1]

def terminate(p):
    if p.poll() is None:
        try: os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError: return
        try: p.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try: os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            p.wait(timeout=20)

def vm_receipts(log):
    decoder=json.JSONDecoder()
    for line in log:
        prefix, found, body=line.partition('BENCH_RECEIPT ')
        if found:
            value, _ = decoder.raw_decode(body)
            yield value


def vm_drained(path):
    prefix='VM_ONLY_SHUTDOWN '
    for line in path.open(errors='replace'):
        _,found,body=line.partition(prefix)
        if found and json.JSONDecoder().raw_decode(body)[0].get('drained'):
            return True
    return False


def vm_case(args,d,method,phase,role):
    n=10 if phase=='smoke' else 100
    plan=fixture(method,n)
    write(d/'fixture.json',plan)
    art={'Artifacts':[{'Contract':c,'Path':str(PACK/f'guest/{c}.wasm'),'SHA256':sha(PACK/f'guest/{c}.wasm')}
                     for c in plan['initial_contracts']]}
    write(d/'guest_manifest.json',art)
    env=dict(ENV,BENCH_VM_ROLE=role,BENCH_FIXTURE=str(d/'fixture.json'),BENCH_MANIFEST=str(d/'guest_manifest.json'),
             BENCH_OUTPUT=str(d/'receipts'),STEP41='1',GOMAXPROCS='2')
    cmd=command('vm-test','-test.run=^TestVMOnlyBenchmark$','-test.v','-test.timeout=110s')
    write(d/'command.json',{'argv':cmd,'role':role,'max_rss_kib':args.vm_gib*GIB})
    peak=0; reason=''; observed=False
    with (d/'raw.log').open('w') as log:
        p=subprocess.Popen(cmd,cwd=d,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        start=time.monotonic()
        try:
            while p.poll() is None:
                try:
                    vals=procrss(p.pid)
                    rss=vals.get('VmRSS',0)
                    peak=max(peak,rss,vals.get('VmHWM',0))
                    append(d/'resources.csv',['time','pid','rss_kib','threads'],
                           {'time':iso(),'pid':p.pid,'rss_kib':rss,'threads':vals.get('Threads',0)})
                    if not observed:
                        paths={l.split(maxsplit=5)[5] for l in Path(f'/proc/{p.pid}/maps').read_text().splitlines()
                               if 'libwasmer.so' in l}
                        if paths and paths!={str(NATIVE)}: reason=f'unexpected Native mapping {paths}'
                        observed=paths=={str(NATIVE)}
                except (FileNotFoundError,ProcessLookupError): pass
                if peak>args.vm_gib*GIB: reason='VM_RSS_LIMIT'
                if available()<args.floor_gib*GIB: reason='HOST_MEMORY_PRESSURE'
                if time.monotonic()-start>120: reason='VM_TIMEOUT'
                if reason: break
                time.sleep(.2)
        finally:
            terminate(p)
    receipts=[]
    with (d/'raw.log').open(errors='replace') as log, (d/'receipts.jsonl').open('w') as output:
        for receipt in vm_receipts(log):
            receipts.append(receipt)
            output.write(json.dumps(receipt)+'\n')
    if not reason and (p.returncode or len(receipts)!=n):
        reason=f'VM exit={p.returncode}; only {len(receipts)}/{n} validated calls'
    if not reason and not observed: reason='candidate Native mapping not observed'
    times=[x['invoke_ns'] for x in receipts]
    gas=sorted({x['gas'] for x in receipts})
    row=dict(sent=n,committed=len(receipts),peak_rss_kib=peak,gas_values=json.dumps(gas),
             status='FAIL' if reason else 'PASS',reason=reason)
    if not reason:
        row.update(tps=n*1e9/sum(times),p50_ms=(median(times)/1e6),p95_ms=percentile(times)/1e6)
        if not vm_drained(d/'raw.log'):
            row.update(status='PASS_WITH_POOL_WARNING',reason='pool did not drain within the historical window')
    return row

def cli():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['vm','node'])
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--vm-gib',type=int,required=True)
    p.add_argument('--node-gib',type=int,required=True)
    p.add_argument('--total-gib',type=int,required=True)
    p.add_argument('--floor-gib',type=int,required=True)
    p.add_argument('--limit',type=int,default=37)
    p.add_argument('--smoke-only',action='store_true')
    p.add_argument('--retry-method', action='append', choices=METHOD_LIST, default=[])
    p.add_argument('--retry-transient', action='store_true')
    p.add_argument('--exclude-method', action='append', choices=METHOD_LIST, default=[])
    p.add_argument('--method-only', choices=METHOD_LIST)
    p.add_argument('--formal-batch-only', type=int, choices=(1,2,3))
    return p.parse_args()

def main():
    args=cli()
    args.out=args.out.resolve()
    args.out.mkdir(parents=True,exist_ok=True)
    assert sha(NATIVE)==SHA
    for p in ('vm-test','chainmaker'):
        assert (PACK/'bin'/p).is_file()
    stage=args.mode
    perform=vm_case
    if stage=='node':
        from node_series import node_case, NodeExit
        perform=node_case
    out=args.out/stage
    out.mkdir(exist_ok=True)
    results=out/'PERFORMANCE.csv'
    done={(r['method'],r['phase'],r['batch'],r['role']):r for r in rows_of(results)}
    methods=(['erc721.mint','compute.hashCal','bigInput.inputSize']+[m for m in METHOD_LIST
                   if m not in ('erc721.mint','compute.hashCal','bigInput.inputSize')])[:args.limit]
    write(out/'CONFIG.json',{'commit':'3fc333c87732831de7cfc8bb5c1ad3aea9e8b8e3','native':SHA,'variant':VARIANT,'wasmer_env':{k:ENV[k] for k in ('CM_CVW_COW','CM_CVW_COPY','CM_WASMER_FORCE_NO_REUSE','CHAINMAKER_WASMER_PROCESS_ISOLATION','CM_CVW_STEP51_PROPOSER_REUSE')},'machine':os.uname().nodename,
                'mode':stage,'vm_rss_gib':args.vm_gib,'node_rss_gib':args.node_gib,'node_total_rss_gib':args.total_gib,
                'available_floor_gib':args.floor_gib,'methods':methods,'formal_batches':3})
    roles=['proposer'] if stage=='vm' else ['strategy-1']
    phases=[('smoke',1)] if args.smoke_only else [('smoke',1),('formal',3)]
    for phase,n_batches in phases:
        if args.formal_batch_only and phase != 'formal':
            continue
        for batch in range(1,n_batches+1):
            if args.formal_batch_only and batch != args.formal_batch_only:
                continue
            for method in methods:
                if args.method_only and method != args.method_only:
                    continue
                if method in args.exclude_method:
                    continue
                if phase=='formal' and any(not done.get((method,'smoke','1',role),{}).get('status','').startswith('PASS')
                                             for role in roles): continue
                if phase=='formal' and any(r['phase']=='formal' and r['method']==method and r['status']=='FAIL'
                                             and int(r['batch'])<batch for r in done.values()): continue
                for role in roles:
                    key=method,phase,str(batch),role
                    previous=done.get(key)
                    transient=(previous and previous['status']=='FAIL' and
                               ('Address already in use' in previous.get('reason','') or
                                'timed out after 4 seconds' in previous.get('reason','')))
                    retry=(method in args.retry_method or (args.retry_transient and transient))
                    if previous and (previous['status']!='FAIL' or not retry):
                        continue
                    write(out/'STATUS.json',{'state':'RUNNING','phase':phase,'method':method,'batch':batch,'role':role,
                                              'completed_cases':len(done),'updated':iso()})
                    folder=out/'raw'/phase/str(batch)/method/role
                    if folder.exists():
                        attempt = 2
                        while folder.with_name(f'{role}-attempt-{attempt}').exists():
                            attempt += 1
                        folder = folder.with_name(f'{role}-attempt-{attempt}')
                    folder.mkdir(parents=True,exist_ok=False)
                    stop=False
                    try: data=perform(args,folder,method,phase,role)
                    except (KeyboardInterrupt, SystemExit): raise
                    except Exception as exc:
                        (folder/'harness-error.log').write_text(traceback.format_exc())
                        data={'status':'FAIL','reason':str(exc)}
                        stop=stage=='node' and (
                            isinstance(exc, NodeExit) or
                            str(exc).startswith(('HOST_', 'NODE_RSS_LIMIT', 'NODE_TOTAL_RSS_LIMIT',
                                                 'NODE_CLEANUP_INCOMPLETE')) or
                            isinstance(exc, OSError))
                    row=dict(mode=stage,method=method,phase=phase,batch=batch,role=role,raw_path=str(folder),**data)
                    if previous:
                        append(out/'SUPERSEDED_ATTEMPTS.csv',STAT,previous)
                    done[key]={**row,'batch':str(batch)}
                    if previous:
                        temporary=results.with_suffix('.csv.tmp')
                        with temporary.open('w',newline='') as handle:
                            writer=csv.DictWriter(handle,fieldnames=STAT)
                            writer.writeheader()
                            writer.writerows(done.values())
                        temporary.replace(results)
                    else:
                        append(results,STAT,row)
                    print(iso(),stage,method,phase,batch,role,row['status'],row.get('reason',''),flush=True)
                    if stop:
                        write(out/'STATUS.json',{'state':'STOPPED','completed_cases':len(done),'method':method,
                                                  'reason':row['reason'],'updated':iso()})
                        return
    failures=Counter(r['status'] for r in done.values())
    assert sha(NATIVE)==SHA
    write(out/'STATUS.json',{'state':'FINISHED','completed_cases':len(done),'counts':dict(failures),
                                 'planned_cases':len(methods)*len(roles)*sum(n for _,n in phases),
                                 'not_tested_cases':len(methods)*len(roles)*sum(n for _,n in phases)-len(done),
                                 'updated':iso()})

if __name__=='__main__':
    os.environ['TZ']='Asia/Shanghai'
    time.tzset()
    main()
