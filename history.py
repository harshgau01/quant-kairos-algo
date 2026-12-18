"""Closed REST 1-minute history, aggregated without inventing missing candles."""
import math
from engine import Candle

def indexed(rows):
    out={}
    for r in rows:
        t=int(r['time'])
        if t%60 or t in out: raise ValueError('Invalid candle timestamp')
        out[t]=r
    return out

def aggregate(prices, ois, tf, end):
    times=range(end-tf*60,end,60)
    if not all(t in prices for t in times):return None
    bars=[prices[t] for t in times]
    o,h,l,c,v=(float(bars[0]['open']),max(float(b['high']) for b in bars),min(float(b['low']) for b in bars),float(bars[-1]['close']),sum(float(b['volume']) for b in bars))
    if not all(math.isfinite(x) for x in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:return None
    oi=ois.get(end-60,{}).get('close')
    try:
        oi=float(oi)
        if not math.isfinite(oi) or oi<0:oi=None
    except (TypeError,ValueError):oi=None
    return Candle(end-tf*60,o,h,l,c,v,oi,None)

def fetch(symbol,tfs,now):
    end=int(now//60)*60
    start=end-(3*max(tfs)+5)*60
    from delta import Delta
    c=Delta()
    params=dict(resolution='1m',start=start,end=end-1)
    prices=indexed(c.call('GET','/v2/history/candles',params=dict(params,symbol=symbol)))
    try:ois=indexed(c.call('GET','/v2/history/candles',params=dict(params,symbol='OI:'+symbol)))
    except Exception:ois={}
    result={}
    for tf in tfs:
        boundary=int(now//(tf*60))*tf*60
        a,b=[aggregate(prices,ois,tf,t) for t in (boundary-tf*60,boundary)]
        if a and b:result[tf]=(a,b)
    return result
