import sqlite3, unittest
from decimal import Decimal as D
from engine import Candle, evaluate, metrics
from history import indexed,aggregate
from scanner import Scanner
from auto_execution import order_prices,claim,no_exposure
from risk import RiskError

class TestV5(unittest.TestCase):
 def test_gates_exact(self):
  a=Candle(0,90,100,80,95,100,100,0)
  b=Candle(60,95,110,90,109,150,110,25)
  r=evaluate(a,b)
  self.assertEqual(r['signal'],'LONG')
  self.assertEqual(len(r['long']),7)
  self.assertTrue(all(r['long'].values()))
  for field,val in [('oi',100),('volume',100),('delta',0),('close',105),('low',79)]:
   q=Candle(**dict(vars(b),**{field:val}))
   self.assertNotEqual(evaluate(a,q)['signal'],'LONG',field)
  q=Candle(60,95,95,70,71,150,110,-20)
  self.assertEqual(evaluate(a,q)['signal'],'SHORT')
  q.delta=None
  self.assertEqual(evaluate(a,q)['signal'],'WAIT')
  self.assertIsNone(evaluate(a,q)['short']['CVD'])
 def test_75m_aggregate_and_missing(self):
  rows=[dict(time=t,open=100,high=120,low=90,close=110,volume=2) for t in range(0,4500,60)]
  p=indexed(rows);o=indexed([dict(time=4440,close=500)])
  c=aggregate(p,o,75,4500)
  self.assertEqual((c.volume,c.oi,c.delta),(150,500,None))
  del p[60];self.assertIsNone(aggregate(p,o,75,4500))
 def test_history_not_actionable(self):
  s=Scanner(':memory:',lambda:180)
  a=Candle(0,90,100,80,95,10,100,None)
  b=Candle(60,95,110,90,109,15,110,None)
  s.tfs=[1];s.running=True;s.connected=True;s.rest={1:(a,b)}
  r=s.status()['rows'][0]
  self.assertEqual(r['signal'],'WAIT');self.assertFalse(r['fresh']);self.assertIsNone(r['metrics']['CVD'])
  self.assertGreater(r['metrics']['Price'],0)
 def test_tick_prices(self):
  self.assertEqual(order_prices('100',D('.5'),D(1),D(2),'LONG'),('100','102.0','99.0'))
  self.assertEqual(order_prices('100',D('.5'),D(1),D(2),'SHORT'),('100','98.0','101.0'))
  with self.assertRaises(RiskError):order_prices('100',D('1'),D('.01'),D(2),'LONG')
 def test_claim_once(self):
  c=sqlite3.connect(':memory:')
  self.assertTrue(claim(c,'1','BTCUSD',5,300))
  self.assertFalse(claim(c,'1','BTCUSD',5,300))
  self.assertTrue(claim(c,'2','BTCUSD',5,300))
 def test_exposure_blocks(self):
  class Fake:
   def __init__(self,size,orders):self.size=size;self.orders=orders
   def call(self,method,path,**kwargs):
    if path.endswith('/positions'):return {'size':self.size}
    return {'result':self.orders,'meta':{}}
  no_exposure(Fake(0,[]),1)
  with self.assertRaises(RiskError):no_exposure(Fake(1,[]),1)
  with self.assertRaises(RiskError):no_exposure(Fake(0,[{}]),1)
if __name__=='__main__':unittest.main()
