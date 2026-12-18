import unittest,os,ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from dashboard_auth import LoginGuard,password_ready,configured_password,CONFIG_MESSAGE
class AuthTests(unittest.TestCase):
 def test_password_boundary_and_env(self):
  for p in ('','12345','      '):self.assertFalse(password_ready(p))
  for p in ('aB1C2d','six123','longer_password'):self.assertTrue(password_ready(p))
  with patch.dict(os.environ,{'DASHBOARD_PASSWORD':'aB1C2d'}):self.assertTrue(password_ready());self.assertEqual(configured_password(),'aB1C2d')
 def test_credentials(self):
  g=LoginGuard()
  self.assertEqual(g.verify('harshgau01','abc123','abc123'),('ok',0))
  self.assertEqual(g.verify('wrong','abc123','abc123'),('invalid',0))
  self.assertEqual(g.verify('harshgau01','wrong','abc123'),('invalid',0))
  self.assertEqual(g.verify(None,None,'abc123'),('invalid',0))
 def test_cooldown(self):
  t=[0];g=LoginGuard(clock=lambda:t[0])
  for _ in range(20):self.assertEqual(g.verify(None,None,'abc123')[0],'invalid')
  for _ in range(5):self.assertEqual(g.verify('harshgau01','wrong','abc123')[0],'invalid')
  self.assertEqual(g.verify('harshgau01','wrong','abc123'),('throttled',60))
  self.assertEqual(g.verify('harshgau01','abc123','abc123')[0],'throttled')
  t[0]=60
  self.assertEqual(g.verify('harshgau01','abc123','abc123'),('ok',0))
 def test_real_route_all_profiles_and_csrf(self):
  tree=ast.parse(Path('app.py').read_text())
  f=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='auth')
  f.decorator_list=[]
  def response(body,status,headers=None,**kw):return (body,status,headers)
  r=SimpleNamespace(path='/',authorization=SimpleNamespace(type='basic',username='harshgau01',password='abc123'),method='GET',is_json=False,headers={})
  ns=dict(request=r,login_guard=LoginGuard(),configured_password=lambda:'abc123',CONFIG_MESSAGE=CONFIG_MESSAGE,Response=response,jsonify=lambda **kw:kw)
  exec(compile(ast.Module(body=[f],type_ignores=[]),'auth','exec'),ns)
  for p in ('local','virtual','testnet'):
   ns['PROFILE']=p;self.assertIsNone(ns['auth']())
  ns['configured_password']=lambda:''
  self.assertEqual(ns['auth']()[1],503)
  r.path='/healthz';self.assertIsNone(ns['auth']())
  r.path='/';ns['configured_password']=lambda:'abc123';r.authorization=None
  self.assertEqual(ns['auth']()[1],401)
  r.authorization=SimpleNamespace(type='basic',username='harshgau01',password='abc123');r.method='POST'
  self.assertEqual(ns['auth']()[1],403)
if __name__=='__main__':unittest.main()
