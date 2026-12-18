import ast,threading,unittest
from pathlib import Path
from types import SimpleNamespace
import test_v12
from risk import RiskError

def compile_helper(g):
 f=next(n for n in ast.parse(Path('app.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='ensure_virtual_demo')
 exec(compile(ast.Module(body=[f],type_ignores=[]),'demo_bind','exec'),g)
 return g['ensure_virtual_demo']

class DemoBindingTests(unittest.TestCase):
 def namespace(self,profile='virtual'):
  calls=[]
  demo=SimpleNamespace(account='demo-local',ensure_feed=lambda:calls.append('feed'))
  risk_demo=object()
  g=dict(PROFILE=profile,client=None,identity=None,mode='demo' if profile=='virtual' else 'real',risk=None,risk_demo=risk_demo,demo=demo,lock=threading.RLock(),auto_state={'active':False},scanner=SimpleNamespace(set_context=lambda *a:calls.append(a)),RiskError=RiskError)
  return g,calls
 def test_idempotent_initialization(self):
  g,calls=self.namespace();bind=compile_helper(g)
  self.assertTrue(bind());self.assertIs(g['client'],g['demo']);self.assertIs(g['risk'],g['risk_demo'])
  self.assertEqual(g['identity']['account_id'],'demo-local')
  g['auto_state']['active']=True
  self.assertTrue(bind());self.assertEqual(calls,[('demo','demo-local'),'feed'])
 def test_real_not_implicitly_connected(self):
  g,calls=self.namespace('local');self.assertFalse(compile_helper(g)());self.assertIsNone(g['client']);self.assertEqual(calls,[])
 def test_active_missing_wallet_refuses_rebind(self):
  g,calls=self.namespace();g['auto_state']['active']=True
  with self.assertRaises(RiskError):compile_helper(g)()
  self.assertEqual(calls,[])
 def test_start_route_rebinds_before_preflight(self):
  t=test_v12.Tests();t.setUp()
  try:
   g=t.g;demo=g['client'];demo.account='demo-local';demo.ensure_feed=lambda:None
   g.update(PROFILE='virtual',client=None,identity=None,mode='demo',demo=demo,risk_demo=t.risk,kind=lambda c:'DEMO')
   g['scanner'].set_context=lambda *a:None
   compile_helper(g);r=t.start()
   self.assertTrue(t.state['active']);self.assertEqual(r['status'],'DEMO · waiting for new 7/7 signal')
   self.assertIs(g['client'],demo);self.assertTrue(t.saved);self.assertFalse(any(x[0]=='POST' for x in t.calls))
  finally:t.doCleanups()
if __name__=='__main__':unittest.main()
