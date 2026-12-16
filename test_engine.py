import unittest
from engine import Candle,evaluate
class Test(unittest.TestCase):
 def test_long(self):
  a=Candle(1,90,100,80,95,10,100,1); b=Candle(2,95,110,90,105,20,110,2); c=Candle(3,105,120,100,119,30,120,5)
  self.assertEqual(evaluate(a,b,c)['signal'],'LONG');c.delta=-1;self.assertEqual(evaluate(a,b,c)['signal'],'WAIT')
 def test_short(self):
  a=Candle(1,110,120,100,105,10,100,-1); b=Candle(2,105,110,90,95,20,110,-2); c=Candle(3,95,100,80,81,30,120,-5)
  self.assertEqual(evaluate(a,b,c)['signal'],'SHORT');c.volume=10;self.assertEqual(evaluate(a,b,c)['signal'],'WAIT')
