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
COLS=["Code","Name","Market","Industry","Marcap"]
FALLBACK=[
("005930","삼성전자","KOSPI"),("000660","SK하이닉스","KOSPI"),("005380","현대차","KOSPI"),
("000270","기아","KOSPI"),("035420","NAVER","KOSPI"),("068270","셀트리온","KOSPI"),
("207940","삼성바이오로직스","KOSPI"),("035720","카카오","KOSPI"),("006400","삼성SDI","KOSPI"),
("086520","에코프로","KOSDAQ"),("247540","에코프로비엠","KOSDAQ"),("196170","알테오젠","KOSDAQ"),
("028300","HLB","KOSDAQ"),("277810","레인보우로보틱스","KOSDAQ"),("069500","KODEX 200","ETF"),
("229200","KODEX 코스닥150","ETF"),("102110","TIGER 200","ETF")]

def normalize_listing(raw, market=None):
    x=raw.copy()
    aliases={"Code":["Code","Symbol","종목코드","단축코드","code","itemcode"],"Name":["Name","종목명","회사명","name","itemname"],
             "Market":["Market","시장","시장구분","MarketId"],"Industry":["Industry","Sector","업종","업종명"],
             "Marcap":["Marcap","MarketCap","시가총액"]}
    out=pd.DataFrame(index=x.index)
    for c,names in aliases.items():
        key=next((v for v in names if v in x),None)
        out[c]=x[key] if key else np.nan
    if market: out["Market"]=market
    out.Code=out.Code.fillna("").astype(str).str.upper().str.replace(r"\.0$","",regex=True).str.zfill(6)
    out.Name=out.Name.fillna(out.Code).astype(str)
    out.Market=out.Market.fillna("").astype(str).str.upper().str.replace("코스피","KOSPI").str.replace("코스닥","KOSDAQ")
    out.Industry=out.Industry.fillna("미분류")
    out.Marcap=pd.to_numeric(out.Marcap.astype(str).str.replace(",",""),errors="coerce")
    return out[out.Code.str.fullmatch(r"[0-9][0-9A-Z]{5}") & out.Market.isin(["KOSPI","KOSDAQ","ETF"])].drop_duplicates("Code")

def universe():
    parts=[]; warnings=[]
    try:
        stocks=normalize_listing(fdr.StockListing("KRX"))
        if stocks.empty: raise ValueError("empty KRX listing")
        if "미분류" in stocks.Industry.values:
            try:
                desc=normalize_listing(fdr.StockListing("KRX-DESC"))
                sec=desc.set_index("Code").Industry
                stocks["Industry"]=stocks.Industry.where(stocks.Industry!="미분류",stocks.Code.map(sec)).fillna("미분류")
            except Exception: pass
        parts.append(stocks)
    except Exception:
        warnings.append("KRX 목록 조회 실패: 예비 종목만 표시됩니다. 전체 목록 CSV를 업로드할 수 있습니다.")
    try:
        etfs=normalize_listing(fdr.StockListing("ETF/KR"),"ETF")
        # ETF 목록 시가총액의 단위가 공급자마다 다르므로 사용하지 않는다.
        etfs["Marcap"]=np.nan
        if etfs.empty: raise ValueError("empty ETF listing")
        parts.append(etfs)
    except Exception:
        warnings.append("ETF 목록 조회 실패: 예비 ETF만 표시됩니다.")
    fallback=normalize_listing(pd.DataFrame(FALLBACK,columns=["Code","Name","Market"]))
    got=set(m for p in parts for m in p.Market.unique())
    parts.append(fallback[~fallback.Market.isin(got)])
    # ETF listing takes precedence if code also exists in equity listing.
    x=pd.concat(parts,ignore_index=True).sort_values("Market",key=lambda s:s.map({"ETF":0,"KOSPI":1,"KOSDAQ":2})).drop_duplicates("Code")
    return x.reset_index(drop=True),warnings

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
