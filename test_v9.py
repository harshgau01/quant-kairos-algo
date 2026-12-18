import unittest,tempfile,sqlite3,json
from datetime import date,datetime,timedelta
from pathlib import Path
from openpyxl import load_workbook
from risk import IST
from trade_view import local_trades,bounds
from report import daily_report
class DashboardTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.real=str(Path(self.tmp.name)/'real.db');self.demo=str(Path(self.tmp.name)/'demo.db');self.signals=str(Path(self.tmp.name)/'signals.db')
  self.day=date(2026,1,2);self.begin=datetime.combine(self.day,datetime.min.time(),IST).timestamp();self.end=self.begin+86400
  with sqlite3.connect(self.real) as c:
   c.execute('CREATE TABLE orders(id TEXT,created INTEGER,status TEXT,payload TEXT,result TEXT)')
   c.execute('CREATE TABLE order_context(id TEXT,account TEXT,tf INTEGER,signal_close INTEGER,ratio TEXT,leverage INTEGER)')
   c.execute('CREATE TABLE trade_results(id TEXT,account TEXT,data TEXT)')
   p=dict(product_symbol='BTCUSD',side='buy',size=1,limit_price='100',bracket_stop_loss_price='99',bracket_take_profit_price='102')
   for ident,created,outcome in [('old',self.begin-60,dict(status='Target hit',closed_epoch=self.begin+60,net_pnl='1.25')),('new',self.begin+100,dict(status='SL hit',closed_epoch=self.begin+200,net_pnl='-.25')),('uncertain',self.begin+250,dict(status='Exchange verification pending')),('previous',self.begin-100,dict(status='Target hit',closed_epoch=self.begin-90,net_pnl='8')),('future',self.end+100,dict(status='Target hit',closed_epoch=self.end+120,net_pnl='9')),('other',self.begin+260,dict(status='Target hit',closed_epoch=self.begin+300,net_pnl='99'))]:
    c.execute('INSERT INTO orders VALUES(?,?,?,?,?)',(ident,created,'EXCHANGE RESPONSE',json.dumps(p),'{}'))
    c.execute('INSERT INTO order_context VALUES(?,?,?,?,?,?)',(ident,'A',1,created,'2',3))
    c.execute('INSERT INTO trade_results VALUES(?,?,?)',(ident,'B' if ident=='other' else 'A',json.dumps(outcome)))
  self.demo_records=[dict(client_order_id='d1',created_epoch=self.begin+30,closed_epoch=self.begin+80,sim_state='CLOSED',exit_reason='SL',realized_pnl='-.5',product_symbol='BTCUSD',side='buy',size=1)]
 def test_overview(self):
  result=local_trades(self.real,self.demo,self.demo_records,self.begin,self.end)
  real=result['summary']['real'];demo=result['summary']['demo']
  self.assertEqual(real['pnl'],'1.00');self.assertEqual(real['closed'],2);self.assertEqual(real['submitted'],3);self.assertEqual(real['unverified'],2)
  self.assertEqual(demo['pnl'],'-0.5');self.assertEqual(demo['sl'],1)
  self.assertEqual({r['id'] for r in result['rows']},{'old','new','uncertain','other','d1'})
 def test_range(self):
  # Date inclusive through end day; excludes later days.
  a,b,begin,end=bounds('2026-01-01','2026-01-02')
  self.assertEqual(end-begin,172800)
  with self.assertRaises(ValueError):bounds('2026-01-03','2026-01-02')
  with self.assertRaises(ValueError):bounds('2099-01-01')
  wb=load_workbook(daily_report(date(2026,1,1),self.real,self.demo,self.signals,self.demo_records,end_date=self.day),data_only=True)
  self.assertEqual(wb['Summary']['B2'].value,'2026-01-01 to 2026-01-02')
  self.assertEqual(wb['Real orders'].max_row,6)
  self.assertEqual(wb['Demo trades'].max_row,2)
if __name__=='__main__':unittest.main()
