import ast, sqlite3, unittest
from pathlib import Path
from decimal import Decimal as D
from auto_execution import rr_prices,rr_settings,reserve_close,track,tracked,reconcile,accepted,ExposureBusy,claim,verify_submission
from risk import RiskError
class TestV6(unittest.TestCase):
 def test_rr_long_short(self):
  long={'signal':'LONG','close':100,'metrics':{'low':95,'previous_low':90}}
  short={'signal':'SHORT','close':100,'metrics':{'high':105,'previous_high':110}}
  for ratio in ('1','1.5','2','5'):
   cfg=rr_settings({'ratio':ratio,'sl_rule':'signal'})
   e,t,s=map(D,rr_prices(long,D('.5'),cfg));self.assertEqual((t-e)/(e-s),D(ratio))
   e,t,s=map(D,rr_prices(short,D('.5'),cfg));self.assertEqual((e-t)/(s-e),D(ratio))
  self.assertEqual(tuple(map(D,rr_prices(long,D('.5'),rr_settings({'ratio':'2','sl_rule':'previous'})))),(D(100),D(120),D(90)))
  self.assertEqual(tuple(map(D,rr_prices(long,D('.5'),rr_settings({'ratio':'2','sl_rule':'percent','sl_pct':'2'})))),(D(100),D(104),D(98)))
 def test_rr_invalid(self):
  for x in ({'ratio':'3','sl_rule':'signal'},{'ratio':'2','sl_rule':''},{'ratio':'2','sl_rule':'percent','sl_pct':'0'}):
   with self.assertRaises(RiskError):rr_settings(x)
  with self.assertRaises(RiskError):rr_prices({'signal':'LONG','close':100,'metrics':{'low':100}},D('.5'),rr_settings({'ratio':'2','sl_rule':'signal'}))
 def test_tick_rounding(self):
  e,t,s=map(D,rr_prices({'signal':'LONG','close':'100.2','metrics':{'low':'98.8'}},D('.5'),rr_settings({'ratio':'1.5','sl_rule':'signal'})))
  self.assertGreaterEqual((t-e)/(e-s),D('1.5'))
  self.assertTrue(all(x%D('.5')==0 for x in (e,t,s)))
 def test_close_once(self):
  c=sqlite3.connect(':memory:')
  self.assertTrue(reserve_close(c,'A','BTCUSD',60))
  self.assertFalse(reserve_close(c,'A','BTCUSD',60))
  self.assertTrue(reserve_close(c,'A','BTCUSD',120))
 def test_reconcile_and_brackets(self):
  p={'client_order_id':'X','size':1,'bracket_stop_loss_price':'95','bracket_take_profit_price':'110'}
  result=dict(p,id=123,state='open',unfilled_size=1)
  class Fake:
   def call(self,method,path,**kw):
    if 'client_order_id' in path:return result
    if path.endswith('/positions'):return {'size':0}
    return {'result':[],'meta':{}}
  c=sqlite3.connect(':memory:');track(c,'A','BTCUSD',p)
  with self.assertRaises(ExposureBusy):reconcile(c,Fake(),'A','BTCUSD',27)
  self.assertIsNotNone(tracked(c,'A','BTCUSD'))
  result['state']='closed'
  reconcile(c,Fake(),'A','BTCUSD',27);self.assertIsNone(tracked(c,'A','BTCUSD'))
  result['bracket_stop_loss_price']='94'
  with self.assertRaises(RiskError):accepted(result,p)
 def test_worker_continuous(self):
  # Execute the real worker function in an isolated namespace with fake clock,
  # scanner, API and database. No Flask runtime or network needed.
  import threading,json
  from types import SimpleNamespace
  c=sqlite3.connect(':memory:')
  c.execute('CREATE TABLE orders(id TEXT PRIMARY KEY,created INTEGER,status TEXT,payload TEXT,result TEXT)')
  cfg={'account':'A','symbol':'BTCUSD','product_id':27,'qty':2,'leverage':3}
  class Event:
   n=0
   def wait(self,t):self.n+=1;return self.n>2
   def is_set(self):return False
  evt=Event();state={'active':True,'since':1,'generation':1,'submissions':0,'skipped':0}
  class Client:
   calls=[]
   def call(self,method,path,**kw):
    p=kw['body'];self.calls.append(p);return dict(p,id=len(self.calls),state='open')
  client=Client()
  def row():
   closed=60*evt.n
   return dict(fresh=True,closed_at=closed,tf=1,signal='LONG',long={str(i):True for i in range(7)},close=100,metrics={'low':95})
  def fake_reconcile(conn,c,account,symbol,product_id):
   from auto_execution import clear_tracking
   clear_tracking(conn,account,symbol)
  def payload(d):
   return dict(size=d['qty'],client_order_id='A'+str(evt.n),bracket_stop_loss_price=d['sl'],bracket_take_profit_price=d['target'])
  ns=dict(auto_cancel=evt,lock=threading.RLock(),auto_state=state,client=client,risk=SimpleNamespace(get=lambda:cfg),scanner=SimpleNamespace(generation=1,status=lambda:dict(running=True,rows=[row()])),time=SimpleNamespace(time=lambda:60*evt.n+9),db=lambda:c,claim=claim,reserve_close=reserve_close,checked=lambda *a:None,reconcile=fake_reconcile,ensure_leverage=lambda *a:None,check_signal=lambda *a:None,rr_prices=rr_prices,payload=payload,track=track,accepted=accepted,verify_submission=verify_submission,json=json,RiskError=RiskError,ExposureBusy=ExposureBusy,kind=lambda c:'REAL',order_context=lambda *args:None)
  tree=ast.parse(Path('app.py').read_text());f=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='automatic_loop')
  exec(compile(ast.Module(body=[f],type_ignores=[]),'worker','exec'),ns)
  ns['automatic_loop'](cfg,client,D('.5'),rr_settings({'ratio':'2','sl_rule':'signal'}),1)
  self.assertEqual(len(client.calls),2);self.assertTrue(state['active']);self.assertEqual(state['submissions'],2)

if __name__=='__main__':unittest.main()
