from dataclasses import dataclass
@dataclass
class Candle:
    time:int; open:float; high:float; low:float; close:float; volume:float; oi:float|None; delta:float|None

def pct(x,y):return round(100*(x-y)/abs(y),4) if x is not None and y not in (None,0) else None
def metrics(b,c):
    clv=100*(2*c.close-c.high-c.low)/(c.high-c.low) if c.high>c.low else 0
    return {'Price':pct(c.close,b.close) if b else None,'OI':pct(c.oi,b.oi) if b else None,'Volume':pct(c.volume,b.volume) if b else None,'CVD':round(100*c.delta/c.volume,4) if c.delta is not None and c.volume else None,'CVDContracts':c.delta,'CLV':round(clv,2),'high':c.high,'low':c.low,'previous_high':b.high if b else None,'previous_low':b.low if b else None}
def evaluate(*candles):
    b,c=candles[-2:]
    m=metrics(b,c)
    clv=100*(2*c.close-c.high-c.low)/(c.high-c.low) if c.high>c.low else 0
    common={'OI':c.oi>b.oi if c.oi is not None and b.oi is not None and b.oi>0 else None,'Volume':c.volume>b.volume if b.volume>0 else None}
    long={'Price':c.close>b.close,**common,'CVD':c.delta>0 if c.delta is not None else None,'CLV':clv>50,'Structure':c.high>b.high and c.low>b.low,'Breakout':c.close>b.high}
    short={'Price':c.close<b.close,**common,'CVD':c.delta<0 if c.delta is not None else None,'CLV':clv< -50,'Structure':c.high<b.high and c.low<b.low,'Breakdown':c.close<b.low}
    return {'metrics':m,'signal':'LONG' if all(v is True for v in long.values()) else 'SHORT' if all(v is True for v in short.values()) else 'WAIT','long':long,'short':short,'clv':round(clv,2)}
