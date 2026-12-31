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

NATIVE = PACK/'native/libwasmer.so'
ENV = dict(os.environ,TZ='Asia/Shanghai',LD_LIBRARY_PATH=str(NATIVE.parent),GOMAXPROCS='4',GODEBUG='gctrace=1',GOTRACEBACK='all')
for option in ('CM_WASMER_FORCE_NO_REUSE','CHAINMAKER_WASMER_PROCESS_ISOLATION','CM_CVW_COPY'):
    ENV.pop(option,None)
VARIANT = os.environ['STEP51_VARIANT']
assert VARIANT in ('R0','F0','F1','F2','F3','F4','F5','F6')
assert PACK.name==('payload-plain' if VARIANT in ('R0','F0','F1') else 'payload-arena')
ENV.update(CM_WASMER_FORCE_NO_REUSE='0' if VARIANT == 'R0' else '1',
           CHAINMAKER_WASMER_PROCESS_ISOLATION='0',
           CM_CVW_COPY='1' if VARIANT in ('F1','F3','F4','F5','F6') else '0',
           CM_CVW_COW='1' if VARIANT in ('F4','F5','F6') else '0',
           CM_STEP53_BULK_COPY='1' if VARIANT in ('F5','F6') else '0',
           STEP54B_MODE=VARIANT, STEP54F_SNAPSHOT='1', STEP54F_STACKS='0',
           CM_CVW_STEP51_TRACE='0', CM_WASMER_CLOSE_DRAIN_TRIM='1',
           CM_CVW_STEP51_PROPOSER_REUSE='1' if VARIANT == 'R0' else '0')
ENV.update(json.loads(os.getenv('USER_ENV','{}')))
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
             BENCH_OUTPUT=str(d/'receipts'),STEP41='1',GOMAXPROCS='2',GOGC='100')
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

