import time,uuid,json,sqlite3,threading,os
from decimal import Decimal,InvalidOperation
class LiveOrders:
 def __init__(self,path):
  self.db=sqlite3.connect(path,check_same_thread=False); self.db.row_factory=sqlite3.Row
  self.db.execute('CREATE TABLE IF NOT EXISTS live_requests(id TEXT PRIMARY KEY, created INTEGER, ticket TEXT, status TEXT, exchange_id TEXT)');self.db.commit()
  self.lock=threading.Lock();self.pending={}
 def preview(self,client,symbol,tf,signal,quantity,price):
  if not client.key or not client.secret:raise ValueError('Connect API first')
  if signal.get('signal') not in ('LONG','SHORT') or time.time()-signal.get('closed_at',0)>tf*60+20:raise ValueError('No fresh confirmed signal')
  if type(quantity) is not int or not 1<=quantity<=100000:raise ValueError('Enter whole number of contracts')
  try:p=Decimal(str(price))
  except InvalidOperation:raise ValueError('Invalid limit price')
  if not p.is_finite() or p<=0 or p>Decimal('1000000000'):raise ValueError('Invalid limit price')
  product=client.call('GET','/v2/products/'+symbol)
  if product.get('symbol')!=symbol:raise ValueError('Product mismatch')
  tick=Decimal(str(product['tick_size']))
  if tick<=0 or p%tick:raise ValueError('Price must be multiple of tick size '+str(tick))
  ident='qk'+uuid.uuid4().hex[:28]
  order={'product_id':int(product['id']),'side':'buy' if signal['signal']=='LONG' else 'sell','size':quantity,'limit_price':format(p,'f'),'order_type':'limit_order','time_in_force':'ioc','client_order_id':ident}
  ticket={'id':ident,'symbol':symbol,'tf':tf,'closed_at':signal['closed_at'],'order':order,'expires':int(time.time())+30}
  with self.lock:
   self.pending={k:v for k,v in self.pending.items() if v[0]['expires']>=time.time()};self.pending[ident]=(ticket,client)
  return ticket
 def submit(self,client,ident,confirmation,signal):
  with self.lock:
   item=self.pending.pop(ident,None)
   if not item:raise ValueError('Ticket expired or used; check exchange before another order')
   ticket,owner=item
   if owner is not client or time.time()>ticket['expires'] or confirmation!='PLACE REAL ORDER':raise ValueError('Confirmation invalid or expired')
   if signal.get('closed_at')!=ticket['closed_at'] or signal.get('signal')!=('LONG' if ticket['order']['side']=='buy' else 'SHORT'):raise ValueError('Signal changed')
   self.db.execute('INSERT INTO live_requests VALUES(?,?,?,?,?)',(ident,int(time.time()),json.dumps(ticket),'SUBMISSION UNKNOWN',None));self.db.commit()
   try:
    result=client.call('POST','/v2/orders',body=ticket['order'],auth=True)
    self.db.execute('UPDATE live_requests SET status=?, exchange_id=? WHERE id=?',('ACKNOWLEDGED',str(result.get('id','')),ident));self.db.commit()
    return {'status':'Exchange acknowledged; verify fills and position on Delta.','exchange_id':result.get('id')}
   except Exception:
    raise ValueError('Order result uncertain or rejected. Check Delta orders and positions before retrying.')
 def records(self):
  with self.lock:return [dict(r) for r in self.db.execute('SELECT * FROM live_requests ORDER BY created DESC LIMIT 100')]
