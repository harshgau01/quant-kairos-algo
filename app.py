import os,hmac,time,uuid,sqlite3,json,threading
from decimal import Decimal,InvalidOperation
from flask import Flask,request,jsonify,Response,render_template_string
from delta import Delta
app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=8192
client=None; tickets={}; lock=threading.RLock()
DB=os.path.join(os.path.dirname(__file__),'manual_orders.sqlite3')
def db():
 c=sqlite3.connect(DB);c.execute('CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, created INTEGER, status TEXT, payload TEXT, result TEXT)');return c
@app.before_request
def auth():
 p=os.getenv('DASHBOARD_PASSWORD','');a=request.authorization
 if len(p)<6:return Response('Set DASHBOARD_PASSWORD first',503)
 if not a or not hmac.compare_digest((a.username or '').encode(),b'harshgau01') or not hmac.compare_digest((a.password or '').encode(),p.encode()):return Response('Login required',401,{'WWW-Authenticate':'Basic realm="Kairos Manual"'})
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
 global client
 d=request.json;c=Delta();c.key=str(d['key']).strip();c.secret=str(d['secret']).strip()
 try:c.auth_check()
 except Exception as e:return jsonify(error=str(e) if isinstance(e,RuntimeError) else 'Connection failed'),400
 with lock:client=c;tickets.clear()
 return jsonify(status='Wallet authentication successful; trading permission not yet verified')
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
@app.post('/preview')
def preview():
 try:p=payload(request.json)
 except (ValueError,InvalidOperation,KeyError,TypeError) as e:return jsonify(error=str(e)),400
 with lock:
  if client is None:return jsonify(error='Connect API first'),400
  tickets.clear();tickets[p['client_order_id']]=(time.monotonic(),p,client)
 return jsonify(ticket=p)
@app.post('/place')
def place():
 d=request.json
 with lock:
  item=tickets.pop(d.get('id'),None)
  if not item or d.get('confirm') is not True or time.monotonic()-item[0]>120 or item[2] is not client:return jsonify(error='Review again; ticket expired or invalid'),400
  _,p,c=item;ident=p['client_order_id']
  with db() as conn:conn.execute('INSERT INTO orders VALUES(?,?,?,?,?)',(ident,int(time.time()),'SUBMITTING',json.dumps(p),'{}'))
  try:r=c.call('POST','/v2/orders',body=p,auth=True);status='EXCHANGE RESPONSE'
  except Exception as e:r={'error':str(e) if isinstance(e,RuntimeError) else 'Network error; outcome unknown. Check Delta before retrying'};status='CHECK EXCHANGE'
  with db() as conn:conn.execute('UPDATE orders SET status=?,result=? WHERE id=?',(status,json.dumps(r),ident))
 return jsonify(status=status,result=r)
@app.get('/records')
def records():
 with db() as c:rows=c.execute('SELECT * FROM orders ORDER BY created DESC LIMIT 100').fetchall()
 return jsonify([dict(id=r[0],time=r[1],status=r[2],order=json.loads(r[3]),result=json.loads(r[4])) for r in rows])
@app.get('/')
def home():return render_template_string(open(os.path.join(os.path.dirname(__file__),'dashboard.html'),encoding='utf8').read())
if __name__=='__main__':app.run(host='127.0.0.1',port=5000,debug=False)
