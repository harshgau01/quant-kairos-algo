import unittest,os,tempfile,sys,types,importlib
from unittest.mock import patch
from hosting import profile,settings,autostart_settings
from test_v9 import DashboardTests
from trade_view import local_trades
from report import daily_report
from openpyxl import load_workbook
class HostTests(unittest.TestCase):
 def test_profiles(self):
  with patch.dict(os.environ,{'RENDER':'true'},clear=True):self.assertEqual(profile(),'virtual')
  with patch.dict(os.environ,{'RENDER':'true','KAIROS_PROFILE':'local'},clear=True):
   with self.assertRaises(ValueError):profile()
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'KAIROS_PROFILE':'testnet','KAIROS_DATA_DIR':d},clear=True):
   p,r=settings();self.assertEqual(p,'testnet');self.assertEqual(r.name,'testnet');self.assertTrue(r.is_dir())
 def test_autostart_explicit(self):
  with patch.dict(os.environ,{'KAIROS_PROFILE':'virtual','DEMO_AUTOSTART':'false'},clear=True):self.assertIsNone(autostart_settings())
  with patch.dict(os.environ,{'KAIROS_PROFILE':'virtual','DEMO_AUTOSTART':'true'},clear=True):
   with self.assertRaises(ValueError):autostart_settings()
  with patch.dict(os.environ,dict(KAIROS_PROFILE='virtual',DEMO_AUTOSTART='true',DEMO_SYMBOL='BTCUSD',DEMO_TFS='1,5',DEMO_QTY='1',DEMO_LEVERAGE='2',DEMO_DAILY_LOSS='1',DEMO_RR='2',DEMO_SL_RULE='signal'),clear=True):
   self.assertEqual(autostart_settings()['tfs'],[1,5])
 def test_no_production_post_in_hosted(self):
  calls=[]
  def request(method,url,**kwargs):
   calls.append((method,url,kwargs));return types.SimpleNamespace(ok=True,json=lambda:{'success':True,'result':{}})
  with patch.dict(sys.modules,{'requests':types.SimpleNamespace(request=request)}):
   sys.modules.pop('delta',None);d=importlib.import_module('delta')
   try:
    with patch.dict(os.environ,{'KAIROS_PROFILE':'virtual','DELTA_API_KEY':'prod','DELTA_API_SECRET':'prodsecret'},clear=True):
     c=d.Delta();c.call('GET','/v2/products')
     with self.assertRaises(ValueError):c.call('POST','/v2/orders',auth=True)
     with self.assertRaises(ValueError):c.call('POST','/v2/orders')
    with patch.dict(os.environ,{'KAIROS_PROFILE':'testnet','DEMO_DELTA_API_KEY':'test','DEMO_DELTA_API_SECRET':'testsecret','DELTA_API_KEY':'prod','DELTA_API_SECRET':'prodsecret'},clear=True):
     c=d.Delta();c.call('POST','/v2/orders',body={},auth=True)
     self.assertEqual(calls[-1][1],'https://cdn-ind.testnet.deltaex.org/v2/orders')
     self.assertEqual(calls[-1][2]['headers']['api-key'],'test')
     self.assertFalse(calls[-1][2]['allow_redirects'])
    self.assertEqual(len(calls),2)
   finally:sys.modules.pop('delta',None)
class MetricsTests(DashboardTests):
 def test_profit_factor_and_testnet_export(self):
  data=local_trades(self.real,self.demo,self.demo_records,self.begin,self.end)
  self.assertEqual(data['summary']['real']['profit_factor'],'5')
  self.assertEqual(data['summary']['real']['win_rate'],'50')
  wb=load_workbook(daily_report(self.day,self.real,self.demo,self.signals,self.demo_records,profile='testnet'))
  self.assertIn('Testnet demo orders',wb.sheetnames)
  self.assertEqual(wb['Testnet demo orders']['A2'].value,'TESTNET')
if __name__=='__main__':unittest.main()
