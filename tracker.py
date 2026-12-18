import sqlite3, os, time, math
from datetime import datetime, timezone, timedelta
IST=timezone(timedelta(hours=5,minutes=30))
class Tracker:
 def __init__(self,path=None):
  self.db=sqlite3.connect(path or os.path.join(os.path.dirname(__file__),'kairos_records.sqlite3'),check_same_thread=False)
  self.db.row_factory=sqlite3.Row
  self.db.execute('CREATE TABLE IF NOT EXISTS signals(symbol TEXT, tf INTEGER, closed INTEGER, side TEXT, price REAL, PRIMARY KEY(symbol,tf,closed))')
  self.db.execute('CREATE TABLE IF NOT EXISTS paper(id INTEGER PRIMARY KEY, symbol TEXT, tf INTEGER, side TEXT, opened INTEGER, entry REAL, margin REAL, leverage REAL, sl REAL, tp REAL, closed INTEGER, exit REAL, pnl REAL)')
  self.db.commit();self.running=False;self.cfg=None;self.last='Stopped'
 def day(self):
  d=datetime.now(IST).replace(hour=0,minute=0,second=0,microsecond=0);return int(d.timestamp())
 def pnl(self):
  return self.db.execute('SELECT COALESCE(SUM(pnl),0) FROM paper WHERE closed>=?',(self.day(),)).fetchone()[0]
 def start(self,cfg):
  if self.db.execute('SELECT 1 FROM paper WHERE closed IS NULL').fetchone():raise ValueError('Existing paper position must close first')
  if self.pnl()<=-cfg['limit']:raise ValueError('Daily loss limit reached')
  self.cfg=cfg;self.running=True;self.last='Paper algo running'
 def stop(self):self.running=False;self.last='Stopped; existing paper positions still monitored'
 def signal(self,s,tf,r):
  if r.get('signal') not in ('LONG','SHORT'):return
  cur=self.db.execute('INSERT OR IGNORE INTO signals VALUES(?,?,?,?,?)',(s,tf,int(r['closed_at']),r['signal'],r['close']));self.db.commit()
  if not cur.rowcount or not self.running or not self.cfg:return
  c=self.cfg
  if s!=c['symbol'] or tf!=c['tf']:return
  if self.pnl()<=-c['limit']:self.stop();self.last='Daily loss limit reached';return
  if self.db.execute('SELECT 1 FROM paper WHERE closed IS NULL').fetchone():return
  # Bound modeled loss at stop, not actual exchange loss.
  margin=c['margin']; lev=c['leverage']; risk=margin*lev*c['sl']/100
  if risk>c['limit']+self.pnl():self.last='Entry blocked: modeled stop risk exceeds remaining daily budget';return
  self.db.execute('INSERT INTO paper(symbol,tf,side,opened,entry,margin,leverage,sl,tp) VALUES(?,?,?,?,?,?,?,?,?)',(s,tf,r['signal'],int(r['closed_at']),r['close'],margin,lev,c['sl'],c['tp']));self.db.commit()
 def tick(self,s,price,stamp):
  for p in self.db.execute('SELECT * FROM paper WHERE symbol=? AND closed IS NULL',(s,)).fetchall():
   if stamp<p['opened']:continue
   move=(price/p['entry']-1)*(1 if p['side']=='LONG' else -1)*100
   if move<=-p['sl'] or move>=p['tp']:
    pnl=p['margin']*p['leverage']*move/100
    self.db.execute('UPDATE paper SET closed=?,exit=?,pnl=? WHERE id=?',(int(stamp),price,pnl,p['id']));self.db.commit()
  if self.running and self.cfg and self.pnl()<=-self.cfg['limit']:self.stop();self.last='Daily loss limit reached'
 def status(self):
  day=self.day();return dict(running=self.running,config=self.cfg,message=self.last,pnl=self.pnl(),signals_today=self.db.execute('SELECT COUNT(*) FROM signals WHERE closed>=?',(day,)).fetchone()[0],trades_today=self.db.execute('SELECT COUNT(*) FROM paper WHERE opened>=?',(day,)).fetchone()[0],open_count=self.db.execute('SELECT COUNT(*) FROM paper WHERE closed IS NULL').fetchone()[0],trades=[dict(x) for x in self.db.execute('SELECT * FROM paper ORDER BY id DESC LIMIT 100')],signals=[dict(x) for x in self.db.execute('SELECT * FROM signals ORDER BY closed DESC LIMIT 100')])
