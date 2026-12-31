#!/usr/bin/python3
from pathlib import Path as P
import os,sys,subprocess as sp,json,time
n=int(os.environ['COUNT']);threads=int(os.environ['THREADS'])
base=P(__file__).resolve().parent
root,path=map(P,sys.argv[2:4])
sp.run([base/'sender',*sys.argv[1:]],check=True)
p=json.load(open(path));t=p['targets'][0]
P('pairs.json').write_text(json.dumps([dict(key=k,value=v,unique=False) for k,v in t['params'].items()]))
cert=root/'node1/config/wx-org1.chainmaker.org/certs/user/admin1'
args=[base/'cmc','parallel','invoke',f'--loop-num={n//threads}',f'--thread-num={threads}','--timeout=6320000','--sleep-time='+os.environ.get('INTERVAL','20'),'--climb-time=5','--show-key=false','--contract-name='+p['contract'],'--method='+p['method'],'--pairs=','--pairs-file=pairs.json','--hosts=127.0.0.1:12301','--auth-type=1','--org-IDs=wx-org1.chainmaker.org','--hash-algorithm=SHA256','--chain-id=chain1','--output-result']
for a,b in [('user-keys','tls.key'),('user-crts','tls.crt'),('sign-crts','sign.crt'),('sign-keys','sign.key')]:args.append('--'+a+'='+str(cert/('admin1.'+b)))
def send(p,t,setup=False):
 if setup:
  P('pairs.json').write_text(json.dumps([dict(key=k,value=v,unique=False) for k,v in t['params'].items()]))
 dynamic=setup or os.environ['DYNAMIC']=='1'
 os.environ.update(CONTRACT=p['contract'],METHOD=p['method'])
 if dynamic:P('dynamic.json').write_text(json.dumps(p['targets']))
 P('args.json').write_text(json.dumps(list(map(str,args))))
 r=sp.Popen([base/('dynamic' if dynamic else 'relay'),cert.parents[1]],stdout=open('acks','w'))
 try:
  time.sleep(1.5);assert r.poll() is None and P('pool').stat().st_size
  with open('cmc.raw','w') as f:sp.run([("--method="+p["method"] if str(z).startswith("--method=") else z) for z in args],check=True,stdout=f,stderr=sp.STDOUT)
  end=time.time_ns()
  while r.poll() is None:
   time.sleep(1);q=P('pool').read_text().splitlines()
   if len(q)>=3 and all(int(l.split()[0])>end and l.endswith(' 0') for l in q[-3:]):break
 finally:r.terminate();r.wait()
 ids=[l.split() for l in open('ids')];ack={i:(int(a),b=='true') for i,a,b in map(str.split,open('acks'))}
 if setup:
  assert len(ack)==n and all(y for _,y in ack.values());return
 p['n']=n;p['targets']=[dict(p['targets'][k] if dynamic else t,tx_id=i) for k,(i,a) in enumerate(ids)]
 if p['contract']=='bigInput':
  for item in p['targets'][1:]:item['params']={}
 path.write_text(json.dumps(p))
 print(json.dumps(dict(kind='actual_targets',targets=p['targets'])))
 for i,a in ids:print(json.dumps(dict(kind='submission',tx_id=i,node=1,started_ns=int(a),ack_ns=ack[i][0],accepted=ack[i][1])))

if p['method'] in ['approve']:
 work=P.cwd();P('auth').mkdir();os.chdir('auth')
 a=dict(p,method='setApprovalForAll2',targets=[dict(params=q['params']) for q in p['setup'] if q['method']=='setApprovalForAll2'])
 send(a,a['targets'][0],True)
 os.chdir(work)
send(p,t)
