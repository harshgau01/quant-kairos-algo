"""Execute actual start route with mocked accounts and no network/order submissions."""
import ast,unittest,threading,sqlite3,time
from pathlib import Path
from types import SimpleNamespace
from risk import RiskError,config,positive
from auto_execution import rr_settings,ExposureBusy
from start_diagnostics import failure_reason
class Tests(unittest.TestCase):
 def setUp(self):
  self.conn=sqlite3.connect(':memory:');self.addCleanup(self.conn.close)
  self.d=dict(symbol='BTCUSD',tfs=[1,5],qty='1',leverage='2',limit='1',live=True,confirm=True,ratio='1.5',sl_rule='signal')
  self.calls=[];self.state={'active':False,'message':'Stopped'}
  self.saved=[]
  self.risk=SimpleNamespace(identify=lambda c,s:dict(account='A',asset=1,currency='USD',product_id=27),get=lambda:None,check=lambda *a:{'blocked':False},save=self.saved.append)
  self.scanner=SimpleNamespace(start=lambda *a:self.calls.append(('scan',a)),generation=1)
  def call(method,path,**kw):
   self.calls.append((method,path));return dict(id=27,symbol='BTCUSD',tick_size='.5')
  class Thread:
   def __init__(self,**kw):self.kw=kw
   def start(self):pass
  g=dict(request=SimpleNamespace(json=self.d),SYMBOLS=('BTCUSD','ETHUSD','SOLUSD'),TFS=(1,5,15,30,60,75),RiskError=RiskError,config=config,positive=positive,rr_settings=rr_settings,lock=threading.RLock(),auto_state=self.state,risk=self.risk,client=SimpleNamespace(call=call),db=lambda:self.conn,reconcile=lambda *a:None,ExposureBusy=ExposureBusy,scanner=self.scanner,tickets={},auto_cancel=threading.Event(),kind=lambda c:'REAL',time=time,threading=SimpleNamespace(Thread=Thread),automatic_loop=lambda *a:None,jsonify=lambda **kw:kw,failure_reason=failure_reason,ensure_virtual_demo=lambda:False,print=lambda *a,**kw:None)
  f=next(n for n in ast.parse(Path('app.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='algo_start');f.decorator_list=[]
  exec(compile(ast.Module(body=[f],type_ignores=[]),'start','exec'),g);self.g=g
 def start(self):return self.g['algo_start']()
 def test_live_start_no_post(self):
  r=self.start();self.assertTrue(self.state['active']);self.assertEqual(r['status'],'REAL · waiting for new 7/7 signal');self.assertIsNone(self.state['start_error']);self.assertTrue(self.saved);self.assertTrue(all(c[0]!='POST' for c in self.calls))
 def test_persistent_stage_and_scan_fallback(self):
  def blocked(*args):raise RuntimeError('HTTP 401 ip_not_whitelisted')
  self.risk.check=blocked
  r,status=self.start();self.assertEqual(status,400);self.assertIn('Daily realized loss limit',r['error']);self.assertIn('ip_not_whitelisted',self.state['start_error']);self.assertFalse(self.state['active']);self.assertFalse(self.calls)
  self.d['live']=False;r=self.start();self.assertEqual(r['status'],'Scanner only');self.assertFalse(self.state['active']);self.assertIn('scanning only',r['warning']);self.assertEqual(self.calls[0][0],'scan');self.assertFalse(self.saved)
 def test_loss_limit_cannot_bypass(self):
  self.risk.check=lambda *a:{'blocked':True}
  r,status=self.start();self.assertEqual(status,400);self.assertIn('Daily loss limit reached',r['error']);self.assertFalse(self.state['active']);self.assertFalse(self.saved)
 def test_previous_order_unknown(self):
  def fail(*a):raise RiskError('Order reference not verified')
  self.g['reconcile']=fail
  r,status=self.start();self.assertEqual(status,400);self.assertIn('previous trade verification',r['error']);self.assertFalse(self.state['active'])
 def test_no_secrets_in_unknown_errors(self):
  self.assertNotIn('credential-secret',failure_reason('Network',RuntimeError('credential-secret')))
if __name__=='__main__':unittest.main()
