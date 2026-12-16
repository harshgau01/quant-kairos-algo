import os,time,hmac,hashlib,json,requests
from urllib.parse import urlencode
BASE='https://api.india.delta.exchange'
class Delta:
 def __init__(self):
  self.key=os.getenv('DELTA_API_KEY',''); self.secret=os.getenv('DELTA_API_SECRET','')
 def call(self,method,path,params=None,body=None,auth=False):
  query='?'+urlencode(params) if params else ''; payload=json.dumps(body,separators=(',',':')) if body is not None else ''
  headers={'Accept':'application/json','Content-Type':'application/json','User-Agent':'QuantKairos/2.0'}
  if auth:
   if not self.key or not self.secret: raise ValueError('API credentials not configured')
   ts=str(int(time.time())); sig=hmac.new(self.secret.encode(),(method+ts+path+query+payload).encode(),hashlib.sha256).hexdigest()
   headers.update({'api-key':self.key,'timestamp':ts,'signature':sig})
  r=requests.request(method,BASE+path+query,headers=headers,data=payload or None,timeout=10)
  try: d=r.json()
  except ValueError: raise RuntimeError('HTTP '+str(r.status_code))
  if not r.ok or not d.get('success'): raise RuntimeError('HTTP '+str(r.status_code)+' '+str(d.get('error',{}).get('code','unknown')))
  return d['result']
 def check(self,symbol):
  t=self.call('GET','/v2/tickers/'+symbol); return {'price':t.get('close'),'oi':t.get('oi_contracts',t.get('oi'))}
 def auth_check(self):
  self.call('GET','/v2/wallet/balances',auth=True);return 'Authenticated wallet request successful'
