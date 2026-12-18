import unittest
from decimal import Decimal
from datetime import datetime,timedelta
from risk import calculate,RiskError,IST
class MissingIDTests(unittest.TestCase):
 def setUp(self):
  self.start=datetime(2026,12,18,tzinfo=IST);self.end=self.start+timedelta(hours=12)
 def row(self,i,amount,balance,kind='cashflow',**kw):
  return dict(asset_id=14,amount=amount,balance=balance,transaction_type=kind,created_at=(self.start+timedelta(minutes=i)).isoformat(),**kw)
 def calc(self,rows,limit='20'):
  return calculate(rows,14,Decimal(limit),self.start,self.end)
 def test_idless_profit(self):
  self.assertEqual(self.calc([self.row(1,'5','105'),self.row(2,'-1','104','commission')]),(Decimal('4'),False))
 def test_sticky_intraday_breach(self):
  rows=[self.row(1,'-20','80'),self.row(2,'100','180','deposit'),self.row(3,'25','205')]
  self.assertEqual(self.calc(rows[::-1]),(Decimal('5'),True))
 def test_duplicate_idless(self):
  r=self.row(1,'5','105')
  with self.assertRaisesRegex(RiskError,'duplicate'):self.calc([r,r])
 def test_gap(self):
  with self.assertRaisesRegex(RiskError,'balance chain'):self.calc([self.row(1,'5','105'),self.row(2,'1','110')])
 def test_missing_balance(self):
  r=self.row(1,'5','105');del r['balance']
  with self.assertRaisesRegex(RiskError,'balance'):self.calc([r])
 def test_mixed(self):
  self.assertEqual(self.calc([self.row(1,'5','105',id=2),self.row(2,'-2','103')]),(Decimal('3'),False))
 def test_equal_timestamp_conservative(self):
  self.assertEqual(self.calc([self.row(1,'20','120'),self.row(1,'-20','100')]),(Decimal(0),True))
 def test_unknown_type(self):
  with self.assertRaises(RiskError):self.calc([self.row(1,'5','105','unknown')])
 def test_null_id(self):
  self.assertEqual(self.calc([self.row(1,'-3','97',id=None)]),(Decimal('-3'),False))
if __name__=='__main__':unittest.main()
