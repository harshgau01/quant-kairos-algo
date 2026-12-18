import os,time,hmac,hashlib,json,requests
from urllib.parse import urlencode
from hosting import profile
BASE='https://api.india.delta.exchange'
TESTNET='https://cdn-ind.testnet.deltaex.org'
class Delta:
 def __init__(self):
  self.environment=profile()
  self.base=TESTNET if self.environment=='testnet' else BASE
  self.key=os.getenv('DEMO_DELTA_API_KEY' if self.environment=='testnet' else 'DELTA_API_KEY',''); self.secret=os.getenv('DEMO_DELTA_API_SECRET' if self.environment=='testnet' else 'DELTA_API_SECRET','')
 def call(self,method,path,params=None,body=None,auth=False,full=False):
  if self.environment=='virtual' and (auth or method!='GET'):raise ValueError('Virtual profile permits only public reads')
  query='?'+urlencode(params) if params else ''; payload=json.dumps(body,separators=(',',':')) if body is not None else ''
  headers={'Accept':'application/json','Content-Type':'application/json','User-Agent':'QuantKairos/2.0'}
  if auth:
   if self.environment=='virtual':raise ValueError('Virtual profile blocks all private exchange calls')
   if not self.key or not self.secret: raise ValueError('API credentials not configured')
   ts=str(int(time.time())); sig=hmac.new(self.secret.encode(),(method+ts+path+query+payload).encode(),hashlib.sha256).hexdigest()
   headers.update({'api-key':self.key,'timestamp':ts,'signature':sig})
  r=requests.request(method,self.base+path+query,headers=headers,data=payload or None,timeout=10,allow_redirects=False)
  try: d=r.json()
  except ValueError: raise RuntimeError('HTTP '+str(r.status_code))
  if not r.ok or not d.get('success'): raise RuntimeError('HTTP '+str(r.status_code)+' '+str(d.get('error',{}).get('code','unknown')))
  return d if full else d['result']
 def check(self,symbol):
  t=self.call('GET','/v2/tickers/'+symbol); return {'price':t.get('close'),'oi':t.get('oi_contracts',t.get('oi'))}
 def auth_check(self):
  self.call('GET','/v2/wallet/balances',auth=True);return 'Authenticated wallet request successful'
