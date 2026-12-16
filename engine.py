from dataclasses import dataclass
@dataclass
class Candle:
    time:int; open:float; high:float; low:float; close:float; volume:float; oi:float; delta:float

def evaluate(a,b,c):
    clv=100*(2*c.close-c.high-c.low)/(c.high-c.low) if c.high>c.low else 0
    common={'OI':c.oi>b.oi,'Volume':c.volume>b.volume}
    long={'Price':c.close>b.close,**common,'CVD':c.delta>0,'CLV':clv>50,'Structure':b.high>a.high and b.low>a.low and c.high>b.high and c.low>b.low,'Breakout':c.close>b.high}
    short={'Price':c.close<b.close,**common,'CVD':c.delta<0,'CLV':clv< -50,'Structure':b.high<a.high and b.low<a.low and c.high<b.high and c.low<b.low,'Breakdown':c.close<b.low}
    return {'signal':'LONG' if all(long.values()) else 'SHORT' if all(short.values()) else 'WAIT','long':long,'short':short,'clv':round(clv,2)}
