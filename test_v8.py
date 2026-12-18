import unittest,sqlite3
from decimal import Decimal
from auto_execution import track,tracked,reconcile,verify_submission,ExposureBusy
from trade_results import match_cycle
class Fake:
 def __init__(self,exit_type='take_profit_order',size=0):
  self.exit_type=exit_type;self.size=size
 def call(self,method,path,**kw):
  assert method=='GET'
  if 'client_order_id' in path:return {'id':1,'state':'closed','client_order_id':'x'}
  if path.endswith('/positions'):return {'size':self.size}
  if path.endswith('/orders'):return {'result':[],'meta':{}}
  return {'id':2,'state':'closed','stop_order_type':self.exit_type,'product_id':27,'user_id':99}
p={'client_order_id':'x','side':'buy','product_symbol':'BTCUSD','size':2,'bracket_stop_loss_price':'95','bracket_take_profit_price':'110'}
parent={'id':1,'user_id':99,'state':'closed','product_id':27}
prod={'contract_value':'.01','contract_unit_currency':'BTC','underlying_asset':{'symbol':'BTC'},'notional_type':'vanilla','quoting_asset':{'symbol':'USD'},'settling_asset':{'symbol':'USD'}}
def fill(i,oid,side,price,size,position):
 return dict(id=i,order_id=oid,product_id=27,product_symbol='BTCUSD',created_at=1700000000+i,side=side,price=price,size=size,commission='.001',settling_asset_symbol='USD',product=prod,meta_data={'new_position':{'size':position}})
class TestV8(unittest.TestCase):
 def test_terminal_missing_brackets_releases_for_next_signal(self):
  conn=sqlite3.connect(':memory:');track(conn,'99','BTCUSD',p)
  reconcile(conn,Fake(),'99','BTCUSD',27)
  self.assertIsNone(tracked(conn,'99','BTCUSD'))
  self.assertEqual(verify_submission(Fake(),{'id':1,'state':'closed','client_order_id':'x'},p,27)['state'],'closed')
 def test_open_position_not_new_order(self):
  conn=sqlite3.connect(':memory:');track(conn,'99','BTCUSD',p)
  with self.assertRaises(ExposureBusy):reconcile(conn,Fake(size=2),'99','BTCUSD',27)
  self.assertIsNotNone(tracked(conn,'99','BTCUSD'))
 def test_target_actual_fills(self):
  r=match_cycle(Fake(),p,parent,[fill(1,1,'buy',100,2,2),fill(2,2,'sell',110,2,0)],Decimal(2))
  self.assertEqual(r['status'],'Target hit');self.assertEqual(Decimal(r['net_pnl']),Decimal('.198'));self.assertTrue(r['final'])
 def test_sl_partial_exit(self):
  r=match_cycle(Fake('stop_loss_order'),p,parent,[fill(1,1,'buy',100,2,2),fill(2,2,'sell',95,1,1),fill(3,2,'sell',94,1,0)],Decimal(2))
  self.assertEqual(r['status'],'SL hit');self.assertEqual(Decimal(r['net_pnl']),Decimal('-.113'))
 def test_ambiguous_preexisting_position(self):
  r=match_cycle(Fake(),p,parent,[fill(1,1,'buy',100,2,3),fill(2,2,'sell',110,2,1)],Decimal(2))
  self.assertNotIn('net_pnl',r)
 def test_open_partial(self):
  r=match_cycle(Fake(),p,parent,[fill(1,1,'buy',100,2,2),fill(2,2,'sell',110,1,1)],Decimal(2))
  self.assertEqual(r['status'],'Open / partially exited');self.assertNotIn('net_pnl',r)
if __name__=='__main__':unittest.main()
