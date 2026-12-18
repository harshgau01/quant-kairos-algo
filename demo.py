"""Local virtual broker. Only public metadata requests, never private REST."""
import json, sqlite3, threading,time,math
from decimal import Decimal as D
from datetime import datetime,timezone
from risk import RiskError
SYMBOLS=('BTCUSD','ETHUSD','SOLUSD')
class DemoBroker:
    is_demo=True
    account='demo-local'
    initial=D('10000')
    def __init__(self,path,public=None,clock=time.time):
        self.path=path;self.clock=clock;self.public=public;self.lock=threading.RLock();self.products={};self.prices={};self.running=False;self.feed='Not started'
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS demo_positions (id TEXT PRIMARY KEY, symbol TEXT, state TEXT, created REAL, data TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS demo_ledger (id TEXT PRIMARY KEY, ts REAL, asset INTEGER, amount TEXT, kind TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS demo_leverage (product INTEGER PRIMARY KEY, value INTEGER)')
            self.active_symbols={r[0] for r in db.execute("SELECT DISTINCT symbol FROM demo_positions WHERE state IN ('PENDING','OPEN')")}
    def db(self):return sqlite3.connect(self.path,timeout=10)
    def product(self,symbol):
        if symbol not in SYMBOLS:raise RiskError('Unsupported demo contract')
        if symbol not in self.products:
            if self.public is None:
                from delta import Delta
                self.public=Delta()
            # This is the only network call made by the simulator.
            p=self.public.call('GET','/v2/products/'+symbol,auth=False)
            if p.get('symbol')!=symbol or p.get('settling_asset',{}).get('symbol')!='USD' or p.get('notional_type')!='vanilla' or p.get('contract_unit_currency')!=p.get('underlying_asset',{}).get('symbol') or p.get('quoting_asset',{}).get('symbol')!='USD':
                raise RiskError('Demo supports verified linear USD contracts only')
            multiplier=D(str(p['contract_value']));tick=D(str(p['tick_size']))
            fee=D(str(p['taker_commission_rate']))
            if not multiplier.is_finite() or multiplier<=0 or not tick.is_finite() or tick<=0 or not fee.is_finite() or not 0<=fee<1:raise RiskError('Invalid public contract specification')
            self.products[symbol]=p
        return self.products[symbol]
    def ensure_feed(self):
        with self.lock:
            if self.running:return
            self.running=True
            threading.Thread(target=self._ws,daemon=True).start()
    def _ws(self):
        try:import websocket
        except ImportError:self.feed='websocket-client missing';return
        while self.running:
            def opened(ws):
                self.feed='Connected';ws.send(json.dumps({'type':'subscribe','payload':{'channels':[{'name':'trades','symbols':list(SYMBOLS)}]}}))
            def msg(ws,raw):
                try:
                    d=json.loads(raw)
                    if d.get('type')=='trades' and d.get('sy') in SYMBOLS:
                        stamp=int(d['t'])/1e6
                        if abs(self.clock()-stamp)<=30:self.tick(d['sy'],d['p'],stamp)
                    elif d.get('type')=='error':self.feed='Subscription error'
                except Exception:self.feed='Demo data error; check feed'
            def closed(*args):self.feed='Disconnected; waiting for ticks'
            try:websocket.WebSocketApp('wss://public-socket.india.delta.exchange',on_open=opened,on_message=msg,on_error=closed,on_close=closed).run_forever(ping_interval=20,ping_timeout=10)
            except Exception:closed()
            closed();time.sleep(5)
    def _rows(self,db):return [json.loads(x[0]) for x in db.execute('SELECT data FROM demo_positions ORDER BY created')]
    def _save(self,db,r):db.execute('UPDATE demo_positions SET state=?,data=? WHERE id=?',(r['sim_state'],json.dumps(r),r['client_order_id']))
    def _ledger(self,db,r,ts,amount,kind):
        db.execute('INSERT INTO demo_ledger VALUES(?,?,?,?,?)',(r['client_order_id']+':'+kind,ts,r['asset_id'],str(amount),'cashflow' if kind=='exit-pnl' else 'commission'))
    def balance(self,db):return self.initial+sum((D(x[0]) for x in db.execute('SELECT amount FROM demo_ledger')),D(0))
    def tick(self,symbol,price,stamp):
        price=D(str(price))
        if not price.is_finite() or price<=0:return
        with self.lock:
            prior=self.prices.get(symbol)
            if prior and stamp<prior[1]:return
            self.prices[symbol]=(price,stamp)
            self.feed='Connected'
            if symbol not in self.active_symbols:return
            self._process_tick(symbol,price,stamp)
    def _process_tick(self,symbol,price,stamp):
        with self.db() as db:
            for (raw,) in db.execute("SELECT data FROM demo_positions WHERE symbol=? AND state IN ('PENDING','OPEN')",(symbol,)).fetchall():
                r=json.loads(raw);before=r['sim_state']
                if r['product_symbol']!=symbol or r['sim_state'] not in ('PENDING','OPEN') or stamp<=r.get('last_tick',r['created_epoch']):continue
                r['last_tick']=stamp
                long=r['side']=='buy';entry=D(r['limit_price']);qty=D(r['size'])*D(r['multiplier'])
                fee=D(r['fee_rate']);sl=D(r['bracket_stop_loss_price']);tp=D(r['bracket_take_profit_price'])
                if r['sim_state']=='PENDING':
                    if (long and price<=entry) or (not long and price>=entry):
                        # Conservative full fill at limit, not a claim of actual exchange matching.
                        r.update(sim_state='OPEN',state='closed',unfilled_size=0,average_fill_price=str(entry),filled_epoch=stamp,entry_fee=str(entry*qty*fee))
                        self._ledger(db,r,stamp, -entry*qty*fee,'entry-fee')
                if r['sim_state']=='OPEN':
                    stop=(price<=sl if long else price>=sl);target=(price>=tp if long else price<=tp)
                    if stop or target:
                        # Stop uses observed tick (gap risk); target uses trigger price.
                        exit_price=price if stop else tp
                        gross=(exit_price-entry)*qty*(1 if long else -1);exit_fee=exit_price*qty*fee
                        self._ledger(db,r,stamp,gross,'exit-pnl');self._ledger(db,r,stamp,-exit_fee,'exit-fee')
                        r.update(sim_state='CLOSED',closed_epoch=stamp,exit_price=str(exit_price),exit_reason='SL' if stop else 'TARGET',realized_pnl=str(gross-D(r['entry_fee'])-exit_fee),exit_fee=str(exit_fee))
                if r['sim_state']!=before:self._save(db,r)
            if not db.execute("SELECT 1 FROM demo_positions WHERE symbol=? AND state IN ('PENDING','OPEN')",(symbol,)).fetchone():self.active_symbols.discard(symbol)
    def call(self,method,path,params=None,body=None,auth=False,full=False):
        params=params or {};body=body or {}
        with self.lock,self.db() as db:
            if method=='GET' and path.startswith('/v2/products/') and not path.endswith('/orders/leverage'):return self.product(path.split('/')[-1])
            if path=='/v2/wallet/balances' and method=='GET':
                return [{'asset_id':a['id'],'asset_symbol':a['symbol'],'user_id':self.account,'balance':str(self.balance(db))} for a in {p['settling_asset']['id']:p['settling_asset'] for p in self.products.values()}.values()]
            if path=='/v2/wallet/transactions' and method=='GET':
                start=int(params['start_time'])/1e6;end=int(params['end_time'])/1e6;asset=int(params['asset_ids'])
                result=[dict(id=i,created_at=datetime.fromtimestamp(ts,timezone.utc).isoformat(),asset_id=a,amount=amt,transaction_type=kind) for i,ts,a,amt,kind in db.execute('SELECT * FROM demo_ledger WHERE ts>=? AND ts<=? AND asset=? ORDER BY ts,id',(start,end,asset))]
                return {'result':result,'meta':{}} if full else result
            if path.endswith('/orders/leverage'):
                pid=int(path.split('/')[3])
                if method=='POST':db.execute('INSERT OR REPLACE INTO demo_leverage VALUES(?,?)',(pid,int(body['leverage'])))
                r=db.execute('SELECT value FROM demo_leverage WHERE product=?',(pid,)).fetchone();return {'leverage':r[0] if r else 1}
            rows=self._rows(db)
            if path=='/v2/positions' and method=='GET':
                pid=int(params['product_id'])
                size=sum(r['size']*(1 if r['side']=='buy' else -1) for r in rows if r['product_id']==pid and r['sim_state']=='OPEN')
                return {'size':size}
            if path=='/v2/orders' and method=='GET':
                pid=int(params['product_ids']);out=[r for r in rows if r['product_id']==pid and r['sim_state']=='PENDING']
                return {'result':out,'meta':{}} if full else out
            if path.startswith('/v2/orders/client_order_id/') and method=='GET':
                oid=path.split('/')[-1]
                for r in rows:
                    if r['client_order_id']==oid:return r
                raise RiskError('Virtual order not found')
            if path=='/v2/orders' and method=='POST':
                p=self.product(body['product_symbol']);pid=int(p['id'])
                if any(r['sim_state'] in ('PENDING','OPEN') for r in rows):raise RiskError('Demo position or pending order exists')
                if any(r['client_order_id']==body['client_order_id'] for r in rows):raise RiskError('Duplicate virtual order')
                # Demo must have observed recent public trade data before accepting.
                price=self.prices.get(body['product_symbol'])
                if not price or self.clock()-price[1]>30:raise RiskError('Demo market feed unavailable')
                lev=db.execute('SELECT value FROM demo_leverage WHERE product=?',(pid,)).fetchone();lev=lev[0] if lev else 1
                entry=D(body['limit_price']);qty=D(body['size'])*D(str(p['contract_value']));fee=D(str(p['taker_commission_rate']))
                if entry*qty/D(lev)+entry*qty*fee>self.balance(db):raise RiskError('Insufficient virtual balance')
                now=self.clock()
                r=dict(body,id=body['client_order_id'],product_id=pid,asset_id=p['settling_asset']['id'],state='open',sim_state='PENDING',created_epoch=now,created_at=datetime.fromtimestamp(now,timezone.utc).isoformat(),unfilled_size=body['size'],multiplier=str(p['contract_value']),fee_rate=str(fee),leverage=lev,mode='DEMO')
                db.execute('INSERT INTO demo_positions VALUES(?,?,?,?,?)',(r['client_order_id'],r['product_symbol'],r['sim_state'],now,json.dumps(r)));self.active_symbols.add(r['product_symbol']);return r
            raise RiskError('Demo blocks unsupported endpoint (no private network access)')
    def records(self):
        with self.lock,self.db() as db:return self._rows(db)
    def status(self):
        with self.lock,self.db() as db:
            rows=self._rows(db)
            return {'balance':str(self.balance(db)),'feed':self.feed,'pending':sum(r['sim_state']=='PENDING' for r in rows),'open':sum(r['sim_state']=='OPEN' for r in rows)}
