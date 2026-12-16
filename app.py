import os,time,json,threading,collections,logging,hmac,re
import websocket
from flask import Flask,jsonify,render_template_string,request,Response
from delta import Delta
from engine import Candle,evaluate
app=Flask(__name__); delta=Delta(); lock=threading.RLock()
app.config['MAX_CONTENT_LENGTH']=8192
connection_lock=threading.Lock()
@app.before_request
def protect():
 if request.path=='/health': return
 password=os.getenv('DASHBOARD_PASSWORD','')
 if len(password)<6:return Response('Set DASHBOARD_PASSWORD (at least 6 characters) in Render Environment.',503)
 a=request.authorization
 if not a or a.type!='basic' or not hmac.compare_digest((a.username or '').encode(),b'harshgau01') or not hmac.compare_digest((a.password or '').encode(),password.encode()):
  return Response('Login required',401,{'WWW-Authenticate':'Basic realm="Quant Kairos", charset="UTF-8"'})
 if request.method=='POST':
  if request.headers.get('X-Kairos-Action')!='connect' or not request.is_json or request.headers.get('Sec-Fetch-Site') not in (None,'same-origin'):
   return jsonify(error='Invalid request'),403
@app.after_request
def secure_response(r):
 r.headers['Cache-Control']='no-store';r.headers['X-Content-Type-Options']='nosniff';r.headers['X-Frame-Options']='DENY';r.headers['Referrer-Policy']='no-referrer';return r
@app.post('/api/connect')
def connect():
 global delta
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return jsonify(error='Invalid input'),400
 key=d.get('key');secret=d.get('secret')
 if not all(isinstance(v,str) and 1<=len(v.strip())<=512 for v in (key,secret)):return jsonify(error='Enter API key and secret'),400
 if not connection_lock.acquire(blocking=False):return jsonify(error='Connection test already running'),429
 try:
  candidate=Delta();candidate.key=key.strip();candidate.secret=secret.strip()
  try: result=candidate.auth_check()
  except Exception as e:
   msg=str(e);msg=msg if re.fullmatch(r'HTTP [0-9]{3} [A-Za-z0-9_-]{1,80}',msg) else 'Authentication or network request failed'
   return jsonify(error=msg),400
  with lock:delta=candidate;diag['private']=result
  return jsonify(status=result)
 finally:connection_lock.release()
@app.post('/api/disconnect')
def disconnect():
 global delta
 with connection_lock,lock:
  delta=Delta();delta.key='';delta.secret='';diag['private']='Disconnected'
 return jsonify(status='Disconnected')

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
    state[s]['signals'][str(tf)]=dict(evaluate(*h),closed_at=end,close=b[3]) if len(h)==3 else {'signal':'WAIT','warmup':len(h)}
  time.sleep(1)

def checks():
 while True:
  for s in SYMBOLS:
   try:
    t=delta.check(s)
    with lock:state[s]['rest']=t;diag['public']='OK'
   except Exception as e:
    with lock:state[s]['rest_error']=str(e);diag['public']='Error'
  with lock: client=delta
  try:r=client.auth_check() if client.key and client.secret else 'Not configured'
  except Exception:r='Authentication or network request failed'
  with lock:
   if client is delta:diag['private']=r;diag['checked_at']=int(time.time())
  time.sleep(60)
@app.get('/health')
def health():return {'status':'ok','mode':'monitor-only'}
@app.get('/api/status')
def status():
 with lock:return jsonify({'diagnostics':diag,'symbols':state,'timeframes':TFS,'execution':'DISABLED — feed validation required'})
@app.get('/')
def home():return render_template_string(open(os.path.join(os.path.dirname(__file__),'dashboard.html'),encoding='utf8').read())
if os.getenv('DISABLE_THREADS')!='1':
 for fn in (socket_loop,close_loop,checks):threading.Thread(target=fn,daemon=True).start()
