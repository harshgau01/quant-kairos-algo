import unittest,sqlite3,json
from auto_execution import track,tracked,reconcile,ExposureBusy
from order_lookup import lookup
from risk import RiskError
P=dict(client_order_id='kmABC',product_symbol='BTCUSD',side='buy',size=1,bracket_stop_loss_price='90',bracket_take_profit_price='110')
R=dict(P,id=123,product_id=27,user_id=9,state='closed')
class Fake:
 def __init__(self,history=None,direct=None,size=0,opens=None,error='HTTP 400 order_not_found'):
  self.history=history or [];self.direct=direct;self.size=size;self.opens=opens or [];self.error=error;self.paths=[]
 def call(self,method,path,**kw):
  assert method=='GET';self.paths.append(path)
  if '/client_order_id/' in path:raise RuntimeError(self.error)
  if path=='/v2/orders/123':
   if self.direct is None:raise RuntimeError('HTTP 400 order_not_found')
   return self.direct
  if path=='/v2/orders/history':return dict(result=self.history,meta={'after':None})
  if path=='/v2/positions':return dict(size=self.size)
  if path=='/v2/orders':return dict(result=self.opens,meta={'after':None})
  raise AssertionError(path)
class TestRecovery(unittest.TestCase):
 def setup_db(self,saved=None):
  c=sqlite3.connect(':memory:');self.addCleanup(c.close)
  c.execute('CREATE TABLE orders(id TEXT PRIMARY KEY,created INTEGER,status TEXT,payload TEXT,result TEXT)')
  c.execute('INSERT INTO orders VALUES(?,?,?,?,?)',('kmABC',100,'CHECK EXCHANGE',json.dumps(P),json.dumps(saved or {})))
  track(c,'9','BTCUSD',P);return c
 def test_history_closed_and_flat(self):
  c=self.setup_db();f=Fake([R]);reconcile(c,f,'9','BTCUSD',27)
  self.assertIsNone(tracked(c,'9','BTCUSD'));self.assertIn('/v2/positions',f.paths)
  self.assertEqual(json.loads(c.execute('SELECT result FROM orders').fetchone()[0])['id'],123)
 def test_saved_exchange_id(self):
  c=self.setup_db(dict(exchange_response=R));f=Fake(direct=R)
  reconcile(c,f,'9','BTCUSD',27);self.assertIsNone(tracked(c,'9','BTCUSD'));self.assertNotIn('/v2/orders/history',f.paths)
 def test_existing_exposure_keeps_tracking(self):
  for f in (Fake([R],size=1),Fake([R],opens=[{'id':9}])):
   c=self.setup_db()
   with self.assertRaises(ExposureBusy):reconcile(c,f,'9','BTCUSD',27)
   self.assertIsNotNone(tracked(c,'9','BTCUSD'))
 def test_missing_stays_blocked(self):
  c=self.setup_db()
  with self.assertRaisesRegex(RiskError,'Tracking retained'):reconcile(c,Fake(),'9','BTCUSD',27)
  self.assertIsNotNone(tracked(c,'9','BTCUSD'))
 def test_wrong_account(self):
  with self.assertRaisesRegex(RiskError,'identity'):lookup(Fake([dict(R,user_id=8)]),P,'9',27)
 def test_auth_failure_not_ignored(self):
  f=Fake(error='HTTP 401 invalid_api_key')
  with self.assertRaises(RuntimeError):lookup(f,P,'9',27)
  self.assertEqual(len(f.paths),1)
 def test_duplicate_history(self):
  with self.assertRaisesRegex(RiskError,'Ambiguous'):lookup(Fake([R,R]),P,'9',27)
if __name__=='__main__':unittest.main()
