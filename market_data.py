"""Free data adapters with bounded history calls; live sources are not guaranteed."""
from datetime import datetime
from zoneinfo import ZoneInfo
import re
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
import requests
import FinanceDataReader as fdr
from engine import clean_daily

HEADERS={"User-Agent":"Mozilla/5.0","Accept":"application/json, text/xml, */*"}
import io
from concurrent.futures import ThreadPoolExecutor

def num(s):
    return pd.to_numeric(s.astype(str).str.replace(",","").str.strip(),errors="coerce").astype(float)

def normalize_listing(raw, market=None, unit=1):
    x=raw.copy().reset_index(drop=True)
    x.columns=x.columns.str.strip()
    def col(*keys):
        return next((x[k] for k in keys if k in x),pd.Series(np.nan,index=x.index))
    out=pd.DataFrame(index=x.index)
    code=col("Code","종목코드","단축코드","code","itemcode","ISU_SRT_CD","Symbol").fillna("").astype(str).str.strip().str.upper().str.replace(r"\.0$","",regex=True)
    out["Code"]=code.str.zfill(6)
    out["Name"]=col("Name","종목명","회사명","name","itemname","ISU_ABBRV").fillna(out.Code).astype(str)
    m=col("Market","시장","시장구분","MKT_NM","MarketId").astype(str).str.strip().str.upper()
    out["Market"]=market or m.replace({"코스피":"KOSPI","유가증권":"KOSPI","STK":"KOSPI","KSQ":"KOSDAQ","코스닥":"KOSDAQ","KOSDAQ GLOBAL":"KOSDAQ","KOSDAQ GLOBAL SEGMENT":"KOSDAQ","코스닥 글로벌":"KOSDAQ"}).str.replace(r"^KOSDAQ\s*글로벌.*","KOSDAQ",regex=True)
    out["Industry"]=col("Industry","Sector","업종","업종명").fillna("미분류")
    cap=num(col("Marcap","MarketCap","시가총액","MKTCAP"))*unit
    for k,mult in [("시가총액(원)",1),("시가총액(억원)",1e8),("시총(억원)",1e8),("시가총액(백만원)",1e6)]:
        if k in x: cap=num(x[k])*mult
    calc=num(col("Close","종가","TDD_CLSPRC"))*num(col("Stocks","상장주식수","ListingShares","LIST_SHRS"))
    out["Marcap"]=cap.where(cap>0,calc.where(calc>0))
    out["Basis"]=np.select([cap>0,calc>0],["제공","종가×상장주식수"],default="미확인")
    return out[code.ne("") & out.Code.ne("000000") & out.Code.str.fullmatch(r"[0-9][0-9A-Z]{5}") & out.Market.isin(["KOSPI","KOSDAQ","ETF"])].drop_duplicates("Code")

def snapshot(date,kind="krx"):
    url=f"https://raw.githubusercontent.com/FinanceData/fdr_krx_data_cache/refs/heads/master/data/listing/{kind}/{date}.csv"
    r=requests.get(url,timeout=(3,8))
    r.raise_for_status()
    return pd.read_csv(io.BytesIO(r.content),dtype=str)

def universe():
    warnings=[]
    best=normalize_listing(pd.DataFrame(columns=["Code"]))
    date=None
    today=datetime.now(ZoneInfo("Asia/Seoul")).date()
    for dt in pd.bdate_range(end=today,periods=8)[::-1]:
        try:
            day=str(dt.date())
            u=normalize_listing(snapshot(day))
            if len(u)>len(best): best,date=u,day
            if set(u.Market)=={"KOSPI","KOSDAQ"} and len(u)>=1800 and u.Marcap.notna().any():
                best,date=u,day
                break
        except Exception: continue
    if date:
        warnings.append(f"시총·목록 기준일 {date} · FinanceDataReader 일별 자료")
        try:
            sec=normalize_listing(snapshot(date,"desc")).set_index("Code").Industry
            best["Industry"]=best.Code.map(sec).fillna("미분류")
        except Exception: pass
    else:
        warnings.append("일별 종목 목록 조회 실패. 전수 검색에는 양 시장 CSV를 올려 주세요.")
    return best.reset_index(drop=True),warnings

def cap_filter(df,threshold,unknown=False):
    if not threshold: return df
    return df[df.Marcap.ge(round(threshold*1e8)) | (unknown & df.Marcap.isna())]

def daily_panel(day):
    raw=snapshot(day)
    d=raw.rename(columns={"Amount":"Value"})
    d["Code"]=d.Code.str.strip().str.zfill(6)
    d=d[["Code","Open","High","Low","Close","Volume"]+(["Value"] if "Value" in d else [])].copy()
    d["Date"]=pd.Timestamp(day)
    if len(d)<1800: raise ValueError(day)
    return d.drop_duplicates("Code")

def panel(days,progress):
    parts=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i,x in enumerate(pool.map(daily_panel,days)):
            parts.append(x)
            progress((i+1)/len(days))
    df=pd.concat(parts,ignore_index=True).set_index("Date")
    return {c:g.drop(columns="Code") for c,g in df.groupby("Code",sort=False)}

def history(code,start,end):
    """Naver stock chart API; XML fallback. Date bounds, timeout, no keys."""
    try:
        if not re.fullmatch(r"[0-9][0-9A-Z]{5}",code): raise ValueError("index")
        u=f"https://api.stock.naver.com/chart/domestic/item/{code}/day"
        r=requests.get(u,params={"startDateTime":pd.Timestamp(start).strftime("%Y%m%d0000"),
                                 "endDateTime":(pd.Timestamp(end)+pd.Timedelta(days=1)).strftime("%Y%m%d0000")},
                       headers=HEADERS,timeout=(4,10))
        r.raise_for_status()
        raw=pd.DataFrame(r.json()).rename(columns={"localDate":"Date","openPrice":"Open","highPrice":"High","lowPrice":"Low",
             "closePrice":"Close","accumulatedTradingVolume":"Volume","accumulatedTradingValue":"Value"})
        raw.index=pd.to_datetime(raw.pop("Date").astype(str),format="%Y%m%d")
        out=clean_daily(raw).loc[start:end]
        if not out.empty: return out,"Naver chart"
    except Exception: pass
    try:
        ticker={"KS11":"KOSPI","KQ11":"KOSDAQ"}.get(code,code)
        r=requests.get("https://fchart.stock.naver.com/sise.nhn",params={"symbol":ticker,"timeframe":"day","count":2600,"requestType":0},
                       headers=HEADERS,timeout=(4,10))
        r.raise_for_status()
        data=[item.attrib.get("data","").split("|") for item in ET.fromstring(r.content).iter("item")]
        data=[i for i in data if len(i)==6]
        raw=pd.DataFrame(data,columns=["Date","Open","High","Low","Close","Volume"])
        raw.index=pd.to_datetime(raw.pop("Date"),format="%Y%m%d")
        out=clean_daily(raw).loc[start:end]
        if not out.empty: return out,"Naver fchart"
    except Exception: pass
    return clean_daily(pd.DataFrame()),"조회 실패"

def calendar_info(start,end,now):
    """KRX scheduled sessions; conservative no current-week confirmation on failure."""
    today=pd.Timestamp(now.date())
    try:
        import exchange_calendars as xc
        cal=xc.get_calendar("XKRX",start=pd.Timestamp(start)-pd.Timedelta(days=7),end=today+pd.Timedelta(days=14))
        sessions=cal.sessions_in_range(pd.Timestamp(start),today+pd.Timedelta(days=7))
        week_map={}
        last=None
        for session in sessions:
            date=pd.Timestamp(session).tz_localize(None).normalize()
            week_end=date.to_period("W-FRI").end_time.normalize()
            week_map[week_end]=date
            if cal.session_close(session)+pd.Timedelta(minutes=20)<=pd.Timestamp(now):
                last=date
        return last,week_map,True
    except Exception:
        # Unknown holidays: only earlier Friday bars can ever confirm; no current week.
        last=today-pd.Timedelta(days=1)
        week_map={t:t for t in pd.date_range(start,today-pd.Timedelta(days=7),freq="W-FRI")}
        return last,week_map,False

def get_flow(code):
    try:
        df=fdr.SnapDataReader(f"NAVER/INVESTORS/{code}")
        if isinstance(df,pd.DataFrame) and not df.empty: return df
    except Exception: pass
    return pd.DataFrame()

def flow_totals(raw, eligible_dates):
    if raw.empty or len(eligible_dates)<5: return None
    x=raw.copy()
    datecol=next((c for c in x if str(c).lower() in ["date","날짜","일자"]),None)
    dates=x[datecol] if datecol is not None else x.index
    if datecol is None and not isinstance(x.index,pd.DatetimeIndex): return None
    idx=pd.to_datetime(pd.Series(dates).astype(str).str.replace(".","-",regex=False),errors="coerce")
    x.index=pd.DatetimeIndex(idx).normalize()
    x=x[~x.index.duplicated(keep="last")]
    f=next((c for c in x if str(c).lower() in ["foreign","외국인","외국인순매수","외국인순매수량"]),None)
    i=next((c for c in x if str(c).lower() in ["institution","institutional","기관","기관순매수","기관순매수량"]),None)
    if f is None or i is None: return None
    vals=x.reindex(eligible_dates[-5:])[[f,i]].apply(lambda s:pd.to_numeric(s.astype(str).str.replace(",",""),errors="coerce"))
    if vals.isna().any().any(): return None
    return tuple(vals.sum().tolist())

def offline(raw,unit=1):
    d=raw.rename(columns={"날짜":"Date","일자":"Date","종목코드":"Code","시가":"Open","고가":"High","저가":"Low","종가":"Close","거래량":"Volume","거래대금":"Value"}).copy()
    d["Date"]=pd.to_datetime(d.Date.astype(str),errors="raise")
    d["Code"]=d.Code.astype(str).str.strip().str.upper().str.zfill(6)
    d=d.sort_values("Date").drop_duplicates(["Code","Date"],keep="last")
    if d.Date.nunique()<2: raise ValueError("2일 이상 필요")
    u=normalize_listing(d[d.Date==d.Date.max()],unit=unit)
    cols=["Open","High","Low","Close","Volume"]+(["Value"] if "Value" in d else [])
    for k in cols: d[k]=num(d[k])
    return u,{c:g[cols] for c,g in d.set_index("Date").groupby("Code")},d.Date.max()
