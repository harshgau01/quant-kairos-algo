"""Read-only local journal overview. No exchange calls or order actions."""
from datetime import date,datetime,time,timedelta
from decimal import Decimal, InvalidOperation
from report import query
from risk import IST
import json
def bounds(start,end=None):
    a=date.fromisoformat(start);b=date.fromisoformat(end or start)
    if a>b or b>datetime.now(IST).date():raise ValueError('Choose a valid past or current date range')
    return a,b,datetime.combine(a,time.min,IST).timestamp(),datetime.combine(b+timedelta(days=1),time.min,IST).timestamp()
def money(v):
    try:
        n=Decimal(str(v));return n if n.is_finite() else None
    except (InvalidOperation,ValueError,TypeError):return None
def local_trades(real_path,demo_path,demo_records,begin,end):
    """Include records submitted or closed in range, plus demo fills in range.
    Real records are all locally saved accounts, explicitly labeled, never live balance."""
    inside=lambda t:isinstance(t,(int,float)) and begin<=t<end
    def load(path):return query(path,'SELECT * FROM orders')
    def ctx(path):return {r[0]:r[1:] for r in query(path,'SELECT * FROM order_context')}
    realctx=ctx(real_path);democtx=ctx(demo_path)
    outcomes={i:(a,json.loads(d)) for i,a,d in query(real_path,'SELECT id,account,data FROM trade_results')}
    rows=[]
    for i,created,status,payload,result in load(real_path):
        a,tf,close,ratio,lev=realctx.get(i,(None,)*5)
        cached_account,outcome=outcomes.get(i,(None,{}))
        if not a or str(cached_account)!=str(a):outcome={}
        if not (inside(created) or inside(outcome.get('closed_epoch'))):continue
        p=json.loads(payload)
        rows.append(dict(id=i,mode='real',account=a or 'Legacy / unknown',time=created,tf=tf,signal_close=close,order=p,status=outcome.get('status',status),outcome=outcome))
    dm={r['client_order_id']:r for r in demo_records}
    for i,r in dm.items():
        if not any(inside(r.get(k)) for k in ('created_epoch','filled_epoch','closed_epoch')):continue
        a,tf,close,ratio,lev=democtx.get(i,(None,)*5)
        state=r['sim_state']
        status={'PENDING':'Pending entry','OPEN':'Open','CLOSED':{'TARGET':'Target hit','SL':'SL hit'}.get(r.get('exit_reason'),'Closed')}.get(state,state)
        outcome=dict(status=status,entry_fill=r.get('average_fill_price'),exit_price=r.get('exit_price'),closed_epoch=r.get('closed_epoch'),net_pnl=r.get('realized_pnl') if state=='CLOSED' else None)
        p={k:r.get(k) for k in ('product_symbol','side','size','limit_price','bracket_stop_loss_price','bracket_take_profit_price')}
        rows.append(dict(id=i,mode='demo',account=a or 'Virtual demo',time=r['created_epoch'],tf=tf,signal_close=close,order=p,status=status,outcome=outcome))
    for i,created,status,payload,result in load(demo_path):
        if i not in dm and inside(created):
            a,tf,close,ratio,lev=democtx.get(i,(None,)*5)
            rows.append(dict(id=i,mode='demo',account=a or 'Virtual demo',time=created,tf=tf,signal_close=close,order=json.loads(payload),status=status,outcome={}))
    summary={}
    for mode in ('real','demo'):
        m=[r for r in rows if r['mode']==mode]
        closed=[r for r in m if inside(r['outcome'].get('closed_epoch'))]
        vals=[money(r['outcome'].get('net_pnl')) for r in closed]
        known=[v for v in vals if v is not None]
        gains=sum((v for v in known if v>0),Decimal(0));losses=-sum((v for v in known if v<0),Decimal(0))
        summary[mode]=dict(profit_factor=str(gains/losses) if losses else None,win_rate=str(Decimal(sum(v>0 for v in known))*100/len(known)) if known else None,gross_profit=str(gains),gross_loss=str(losses),records=len(m),submitted=sum(inside(r['time']) for r in m),closed=len(closed),verified=len(known),pnl=str(sum(known,Decimal(0))) if known else None,profit=sum(v>0 for v in known),loss=sum(v<0 for v in known),target=sum(r['status']=='Target hit' for r in closed),sl=sum(r['status']=='SL hit' for r in closed),unverified=sum(not r['outcome'].get('closed_epoch') and r['status'] not in ('Open','Open / partially exited','Pending entry','Cancelled — no fill') for r in m))
    return dict(rows=sorted(rows,key=lambda r:max(r['time'],r['outcome'].get('closed_epoch') or 0),reverse=True),summary=summary)
