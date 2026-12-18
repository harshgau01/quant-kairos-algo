"""Account settlement-wallet cashflow guard. No order submission."""
from decimal import Decimal,InvalidOperation
from datetime import datetime,timezone,timedelta
import sqlite3,json
IST=timezone(timedelta(hours=5,minutes=30))
TRADE_TYPES={'cashflow','commission','funding','settlement','liquidation_fee','commission_rebate','trading_fee','trading_fees','fill_appropriation'}
OTHER_TYPES={'deposit','withdrawal','conversion','spot_trade','withdrawal_cancellation','referral_bonus','sub_account_transfer','promo_credit','trading_credits','trading_credits_forfeited','trading_credits_paid','trading_fee_credits_paid_liquidation_fee','trading_credits_reverted','interest_credit','external_deposit','credit_line','trading_competition','fund_deposit','fund_withdrawal','fund_wallet_deposit','fund_wallet_withdrawal','fund_reward','trade_farming_reward','revert','raf_bonus','incident_compensation','deposit_fee','withdrawal_fee'}
class RiskError(ValueError):pass
def positive(v,name,maximum):
    try:
        n=Decimal(str(v))
        if not n.is_finite() or not 0<n<=Decimal(str(maximum)):raise ValueError()
        return n
    except (ValueError,InvalidOperation,TypeError):raise RiskError('Invalid '+name)
def whole(v,name,maximum):
    n=positive(v,name,maximum)
    if n!=n.to_integral_value():raise RiskError(name+' must be a whole number')
    return int(n)
def config(d):
    return {'qty':whole(d.get('qty'),'Quantity',100000),'leverage':whole(d.get('leverage'),'Leverage',200),'limit':str(positive(d.get('limit'),'Daily loss limit',1000000000))}
def _stamp(x):
    t=datetime.fromisoformat(str(x).replace('Z','+00:00'))
    if t.tzinfo is None:raise RiskError('Missing ledger timezone')
    return t
def _ledger_decimal(value,field):
    try:
        n=Decimal(str(value))
        if not n.is_finite():raise ValueError()
        return n
    except (InvalidOperation,ValueError,TypeError):
        raise RiskError('Invalid or missing wallet '+field)
def calculate(rows,asset,limit,start,end):
    entries=[];seen=set();ledger=[];fingerprints=set()
    # Delta's Transaction schema makes id optional. If it is absent, require
    # the documented post-transaction balances and reconcile the entire chain.
    fallback=any(r.get('id') is None or r.get('id')=='' for r in rows)
    for i,r in enumerate(rows):
        if str(r.get('asset_id'))!=str(asset):raise RiskError('Unexpected wallet asset in ledger')
        ts=_stamp(r['created_at'])
        if not start<=ts<=end:raise RiskError('Unexpected ledger date')
        kind=r['transaction_type']
        if kind not in TRADE_TYPES|OTHER_TYPES:raise RiskError('Unrecognized wallet transaction type: '+str(kind))
        ident=r.get('id')
        if ident is not None and ident!='':
            key=str(ident)
            if key in seen:raise RiskError('Duplicate ledger record')
            seen.add(key)
        if fallback:
            amt=_ledger_decimal(r.get('amount'),'amount')
            balance=_ledger_decimal(r.get('balance'),'balance (required when transaction ID is absent)')
            fingerprint=(ts,amt,balance,kind)
            if fingerprint in fingerprints:raise RiskError('Ambiguous duplicate wallet transaction without reliable IDs')
            fingerprints.add(fingerprint)
            ledger.append((ts,i,amt,balance))
        elif kind in TRADE_TYPES:
            amt=_ledger_decimal(r.get('amount'),'amount')
        if kind in TRADE_TYPES:
            entries.append((ts,amt))
    if fallback:
        # Ascending timestamps, with either source order or reversed source order
        # for equal timestamps. No rows are dropped or assigned invented amounts.
        def continuous(reverse_ties):
            ordered=sorted(ledger,key=lambda r:(r[0],-r[1] if reverse_ties else r[1]))
            return all(b[3]-b[2]==a[3] for a,b in zip(ordered,ordered[1:]))
        if not (continuous(False) or continuous(True)):
            raise RiskError('Wallet balance chain cannot be verified without transaction IDs')
    total=Decimal(0);worst=Decimal(0)
    # At equal timestamps apply debits first, conservatively testing the limit.
    for _,amt in sorted(entries):
        total+=amt;worst=min(worst,total)
    return total,worst<=-limit
class Risk:
    def __init__(self,path):
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, data TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS blocks (account TEXT, day TEXT, PRIMARY KEY(account,day))')
        self.db.commit()
    def get(self):
        r=self.db.execute('SELECT data FROM settings WHERE id=1').fetchone()
        return json.loads(r[0]) if r else None
    def save(self,c):
        self.db.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',(json.dumps(c),));self.db.commit()
    def identify(self,client,symbol):
        product=client.call('GET','/v2/products/'+symbol)
        if product.get('symbol')!=symbol:raise RiskError('Product mismatch')
        a=product['settling_asset'];asset=int(a['id']);currency=a['symbol']
        wallets=client.call('GET','/v2/wallet/balances',auth=True)
        w=[x for x in wallets if int(x['asset_id'])==asset and x['asset_symbol']==currency]
        if len(w)!=1 or not w[0].get('user_id'):raise RiskError('Cannot verify settlement wallet/account')
        return {'account':str(w[0]['user_id']),'asset':asset,'currency':currency,'product_id':int(product['id'])}
    def check(self,client,symbol,c=None,now=None):
        c=c or self.get()
        if not c:raise RiskError('Set daily loss limit in Algo panel first')
        ident=self.identify(client,symbol)
        if any(ident[k]!=c[k] for k in ('account','asset','currency')):raise RiskError('Account or settlement wallet differs from saved loss settings')
        end=now or datetime.now(IST);start=end.replace(hour=0,minute=0,second=0,microsecond=0);day=start.date().isoformat()
        params={'asset_ids':str(c['asset']),'start_time':int(start.timestamp()*1e6),'end_time':int(end.timestamp()*1e6),'page_size':100}
        rows=[];cursors=set()
        for _ in range(100):
            page=client.call('GET','/v2/wallet/transactions',params=params,auth=True,full=True)
            batch=page['result']
            if not isinstance(batch,list) or not isinstance(page.get('meta'),dict):raise RiskError('Incomplete wallet ledger response')
            rows.extend(batch);after=page['meta'].get('after')
            if not after:break
            if after in cursors:raise RiskError('Repeated ledger cursor')
            cursors.add(after);params['after']=after
        else:raise RiskError('Wallet ledger too large to verify safely')
        total,breach=calculate(rows,c['asset'],Decimal(c['limit']),start,end)
        if breach:
            self.db.execute('INSERT OR IGNORE INTO blocks VALUES(?,?)',(ident['account'],day));self.db.commit()
        blocked=bool(self.db.execute('SELECT 1 FROM blocks WHERE account=? AND day=?',(ident['account'],day)).fetchone())
        return dict(pnl=str(total),loss=str(max(Decimal(0),-total)),limit=c['limit'],currency=c['currency'],blocked=blocked,day=day,checked_at=end.isoformat())
def ensure_leverage(client,product_id,wanted):
    path=f'/v2/products/{product_id}/orders/leverage'
    current=client.call('GET',path,auth=True)
    if Decimal(str(current['leverage']))==wanted:return
    # Do not change the product-wide setting around existing exposure or pending orders.
    pos=client.call('GET','/v2/positions',params={'product_id':product_id},auth=True)
    if not isinstance(pos,dict) or Decimal(str(pos['size']))!=0:raise RiskError('Existing position or unknown position state; set leverage on Delta first')
    orders=client.call('GET','/v2/orders',params={'product_ids':str(product_id),'states':'open,pending','page_size':100},auth=True,full=True)
    if orders['result'] or orders.get('meta',{}).get('after'):raise RiskError('Existing order; set leverage on Delta first')
    client.call('POST',path,body={'leverage':str(wanted)},auth=True)
    actual=client.call('GET',path,auth=True)
    if Decimal(str(actual['leverage']))!=wanted:raise RiskError('Exchange leverage verification failed')
