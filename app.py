import os,hmac,time,uuid,sqlite3,json,threading
from decimal import Decimal,InvalidOperation
from hosting import load_environment,settings,autostart_settings
from dashboard_auth import LoginGuard,configured_password,password_ready,CONFIG_MESSAGE
load_environment()
from trade_results import cached, sync
from start_diagnostics import failure_reason
from flask import Flask,request,jsonify,Response,render_template_string,send_file
from delta import Delta
from demo import DemoBroker
from scanner import Scanner, SYMBOLS, TFS
from risk import Risk, RiskError, config, ensure_leverage, positive
from auto_execution import rr_prices, rr_settings, claim, reconcile, track, accepted, ExposureBusy, reserve_close, verify_submission
app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=8192
login_guard=LoginGuard()
client=None; identity=None; mode="real"; tickets={}; lock=threading.RLock()
auto_state={'active':False,'message':'Stopped'}
auto_cancel=threading.Event()
PROFILE,DATA_ROOT=settings()
ROOT=str(DATA_ROOT)
CODE_ROOT=os.path.dirname(__file__)
if PROFILE=="virtual":mode="demo"
HOST_NOTICE=""
DB=os.path.join(ROOT,'manual_orders.sqlite3')
DEMO_DB=os.path.join(ROOT,'demo_orders.sqlite3')
scanner=Scanner(os.path.join(ROOT,'algo_signals.sqlite3'))
risk_real=Risk(os.path.join(ROOT,'kairos_risk.sqlite3'))
risk_demo=Risk(os.path.join(ROOT,'demo_risk.sqlite3'))
risk=risk_real
demo=DemoBroker(os.path.join(ROOT,'demo_wallet.sqlite3'))
if any(r['sim_state'] in ('PENDING','OPEN') for r in demo.records()):demo.ensure_feed()
def db(which=None):
 c=sqlite3.connect(DEMO_DB if (which or mode)=='demo' else DB)
 c.execute('CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, created INTEGER, status TEXT, payload TEXT, result TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS order_context (id TEXT PRIMARY KEY, account TEXT, tf INTEGER, signal_close INTEGER, ratio TEXT, leverage INTEGER)')
 return c
def order_context(conn,ident,cfg,ref=None):
 conn.execute('INSERT OR REPLACE INTO order_context VALUES(?,?,?,?,?,?)',(ident,str(cfg['account']),ref['tf'] if ref else None,ref['closed_at'] if ref else None,cfg.get('ratio') if ref else None,cfg.get('leverage') if ref else None))
def kind(c):return 'DEMO' if getattr(c,'is_demo',False) else 'TESTNET' if PROFILE=='testnet' else 'REAL'
def ensure_virtual_demo():
 # Hosted-only, idempotent local wallet binding. Never opens a private
 # exchange connection, changes settings, or submits an order.
 global client,identity,mode,risk
 if PROFILE!='virtual':return False
 with lock:
  if client is demo and mode=='demo' and identity and risk is risk_demo:return True
  if auto_state['active']:raise RiskError('Stop Algo before reconnecting demo account')
  scanner.set_context('demo',demo.account)
  demo.ensure_feed()
  mode='demo';risk=risk_demo;client=demo
  identity={'account_id':demo.account,'label':'Virtual demo account','dashboard_user':'harshgau01'}
  return True

@app.before_request
def auth():
 if request.path=='/healthz':return None
 a=request.authorization
 basic=a is not None and getattr(a,'type','').lower()=='basic'
 status,wait=login_guard.verify(a.username if basic else None,a.password if basic else None,configured_password(),throttle=PROFILE!='local')
 if status=='unconfigured':return Response(CONFIG_MESSAGE,503,content_type='text/plain; charset=utf-8')
 if status=='throttled':return Response('Too many login attempts. Wait 60 seconds and try again.',429,{'Retry-After':str(wait)})
 if status!='ok':return Response('Login required',401,{'WWW-Authenticate':'Basic realm="Kairos Manual"'})
 if request.method=='POST' and (not request.is_json or request.headers.get('X-Kairos-Action')!='manual' or request.headers.get('Sec-Fetch-Site') not in (None,'same-origin')):return jsonify(error='Invalid request'),403
@app.after_request
def headers(r):
 r.headers['Cache-Control']='no-store';r.headers['X-Frame-Options']='DENY';r.headers['X-Content-Type-Options']='nosniff';return r
@app.errorhandler(Exception)
def errors(e):
 from werkzeug.exceptions import HTTPException
 if isinstance(e,HTTPException):return jsonify(error=e.name),e.code
 return jsonify(error='Request failed; check exchange before retrying'),400
@app.post('/connect')
def connect():
 global client,identity,mode,risk
 if PROFILE=='virtual':return jsonify(error='Virtual hosting profile blocks exchange API connections'),403
 if mode!="real":return jsonify(error="Select Real mode first"),400
 d=request.json;c=Delta()
 if PROFILE=='local':
  c.key=str(d.get('key') or c.key).strip();c.secret=str(d.get('secret') or c.secret).strip()
 try:
  wallets=c.call('GET','/v2/wallet/balances',auth=True)
  ids={str(x['user_id']) for x in wallets if x.get('user_id')}
  if len(ids)!=1:raise RiskError('Cannot verify a unique Delta account ID')
  label=str(d.get('label','')).strip()[:80]
  person={'account_id':ids.pop(),'label':label,'dashboard_user':'harshgau01'}
 except Exception as e:return jsonify(error=str(e) if isinstance(e,RuntimeError) else 'Connection failed'),400
 with lock:
  if mode!='real':return jsonify(error='Mode changed; real connection cancelled'),409
  auto_cancel.set();scanner.stop();auto_state.update(active=False,paused_until=None,message='Stopped',start_error=None,start_stage=None);mode="real";risk=risk_real;client=c;identity=person;scanner.set_context("real",person["account_id"]);tickets.clear()
 return jsonify(status='Wallet authentication successful; trading permission not yet verified',connected=True,identity=person,mode='real')
@app.get('/connection/status')
def connection_status():
 with lock:return jsonify(connected=client is not None,identity=identity,mode=mode,profile=PROFILE,host_notice=HOST_NOTICE,demo=demo.status() if mode=='demo' else None)
@app.post('/mode')
def select_mode():
 global client,identity,mode,risk
 wanted=request.json.get('mode')
 if wanted not in ('demo','real'):return jsonify(error='Choose Demo or Real'),400
 if PROFILE=='virtual' and wanted!='demo' or PROFILE=='testnet' and wanted!='real':return jsonify(error='Account mode locked to hosted demo profile'),403
 auto_cancel.set()
 with lock:
  scanner.stop();tickets.clear();auto_state.update(active=False,paused_until=None,message='Stopped',submissions=0,skipped=0,start_error=None,start_stage=None)
  mode=wanted;client=None;identity=None;risk=risk_demo if wanted=='demo' else risk_real
  if mode=='demo':
   client=demo;identity={'account_id':demo.account,'label':'Virtual demo account','dashboard_user':'harshgau01'};scanner.set_context('demo',demo.account);demo.ensure_feed()
  else:scanner.set_context('real','not-connected')
 return jsonify(mode=mode,connected=client is not None,identity=identity,status='Demo selected — no real orders' if mode=='demo' else 'Real mode — connect Delta API',demo=demo.status() if mode=='demo' else None)
@app.post('/disconnect')
def disconnect():
 global client,identity
 auto_cancel.set()
 with lock:
  scanner.stop();auto_state.update(active=False,paused_until=None,message='Disconnected',start_error=None,start_stage=None);client=None;identity=None;tickets.clear()
 return jsonify(connected=False,mode=mode,status='Disconnected. Existing orders are not cancelled.')
def payload(d):
 symbol=d['symbol'];side=d['side'];q=str(d['qty'])
 if symbol not in ('BTCUSD','ETHUSD','SOLUSD') or side not in ('buy','sell') or not q.isascii() or not q.isdigit() or not 1<=int(q)<=100000:raise ValueError('Invalid contract, side or quantity')
 vals=[]
 for k in ('entry','target','sl'):
  raw=str(d[k]);v=Decimal(raw)
  if len(raw)>30 or not v.is_finite() or v<=0 or v>Decimal('1000000000') or v.as_tuple().exponent < -10:raise ValueError('Invalid price')
  vals.append(v)
 e,t,s=vals
 if not (s<e<t if side=='buy' else t<e<s):raise ValueError('For LONG: SL < entry < target; SHORT: target < entry < SL')
 return dict(product_symbol=symbol,side=side,size=int(q),order_type='limit_order',limit_price=format(e,'f'),bracket_stop_loss_price=format(s,'f'),bracket_take_profit_price=format(t,'f'),bracket_stop_trigger_method='last_traded_price',time_in_force='gtc',reduce_only=False,client_order_id='km'+uuid.uuid4().hex[:24])
def check_signal(d,c):
 if not isinstance(d,dict):raise RiskError('Invalid signal reference')
 snap=scanner.status()
 r=next((r for r in snap['rows'] if r['tf']==d.get('tf')),None)
 if not snap['running'] or snap['symbol']!=c['symbol'] or not r or not r.get('fresh') or r.get('closed_at')!=d.get('closed_at') or r['signal']!=d.get('side') or r['signal'] not in ('LONG','SHORT'):
  raise RiskError('Signal expired or scanner changed; select a fresh signal')
 return r
def checked(c,symbol):
 try:info=risk.check(c,symbol)
 except RiskError:raise
 except Exception:raise RiskError('Daily P&L unavailable; no new order sent')
 if info['blocked']:raise RiskError('Daily loss limit reached; new orders blocked until midnight IST')
 return info
@app.post('/preview')
def preview():
 d=request.json
 try:
  with lock:
   if client is None:raise RiskError('Connect API first')
   if auto_state['active']:raise RiskError('Stop automatic execution before using manual ticket')
   cfg=risk.get()
   if not cfg:raise RiskError('Save risk settings in Algo panel first')
   ref=d.get('signal_ref')
   if ref is not None:
    r=check_signal(ref,cfg)
    d=dict(d,symbol=cfg['symbol'],side='buy' if r['signal']=='LONG' else 'sell',qty=cfg['qty'])
   p=payload(d);info=checked(client,p['product_symbol'])
   tickets.clear();tickets[p['client_order_id']]=(time.monotonic(),p,client,cfg,ref)
  return jsonify(ticket=p,risk=info,leverage=cfg['leverage'] if ref is not None else None)
 except (ValueError,InvalidOperation,KeyError,TypeError) as e:return jsonify(error=str(e)),400
@app.post('/place')
def place():
 d=request.json
 with lock:
  item=tickets.pop(d.get('id'),None)
  if not item or d.get('confirm') is not True or time.monotonic()-item[0]>120 or item[2] is not client:return jsonify(error='Review again; ticket expired or invalid'),400
  _,p,c,cfg,ref=item;ident=p['client_order_id']
  try:
   if auto_state['active']:raise RiskError('Stop automatic execution before using manual ticket')
   if cfg!=risk.get():raise RiskError('Risk settings changed; review again')
   if ref is not None:check_signal(ref,cfg)
   checked(c,p['product_symbol'])
   if ref is not None:
    product=risk.identify(c,p['product_symbol'])
    ensure_leverage(c,product['product_id'],cfg['leverage'])
    # Check again after changing product leverage; if blocked, do not submit.
    checked(c,p['product_symbol'])
    check_signal(ref,cfg)
  except Exception as e:
   return jsonify(error=str(e) if isinstance(e,RiskError) else 'Exchange risk/leverage check failed; no order sent. Check leverage on Delta.'),400
  with db() as conn:
   conn.execute('INSERT INTO orders VALUES(?,?,?,?,?)',(ident,int(time.time()),'SUBMITTING',json.dumps(p),'{}'));order_context(conn,ident,cfg,ref)
  try:r=c.call('POST','/v2/orders',body=p,auth=True);status='DEMO SUBMITTED' if kind(c)=='DEMO' else 'EXCHANGE RESPONSE'
  except Exception as e:r={'error':str(e) if isinstance(e,RuntimeError) else 'Network error; outcome unknown. Check Delta before retrying'};status='CHECK EXCHANGE'
  with db() as conn:conn.execute('UPDATE orders SET status=?,result=? WHERE id=?',(status,json.dumps(r),ident))
 return jsonify(status=status,result=r,mode=mode)
def journal():
 with db() as conn:
  rows=conn.execute('SELECT o.*,x.account,x.tf,x.signal_close FROM orders o LEFT JOIN order_context x ON o.id=x.id ORDER BY created DESC LIMIT 200').fetchall()
  real=cached(conn,identity['account_id']) if mode=='real' and identity else {}
 sim={r['client_order_id']:r for r in demo.records()} if mode=='demo' else {}
 out=[]
 for r in rows:
  if mode=='real' and (not identity or r[5]!=identity['account_id']):continue
  p=json.loads(r[3]);d=sim.get(r[0]);outcome=real.get(r[0],{})
  if d:
   status={'PENDING':'Pending entry','OPEN':'Open','CLOSED':{'TARGET':'Target hit','SL':'SL hit'}.get(d.get('exit_reason'),'Closed')}.get(d['sim_state'],d['sim_state'])
   outcome=dict(status=status,entry_fill=d.get('average_fill_price'),exit_price=d.get('exit_price'),closed_epoch=d.get('closed_epoch'),net_pnl=d.get('realized_pnl') if d['sim_state']=='CLOSED' else None)
  out.append(dict(id=r[0],time=r[1],status=outcome.get('status',r[2]),order=p,result=json.loads(r[4]),outcome=outcome,tf=r[6],signal_close=r[7],mode=mode))
 return out
@app.get('/records')
def records():
 with lock:return jsonify(journal())

def result_monitor():
 while True:
  try:
   with lock:
    c=client if mode=='real' else None
    account=identity['account_id'] if c and identity else None
   if c and account:
    sync(DB,c,account)
  except Exception:pass
  time.sleep(12)
@app.get('/trades/overview')
def trades_overview():
 from trade_view import local_trades,bounds
 from datetime import datetime
 from risk import IST
 day=request.args.get('date') or datetime.now(IST).date().isoformat()
 try:
  a,b,begin,end=bounds(day)
  if request.args.get('scope')=='all':begin=0
  data=local_trades(DB,DEMO_DB,demo.records(),begin,end)
  return jsonify(**data,date=a.isoformat(),profile=PROFILE,real_sync_active=mode=='real' and client is not None,demo=demo.status())
 except ValueError:return jsonify(error='Invalid date'),400
 except Exception:return jsonify(error='Local trade records unavailable'),400

@app.get('/report.xlsx')
def report():
 from report import daily_report
 from datetime import datetime
 from risk import IST
 day=request.args.get('date') or datetime.now(IST).date().isoformat()
 try:
  from trade_view import bounds
  date,end_date,_,_=bounds(day,request.args.get('end_date'))
  output=daily_report(date,DB,DEMO_DB,os.path.join(ROOT,'algo_signals.sqlite3'),demo.records(),end_date=end_date,profile=PROFILE)
  filename='Quant_Kairos_Daily_'+date.isoformat() if date==end_date else 'Quant_Kairos_Trades_'+date.isoformat()+'_to_'+end_date.isoformat()
  return send_file(output,as_attachment=True,download_name=filename+'.xlsx',mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
 except Exception:return jsonify(error='Unable to export report; verify date'),400
@app.get('/algo/status')
def algo_status():return jsonify(**scanner.status(),automatic=dict(auto_state),mode=mode,demo=demo.status() if mode=='demo' else None)
@app.get('/risk/status')
def risk_status():
 with lock:
  cfg=risk.get()
  if not cfg:return jsonify(config=None,message='Set risk settings before trading')
  public={k:cfg[k] for k in ('qty','leverage','limit','currency','symbol','ratio','sl_rule','sl_pct') if k in cfg}
  if client is None:return jsonify(config=public,message='Connect API to verify daily P&L')
  try:return jsonify(config=public,**risk.check(client,cfg['symbol'],cfg))
  except Exception as e:return jsonify(config=public,message=failure_reason('Daily realized P&L check',e)+' — new orders blocked')
@app.post('/algo/start')
def algo_start():
 d=request.json
 stage='Setup validation'
 live=isinstance(d,dict) and d.get('live') is True
 try:
  if not isinstance(d,dict):raise RiskError('Invalid setup request')
  symbol=d.get('symbol');tfs=d.get('tfs')
  if symbol not in SYMBOLS or not isinstance(tfs,list) or not tfs or any(type(x)!=int or x not in TFS for x in tfs):raise RiskError('Select a contract and timeframe')
  if live and d.get('confirm') is not True:raise RiskError('Confirm live Start Algo once')
  rules=rr_settings(d) if live else None
  with lock:
   if auto_state['active']:raise RiskError('Stop Algo before changing settings')
   auto_state.update(start_error=None,start_stage=None,message='Checking setup')
   # Scan-only can show public data without private account or risk readiness.
   # Preserve the old behavior of saving risk settings when every check succeeds.
   try:
    stage='Account connection'
    if client is None:ensure_virtual_demo()
    if client is None:raise RiskError('Connect Delta API or choose Demo first')
    stage='Quantity, leverage and daily loss limit'
    cfg=config(d)
    stage='Product and settlement wallet'
    cfg.update(risk.identify(client,symbol),symbol=symbol)
    if rules:cfg.update(rules)
    if cfg['currency']!='USD':raise RiskError('Expected USD settlement wallet')
    stage='Previous daily loss settings'
    prior=risk.get()
    if prior and prior['account']==cfg['account'] and prior['asset']==cfg['asset']:risk.check(client,prior['symbol'],prior)
    stage='Daily realized loss limit'
    info=risk.check(client,symbol,cfg)
    if info['blocked']:raise RiskError('Daily loss limit reached; new orders blocked until midnight IST')
    if live:
     stage='Contract tick size'
     product=client.call('GET','/v2/products/'+symbol)
     if product.get('symbol')!=symbol or int(product['id'])!=cfg['product_id']:raise RiskError('Product mismatch')
     tick=positive(product['tick_size'],'Tick size',1000000000)
     stage='Existing orders / previous trade verification'
     with db() as conn:
      try:reconcile(conn,client,cfg['account'],symbol,cfg['product_id'])
      except ExposureBusy:pass
    stage='Save verified settings'
    risk.save(cfg)
    warning=None
   except Exception as e:
    if live:raise
    warning=failure_reason(stage,e)+' — scanning only; risk settings were not saved and no automatic orders are enabled.'
   stage='Start market scanner'
   tickets.clear();auto_cancel.clear()
   try:
    scanner.start(symbol,tfs)
    auto_state.update(active=live,paused_until=None,message=kind(client)+' · waiting for new 7/7 signal' if live else 'Scanner only',since=time.time(),generation=scanner.generation,ratio=rules['ratio'] if rules else None,submissions=0,skipped=0,start_error=warning,start_stage=None)
    if live:threading.Thread(target=automatic_loop,args=(dict(cfg),client,tick,dict(rules),auto_state['since']),daemon=True).start()
   except Exception:
    auto_cancel.set()
    auto_state.update(active=False)
    scanner.stop()
    raise
  return jsonify(status=auto_state['message'],warning=warning)
 except Exception as e:
  reason=failure_reason(stage,e)
  with lock:
   auto_state.update(start_error=reason,start_stage=stage)
   if not auto_state['active']:auto_state['message']='Start blocked — '+reason
  print('Algo start blocked: '+reason,flush=True)
  return jsonify(error=reason,stage=stage),400
@app.post('/algo/stop')
def algo_stop():
 auto_cancel.set()
 with lock:
  auto_state.update(active=False,paused_until=None,message='Stopped',start_error=None,start_stage=None);scanner.stop();tickets.clear()
 return jsonify(status='Algo stopped; existing exchange orders are not cancelled')
def automatic_loop(cfg,c,tick,rules,since):
 # active stays true during the daily-loss pause: settings remain locked,
 # manual orders remain disabled, and Stop terminates the scheduled resume.
 paused_until=None
 resume_after=since
 while not auto_cancel.wait(.5):
  with lock:
   if not auto_state['active'] or auto_state.get('since')!=since:return
   if client is not c or cfg!=risk.get() or scanner.generation!=auto_state['generation']:
    auto_state.update(active=False,message='Stopped: settings changed');return
   snap=scanner.status()
   if not snap['running']:
    auto_state.update(active=False,message='Scanner stopped');return
   if paused_until is not None:
    if time.time()<paused_until:continue
    # No already-closed candle from the paused interval may be replayed.
    resume_after=time.time()
    paused_until=None
    auto_state.update(paused_until=None,message=kind(c)+' · new IST day; waiting for fresh 7/7 signal and risk verification')
   rows=[r for r in snap['rows'] if r.get('fresh') and r.get('closed_at',0)>resume_after and 0<=time.time()-r['closed_at']<=30 and r.get('signal') in ('LONG','SHORT')]
   for row in sorted(rows,key=lambda r:(r['closed_at'],r['tf'])):
    if auto_cancel.is_set():return
    ref={'tf':row['tf'],'closed_at':row['closed_at'],'side':row['signal']}
    gates=row['long'] if row['signal']=='LONG' else row['short']
    if len(gates)!=7 or not all(v is True for v in gates.values()):continue
    submitted=False
    try:
     with db() as conn:
      if not claim(conn,cfg['account'],cfg['symbol'],row['tf'],row['closed_at']):continue
     checked(c,cfg['symbol'])
     with db() as conn:reconcile(conn,c,cfg['account'],cfg['symbol'],cfg['product_id'])
     ensure_leverage(c,cfg['product_id'],cfg['leverage'])
     checked(c,cfg['symbol'])
     with db() as conn:reconcile(conn,c,cfg['account'],cfg['symbol'],cfg['product_id'])
     check_signal(ref,cfg)
     try:entry,target,stop=rr_prices(row,tick,rules)
     except RiskError as e:
      auto_state.update(message='Signal skipped: '+str(e),skipped=auto_state['skipped']+1);continue
     p=payload(dict(symbol=cfg['symbol'],side='buy' if row['signal']=='LONG' else 'sell',qty=cfg['qty'],entry=entry,target=target,sl=stop))
     if auto_cancel.is_set():return
     if time.time()-row['closed_at']>30:
      auto_state.update(message='Signal expired before execution; waiting for next signal',skipped=auto_state['skipped']+1);continue
     ident=p['client_order_id']
     with db() as conn:
      if not reserve_close(conn,cfg['account'],cfg['symbol'],row['closed_at']):
       auto_state.update(message=kind(c)+' · same candle close already attempted',skipped=auto_state['skipped']+1);continue
      track(conn,cfg['account'],cfg['symbol'],p)
      conn.execute('INSERT INTO orders VALUES(?,?,?,?,?)',(ident,int(time.time()),'SUBMITTING',json.dumps(p),'{}'));order_context(conn,ident,cfg,ref)
     if auto_cancel.is_set():
      from auto_execution import clear_tracking
      with db() as conn:
       clear_tracking(conn,cfg['account'],cfg['symbol'])
       conn.execute('UPDATE orders SET status=? WHERE id=?',('NOT SENT — STOPPED',ident))
      return
     result=None
     submitted=True
     try:
      result=c.call('POST','/v2/orders',body=p,auth=True)
      result=verify_submission(c,result,p,cfg['product_id'])
      state='DEMO SUBMITTED' if kind(c)=='DEMO' else 'EXCHANGE RESPONSE'
     except Exception as e:
      result={'error':'Order or bracket outcome not verified: '+str(e),'exchange_response':result};state='CHECK EXCHANGE'
     with db() as conn:conn.execute('UPDATE orders SET status=?,result=? WHERE id=?',(state,json.dumps(result),ident))
     if state not in ('EXCHANGE RESPONSE','DEMO SUBMITTED'):
      auto_state.update(active=False,message='STOPPED — '+result['error']+'. Verify on Delta.');return
     auto_state.update(message=kind(c)+' · order submitted; monitoring exposure before next signal',submissions=auto_state['submissions']+1)
     # Reconcile accepted order and exposure on next fresh signal, never
     # open multiple positions based on simultaneous timeframes.
     break
    except ExposureBusy as e:
     auto_state.update(message=kind(c)+' · '+str(e),skipped=auto_state['skipped']+1);continue
    except Exception as e:
     reason=str(e) if isinstance(e,(RiskError,RuntimeError)) else 'Risk/exchange validation failed'
     if submitted:
      auto_state.update(active=False,paused_until=None,message='STOPPED: '+reason);return
     if 'Daily loss limit reached' in reason:
      # IST is UTC+05:30 year-round. This pause is NOT an order retry.
      # Risk.check retains the per-account sticky block on disk.
      paused_until=(int((time.time()+19800)//86400)+1)*86400-19800
      auto_state.update(paused_until=paused_until,message='Daily loss limit reached — PAUSED until 12:00 AM IST; resumes on fresh signal',skipped=auto_state['skipped']+1)
      break
     # No order was sent. Skip this signal, keep checking future fresh
     # signals, never retry the same submission or bypass any risk check.
     auto_state.update(message='Waiting for next fresh signal — blocked: '+reason,skipped=auto_state['skipped']+1)
     continue
@app.get('/')
def home():return render_template_string(open(os.path.join(CODE_ROOT,'dashboard.html'),encoding='utf8').read(),host_profile=PROFILE,on_render=bool(os.getenv('RENDER')))
@app.get('/healthz')
def health():return jsonify(ok=True)
def hosted_start():
 global HOST_NOTICE
 if PROFILE=='local':return
 # Initialize precisely the configured safe demo lane; no production secret path.
 try:
  if PROFILE=='virtual':
   ensure_virtual_demo()
   HOST_NOTICE='Virtual demo activated — public live data only, no real orders.'
  else:
   with app.test_request_context('/connect',method='POST',json={'label':'Delta testnet demo'}):
    response=connect()
    if isinstance(response,tuple):raise RuntimeError('Testnet authentication failed; check environment keys and allowlist')
   HOST_NOTICE='Delta testnet connected; no production orders.'
  cfg=autostart_settings()
  if cfg:
   with app.test_request_context('/algo/start',method='POST',json=cfg):
    response=algo_start()
    if isinstance(response,tuple):raise RuntimeError(response[0].get_json().get('error','Demo start failed'))
   HOST_NOTICE+=' Automatic demo started.'
 except Exception as e:
  HOST_NOTICE='Demo startup blocked: '+str(e)

if __name__=='__main__':
 # Start the protected server even if setup is incomplete, but never auto-start
 # trading while the dashboard is locked by a missing/invalid password.
 if password_ready():
  threading.Thread(target=result_monitor,daemon=True).start()
  if PROFILE=='virtual':
   # Bind before listening for requests. Only optional demo autostart uses
   # a background thread, and its binding is also idempotent.
   ensure_virtual_demo()
   HOST_NOTICE='Virtual demo activated — public live data only, no real orders.'
  if PROFILE!='local':
   threading.Thread(target=hosted_start,daemon=True).start()
 else:print(CONFIG_MESSAGE,flush=True)
 if os.getenv('RENDER'):
  from waitress import serve
  serve(app,host='0.0.0.0',port=int(os.getenv('PORT','10000')),threads=8)
 else:app.run(host='127.0.0.1',port=int(os.getenv('PORT','5000')),debug=False)
