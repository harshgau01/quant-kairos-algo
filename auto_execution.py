from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING
from risk import RiskError
from order_lookup import lookup,local_snapshot

def order_prices(close,tick,sl,tp,side):
    close=Decimal(str(close))
    if side not in ('LONG','SHORT'):raise RiskError('Invalid side')
    def round_tick(n,mode):return (n/tick).to_integral_value(rounding=mode)*tick
    if side=='LONG':
        entry=round_tick(close,ROUND_FLOOR)
        target=round_tick(entry*(1+tp/100),ROUND_CEILING)
        stop=round_tick(entry*(1-sl/100),ROUND_CEILING)
        valid=0<stop<entry<target
    else:
        entry=round_tick(close,ROUND_CEILING)
        target=round_tick(entry*(1-tp/100),ROUND_FLOOR)
        stop=round_tick(entry*(1+sl/100),ROUND_FLOOR)
        valid=0<target<entry<stop
    if not valid:raise RiskError('SL/target distance too small for exchange tick size')
    return tuple(format(v,'f') for v in (entry,target,stop))

def no_exposure(c,product_id):
    pos=c.call('GET','/v2/positions',params={'product_id':product_id},auth=True)
    if not isinstance(pos,dict) or Decimal(str(pos['size']))!=0:raise RiskError('Existing or unknown position; automatic execution disarmed')
    orders=c.call('GET','/v2/orders',params={'product_ids':str(product_id),'states':'open,pending','page_size':100},auth=True,full=True)
    if not isinstance(orders.get('result'),list) or not isinstance(orders.get('meta'),dict) or orders['result'] or orders['meta'].get('after'):raise RiskError('Existing or unknown open orders; automatic execution disarmed')

def claim(conn,account,symbol,tf,closed):
    conn.execute('CREATE TABLE IF NOT EXISTS auto_claims(account TEXT,symbol TEXT,tf INTEGER,closed INTEGER,PRIMARY KEY(account,symbol,tf,closed))')
    return conn.execute('INSERT OR IGNORE INTO auto_claims VALUES(?,?,?,?)',(account,symbol,tf,closed)).rowcount==1

# V6 risk/reward settings. No automatic default risk amount is selected.
RR_VALUES=('1','1.5','2','5')
SL_RULES=('signal','previous','percent')
class ExposureBusy(RiskError):pass

def rr_settings(d):
    ratio=str(d.get('ratio',''))
    rule=str(d.get('sl_rule',''))
    if ratio not in RR_VALUES:raise RiskError('Select a risk-reward ratio')
    if rule not in SL_RULES:raise RiskError('Select stop loss basis')
    from risk import positive
    pct=positive(d.get('sl_pct'),'Stop loss %',99) if rule=='percent' else None
    return {'ratio':ratio,'sl_rule':rule,'sl_pct':str(pct) if pct is not None else None}

def rr_prices(row,tick,settings):
    side=row.get('signal')
    if side not in ('LONG','SHORT'):raise RiskError('Invalid signal side')
    ratio=Decimal(str(settings['ratio']))
    if str(settings['ratio']) not in RR_VALUES or not tick.is_finite() or tick<=0:raise RiskError('Invalid ratio or price tick')
    def value(v):
        try:x=Decimal(str(v))
        except Exception:raise RiskError('Missing candle price')
        if not x.is_finite() or x<=0:raise RiskError('Invalid candle price')
        return x
    def rt(n,mode):return (n/tick).to_integral_value(rounding=mode)*tick
    close=value(row.get('close'));m=row.get('metrics') or {}
    if side=='LONG':
        entry=rt(close,ROUND_FLOOR)
        rule=settings['sl_rule']
        if rule=='percent':raw=entry*(1-value(settings['sl_pct'])/100)
        elif rule in ('signal','previous'):raw=value(m.get('low' if rule=='signal' else 'previous_low'))
        else:raise RiskError('Missing stop loss basis')
        stop=rt(raw,ROUND_FLOOR);target=rt(entry+(entry-stop)*ratio,ROUND_CEILING)
        valid=0<stop<entry<target
    else:
        entry=rt(close,ROUND_CEILING)
        rule=settings['sl_rule']
        if rule=='percent':raw=entry*(1+value(settings['sl_pct'])/100)
        elif rule in ('signal','previous'):raw=value(m.get('high' if rule=='signal' else 'previous_high'))
        else:raise RiskError('Missing stop loss basis')
        stop=rt(raw,ROUND_CEILING);target=rt(entry-(stop-entry)*ratio,ROUND_FLOOR)
        valid=0<target<entry<stop
    if not valid:raise RiskError('Invalid entry/SL/target after tick rounding')
    return tuple(format(x,'f') for x in (entry,target,stop))

def exposure_check(c,product_id):
    pos=c.call('GET','/v2/positions',params={'product_id':product_id},auth=True)
    if not isinstance(pos,dict):raise RiskError('Unknown position response')
    size=Decimal(str(pos['size']))
    if not size.is_finite():raise RiskError('Unknown position size')
    orders=c.call('GET','/v2/orders',params={'product_ids':str(product_id),'states':'open,pending','page_size':100},auth=True,full=True)
    if not isinstance(orders.get('result'),list) or not isinstance(orders.get('meta'),dict):raise RiskError('Unknown order response')
    if size!=0 or orders['result'] or orders['meta'].get('after'):raise ExposureBusy('Existing position or pending order; waiting for next fresh signal')

def tracking_table(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS auto_tracking(account TEXT,symbol TEXT,client_id TEXT,payload TEXT,PRIMARY KEY(account,symbol))')
def track(conn,account,symbol,p):
    import json
    tracking_table(conn)
    conn.execute('INSERT INTO auto_tracking VALUES(?,?,?,?)',(account,symbol,p['client_order_id'],json.dumps(p)))
def tracked(conn,account,symbol):
    import json
    tracking_table(conn)
    row=conn.execute('SELECT client_id,payload FROM auto_tracking WHERE account=? AND symbol=?',(account,symbol)).fetchone()
    return (row[0],json.loads(row[1])) if row else None
def clear_tracking(conn,account,symbol):
    tracking_table(conn);conn.execute('DELETE FROM auto_tracking WHERE account=? AND symbol=?',(account,symbol))
def order_identity(result,p):
    if not isinstance(result,dict) or not result.get('id') or result.get('state') not in ('open','pending','closed','cancelled'):
        raise RiskError('Order response not verifiable; stop and check Delta')
    if str(result.get('client_order_id'))!=p['client_order_id']:raise RiskError('Order reference not verified')
    return result

def accepted(result,p):
    order_identity(result,p)
    # Cancelled without fills does not require an active bracket.
    if result.get('state')=='cancelled' and Decimal(str(result.get('unfilled_size','-1')))==Decimal(str(p['size'])):return
    try:
        matches=all(Decimal(str(result[k]))==Decimal(str(p[k])) for k in ('bracket_stop_loss_price','bracket_take_profit_price'))
    except Exception:matches=False
    if not matches:raise RiskError('Bracket trigger prices not verified; stop and check Delta')

def reconcile(conn,c,account,symbol,product_id):
    item=tracked(conn,account,symbol)
    if item:
        oid,p=item
        created,saved=local_snapshot(conn,oid)
        result=lookup(c,p,account,product_id,created,saved)
        order_identity(result,p)
        if not getattr(c,'is_demo',False):
            # Refresh the local snapshot when exchange confirms the previous order.
            import json
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='orders'").fetchone():
                conn.execute('UPDATE orders SET result=? WHERE id=?',(json.dumps(result),oid))
        if result['state'] in ('open','pending'):
            accepted(result,p)
            raise ExposureBusy('Previous automatic entry still open')
        # Once terminal, a flat contract with no working orders is sufficient.
        # Do not demand obsolete bracket fields after the exit.
        try:exposure_check(c,product_id)
        except ExposureBusy:
            raise ExposureBusy('Previous trade or protective orders still active; waiting for flat contract')
        clear_tracking(conn,account,symbol)
    else:exposure_check(c,product_id)

def reserve_close(conn,account,symbol,closed):
    """At most one actual submission attempt per symbol and close across timeframes."""
    conn.execute('CREATE TABLE IF NOT EXISTS auto_close_attempts(account TEXT,symbol TEXT,closed INTEGER,PRIMARY KEY(account,symbol,closed))')
    return conn.execute('INSERT OR IGNORE INTO auto_close_attempts VALUES(?,?,?)',(account,symbol,closed)).rowcount==1


def verify_submission(c,result,p,product_id):
    try:accepted(result,p);return result
    except RiskError:
        fresh=c.call('GET','/v2/orders/client_order_id/'+p['client_order_id'],auth=True)
        order_identity(fresh,p)
        if fresh['state'] in ('closed','cancelled'):
            try:exposure_check(c,product_id);return fresh
            except ExposureBusy:pass
        accepted(fresh,p)
        return fresh
