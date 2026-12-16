import os,time,threading,requests
from flask import Flask,jsonify,render_template_string
from engine import Candle,evaluate
app=Flask(__name__)
BASE='https://api.india.delta.exchange/v2'
SYMBOLS=os.getenv('SYMBOLS','BTCUSD,ETHUSD').split(',')
TFS=[int(x) for x in os.getenv('TIMEFRAMES','1,5,15,30,60').split(',')]
state={}; lock=threading.Lock(); buckets={}; history={}; seen={}
def fetch(path,params=None):
    r=requests.get(BASE+path,params=params,timeout=10);r.raise_for_status(); data=r.json();return data['result']
def loop():
    while True:
        for symbol in SYMBOLS:
            try:
                ticker=fetch('/tickers/'+symbol); oi=float(ticker['oi'])
                # REST snapshots only: do not fabricate aggressor CVD or claim full trade coverage.
                with lock:
                    state[symbol]={'price':ticker.get('close'),'oi':oi,'status':'Public feed connected; full trade-stream collector required','time':int(time.time()),'signals':{str(tf):'WAIT — incomplete CVD/candle data' for tf in TFS}}
            except Exception as e:
                with lock: state[symbol]={'status':'Feed error: '+str(e)[:180]}
        time.sleep(15)
@app.get('/api/status')
def status():
    with lock:return jsonify(state)
@app.get('/health')
def health():return {'status':'ok','mode':'monitor-only'}
@app.get('/')
def home():return render_template_string('''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quant Kairos Algo</title><style>body{font:16px system-ui;background:#f5f7fa;color:#142337;margin:5%}section{background:white;border:1px solid #ddd;border-radius:12px;padding:20px;margin:12px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Quant Kairos Algo Trading</h1><p>Delta India · Monitor only · No live orders</p><section><h2>Market feed</h2><pre id="data">Connecting...</pre></section><script>async function refresh(){try{let r=await fetch('/api/status');document.getElementById('data').textContent=JSON.stringify(await r.json(),null,2)}catch(e){document.getElementById('data').textContent='Connection unavailable'}}refresh();setInterval(refresh,15000)</script>''')
threading.Thread(target=loop,daemon=True).start()
