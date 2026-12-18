import unittest
from datetime import datetime,timedelta
from decimal import Decimal
from risk import Risk, RiskError, config, calculate, ensure_leverage, IST
class Mock:
 def __init__(self):self.rows=[];self.leverage=1;self.pos=0;self.changed=0;self.open_orders=[]
 def call(self,method,path,**kw):
  if path.startswith('/v2/products/') and not path.endswith('/leverage'):return dict(symbol=path.rsplit('/',1)[-1],id=27,settling_asset={'id':14,'symbol':'USD'})
  if path=='/v2/wallet/balances':return [{'user_id':7,'asset_id':14,'asset_symbol':'USD'}]
  if path=='/v2/wallet/transactions':return {'result':self.rows,'meta':{'after':None}}
  if path=='/v2/positions':return {'size':self.pos}
  if path=='/v2/orders':return {'result':self.open_orders,'meta':{'after':None}}
  if path.endswith('/leverage'):
   if method=='POST':self.changed+=1;self.leverage=int(kw['body']['leverage'])
   return {'leverage':self.leverage}
  raise AssertionError(path)
class TestRisk(unittest.TestCase):
 def setUp(self):
  self.r=Risk(':memory:');self.c=Mock();self.now=datetime(2026,12,17,12,tzinfo=IST)
  self.cfg=config({'qty':'3','leverage':'10','limit':'20'});self.cfg.update(self.r.identify(self.c,'BTCUSD'),symbol='BTCUSD');self.r.save(self.cfg)
 def row(self,i,amount,kind='cashflow'):
  return {'id':i,'asset_id':14,'amount':amount,'transaction_type':kind,'created_at':(self.now-timedelta(minutes=60-i)).isoformat()}
 def check(self):return self.r.check(self.c,'BTCUSD',now=self.now)
 def test_loss_and_sticky(self):
  self.c.rows=[self.row(1,'-18'),self.row(2,'-3','commission'),self.row(3,'30','deposit'),self.row(4,'10')]
  v=self.check();self.assertEqual(v['pnl'],'-11');self.assertTrue(v['blocked'])
  self.c.rows=[];self.assertTrue(self.check()['blocked'])
  self.now+=timedelta(days=1);self.assertFalse(self.check()['blocked'])
 def test_exact(self):
  self.c.rows=[self.row(1,'-20')];self.assertTrue(self.check()['blocked'])
 def test_bad_input(self):
  for d in [{'qty':'1.5','leverage':'10','limit':'20'},{'qty':'1','leverage':'0','limit':'20'},{'qty':'1','leverage':'10','limit':'NaN'}]:
   with self.assertRaises(RiskError):config(d)
 def test_unknown(self):
  self.c.rows=[self.row(1,'-100','unknown')]
  with self.assertRaises(RiskError):self.check()
 def test_leverage(self):
  ensure_leverage(self.c,27,10);self.assertEqual(self.c.leverage,10)
  self.c.pos=1
  with self.assertRaises(RiskError):ensure_leverage(self.c,27,20)
  self.assertEqual(self.c.changed,1)
  self.c.pos=0;self.c.open_orders=[{'id':1}]
  with self.assertRaises(RiskError):ensure_leverage(self.c,27,20)
if __name__=='__main__':unittest.main()
