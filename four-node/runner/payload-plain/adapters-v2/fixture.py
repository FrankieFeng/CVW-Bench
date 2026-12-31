import json,copy,re,yaml,hashlib
from support import *
OWNER='8acfaca5eeec9f6f7c23c4ffac969b86f27799b0';TO='818fac1ac51525aeedf619a9a339b95854930159'
def fixture(method,n=3):
 c,m=method.split('.');old=json.loads((OLD37/'inputs'/(c+'_'+m+'-case.json')).read_text());x={k:old.get(k) for k in ['case','contract','method','params','setup','expected','kind']};x['initial_contracts']=['identity','erc721','exchange'] if c=='exchange' else [c];x['targets']=[];x['setup']=[];x['checks']={}
 def step(method,params,contract=c):return {'contract':contract,'method':method,'params':params}
 for i in range(n):
  args=copy.deepcopy(old['params']);steps=copy.deepcopy(old.get('setup',[]));suffix=str(i+1)
  if c=='erc721':
   # All setup transactions are real VM invocations. Each target gets a unique
   # token/account so later calls cannot accidentally exercise duplicate mint.
   owner=OWNER if m in ['name','symbol'] else hashlib.sha256(('owner-'+suffix).encode()).hexdigest()[:40]
   if m in ['mint','mint2']:args.update(tokenId=suffix,to=owner)
   if 'account' in args:args['account']=owner
   if 'tokenId' in args:args['tokenId']=suffix
   if m=='setApprovalForAll2':args['approvalFrom']=owner
   if m=='transferFrom':args.update(from_=owner);args['from']=args.pop('from_')
   for s in steps:
    s['contract']=c
    if 'tokenId' in s['params']:s['params']['tokenId']=suffix
    if s['method']=='mint':s['params']['to']=owner
    if s['method']=='setApprovalForAll2':s['params']['approvalFrom']=owner
   if m=='ownerOf':x['expected']='@OWNER'
   if m=='accountTokens':x['expected']=''
  elif c=='fact':
   key=hashlib.sha256(('file-'+suffix).encode()).hexdigest();args['file_hash']=key
   for s in steps:s['contract']=c;s['params']['file_hash']=key
   x['expected']='' # checked against decoded stored object, not legacy literals
  elif c=='identity' and 'address' in args:
   address=hashlib.sha256(('address-'+suffix).encode()).hexdigest()[:40];args['address']=address
   for s in steps:s['contract']=c;s['params']['address']=address
  elif c=='itinerary':
   args['phone']=str(13800000000+i)
   for s in steps:s['contract']=c;s['params']['phone']=args['phone']
  elif c=='exchange':args['tokenId']=suffix
  elif c=='raffle':
   # Raffle draw consumes its inventory; regenerate the same legitimate draw
   # state before each target outside the measured target entry.
   if m=='raffle':
    for s in steps:s['contract']=c
    x.setdefault('per_target_setup',{})[str(i)]=steps;steps=[]
   if m in ['raffle','registRaffle']:args['timestamp']=str(1700000000+i);x['expected']=''
  for s in steps:s.setdefault('contract',c)
  x['setup']+=steps
  x['targets'].append({'index':i,'tx_id':hashlib.sha256(('cvw37-v1|'+method+'|'+suffix).encode()).hexdigest(),'params':args})
 x['n']=n
 return x
def inventory(run):
 rows=[];specs=[];source=run/'guests/source/chainmaker/testdata-instrument';audit=run/'audit/method-source';audit.mkdir(parents=True,exist_ok=True)
 for item in METHODS:
  method=item['contract']+'.'+item['method'];x=fixture(method,config()['preflight_calls']);f=source/item['contract']/(item['contract']+'.go')
  if not f.exists():
   files=list((source/item['contract']).glob('*.go'));text='\n'.join(p.read_text() for p in files)
  else:text=f.read_text()
  match=re.search(r'//go:wasmexport\s+'+re.escape(item['method'])+r'\s*\n',text)
  exported=bool(match);reason='';status='NOT_RUN'
  if not exported:status='INVALID_FIXTURE';reason='target export missing from fixed source'
  if match:
   end=text.find('\nfunc ',match.end()+20);excerpt=text[match.start():end if end>0 else len(text)];(audit/(method+'.go.txt')).write_text(excerpt)
  path=run/'fixtures'/(method+'.json')
  if path.exists():assert json.loads(path.read_text())==x,'fixture changed; preserve old Run ID and create a new run: '+method
  else:write_json(path,x)
  rows.append({'method':method,'status':status,'reason':reason,'source_export':exported,'params':','.join(x['params']),'initial_contracts':','.join(x['initial_contracts']),'setup_calls':len(x['setup']),'per_target_setup':bool(x.get('per_target_setup')),'fixture_path':str(path),'fixture_sha':sha(path)})
  specs.append({'method':method,'fixture':str(path.relative_to(run)),'status':status,'reason':reason})
 write_csv(run/'FIXTURE_STATUS.csv',rows);(ROOT/'config/methods.yaml').write_text(yaml.safe_dump({'methods':specs},allow_unicode=True,sort_keys=False))
