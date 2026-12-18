import ast,json,sqlite3,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal
from auto_execution import claim,reserve_close,track,clear_tracking,rr_prices,rr_settings,ExposureBusy
from risk import RiskError

class TestDailyPause(unittest.TestCase):
 def run_worker(self,stop_during_pause=False):
  midnight=86400-19800
  clocks=[midnight-100,midnight-40,midnight+5,midnight+65]
  candles=[midnight-105,midnight-45,midnight,midnight+60]
  cfg={'account':'A','symbol':'BTCUSD','product_id':27,'qty':2,'leverage':3}
  state={'active':True,'since':1,'generation':1,'submissions':0,'skipped':0}
  conn=sqlite3.connect(':memory:');self.addCleanup(conn.close)
  conn.execute('CREATE TABLE orders(id TEXT PRIMARY KEY,created INTEGER,status TEXT,payload TEXT,result TEXT)')
  calls=[];observed=[]
  class Event:
   n=-1
   def wait(self,t):
    self.n+=1
    if self.n:observed.append(dict(state))
    if stop_during_pause and self.n==2:state.update(active=False);return True
    return self.n>=len(clocks)
   def is_set(self):return False
  evt=Event()
  class Client:
   def call(self,method,path,**kw):
    self_assert=method=='POST' and path=='/v2/orders'
    assert self_assert
    calls.append((clocks[evt.n],kw['body']))
    return dict(kw['body'],id=1,state='open')
  client=Client()
  def checked(c,symbol):
   if clocks[evt.n]<midnight:raise RiskError('Daily loss limit reached; new orders blocked until midnight IST')
  def row():
   return dict(fresh=True,closed_at=candles[evt.n],tf=1,signal='LONG',long={str(i):True for i in range(7)},close=100,metrics={'low':95})
  def reconcile(conn,c,*args):clear_tracking(conn,cfg['account'],cfg['symbol'])
  def payload(d):return dict(size=d['qty'],client_order_id='new'+str(evt.n),bracket_stop_loss_price=d['sl'],bracket_take_profit_price=d['target'])
  ns=dict(auto_cancel=evt,lock=threading.RLock(),auto_state=state,client=client,risk=SimpleNamespace(get=lambda:cfg),scanner=SimpleNamespace(generation=1,status=lambda:dict(running=True,rows=[row()])),time=SimpleNamespace(time=lambda:clocks[evt.n]),db=lambda:conn,claim=claim,reserve_close=reserve_close,checked=checked,reconcile=reconcile,ensure_leverage=lambda *a:None,check_signal=lambda *a:None,rr_prices=rr_prices,payload=payload,track=track,verify_submission=lambda c,r,p,prod:r,json=json,RiskError=RiskError,ExposureBusy=ExposureBusy,kind=lambda c:'REAL',order_context=lambda *args:None)
  f=next(n for n in ast.parse(Path('app.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='automatic_loop')
  exec(compile(ast.Module(body=[f],type_ignores=[]),'worker','exec'),ns)
  ns['automatic_loop'](cfg,client,Decimal('.5'),rr_settings({'ratio':'2','sl_rule':'signal'}),1)
  return midnight,calls,observed,state
 def test_pause_until_midnight_fresh_signal_only(self):
  midnight,calls,observed,state=self.run_worker()
  self.assertEqual(observed[0]['paused_until'],midnight)
  self.assertTrue(observed[0]['active'])
  self.assertEqual(observed[1]['paused_until'],midnight)
  self.assertIsNone(observed[2]['paused_until'])
  self.assertEqual([x[0] for x in calls],[midnight+65])
  self.assertEqual(state['submissions'],1)
 def test_stop_prevents_resume(self):
  midnight,calls,observed,state=self.run_worker(True)
  self.assertFalse(calls);self.assertFalse(state['active'])
if __name__=='__main__':unittest.main()
