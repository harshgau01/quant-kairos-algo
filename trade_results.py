"""Read-only real trade reconciliation. Never submits or modifies orders."""
import json, time, sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from risk import RiskError
from order_lookup import lookup

def dec(v):
    d=Decimal(str(v))
    if not d.is_finite():raise ValueError('Nonfinite exchange value')
    return d

def epoch(v):
    if isinstance(v,(int,float)) or str(v).isdigit():
        n=float(v);return n/1e6 if n>1e14 else n/1000 if n>1e11 else n
    t=datetime.fromisoformat(str(v).replace('Z','+00:00'))
    if t.tzinfo is None:raise ValueError('Missing timezone')
    return t.timestamp()

def pages(c,path,params):
    params=dict(params,page_size=100);seen=set();rows=[]
    for _ in range(30):
        r=c.call('GET',path,params=params,auth=True,full=True)
        if not isinstance(r.get('result'),list) or not isinstance(r.get('meta'),dict):raise ValueError('Incomplete exchange history')
        rows.extend(r['result']);after=r['meta'].get('after')
        if not after:return rows
        if after in seen:raise ValueError('Repeated cursor')
        seen.add(after);params['after']=after
    raise ValueError('History pagination limit')

def snapshot(c,p,created,account,saved=None):
    result=lookup(c,p,account,created=created,saved=saved)
    if str(result.get('client_order_id'))!=p['client_order_id'] or str(result.get('user_id'))!=str(account) or result.get('product_symbol')!=p['product_symbol'] or result.get('side')!=p['side']:
        raise ValueError('Order account or identity not verified')
    if result.get('state') not in ('open','pending','closed','cancelled'):raise ValueError('Unknown order state')
    qty=dec(result['size'])-dec(result['unfilled_size'])
    if qty<0 or qty>dec(p['size']):raise ValueError('Inconsistent entry quantity')
    base={'status':'Pending entry' if result['state'] in ('open','pending') else 'Cancelled — no fill','entry_fill':result.get('average_fill_price'),'filled_qty':str(qty),'checked_at':time.time(),'final':False}
    if qty==0:
        base['final']=result['state']=='cancelled'
        return base,result
    base['status']='Entry filled — exit not verified'
    fills=pages(c,'/v2/fills',{'product_ids':str(result['product_id']),'start_time':int((created-5)*1e6),'end_time':int(time.time()*1e6)})
    base.update(match_cycle(c,p,result,fills,qty))
    return base,result

def match_cycle(c,p,parent,fills,qty):
    """Attribute a flat-to-flat cycle only if exchange position-after data proves it.
    Reject unrelated additions, reversals, ambiguous timestamps and incomplete fills."""
    unknown={'status':'Exit not verified — check Delta'}
    try:
        ids=[str(f['id']) for f in fills]
        if len(set(ids))!=len(ids):return unknown
        rows=sorted(fills,key=lambda f:epoch(f['created_at']))
        first=next(i for i,f in enumerate(rows) if str(f['order_id'])==str(parent['id']))
        sign=Decimal(1 if p['side']=='buy' else -1);position=Decimal(0);entries=[];exits=[];entered=Decimal(0)
        # Ties cannot be ordered reliably unless only one relevant fill.
        last_time=None
        for f in rows[first:]:
            ts=epoch(f['created_at'])
            if ts==last_time:return unknown
            last_time=ts
            if str(f['product_id'])!=str(parent['product_id']) or f['product_symbol']!=p['product_symbol']:return unknown
            size=dec(f['size']);price=dec(f['price']);after=dec(f['meta_data']['new_position']['size'])
            if size<=0 or price<=0 or f['side'] not in ('buy','sell'):return unknown
            delta=size*(1 if f['side']=='buy' else -1)
            if after!=position+delta or after*sign<0:return unknown
            if str(f['order_id'])==str(parent['id']):
                if exits or delta*sign<=0:return unknown
                entries.append(f);entered+=size
            else:
                if delta*sign>=0:return unknown
                exits.append(f)
            position=after
            if position==0:
                if entered!=qty or parent['state'] not in ('closed','cancelled'):return unknown
                break
        if entered!=qty:return unknown
        if position!=0:return {'status':'Open / partially exited','remaining_qty':str(abs(position))}
        if not exits:return unknown
        def avg(fs):return sum(dec(f['price'])*dec(f['size']) for f in fs)/sum(dec(f['size']) for f in fs)
        entry,exit=avg(entries),avg(exits)
        data={'status':'Closed — exit reason unverified','entry_fill':str(entry),'exit_price':str(exit),'closed_epoch':epoch(exits[-1]['created_at']),'final':False}
        reason=[]
        for oid in set(str(f['order_id']) for f in exits):
            try:
                order=c.call('GET','/v2/orders/'+oid,auth=True)
                if str(order.get('id'))!=oid or str(order.get('user_id'))!=str(parent['user_id']) or str(order.get('product_id'))!=str(parent['product_id']):continue
                typ=order.get('stop_order_type')
                if typ=='take_profit_order':reason.append('Target hit')
                elif typ=='stop_loss_order':reason.append('SL hit')
                elif typ=='liquidation_order':reason.append('Liquidation')
                else:reason.append('Other exit')
            except Exception:pass
        if len(reason)==len({str(f['order_id']) for f in exits}):
            data['status']=reason[0] if len(set(reason))==1 else 'Mixed exits'
            data['final']=True
        # Linear USD contract, actual fills, actual commissions; funding excluded.
        try:
            prod=entries[0]['product'];mult=dec(prod['contract_value'])
            if mult<=0 or prod['notional_type']!='vanilla' or prod['contract_unit_currency']!=prod['underlying_asset']['symbol'] or prod['quoting_asset']['symbol']!='USD' or prod['settling_asset']['symbol']!='USD':raise ValueError()
            if any(f['settling_asset_symbol']!='USD' for f in entries+exits):raise ValueError()
            fee=sum(dec(f['commission']) for f in entries+exits)
            gross=(exit-entry)*qty*mult*sign
            data.update(gross_pnl=str(gross),fees=str(fee),net_pnl=str(gross-fee),pnl_basis='Actual fills minus commissions; excludes funding and other wallet charges')
        except Exception:data['pnl_basis']='P&L not verified'
        return data
    except Exception:return unknown

def table(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS trade_results(id TEXT PRIMARY KEY, account TEXT, data TEXT)')
def cached(conn,account=None):
    table(conn)
    return {r[0]:json.loads(r[1]) for r in conn.execute('SELECT id,data FROM trade_results'+(' WHERE account=?' if account else ''),(account,) if account else ())}
def sync(path,c,account):
    # Read SQLite outside network calls; no long-lived write transaction.
    with sqlite3.connect(path) as conn:
        prior=cached(conn,account)
        rows=conn.execute('SELECT o.id,o.created,o.payload,o.result FROM orders o JOIN order_context x ON o.id=x.id WHERE x.account=? ORDER BY o.created DESC',(account,)).fetchall()
    pending=[r for r in rows if not prior.get(r[0],{}).get('final')]
    pending.sort(key=lambda r:prior.get(r[0],{}).get('checked_at',0))
    for ident,created,raw,saved in pending[:5]:
        try:
            data,result=snapshot(c,json.loads(raw),created,account,json.loads(saved))
        except Exception:
            data=dict(prior.get(ident,{}),sync_error='Exchange reconciliation unavailable',checked_at=time.time())
            data.setdefault('status','Exchange verification pending')
            result=None
        with sqlite3.connect(path) as conn:
            table(conn)
            conn.execute('INSERT OR REPLACE INTO trade_results VALUES(?,?,?)',(ident,account,json.dumps(data)))
            if result is not None:conn.execute('UPDATE orders SET result=? WHERE id=?',(json.dumps(result),ident))
