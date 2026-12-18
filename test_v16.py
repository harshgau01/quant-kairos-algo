import unittest,os,tempfile,sys,types,importlib
from unittest.mock import patch
from hosting import profile,settings
class TestRenderDemo(unittest.TestCase):
 def test_legacy_config_migrates(self):
  with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'RENDER':'true','KAIROS_PROFILE':'testnet','KAIROS_DATA_DIR':root,'DEMO_DELTA_API_KEY':'unused','DELTA_API_KEY':'unused'},clear=True):
   p,d=settings();self.assertEqual(p,'virtual');self.assertEqual(d.name,'virtual')
   def denied(*a,**kw):raise AssertionError('Network must not be called')
   with patch.dict(sys.modules,{'requests':types.SimpleNamespace(request=denied)}):
    sys.modules.pop('delta',None)
    try:
     c=importlib.import_module('delta').Delta()
     with self.assertRaises(ValueError):c.call('GET','/v2/wallet/balances',auth=True)
     with self.assertRaises(ValueError):c.call('POST','/v2/orders',auth=True)
    finally:sys.modules.pop('delta',None)
 def test_local_real_unchanged(self):
  with patch.dict(os.environ,{'KAIROS_PROFILE':'local'},clear=True):self.assertEqual(profile(),'local')
 def test_host_real_rejected(self):
  with patch.dict(os.environ,{'RENDER':'true','KAIROS_PROFILE':'local'},clear=True):
   with self.assertRaises(ValueError):profile()
if __name__=='__main__':unittest.main()
