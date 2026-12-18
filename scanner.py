"""Read-only live scanner. Never imports the order client or places orders."""
import collections, json, math, sqlite3, threading, time
from datetime import datetime, timezone, timedelta
from engine import Candle, evaluate, metrics
from history import fetch
from hosting import profile

SYMBOLS=("BTCUSD","ETHUSD","SOLUSD")
TFS=(1,5,15,30,75,60)
IST=timezone(timedelta(hours=5,minutes=30))

class Scanner:
    def __init__(self, path, clock=time.time):
        self.clock=clock
        self.lock=threading.RLock()
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS signals(symbol TEXT,tf INTEGER,closed INTEGER,side TEXT,price REAL,details TEXT,PRIMARY KEY(symbol,tf,closed))")
        self.db.execute("CREATE TABLE IF NOT EXISTS mode_signals(mode TEXT,account TEXT,symbol TEXT,tf INTEGER,closed INTEGER,side TEXT,price REAL,details TEXT,PRIMARY KEY(mode,account,symbol,tf,closed))")
        self.db.commit()
        self.context=None
        self.running=False
        self.message="Stopped"
        self.symbol="BTCUSD"
        self.tfs=[1,5,15,30,75,60]
        self.generation=0
        self.rest={}
        self.rest_message=""
        self.ws=None
        self.connected=False
        self.reset()
    def reset(self):
        self.started=self.clock()
        self.buckets={}
        self.history=collections.defaultdict(lambda:collections.deque(maxlen=3))
        self.samples=collections.deque()
        self.results={}
        self.last_trade=0
        self.last_oi=0
        self.last_price=None
        self.last_message=self.clock()
    def start(self,symbol,tfs):
        if symbol not in SYMBOLS or not isinstance(tfs,list) or not tfs or any(type(x)!=int or x not in TFS for x in tfs):
            raise ValueError("Select a contract and at least one supported timeframe")
        self.stop()
        with self.lock:
            self.generation+=1; g=self.generation
            self.symbol=symbol; self.tfs=[x for x in TFS if x in tfs]
            self.reset(); self.rest={}; self.rest_message="Loading closed historical data"; self.running=True; self.message="Connecting"
        threading.Thread(target=self._socket,args=(g,),daemon=True).start()
        threading.Thread(target=self._closing,args=(g,),daemon=True).start()
        threading.Thread(target=self._history,args=(g,),daemon=True).start()
    def stop(self):
        with self.lock:
            self.generation+=1; self.running=False;self.connected=False
            self.message="Stopped"; ws=self.ws;self.ws=None
            self.reset();self.rest={};self.rest_message=""
        if ws:
            threading.Thread(target=ws.close,daemon=True).start()
    def _active(self,g):return self.running and g==self.generation
    def _history(self,g):
        while self._active(g):
            with self.lock:
                if not self._active(g):return
                symbol,tfs=self.symbol,list(self.tfs)
            try:
                bars=fetch(symbol,tfs,self.clock()-8)
                with self.lock:
                    if not self._active(g):return
                    self.rest=bars;self.rest_message="REST closed history loaded" if bars else "No complete historical candles returned"
            except Exception:
                with self.lock:
                    if not self._active(g):return
                    self.rest_message="REST history unavailable; using live closed candles"
            for _ in range(15):
                if not self._active(g):return
                time.sleep(2)

    def _socket(self,g):
        try: import websocket
        except ImportError:
            with self.lock:
                if self._active(g):self.message="websocket-client missing; install requirements"
            return
        while self._active(g):
            def opened(ws):
                with self.lock:
                    if not self._active(g):return
                    self.reset();self.connected=True;self.message="Connected — collecting full candles"
                    symbol=self.symbol
                ws.send(json.dumps({"type":"subscribe","payload":{"channels":[{"name":n,"symbols":[symbol]} for n in ("trades","ticker")]}}))
            def message(ws,raw):
                with self.lock:
                    if not self._active(g):return
                    try:self.ingest(json.loads(raw))
                    except (ValueError,KeyError,TypeError,IndexError,OverflowError):
                        self.reset();self.message="Malformed feed; restarting candle warmup"
            def closed(ws,*args):
                with self.lock:
                    if self._active(g):
                        self.connected=False;self.reset();self.message="Disconnected; reconnecting"
            ws=websocket.WebSocketApp("wss://socket-ind-pub.testnet.deltaex.org" if profile()=="testnet" else "wss://public-socket.india.delta.exchange",on_open=opened,on_message=message,on_close=closed,on_error=closed)
            with self.lock:
                if not self._active(g):return
                self.ws=ws
            try:ws.run_forever(ping_interval=20,ping_timeout=10)
            except Exception:pass
            closed(ws);time.sleep(10)
    def ingest(self,d):
        typ=d.get("type");now=self.clock()
        if typ=="error":
            self.reset();self.connected=False;self.message="Exchange subscription error";return
        if typ=="ticker":
            stamp=int(d["ts"])/1e6
            if abs(stamp-now)>30:return
            for x in d["d"]:
                if x["s"]!=self.symbol:continue
                oi=float(x["oi"][0])
                if not math.isfinite(oi) or oi<0:raise ValueError("Invalid OI")
                self.samples.append((stamp,oi));self.last_oi=max(self.last_oi,stamp);self.last_message=now
            while self.samples and self.samples[0][0]<now-60:self.samples.popleft()
        elif typ=="trades" and d.get("sy")==self.symbol:
            stamp=int(d["t"])/1e6;p=float(d["p"]);v=float(d["s"]);role=d["r"]
            if not all(math.isfinite(x) and x>0 for x in (p,v)) or role not in ("m","t"):raise ValueError("Invalid trade")
            if stamp>now+5 or stamp<now-30:
                self.reset();self.message="Delayed trade; restarting candle warmup";return
            self.last_message=now;self.last_trade=max(self.last_trade,stamp);self.last_price=p
            for tf in self.tfs:
                w=tf*60;begin=int(stamp//w)*w
                if begin<self.started:continue
                if now>=begin+w+8:
                    self.history[tf].clear();self.results[tf]={"signal":"WAIT","reason":"Late trade; candle invalidated"};continue
                k=(tf,begin);b=self.buckets.get(k);delta=v if role=="t" else -v
                if b is None:self.buckets[k]=[p,p,p,p,v,delta,stamp,stamp]
                else:
                    b[1]=max(b[1],p);b[2]=min(b[2],p);b[4]+=v;b[5]+=delta
                    if stamp<b[6]:b[0]=p;b[6]=stamp
                    if stamp>=b[7]:b[3]=p;b[7]=stamp
    def finalize(self):
        now=self.clock()
        if not self.connected:return
        if now-self.last_message>30:
            self.reset();self.message="Feed stale; collecting again";return
        for (tf,begin),b in sorted(list(self.buckets.items())):
            end=begin+tf*60
            if now<end+8:continue
            del self.buckets[(tf,begin)]
            h=self.history[tf]
            samples=[x for x in self.samples if end-15<=x[0]<=end]
            if not samples or now>end+25:
                h.clear();self.results[tf]={"signal":"WAIT","reason":"Missing near-close OI or delayed finalization","metrics":metrics(None,Candle(begin,*b[:5],None,b[5])),"closed_at":end};continue
            if h and h[-1].time+tf*60!=begin:h.clear()
            h.append(Candle(begin,*b[:5],max(samples)[1],b[5]))
            if len(h)<2:self.results[tf]={"signal":"WAIT","reason":"Collecting second full live candle","metrics":metrics(None,h[-1]),"closed_at":end};continue
            r=dict(evaluate(*h),closed_at=end,close=b[3],source="Live closed",confirmed=True)
            self.results[tf]=r
            if r["signal"] in ("LONG","SHORT"):
                self.db.execute("INSERT OR IGNORE INTO signals VALUES(?,?,?,?,?,?)",(self.symbol,tf,end,r["signal"],b[3],json.dumps(r)))
                if self.context:self.db.execute("INSERT OR IGNORE INTO mode_signals VALUES(?,?,?,?,?,?,?,?)",(*self.context,self.symbol,tf,end,r["signal"],b[3],json.dumps(r)))
                self.db.commit()
    def _closing(self,g):
        while self._active(g):
            with self.lock:
                if not self._active(g):return
                self.finalize()
            time.sleep(.5)
    def set_context(self,mode,account):
        with self.lock:self.context=(mode,account)
    def status(self):
        with self.lock:
            now=self.clock();day=int(datetime.fromtimestamp(now,IST).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
            rows=[]
            for tf in self.tfs:
                r=dict(self.results.get(tf,{"signal":"WAIT","reason":"Waiting for full candle data"}))
                fresh=self.running and self.connected and r.get("confirmed",False) and now-self.last_message<=30 and now-self.last_oi<=30 and 0<=now-r.get("closed_at",0)<tf*60+8
                if not fresh:
                    r["signal"]="WAIT"
                    pair=self.rest.get(tf)
                    if pair:
                        a,b=pair
                        hist=metrics(a,b);closed=b.time+tf*60
                        # Only merge same-interval metrics; never imply historical CVD.
                        if closed>=r.get("closed_at",0):
                            if closed==r.get("closed_at"):
                                hist.update({k:v for k,v in r.get("metrics",{}).items() if v is not None})
                            r.update(metrics=hist,closed_at=closed,source="REST closed / display only",long=None,short=None)
                    if r.get("metrics") and not r.get("source"):r["source"]="Live partial / display only"
                rows.append(dict(r,tf=tf,complete=len(self.history[tf]),fresh=fresh))
            recent=[dict(zip(("symbol","tf","closed","side","price"),x)) for x in self.db.execute("SELECT symbol,tf,closed,side,price FROM signals ORDER BY closed DESC LIMIT 100")]
            count=self.db.execute("SELECT COUNT(*) FROM signals WHERE closed>=?",(day,)).fetchone()[0]
            if self.context:
                recent=[dict(zip(("symbol","tf","closed","side","price"),x)) for x in self.db.execute("SELECT symbol,tf,closed,side,price FROM mode_signals WHERE mode=? AND account=? ORDER BY closed DESC LIMIT 100",self.context)]
                count=self.db.execute("SELECT COUNT(*) FROM mode_signals WHERE mode=? AND account=? AND closed>=?",(*self.context,day)).fetchone()[0]
            return dict(running=self.running,connected=self.connected,message=self.message,symbol=self.symbol,tfs=self.tfs,price=self.last_price,history_message=self.rest_message,rows=rows,signals_today=count,recent=recent)
