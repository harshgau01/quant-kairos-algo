import unittest
from scanner import Scanner
class TestScanner(unittest.TestCase):
 def setUp(self):
  self.now=120.0;self.s=Scanner(':memory:',lambda:self.now);self.s.running=True;self.s.connected=True;self.s.tfs=[1,5]
 def candle(self,start,prices,volume,oi,role):
  for i,p in enumerate(prices):
   self.now=start+1+i
   self.s.ingest(dict(type='trades',sy='BTCUSD',t=int(self.now*1e6),p=p,s=volume,r=role))
  self.now=start+59
  self.s.ingest(dict(type='ticker',ts=int(self.now*1e6),d=[dict(s='BTCUSD',oi=[oi])]))
  self.now=start+68;self.s.finalize()
 def test_long_and_independent(self):
  self.candle(120,[95,80,100,95],1,100,'t')
  self.candle(180,[95,90,110,105],2,110,'t')
  self.candle(240,[105,100,120,119],3,120,'t')
  self.assertEqual(self.s.results[1]['signal'],'LONG')
  self.assertNotIn(5,self.s.results)
  self.assertEqual(self.s.status()['signals_today'],1)
  self.s.finalize();self.assertEqual(self.s.status()['signals_today'],1)
 def test_short_and_stale(self):
  self.candle(120,[105,120,100,105],1,100,'m')
  self.candle(180,[105,110,90,95],2,110,'m')
  self.candle(240,[95,100,80,81],3,120,'m')
  self.assertEqual(self.s.results[1]['signal'],'SHORT')
  self.now=400
  self.assertEqual(self.s.status()['rows'][0]['signal'],'WAIT')
 def test_missing_oi(self):
  self.now=125;self.s.ingest(dict(type='trades',sy='BTCUSD',t=125000000,p=100,s=1,r='t'))
  self.now=179;self.s.last_message=179;self.now=188;self.s.finalize()
  self.assertEqual(self.s.results[1]['signal'],'WAIT')
  self.assertEqual(len(self.s.history[1]),0)
 def test_stop(self):
  self.s.stop();self.assertFalse(self.s.status()['running'])
if __name__=='__main__':unittest.main()
