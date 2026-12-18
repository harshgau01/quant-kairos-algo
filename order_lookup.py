"""Read-only fallback for previous-order lookup, without relaxing exposure checks."""
import json,time
from decimal import Decimal
from risk import RiskError

def not_found(e):
    return isinstance(e,RuntimeError) and str(e) in ('HTTP 400 order_not_found','HTTP 404 order_not_found')

def local_snapshot(conn,oid):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='orders'").fetchone():
        return None,None
    r=conn.execute('SELECT created,result FROM orders WHERE id=?',(oid,)).fetchone()
    return (r[0],json.loads(r[1])) if r else (None,None)

def _matches(r,p,account,product_id):
    try:
        return (isinstance(r,dict) and bool(r['id']) and
                str(r['client_order_id'])==p['client_order_id'] and
                str(r['user_id'])==str(account) and
                (product_id is None or str(r['product_id'])==str(product_id)) and
                r['product_symbol']==p['product_symbol'] and r['side']==p['side'] and
                Decimal(str(r['size']))==Decimal(str(p['size'])) and
                r['state'] in ('open','pending','closed','cancelled'))
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return False

def lookup(c,p,account,product_id=None,created=None,saved=None):
    oid=p['client_order_id']
    try:
        return c.call('GET','/v2/orders/client_order_id/'+oid,auth=True)
    except RuntimeError as e:
        if not not_found(e):raise
    # A previously saved, matching exchange response may contain the numeric
    # exchange ID even when the client-ID lookup no longer finds it.
    if isinstance(saved,dict):
        candidate=saved.get('exchange_response') if isinstance(saved.get('exchange_response'),dict) else saved
        if _matches(candidate,p,account,product_id) and str(candidate['id']).isdigit():
            try:
                direct=c.call('GET','/v2/orders/'+str(candidate['id']),auth=True)
            except RuntimeError as e:
                if not not_found(e):raise
            else:
                if not _matches(direct,p,account,product_id) or str(direct['id'])!=str(candidate['id']):
                    raise RiskError('Saved exchange order identity does not match')
                return direct
    # Closed/cancelled orders may still exist in history. Search exact client
    # ID only, never approximate order price/time or an unrelated account.
    params={'page_size':100}
    if product_id is not None:params['product_ids']=str(product_id)
    if created is not None:params['start_time']=max(0,int((created-60)*1e6))
    params['end_time']=int(time.time()*1e6)
    cursors=set();matches=[]
    for _ in range(30):
        page=c.call('GET','/v2/orders/history',params=params,auth=True,full=True)
        if not isinstance(page.get('result'),list) or not isinstance(page.get('meta'),dict):
            raise RiskError('Incomplete previous order history; new orders blocked')
        for row in page['result']:
            if not isinstance(row,dict):raise RiskError('Invalid previous order history')
            if row.get('client_order_id')==oid:
                if not _matches(row,p,account,product_id) or row['state'] not in ('closed','cancelled'):
                    raise RiskError('Previous history order identity not verified')
                matches.append(row)
        after=page['meta'].get('after')
        if not after:break
        if after in cursors:raise RiskError('Repeated previous order history cursor')
        cursors.add(after);params['after']=after
    else:raise RiskError('Previous order history verification exceeded page limit')
    if len(matches)==1:return matches[0]
    if matches:raise RiskError('Ambiguous previous order history')
    raise RiskError('Previous order missing from Delta order lookup and history; verify orders and positions on Delta (reference '+oid[-12:]+'). Tracking retained.')
