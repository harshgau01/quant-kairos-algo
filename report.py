"""Excel export endpoint; workbook is generated locally when user downloads."""
from datetime import datetime,time,timedelta
from io import BytesIO
import sqlite3,json,os
from decimal import Decimal
from risk import IST
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter

def ist(ts):
    if ts is None:return None
    return datetime.fromtimestamp(ts,IST).strftime('%Y-%m-%d %H:%M:%S')
def n(v):
    try:
        q=Decimal(str(v))
        return float(q) if q.is_finite() else None
    except Exception:return None
def query(path,sql,params=()):
    if not os.path.isfile(path):return []
    with sqlite3.connect(path) as c:
        try:return c.execute(sql,params).fetchall()
        except sqlite3.OperationalError as e:
            if 'no such table' in str(e):return []
            raise
def order_data(path,begin,end):
    rows=query(path,'SELECT * FROM orders WHERE created>=? AND created<? ORDER BY created',(begin,end))
    context={r[0]:r[1:] for r in query(path,'SELECT * FROM order_context')}
    return rows,context
def sheet(wb,name,headers,rows):
    ws=wb.create_sheet(name);ws.append(headers)
    for row in rows:
        ws.append(row)
        # Never interpret exchange/user supplied text as a formula.
        for c in ws[ws.max_row]:
            if c.data_type=='f':c.data_type='s'
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    for c in ws[1]:
        c.fill=PatternFill('solid',fgColor='14283B');c.font=Font(name='Calibri',bold=True,color='FFFFFF');c.alignment=Alignment(wrap_text=True,vertical='center')
    ws.row_dimensions[1].height=30
    for idx,h in enumerate(headers,1):
        ws.column_dimensions[get_column_letter(idx)].width=max(13,min(33,len(h)+5))
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if c.data_type=='n' and isinstance(c.value,float):c.number_format='0.000000'
    return ws
def daily_report(date,real_path,demo_path,signals_path,demo_records,real_account=None,real_snapshots=None,end_date=None,profile="local"):
    begin=datetime.combine(date,time.min,IST).timestamp();end=datetime.combine((end_date or date)+timedelta(days=1),time.min,IST).timestamp()
    in_day=lambda ts:ts is not None and begin<=ts<end
    real,rc=order_data(real_path,begin,end);drows,dc=order_data(demo_path,begin,end)
    outcomes={i:json.loads(data) for i,account,data in query(real_path,'SELECT id,account,data FROM trade_results') if i in rc and str(rc[i][0])==str(account)}
    already={r[0] for r in real}
    for r in query(real_path,'SELECT * FROM orders WHERE created<?',(begin,)):
        if r[0] not in already and in_day(outcomes.get(r[0],{}).get('closed_epoch')):real.append(r)
    # All real rows for this single local operator; legacy rows have no verified account tag.
    rdata=[]
    for ident,created,status,raw,response in real:
        p=json.loads(raw);r=json.loads(response);a,tf,close,rr,lev=rc.get(ident,(None,)*5)
        if real_account is not None and a not in (None,real_account):continue
        snap=(real_snapshots or {}).get(ident)
        if snap:r=snap
        o=outcomes.get(ident,{})
        rdata.append(['REAL',a or 'Legacy / unknown',ist(created),ist(close),tf,p.get('product_symbol'),p.get('side'),p.get('size'),lev,rr,n(p.get('limit_price')),n(p.get('bracket_stop_loss_price')),n(p.get('bracket_take_profit_price')),status,r.get('state'),r.get('id'),n(r.get('average_fill_price')),n(r.get('unfilled_size')),n(r.get('paid_commission')),ident,'Refreshed order snapshot' if snap else 'Submission / latest snapshot',o.get('status'),ist(o.get('closed_epoch')),n(o.get('exit_price')),n(o.get('gross_pnl')),n(o.get('fees')),n(o.get('net_pnl')),o.get('pnl_basis')])
    dmap={r['client_order_id']:r for r in demo_records}
    dctx={r[0]:r[1:] for r in query(demo_path,'SELECT * FROM order_context')}
    dat=[]
    for ident,r in dmap.items():
        if not any(in_day(r.get(k)) for k in ('created_epoch','filled_epoch','closed_epoch')):continue
        a,tf,close,rr,lev=dctx.get(ident,(None,)*5)
        dat.append(['DEMO',ist(r.get('created_epoch')),ist(close),tf,r.get('product_symbol'),r.get('side'),r.get('size'),r.get('leverage',lev),rr,n(r.get('limit_price')),n(r.get('bracket_stop_loss_price')),n(r.get('bracket_take_profit_price')),r['sim_state'],ist(r.get('filled_epoch')),n(r.get('average_fill_price')),ist(r.get('closed_epoch')),n(r.get('exit_price')),r.get('exit_reason'),n(r.get('entry_fee')),n(r.get('exit_fee')),n(r.get('realized_pnl')),ident])
    skipped=[]
    for ident,created,status,raw,result in drows:
        if ident in dmap:continue
        p=json.loads(raw);r=json.loads(result);skipped.append(['DEMO',ist(created),p.get('product_symbol'),p.get('side'),status,r.get('error'),ident])
    sig=query(signals_path,'SELECT mode,account,symbol,tf,closed,side,price,details FROM mode_signals WHERE closed>=? AND closed<? ORDER BY closed',(begin,end))
    sigrows=[]
    for mode,acc,sym,tf,close,side,price,details in sig:
        if mode=='real' and real_account is not None and acc!=real_account:continue
        m=json.loads(details).get('metrics',{});sigrows.append([mode.upper(),acc,sym,tf,ist(close),side,price,m.get('Price'),m.get('OI'),m.get('Volume'),m.get('CVDContracts'),m.get('CLV')])
    closed_demo=[r for r in demo_records if r['sim_state']=='CLOSED' and in_day(r.get('closed_epoch'))]
    total=sum((Decimal(str(r.get('realized_pnl','0'))) for r in closed_demo),Decimal(0))
    wb=Workbook();wb.remove(wb.active)
    summary=[['Report date (IST)',date.isoformat() if end_date is None or end_date==date else date.isoformat()+' to '+end_date.isoformat()],['Demo signals',sum(r[0]=='DEMO' for r in sigrows)],['Real signals',sum(r[0]=='REAL' for r in sigrows)],['Demo orders submitted in period',sum(in_day(r.get('created_epoch')) for r in demo_records)],['Demo positions closed in period',len(closed_demo)],['Demo net P&L of trades closed in period (USD)',float(total)],['Real order requests recorded in period',len(rdata)],['Real matched closed trades net P&L USD (excludes funding)',sum(n(outcomes[r[0]].get('net_pnl')) or 0 for r in real if (real_account is None or rc.get(r[0],(None,))[0]==real_account) and in_day(outcomes.get(r[0],{}).get('closed_epoch')) and outcomes[r[0]].get('net_pnl') is not None) if any((real_account is None or rc.get(r[0],(None,))[0]==real_account) and in_day(outcomes.get(r[0],{}).get('closed_epoch')) and outcomes[r[0]].get('net_pnl') is not None for r in real) else 'Not verified'],['Demo execution','Virtual full fills on observed trades; no orderbook, funding or liquidation recreation'],['Real execution','Matched flat-to-flat exchange fills only; unverified outcomes left blank. Not full wallet ledger.']]
    from trade_view import local_trades
    perf=local_trades(real_path,demo_path,demo_records,begin,end)['summary']
    for mode,label in [('demo','Virtual demo'),('real','Testnet demo' if profile=='testnet' else 'Real')]:
        m=perf[mode]
        summary.extend([[label+' win rate %',n(m['win_rate'])],[label+' profit factor (gross gains / gross losses)',n(m['profit_factor'])],[label+' gross winning P&L USD',n(m['gross_profit'])],[label+' gross losing P&L USD',n(m['gross_loss'])]])
    ws=sheet(wb,'Summary',['Metric','Value / note'],summary);ws.column_dimensions['A'].width=49;ws.column_dimensions['B'].width=88
    sheet(wb,'Demo trades',['Mode','Created IST','Signal close IST','TF min','Contract','Side','Qty','Leverage','RR 1:x','Entry limit','SL','Target','Virtual status','Fill IST','Fill price','Exit IST','Exit price','Exit reason','Entry fee USD','Exit fee USD','Net P&L USD','Client order ID'],dat)
    sheet(wb,'Real orders',['Mode','Account','Created IST','Signal close IST','TF min','Contract','Side','Qty','Leverage','RR 1:x','Entry limit','SL','Target','Request status','Order state','Exchange ID','Avg fill price','Unfilled qty','Paid commission','Client order ID','Data basis','Trade outcome','Exit IST','Exit fill price','Gross P&L USD','Commission USD','Net P&L USD','P&L basis'],rdata)
    sheet(wb,'Confirmed signals',['Mode','Account','Contract','TF min','Candle close IST','Side','Price','Price ch %','OI ch %','Volume ch %','CVD delta contracts','CLV %'],sigrows)
    sheet(wb,'Demo failed requests',['Mode','Created IST','Contract','Side','Status','Reason','Client order ID'],skipped)
    if profile=='testnet':
        wb['Real orders'].title='Testnet demo orders'
        for row in wb['Testnet demo orders'].iter_rows(min_row=2):
            row[0].value='TESTNET'
        for row in wb['Confirmed signals'].iter_rows(min_row=2):
            if row[0].value=='REAL':row[0].value='TESTNET'
        for row in wb['Summary'].iter_rows(min_row=2):
            if isinstance(row[0].value,str) and row[0].value.startswith('Real '):row[0].value=row[0].value.replace('Real ','Testnet demo ',1)
    out=BytesIO();wb.save(out);out.seek(0);return out
