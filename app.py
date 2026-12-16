import os,time,json,threading,collections,logging
import websocket
from flask import Flask,jsonify,render_template_string
from delta import Delta
from engine import Candle,evaluate
app=Flask(__name__); delta=Delta(); lock=threading.RLock()
SYMBOLS=[s.strip() for s in os.getenv('SYMBOLS','BTCUSD,ETHUSD').split(',') if s.strip()]
TFS=sorted(set(int(t) for t in os.getenv('TIMEFRAMES','1,3,5,15,30,60,240').split(',') if int(t)>0))
state={s:{'status':'Initializing','signals':{}} for s in SYMBOLS}; diag={'public':'Pending','private':'Pending','websocket':'Connecting'}
# A gap invalidates all candle history. Never infer missing trades.
buckets={}; history=collections.defaultdict(lambda:collections.deque(maxlen=3)); oi={}; connected_at=0

def reset():
 global connected_at
 buckets.clear();history.clear();oi.clear();connected_at=time.time()
 for s in state: state[s]['signals']={}

def on_open(ws):
 with lock: reset();diag['websocket']='Connected; warming up'
 ws.send(json.dumps({'type':'subscribe','payload':{'channels':[{'name':n,'symbols':SYMBOLS} for n in ['trades','ticker']]}}))

def on_message(ws,raw):
 try:
  d=json.loads(raw); typ=d.get('type')
  with lock:
   if typ=='ticker':
    for t in d['d']:
     s=t['s']; stamp=int(d['ts'])/1e6
     if s in state:
      val=float(t['oi'][0]);oi[s]=(stamp,val);state[s].update(price=t['ohlc'][3],oi=val,status='Ticker received')
   elif typ=='trades':
    s=d['sy']; stamp=int(d['t'])/1e6; p=float(d['p']); v=float(d['s']); role=d['r']
    if s not in state or role not in ('m','t') or v<=0 or p<=0:return
    state[s]['last_trade']=stamp
    for tf in TFS:
     width=tf*60; start=int(stamp//width)*width; k=(s,tf,start)
     if start<connected_at:continue
     if time.time()>start+width+8: reset();return
     b=buckets.get(k)
     if b is None:buckets[k]=[p,p,p,p,v,v if role=='t' else -v,stamp,stamp]
     else:
      b[1]=max(b[1],p);b[2]=min(b[2],p);b[4]+=v;b[5]+=v if role=='t' else -v
      if stamp<b[6]:b[0]=p;b[6]=stamp
      if stamp>=b[7]:b[3]=p;b[7]=stamp
   elif typ=='error':diag['websocket']='Subscription error';reset()
 except Exception:
  with lock: reset();diag['websocket']='Invalid feed message; history cleared'

def on_close(ws,*args):
 with lock:reset();diag['websocket']='Disconnected'

def socket_loop():
 while True:
  try:websocket.WebSocketApp('wss://public-socket.india.delta.exchange',on_open=on_open,on_message=on_message,on_close=on_close,on_error=lambda ws,e:on_close(ws)).run_forever(ping_interval=20,ping_timeout=10)
  except Exception:pass
  time.sleep(3)

def close_loop():
 while True:
  with lock:
   now=time.time()
   for k,b in list(buckets.items()):
    s,tf,start=k; end=start+tf*60
    if now<end+5:continue
    del buckets[k]; h=history[(s,tf)]; sample=oi.get(s)
    if not sample or abs(sample[0]-end)>12 or now-end>15 or diag['websocket']=='Disconnected':h.clear();continue
    if h and h[-1].time+tf*60!=start:h.clear()
    h.append(Candle(start,*b[:5],sample[1],b[5]))
    state[s]['signals'][str(tf)]=evaluate(*h) if len(h)==3 else {'signal':'WAIT','warmup':len(h)}
  time.sleep(1)

def checks():
 while True:
  for s in SYMBOLS:
   try:
    t=delta.check(s)
    with lock:state[s]['rest']=t;diag['public']='OK'
   except Exception as e:
    with lock:state[s]['rest_error']=str(e);diag['public']='Error'
  try:r=delta.auth_check()
  except Exception as e:r=str(e)
  with lock:diag['private']=r;diag['checked_at']=int(time.time())
  time.sleep(60)
@app.get('/health')
def health():return {'status':'ok','mode':'monitor-only'}
@app.get('/api/status')
def status():
 with lock:return jsonify({'diagnostics':diag,'symbols':state,'execution':'DISABLED — feed validation required'})
@app.get('/')
def home():return render_template_string('''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quant Kairos Algo</title><style>body{font:16px system-ui;background:#f2f5f9;color:#142337;margin:4%}section{background:white;border:1px solid #ddd;border-radius:12px;padding:20px;margin:12px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Quant Kairos Algo Trading</h1><p>Delta India · Feed validation · No live orders</p><section><h2>API and strategy diagnostics</h2><pre id="data">Connecting...</pre></section><script>async function refresh(){try{let r=await fetch('/api/status');document.getElementById('data').textContent=JSON.stringify(await r.json(),null,2)}catch(e){document.getElementById('data').textContent='Connection unavailable'}}refresh();setInterval(refresh,5000)</script>''')
if os.getenv('DISABLE_THREADS')!='1':
 for fn in (socket_loop,close_loop,checks):threading.Thread(target=fn,daemon=True).start()
