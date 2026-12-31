from collections import Counter, defaultdict
from datetime import datetime
import base64, signal, hashlib, csv, math
import json
import os
from pathlib import Path
import re
import shutil
import socket
from statistics import median
import subprocess
import time

import yaml

from run_series import (ENV, GIB, NATIVE, PACK, append, available, command,
                        fixture, iso, percentile, procrss, terminate, write)

P2P, RPC = 21500, 22500
SAMPLE = ('time', 'phase', 'node', 'pid', 'rss_kib', 'peak_rss_kib', 'cpu_seconds',
          'threads','fd','group_bytes','group_tasks','go_gc_count', 'height', 'native_segments', 'native_path', 'host_available_kib')
COMMIT = re.compile(r'commit block \[(\d+)\]\(count:\d+,hash:([0-9a-f]+)\)')
START = re.compile(r'consensus commit block \((\d+)/([0-9a-f]+)\)')
VM_TIME = re.compile(r'invoke vm, tx id:([^,]+), contractName:([^,]+), contractMethod:([^,]+), runtime type:WASMER, runtimeContractResult:(\d+) ,startTime:(\d+), endTime:(\d+)')
VM_GAS = re.compile(r'contract invoke finished, tx:([^,]+), contractName:([^,]+), contractMethod:([^,]+), runtimeContractResult:(\d+), gasUsed:(\d+)')
FRESH = re.compile(r'new instance id: ([0-9a-f]+)')
CLOSE = re.compile(r'CallDeallocate site=CloseInstance instance_id=([0-9a-f]+)')


class NodeExit(RuntimeError):
    pass


def configuration(root):
    evidence = []
    for i in range(1,5):
        org = f'wx-org{i}.chainmaker.org'
        node = root/f'node{i}'
        shutil.copytree(PACK/f'config-template/node{i}', node/'config')
        (node/'bin').mkdir()
        location = node/'config'/org
        cfg = location/'chainmaker.yml'
        raw = cfg.read_text().replace('/ip4/0.0.0.0/tcp/', '/ip4/127.0.0.1/tcp/')
        raw = raw.replace('  host: 0.0.0.0', '  host: 127.0.0.1')
        for n in range(1,5):
            raw = raw.replace(f'/tcp/{21300+n}',f'/tcp/{P2P+n}')
        raw = raw.replace(f'port: {22300+i}',f'port: {RPC+i}')
        cfg.write_text(raw)
        log = location/'log.yml'
        log.write_text(log.read_text().replace('vm: INFO','vm: DEBUG').replace('show_color: true','show_color: false'))
        config = yaml.safe_load(raw)
        chain=location/'chainconfig/bc1.yml'
        if ENV.get('STEP54F_BLOCK_CAP','1000')=='4':
            assert chain.read_text().count('block_tx_capacity: 1000')==1
            chain.write_text(chain.read_text().replace('block_tx_capacity: 1000','block_tx_capacity: 4'))
        genesis = yaml.safe_load(chain.read_text())
        assert genesis['block']['block_tx_capacity']==int(ENV.get('STEP54F_BLOCK_CAP','1000'))
        seeds = config['net']['seeds']
        p2p = f'/ip4/127.0.0.1/tcp/{P2P+i}'
        assert config['net']['listen_addr'] == p2p
        assert config['rpc']['host'] == '127.0.0.1' and config['rpc']['port'] == RPC+i
        assert config['rpc']['tls']['mode'] == 'twoway'
        assert config['net']['provider'] == 'LibP2P'
        assert not config['monitor']['enabled'] and not config['pprof']['enabled']
        assert not config['vm']['go']['enable'] and not config['vm']['java']['enable']
        assert genesis['chain_id'] == 'chain1' and genesis['consensus']['type'] == 1
        assert len(seeds) == 4 and all(seeds[n-1].startswith(f'/ip4/127.0.0.1/tcp/{P2P+n}/p2p/') for n in range(1,5))
        assert {v.split('/')[-1] for v in seeds} == {v['node_id'][0] for v in genesis['consensus']['nodes']}
        store = (node/'bin'/config['storage']['store_path']).resolve()
        assert store.is_relative_to(node) and not store.exists()
        for port in (P2P+i, RPC+i):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                sock.bind(('127.0.0.1',port))
        certs = location/'certs'
        client = certs/'user/client1/client1'
        sdk = {'chain_id':'chain1','org_id':org,
               'rpc_client':{'max_receive_message_size':32,'max_send_message_size':32},
               'nodes':[{'node_addr':f'127.0.0.1:{RPC+i}','conn_cnt':1,'enable_tls':True,
                         'tls_host_name':'chainmaker.org','trust_root_paths':[str(certs/'ca'/org)]}]}
        for field, ext in [('user_crt_file_path','tls.crt'),('user_key_file_path','tls.key'),
                           ('user_sign_crt_file_path','sign.crt'),('user_sign_key_file_path','sign.key')]:
            path = client.with_suffix('.'+ext)
            assert path.is_file(), path
            sdk[field] = str(path)
        (node/'sdk.yml').write_text(yaml.safe_dump({'chain_client':sdk}))
        evidence.append({'node':i,'org':org,'p2p':p2p,'rpc':sdk['nodes'][0]['node_addr'],'seeds':seeds,
                         'gas_accounting':genesis['account_config']['enable_gas'],'ledger':str(store),'config':str(cfg)})
    return evidence


def json_rows(path):
    with path.open(errors='replace') as handle:
        for line in handle:
            if line.startswith('{'):
                yield json.loads(line)


def log_lines(node):
    # Mirror Toolkit's step54Logs across a calendar-hour boundary. Exclude the symlink.
    for file in sorted((node/'log').glob('system.log.20*')) or [node/'log/system.log']:
        with file.open(errors='replace') as handle:
            yield from handle


class Network:
    def __init__(self,args,folder):
        self.args, self.folder = args, folder
        self.root = folder/'network'
        self.nodes, self.observed, self.peak = {}, set(), 0
        self.next_sample = 0
        self.phase = 'configure'
        self.gc, self.offsets, self.heights = {}, {}, defaultdict(int)
        self.last_activity = time.monotonic()

    def event(self,message):
        with (self.folder/'events.log').open('a') as out:
            print(iso(), message, file=out)

    def start(self):
        configs = configuration(self.root)
        write(self.folder/'config.json',configs)
        self.phase = 'startup'
        for item in configs:
            i = item['node']
            console = self.folder/f'node{i}.console.log'
            with console.open('x') as out:
                p = subprocess.Popen(command('chainmaker','start','-c',item['config']),
                                     cwd=self.root/f'node{i}/bin',env=ENV,stdout=out,stderr=subprocess.STDOUT,
                                     start_new_session=True)
            self.nodes[i] = p
            self.event(f'node{i} pid={p.pid}')
        deadline = time.monotonic()+35
        while time.monotonic()<deadline:
            self.guard()
            ready=0
            for i in self.nodes:
                try:
                    with socket.create_connection(('127.0.0.1',RPC+i),.1):
                        ready+=1
                except OSError:
                    pass
            if ready==4:
                settings = ('CM_WASMER_FORCE_NO_REUSE', 'CM_CVW_COPY', 'CHAINMAKER_WASMER_PROCESS_ISOLATION', 'CM_CVW_COW', 'CM_CVW_STEP51_PROPOSER_REUSE','CM_STEP53_BULK_COPY','STEP54B_MODE','STEP54F_SNAPSHOT','STEP54F_STACKS','CM_WASMER_CLOSE_DRAIN_TRIM','GOMAXPROCS','CM_CVW_STEP51_TRACE')
                expected = {key:ENV[key] for key in settings}
                expected.update({k:ENV[k] for k in ("GROUP","F7_K") if k in ENV})
                identities = {}
                for i, p in self.nodes.items():
                    proc = Path(f'/proc/{p.pid}')
                    actual = {}
                    for part in (proc/'environ').read_bytes().split(b'\0'):
                        key, _, value = part.partition(b'=')
                        if key.decode(errors='replace') in expected:
                            actual[key.decode()] = value.decode()
                    exe = (proc/'exe').resolve(strict=True)
                    if actual != expected or exe != (PACK/'bin/chainmaker').resolve():
                        raise NodeExit(f'node{i} unexpected process execution identity: {actual}, {exe}')
                    identities[i] = {'pid':p.pid, 'binary':str(exe), 'wasmer_env':actual}
                    hashes=(PACK.parent.parent/"sha").read_text().split(); elf=hashlib.file_digest((proc/"exe").open("rb"),"sha256").hexdigest();lib=hashlib.file_digest(NATIVE.open("rb"),"sha256").hexdigest();assert lib==hashes[0] and elf==hashes[1];identities[i].update(elf=elf,native=lib)
                write(self.folder/'execution-identity.json', identities)
                self.event('four RPC ports up, handbook 25s settling period')
                ready_at=time.monotonic()+25
                while time.monotonic()<ready_at:
                    self.guard()
                    time.sleep(.2)
                self.event('end of settling period')
                return
            time.sleep(.2)
        raise TimeoutError('four RPC listeners did not open')

    def guard(self, *, force=False):
        for i,p in self.nodes.items():
            if p.poll() is not None:
                raise NodeExit(f'node{i} exited unexpectedly, rc={p.returncode}, phase={self.phase}')
        now = time.monotonic()
        if not force and now < self.next_sample:
            return
        self.next_sample = now+(.2 if self.args.node_gib >= 18 else 1)
        available_kib = available()
        cgroup_path = Path('/sys/fs/cgroup') / Path('/proc/self/cgroup').read_text().strip().split(':')[-1].lstrip('/')
        current_file = cgroup_path / 'memory.current'
        if current_file.exists():
            cgroup_bytes = int(current_file.read_text())
            if not hasattr(self,'cg'):
                self.cg=cgroup_path
                self.cgsample('before')
        if shutil.disk_usage(self.folder).free < 24*1024**3:
            raise RuntimeError('HOST_DISK_FLOOR_24_GIB')
        total=0
        for i,p in self.nodes.items():
            try:
                proc=Path(f'/proc/{p.pid}')
                vals=procrss(p.pid)
                rss,peak=vals.get('VmRSS',0),vals.get('VmHWM',0)
                total+=rss
                self.peak=max(self.peak,peak)
                points=(proc/'stat').read_text().rsplit(')',1)[1].split()
                cpu=(int(points[11])+int(points[12]))/os.sysconf('SC_CLK_TCK')
                maps=[line for line in (proc/'maps').read_text().splitlines() if 'libwasmer.so' in line]
            except (FileNotFoundError,ProcessLookupError):
                continue
            if maps:
                paths={line.split(maxsplit=5)[-1] for line in maps}
                if paths!={str(NATIVE)}: raise NodeExit(f'node{i} unexpected Native mapping {paths}')
                if i not in self.observed:
                    (self.folder/f'node{i}.native.maps').write_text('\n'.join(maps)+'\n')
                    self.observed.add(i)
            for file in (self.folder/f'node{i}.console.log',self.root/f'node{i}/log/system.log'):
                if not file.exists():
                    continue
                with file.open(errors='replace') as handle:
                    offset=self.offsets.get(file,0)
                    handle.seek(offset if file.stat().st_size>=offset else 0)
                    for line in iter(handle.readline,''):
                        if line.startswith('gc '): self.gc[i]=line.split()[1]
                        if match:=COMMIT.search(line):
                            self.heights[i]=int(match[1])
                            self.last_activity=now
                    self.offsets[file]=handle.tell()
            append(self.folder/'resources.csv',SAMPLE,
                   dict(time=datetime.now().timestamp(),phase=self.phase,node=i,pid=p.pid,rss_kib=rss,peak_rss_kib=peak,
                        threads=vals.get('Threads',0),fd=len(os.listdir(proc/'fd')),group_bytes=cgroup_bytes,
                        group_tasks=int((self.cg/'pids.current').read_text()),cpu_seconds=cpu,go_gc_count=self.gc.get(i,0),height=self.heights[i],
                        native_segments=len(maps),native_path=str(NATIVE) if maps else '',
                        host_available_kib=available_kib))

    def sdk(self, label, action, *args, timeout):
        self.phase = label
        self.last_activity=time.monotonic()
        result=self.folder/f'{label}.jsonl'
        with result.open('x') as output, (self.folder/f'{label}.stderr.log').open('x') as error:
            env=ENV.copy()
            if label=='invoke':
                env.update(BENCH_NODE_FIXTURE=str(args[0]),STEP54F_NETWORK=str(self.root),STEP54F_GUEST=str(args[1]))
                cmd=[str(PACK.parent/'client.py'),action,str(self.root),*map(str,args)]
            else:
                cmd=[str(PACK.parent/"sender"),action,str(self.root),*map(str,args)]
            self.event('command '+str(cmd))
            p=subprocess.Popen(cmd,cwd=self.folder,env=env,
                               stdout=output,stderr=error,start_new_session=True)
            try:
                start=time.monotonic()
                while p.poll() is None:
                    self.guard()
                    if label=='invoke' and time.monotonic()-self.last_activity>120:
                        raise TimeoutError('no new block commit for 120s')
                    time.sleep(.2)
                self.guard()
            finally:
                terminate(p)
        return p.returncode,result

    def cgsample(self,label):
        fs=('memory.max','memory.swap.max','memory.current','memory.events','memory.peak','memory.stat','cpu.stat','pids.events','pids.current','pids.peak','pids.max')
        write(self.folder/('cgroup-'+label+'.json'),{k:(self.cg/k).read_text().strip() for k in fs if (self.cg/k).is_file()})

    def snapshot(self):
        self.phase='after-ledger'
        for i,p in self.nodes.items():
            if not Path(f'/proc/{p.pid}/exe').samefile(PACK/'bin/chainmaker'): raise NodeExit('PID changed')
            p.send_signal(signal.SIGUSR2)
        for i,p in self.nodes.items():
            f=self.root/f'node{i}/bin/step54f-01.json'
            deadline=time.monotonic()+5
            while not f.is_file() and time.monotonic()<deadline:
                self.guard()
                time.sleep(.02)
            shutil.copyfile(f,self.folder/f'node{i}.runtime.json')
        self.guard(force=True)

    def cleanup(self):
        self.phase='shutdown'
        errors=[]
        for i,p in self.nodes.items():
            try:
                terminate(p)
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f'node{i} pid={p.pid} {type(exc).__name__}')
                self.event(f'node{i} cleanup incomplete pid={p.pid} error={type(exc).__name__}')
                continue
            self.event(f'node{i} stopped rc={p.returncode}')
        if hasattr(self,'cg'):
            self.cgsample('after')
        if errors:
            raise NodeExit('NODE_CLEANUP_INCOMPLETE ' + ', '.join(errors))


def decoded(value):
    return base64.b64decode(value or '').decode(errors='replace')


def semantic(plan,target,row):
    result = decoded(row['result'].get('result'))
    expected=plan.get('expected') or ''
    if expected=='@OWNER':
        import hashlib
        expected=hashlib.sha256(f'owner-{target["index"]+1}'.encode()).hexdigest()[:40]
    params=target['params']
    if plan['contract']=='erc721' and plan['method']=='tokenURI':
        expected='https://chainmaker.org.cn/'+params['tokenId']
    kind=plan['kind']
    writes={(w.get('contract_name'),decoded(w.get('key'))):decoded(w.get('value'))
            for w in row['rw_set'].get('tx_writes',[])}
    events=row['result'].get('contract_event',[])
    if row['tx_code'] or row['result'].get('code',0) or (expected and not result.startswith(expected)):
        return False
    if kind=='compute': return result.startswith('success '+plan['method'])
    if kind=='big_size': return result==str(len(params['data']))
    if kind=='big_multi': return result==str(sum(len(v) for k,v in params.items() if k.startswith('data')))
    if kind=='io': return result=='100' and len(writes)==100 and all(len(v)==256 for v in writes.values())
    if kind in ('erc_mint','erc_mint2_partial'):
        token=params['tokenId']
        latest=json.loads(writes.get(('erc721','tokenInfo#'+token+'_latestTxInfo'),'{}'))
        if not (latest.get('TxId')==target['tx_id'] and latest.get('To')==params['to'] and latest.get('BlockHeight')==row['block_height']):
            return False
        if kind=='erc_mint2_partial':
            return len(writes)==1 and not events
        to=params['to']
        return (writes.get(('erc721','tokenIds#'+token))==to and
                writes.get(('erc721',f'accountInfo#{to}_{token}'))=='1' and
                writes.get(('erc721','balanceInfo#'+to))=='1' and
                writes.get(('erc721',f'tokenInfo#{token}_metadata'), '')==params.get('metadata',''))
    if kind=='erc_transfer': return writes.get(('erc721','tokenIds#'+params['tokenId']))==params['to'] and bool(events)
    if kind=='erc_approve': return writes.get(('erc721','tokenApprove#'+params['tokenId']))==params['to']
    if kind=='erc_approval_all': return len(events)==1 and len(writes)==1
    if kind=='erc_unapproved': return not result
    if kind=='erc_tokens':
        tokens={key.lower(): value for key, value in json.loads(result).items()}
        return tokens.get('account')==params['account'] and tokens.get('tokens')==[str(target['index']+1)]
    if kind=='erc_latest': return 'tokenLatestTxInfo is ' in result
    if kind in ('fact','fact_find','fact_save'): return params['file_hash'] in result
    if kind=='identity_add': return writes.get(('identity','identity#'+params['address']))=='1'
    if kind=='identity_remove': return writes.get(('identity','identity#'+params['address']))==''
    if kind=='identity_admin': return ','.join(json.loads(writes.get(('identity','identity#adminAddress'),'[]')))==params['address']
    if kind=='identity_address': return bool(re.fullmatch(r'[0-9a-fA-F]{40}',result))
    if kind=='caller_address': return bool(re.search(r'[0-9a-fA-F]{40}',result))
    if kind in ('itinerary_save','itinerary_history'): return json.loads(result).get('code')==200
    if kind=='raffle_register': return writes.get(('raffle','peoples'))==params['peoples']
    if kind=='raffle_draw': return result.startswith('num: ') and ('raffle','peoples') in writes
    if kind=='buyNow': return writes.get(('erc721','tokenIds#'+params['tokenId']))==params['to']
    return True


def canonical(row):
    copy=dict(row)
    copy.pop('node')
    copy['rw_set']=dict(row['rw_set'])
    for key in ('tx_reads','tx_writes'):
        if key in copy['rw_set']:
            copy['rw_set'][key]=sorted(copy['rw_set'][key],key=lambda value:json.dumps(value,sort_keys=True))
    return copy


def traces(net,plan,targets):
    metrics={'vm':[],'commits':{},'consensus':{},'instances':{},'gas_mismatch':[]}
    for i in net.nodes:
        creates,closes=set(),set()
        active=0
        for line in log_lines(net.root/f'node{i}'):
            if match:=COMMIT.search(line):
                metrics['commits'][i,int(match[1]),match[2]]=datetime.strptime(line[:23],'%Y-%m-%d %H:%M:%S.%f').timestamp()
            if match:=START.search(line):
                metrics['consensus'][i,int(match[1]),match[2]]=datetime.strptime(line[:23],'%Y-%m-%d %H:%M:%S.%f').timestamp()
            if match:=VM_TIME.search(line):
                if (match[2],match[3])==(plan['contract'],plan['method']) and match[1] in targets:
                    a,b=int(match[5]),int(match[6])
                    metrics['vm'].append((a,b))
                    append(net.folder/'vm-execution.csv',('node','tx_id','result_code','start_ns','end_ns','elapsed_ns'),
                           dict(node=i,tx_id=match[1],result_code=match[4],start_ns=a,end_ns=b,elapsed_ns=b-a))
            if match:=VM_GAS.search(line):
                if (match[2],match[3])==(plan['contract'],plan['method']) and match[1] in targets:
                    append(net.folder/'vm-gas.csv',('node','tx_id','result_code','gas_used'),
                           dict(node=i,tx_id=match[1],result_code=match[4],gas_used=match[5]))
            if 'gas precheck mismatch,' in line:
                metrics['gas_mismatch'].append({'node':i,'line':line.rstrip()})
            if match:=FRESH.search(line):
                creates.add(match[1])
            if match:=CLOSE.search(line):
                closes.add(match[1])
            if 'wasm_store_delete' in line: active+=1
        metrics['instances'][i]={'create_log_ids':len(creates),'close_log_ids':len(closes),'paired_log_ids':len(creates&closes),
                                  'wasm_store_delete_log_lines':active,
                                  'pool_checkout_count':'NOT_TESTED','pool_size':'NOT_TESTED'}
    write(net.folder/'instance-observations.json',metrics['instances'])
    write(net.folder/'gas-mismatch.json',{'status':'NOT_TRIGGERED' if not metrics['gas_mismatch'] else 'OBSERVED',
                                          'entries':metrics['gas_mismatch']})
    return metrics


def node_case(args,d,method,phase,role):
    n=int(ENV['COUNT']);plan=fixture(method,int(ENV['COUNT']) if method in (PACK.parent/'writes').read_text().split() else 40)
    if plan.get('per_target_setup'):
        inventory={'peoples':[{'num':i+1,'name':str(i+1)} for i in range(n+2)]}
        plan['setup']=[{'contract':'raffle','method':'registerAll','params':{'peoples':json.dumps(inventory,separators=(',',':'))}}]
        plan['per_target_setup']={}
    path=d/'fixture.json'
    write(path,plan)
    (d/'clients.yml').write_text(yaml.safe_dump(dict(node_num=4)))
    (d/'const_config.yml').write_text(yaml.safe_dump(dict(chain_information=dict(model='PermissionWithCert'),
        contract_configurable_parameters=dict(contract_name=plan['contract'],file_name=plan['contract'],contract_type='go',runtime_type='WASMER',contract_method=plan['method'],params=''),
        pressure_configurable_parameters=dict(thread_num=int(ENV['THREADS']),loop_num=n//int(ENV['THREADS']),sleep_time=int(ENV['INTERVAL']),climb_time=5,add_option='no'))))
    write(d/'identity.json',{'profile':ENV['STEP51_VARIANT'],'block_tx_capacity':ENV.get('STEP54F_BLOCK_CAP','1000'),
        'sha256':{str(f.relative_to(PACK)):hashlib.file_digest(f.open('rb'),'sha256').hexdigest() for f in [
             PACK/'bin/chainmaker',NATIVE,*[PACK/f'guest/{name}.wasm' for name in plan['initial_contracts']]]}})
    net=Network(args,d)
    try:
        net.start()
        for attempt in range(4):
            rc,heads=net.sdk(f'startup-head-{attempt}','head',timeout=12)
            startup=list(json_rows(heads))
            if not rc and len(startup)==4 and all(row['header']==startup[0]['header'] for row in startup):
                break
            time.sleep(.4)
        else:
            raise RuntimeError('four RPC genesis heads did not converge')
        net.guard(force=True)
        missing_nodes = set(net.nodes) - net.observed
        if missing_nodes:
            raise NodeExit(f'Native mapping missing after RPC startup: nodes {sorted(missing_nodes)}')
        ports=' or '.join(f'sport = :{P2P+i} or dport = :{P2P+i}' for i in net.nodes)
        with (d/'p2p-established.txt').open('w') as evidence:
            subprocess.run(['ss','-tnp','state','established',f'( {ports} )'],stdout=evidence,check=True)
        rc, invocation=net.sdk('invoke','run',path,PACK/"guest",timeout=1800)
        submitted={}; targets={t['tx_id']:t for t in plan['targets']}
        for row in json_rows(invocation):
            if row.get('kind')=='submission': submitted[row['tx_id']]=row
            if row.get('kind')=='actual_targets': targets={t['tx_id']:t for t in row['targets']}
        if rc and not submitted:
            raise RuntimeError(f'deploy or setup failed, sdk exit={rc}; see invoke.stderr.log')
        plan=json.load(open(path)); plan["n"]=int(ENV['COUNT'])
        if plan['contract']=='bigInput':
            for x in targets.values():x['params']=plan['targets'][0]['params']
        if method=='exchange.buyNow' and len(submitted)==n:
            # Pool eviction may precede ledger completion. Keep original admission.
            deadline=time.monotonic()+3600
            want=n+len(plan['initial_contracts'])+len(plan['setup'])
            offsets={}; counts={i:{} for i in net.nodes}
            while True:
                net.guard()
                for i in net.nodes:
                    file=net.root/f'node{i}/log/system.log'
                    with file.open(errors='replace') as fp:
                        fp.seek(offsets.get(i,0))
                        for line in iter(fp.readline,''):
                            if match:=re.search(r'commit block \\[(\\d+)\\]\\(count:(\\d+),hash:',line):
                                counts[i][match[1]]=int(match[2])
                        offsets[i]=fp.tell()
                totals=[sum(c.values()) for c in counts.values()]
                with (d/'drain-monitor').open('a') as out:print(time.time(),want,totals,file=out)
                if min(totals)>=want or time.monotonic()>deadline or time.monotonic()-net.last_activity>120:break
                time.sleep(1)
        collect_rc,receipts=net.sdk('collect','collect',path,timeout=1200)
        net.guard()
        net.snapshot()
        stats=traces(net,plan,targets)
        observed, headers=defaultdict(dict),defaultdict(dict)
        for row in json_rows(receipts):
            if row.get('kind')=='receipt':
                observed[row['tx_id']][row['node']]=row
            if row.get('kind')=='commit_header':
                headers[row['height']][row['node']]=row['header']
        committed,failed,latencies,commit_times,consensus_wait=[],[],[],[],[]
        gases=set()
        gas_columns=('tx_id','gas_used','tx_code','result_code','block_height','block_hash',
                     'four_node_receipts_equal','semantic_ok','client_to_ledger_ms','first_qc_to_last_ledger_ms')
        for id,item in observed.items():
            row=item[min(item)]
            height=row['block_height']
            head=base64.b64decode(headers.get(height,{}).get(min(item),{}).get('block_hash','')).hex()
            # SDK transaction-with-RWSet can omit the hash. Resolve from the
            # four complete headers and require the same height in all receipts.
            block_hash=row['block_hash'] or head
            equal=(len(item)==4 and len(headers[height])==4 and bool(head) and block_hash==head and
                   all(canonical(other)==canonical(row) for other in item.values()) and
                   all(header==headers[height][1] for header in headers[height].values()))
            try:
                valid=semantic(plan,targets[id],row)
            except (ValueError,KeyError,TypeError):
                valid=False
            gas=row['result'].get('gas_used',0)
            gases.add(gas)
            times=[t for (i,h,b),t in stats['commits'].items() if h==height and b==block_hash]
            qcs=[t for (i,h,b),t in stats['consensus'].items() if h==height and b==block_hash]
            ending=max(times) if len(times)==4 else None
            begin=submitted.get(id,{}).get('started_ns')
            e2e=(ending-begin/1e9)*1000 if ending and begin else None
            qc=(ending-min(qcs))*1000 if ending and qcs else None
            append(d/'gas-per-tx.csv',gas_columns,
                   dict(tx_id=id,gas_used=gas,tx_code=row['tx_code'],result_code=row['result'].get('code',0),
                        block_height=height,block_hash=block_hash,four_node_receipts_equal=equal,semantic_ok=valid,
                        client_to_ledger_ms=e2e,first_qc_to_last_ledger_ms=qc))
            if equal and valid:
                committed.append(id)
                if ending: commit_times.append(ending)
                if e2e is not None: latencies.append(e2e)
                if qc is not None: consensus_wait.append(qc)
            else:
                failed.append({'tx_id':id,'nodes':sorted(item),'receipts_equal':equal,'semantic_ok':valid,
                               'result':decoded(row['result'].get('result')),'message':row['result'].get('message','')})
        vm_times=[(b-a)/1e6 for a,b in stats['vm']]
        span=((max(b for a,b in stats['vm'])-min(a for a,b in stats['vm']))/1e9) if stats['vm'] else 0
        started=min((row['started_ns'] for row in submitted.values()),default=0)/1e9
        tps=len(committed)/(max(commit_times)-started) if started and commit_times and max(commit_times)>started else None
        write(d/'verification.json',{'submitted':len(submitted),'accepted':sum(row['accepted'] for row in submitted.values()),
                                       'planned':n,'committed_success':len(committed),'failed':failed,
                                       'missing_tx_ids':sorted(set(targets)-set(observed)),
                                       'committed_tps':tps,'vm_log_tps':len(vm_times)/span if span else None,
                                       'vm_invocations':len(vm_times),'vm_median_ms':median(vm_times) if vm_times else None,
                                       'vm_p95_ms':percentile(vm_times) if vm_times else None,
                                       'e2e_samples':len(latencies),'e2e_median_ms':median(latencies) if latencies else None,
                                       'e2e_p95_ms':percentile(latencies) if latencies else None,
                                       'qc_to_ledger_samples':len(consensus_wait),
                                       'qc_to_ledger_median_ms':median(consensus_wait) if consensus_wait else None,
                                       'qc_to_ledger_p95_ms':percentile(consensus_wait) if consensus_wait else None})
        from validate_f import verify
        evidence=verify(d,plan,targets,submitted,observed,stats,rc,collect_rc,committed,commit_times,tps)
        write(d/'admission.json',evidence)
        ok=(evidence['ok'] and not rc and not collect_rc and len(committed)==n and len(submitted)==n and
            all(row['accepted'] for row in submitted.values()) and len(vm_times)>=4*n)
        return dict(status='PASS' if ok else 'FAIL',sent=len(submitted),committed=len(committed),
                    tps=tps if ok else None,p50_ms=median(vm_times) if vm_times else None,
                    p95_ms=percentile(vm_times) if vm_times else None,gas_values=json.dumps(sorted(gases)),
                    peak_rss_kib=net.peak, reason='' if ok else ','.join(evidence['issues'])+f' {len(committed)}/{n} verified, sdk exit={rc}/{collect_rc}, VM logs={len(vm_times)}')
    finally:
        net.cleanup()
