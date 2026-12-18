import tempfile,unittest,sqlite3,json,os
from datetime import datetime,date,timezone
from decimal import Decimal
from demo import DemoBroker
from risk import Risk,RiskError,IST
from auto_execution import rr_prices,rr_settings,accepted,reconcile,ExposureBusy,track
from report import daily_report
from openpyxl import load_workbook

class Public:
 def __init__(self):self.calls=[]
 def call(self,method,path,**kwargs):
  self.calls.append((method,path,kwargs))
  assert method=='GET' and path=='/v2/products/BTCUSD' and kwargs=={'auth':False}
  return dict(id=27,symbol='BTCUSD',settling_asset={'id':1,'symbol':'USD'},quoting_asset={'symbol':'USD'},underlying_asset={'symbol':'BTC'},notional_type='vanilla',contract_unit_currency='BTC',contract_value='0.01',tick_size='.5',taker_commission_rate='.001')

class TestV7(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.clock=datetime(2026,12,18,10,tzinfo=IST).timestamp()
  self.public=Public();self.b=DemoBroker(os.path.join(self.tmp.name,'wallet.db'),self.public,lambda:self.clock);self.b.product('BTCUSD')
  self.b.tick('BTCUSD',101,self.clock)
  self.risk=Risk(':memory:')
  self.cfg=dict(self.risk.identify(self.b,'BTCUSD'),symbol='BTCUSD',qty=1,leverage=2,limit='1')
  self.risk.save(self.cfg)
 def order(self,side='buy',ident='demo1'):
  return dict(product_symbol='BTCUSD',side=side,size=1,limit_price='100',bracket_stop_loss_price='95' if side=='buy' else '105',bracket_take_profit_price='110' if side=='buy' else '90',client_order_id=ident)
 def tick(self,p):self.clock+=1;self.b.tick('BTCUSD',p,self.clock)
 def test_demo_long_fill_target_and_no_private(self):
  p=self.order();r=self.b.call('POST','/v2/orders',body=p,auth=True);accepted(r,p)
  self.assertEqual(r['sim_state'],'PENDING')
  self.tick(101);self.assertEqual(self.b.records()[0]['sim_state'],'PENDING')
  self.tick(100);self.assertEqual(self.b.records()[0]['sim_state'],'OPEN')
  self.tick(110);r=self.b.records()[0];self.assertEqual(r['sim_state'],'CLOSED')
  self.assertEqual(r['exit_reason'],'TARGET')
  self.assertEqual(Decimal(r['realized_pnl']),Decimal('.0979'))
  self.assertEqual(len(self.public.calls),1)
  self.assertTrue(all(x[2]['auth'] is False for x in self.public.calls))
  with self.assertRaises(RiskError):self.b.call('POST','/v2/wallet/withdraw',body={'amount':1},auth=True)
 def test_short_sl_and_daily_loss(self):
  self.cfg['limit']='.01';self.risk.save(self.cfg)
  self.b.call('POST','/v2/orders',body=self.order('sell'),auth=True)
  self.tick(100);self.tick(107)
  r=self.b.records()[0];self.assertEqual(r['exit_reason'],'SL');self.assertEqual(Decimal(r['realized_pnl']),Decimal('-.07207'))
  info=self.risk.check(self.b,'BTCUSD',now=datetime.fromtimestamp(self.clock+1,IST));self.assertTrue(info['blocked'])
  self.assertEqual(Decimal(info['pnl']),Decimal('-.07207'))
 def test_persisted_and_overlap(self):
  self.b.call('POST','/v2/orders',body=self.order(),auth=True)
  with self.assertRaises(RiskError):self.b.call('POST','/v2/orders',body=self.order(ident='demo2'),auth=True)
  b=DemoBroker(self.b.path,self.public,lambda:self.clock)
  self.assertEqual(b.records()[0]['sim_state'],'PENDING');self.assertIn('BTCUSD',b.active_symbols)
 def test_report(self):
  p=self.order();self.b.call('POST','/v2/orders',body=p,auth=True);self.tick(100);self.tick(110)
  paths=[os.path.join(self.tmp.name,x) for x in ('real.db','demo.db','signals.db')]
  with sqlite3.connect(paths[0]) as c:
   c.execute('CREATE TABLE orders(id TEXT,created INT,status TEXT,payload TEXT,result TEXT)')
   c.execute('INSERT INTO orders VALUES(?,?,?,?,?)',('real-id',int(self.clock),'EXCHANGE RESPONSE',json.dumps(p),json.dumps({'id':7,'state':'open'})))
  xml=daily_report(date(2026,12,18),*paths,self.b.records())
  wb=load_workbook(xml,data_only=True)
  self.assertEqual(wb.sheetnames,['Summary','Demo trades','Real orders','Confirmed signals','Demo failed requests'])
  self.assertEqual(wb['Demo trades']['A2'].value,'DEMO');self.assertEqual(wb['Real orders']['A2'].value,'REAL')
  self.assertAlmostEqual(wb['Demo trades']['U2'].value,.0979)
  self.assertEqual(wb['Summary']['B6'].value,1)
  # A different IST day must not include either order.
  empty=load_workbook(daily_report(date(2026,12,19),*paths,self.b.records()),data_only=True)
  self.assertEqual(empty['Demo trades'].max_row,1);self.assertEqual(empty['Real orders'].max_row,1)
if __name__=='__main__':unittest.main()
