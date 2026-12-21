"""Generate next-session watchlists. No credentials are handled by Streamlit."""
import pandas as pd
import re

def session(date):
    import exchange_calendars as xc
    d=pd.Timestamp(date)
    cal=xc.get_calendar("XKRX",start=d-pd.Timedelta(days=30),end=d+pd.Timedelta(days=25))
    if not cal.is_session(d): raise ValueError("not a session")
    n=cal.next_session(d)
    def hm(t): return t.tz_convert("Asia/Seoul").strftime("%H%M")
    return n.strftime("%Y%m%d"),hm(cal.session_open(n)),hm(cal.session_close(n))

def shortlist(view,limit):
    if "시그널" not in view or view.empty: return pd.DataFrame()
    x=view.loc[view.시장.isin(["KOSPI","KOSDAQ"]) & view.상태.eq("일봉 확정") &
        view.시그널.isin(["돌파 임박","셋업 준비"]) & view.종가.le(view.피벗) &
        view.과열필터.eq(False) & view.평균수량.gt(0) & view.종가.gt(0)].copy()
    return x.sort_values(["돌파 점수","피벗 거리(%)","코드"],ascending=[False,False,True]).head(limit)

def command(x,date,mult):
    if x.empty or not x.기준일.eq(str(pd.Timestamp(date).date())).all(): raise ValueError("date")
    items=[]
    for _,r in x.iterrows():
        name=re.sub(r"[^가-힣A-Za-z0-9]","",r.종목명)[:16] or r.코드
        items.append(f"{r.코드},{name},{r.피벗:.0f},{r.평균수량:.2f}")
    return " ".join(["/watch",*session(date),str(mult),*items])
