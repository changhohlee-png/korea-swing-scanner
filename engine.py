"""Pure calculations. No network or UI dependency."""
import numpy as np
import pandas as pd

OHLCV = ["Open", "High", "Low", "Close", "Volume"]
SIGNALS = ["신규 골든크로스", "골든크로스 임박", "상승 추세 유지", "추세 약화", "신규 데드크로스", "하락 추세", "데이터 부족"]


def clean_daily(raw):
    x = raw.copy()
    if x.empty:
        return pd.DataFrame(columns=OHLCV, index=pd.DatetimeIndex([]))
    x.index = pd.to_datetime(x.index, errors="coerce")
    if x.index.tz is not None:
        x.index = x.index.tz_convert("Asia/Seoul").tz_localize(None)
    x.index = x.index.normalize()
    x = x.loc[~x.index.isna()].sort_index()
    x = x[~x.index.duplicated(keep="last")]
    for c in OHLCV + ["Value"]:
        if c not in x:
            x[c] = np.nan
        x[c] = pd.to_numeric(x[c], errors="coerce")
    x = x.dropna(subset=OHLCV[:4])
    x = x[(x[OHLCV[:4]] > 0).all(axis=1)]
    x = x[(x.High >= x[["Open", "Close", "Low"]].max(axis=1)) &
          (x.Low <= x[["Open", "Close", "High"]].min(axis=1))]
    x.loc[x.Volume < 0, "Volume"] = np.nan
    x.loc[x.Value < 0, "Value"] = np.nan
    return x[OHLCV + ["Value"]]


def bars(d, timeframe):
    if d.empty or timeframe == "일봉":
        return d.copy()
    freq = "W-FRI" if timeframe == "주봉" else "ME"
    g = d.resample(freq)
    out = g.agg({"Open":"first", "High":"max", "Low":"min", "Close":"last"})
    out["Volume"] = g.Volume.sum(min_count=1)
    out["LastSession"] = g.Close.apply(lambda s:s.index.max() if len(s) else pd.NaT)
    return out.dropna(subset=["Close"])


def ema(s, n):
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def indicators(d):
    x = d.copy()
    c = x.Close
    for n in [3, 9, 20, 50, 200]:
        x[f"EMA{n}"] = ema(c, n)
    delta = c.diff()
    up = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = up/dn.replace(0,np.nan)
    x["RSI"] = (100 - 100/(1+rs)).mask((dn==0)&(up>0),100).mask((dn==0)&(up==0),50)
    x["MACD"] = ema(c,12)-ema(c,26)
    x["MACDSignal"] = ema(x.MACD,9)
    tr = pd.concat([x.High-x.Low,(x.High-c.shift()).abs(),(x.Low-c.shift()).abs()],axis=1).max(axis=1)
    x["ATR"] = tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    plus = x.High.diff()
    minus = -x.Low.diff()
    p = plus.where((plus>minus)&(plus>0),0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    m = minus.where((minus>plus)&(minus>0),0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    pdi = 100*p/x.ATR.replace(0,np.nan)
    mdi = 100*m/x.ATR.replace(0,np.nan)
    dx = 100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)
    x["ADX"] = dx.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    x["VolumeRatio"] = x.Volume/x.Volume.shift().rolling(20).mean().replace(0,np.nan)
    return x


def weekly_signals(d, near_pct=1.0):
    w = indicators(bars(d, "주봉"))
    gap = (w.EMA3/w.EMA9-1)*100
    prev = gap.shift()
    w["Gap"] = gap
    w["GC"] = (prev<=0)&(gap>0)
    w["DC"] = (prev>=0)&(gap<0)
    w["Signal"] = np.select(
        [prev.isna()|gap.isna(), w.GC, w.DC,
         (gap<=0)&(gap>=-near_pct)&(gap>prev)&(w.EMA3>w.EMA3.shift()),
         (gap>0)&(w.EMA3<w.EMA3.shift())&(gap<prev), gap>0],
        ["데이터 부족","신규 골든크로스","신규 데드크로스","골든크로스 임박","추세 약화","상승 추세 유지"],
        default="하락 추세")
    w["CrossAge"] = np.nan
    age = None
    for i, (gc, dc) in enumerate(zip(w.GC,w.DC)):
        if gc: age=0
        elif dc: age=None
        elif age is not None: age+=1
        if age is not None:
            w.iloc[i,w.columns.get_loc("CrossAge")] = age
    return w


def week_closed(w, last_closed_session, scheduled_last):
    """Only close a week when its last expected trading session is observed."""
    if w.empty: return pd.Series(dtype=bool,index=w.index)
    if last_closed_session is None:
        return pd.Series(False,index=w.index)
    expected = pd.Series([scheduled_last.get(t) for t in w.index],index=w.index)
    expected = pd.to_datetime(expected)
    return expected.notna() & (expected <= last_closed_session) & (w.LastSession==expected)


def relative_strength(d, benchmark, n=20):
    if benchmark is None or benchmark.empty: return np.nan
    joined = pd.concat([d.Close.rename("asset"),benchmark.Close.rename("bench")],axis=1,join="inner").dropna()
    if len(joined)<=n or joined.index[-1]!=d.index[-1]: return np.nan
    old,new = joined.iloc[-n-1],joined.iloc[-1]
    return float(((new.asset/old.asset)/(new.bench/old.bench)-1)*100)


def score_row(z, daily, rs, flows=None):
    """Raw score and available maximum, no invented values for missing inputs."""
    vals = {}
    sig = z.Signal
    if sig != "데이터 부족":
        vals["주봉 EMA"] = ({"신규 골든크로스":35,"상승 추세 유지":25,"골든크로스 임박":20,"추세 약화":10}.get(sig,0),35)
    if pd.notna(daily.VolumeRatio):
        vals["거래량"] = (20 if daily.VolumeRatio>=1.5 else 10 if daily.VolumeRatio>=1 else 0,20)
    if pd.notna(daily.EMA50) and pd.notna(daily.EMA200):
        vals["중장기 EMA"] = (15 if daily.Close>daily.EMA50>daily.EMA200 else 5 if daily.Close>daily.EMA50 else 0,15)
    if pd.notna(rs):
        vals["상대강도"] = (10 if rs>0 else 0,10)
    if pd.notna(daily.RSI) and pd.notna(daily.MACDSignal):
        vals["모멘텀"] = (5*int(daily.RSI>=50)+5*int(daily.MACD>daily.MACDSignal),10)
    if flows is not None:
        foreign,institution = flows
        if pd.notna(foreign) and pd.notna(institution):
            vals["수급"] = (5*int(foreign>0)+5*int(institution>0),10)
    return sum(v[0] for v in vals.values()),sum(v[1] for v in vals.values()),vals


def event_study(d,w,confirmed,fee_bps=20):
    """Each confirmed GC: buy next observed open, sell at +N weekly label.
    Independent event returns, not a portfolio simulation."""
    out=[]
    for idx, row in w.loc[confirmed & w.GC].iterrows():
        nxt=d.loc[d.index>idx]
        if nxt.empty: continue
        entry=nxt.iloc[0].Open
        if not np.isfinite(entry) or entry<=0: continue
        record={"신호 주":idx.date(),"진입일":nxt.index[0].date(),"진입가":entry}
        for n in [1,2,4,8]:
            end=idx+pd.Timedelta(weeks=n)
            if end in w.index and bool(confirmed.loc[end]) and w.loc[end,"LastSession"]>=nxt.index[0]:
                c=fee_bps/10000
                record[f"{n}주 수익률(%)"]=(w.loc[end,"Close"]*(1-c)/(entry*(1+c))-1)*100
            else:
                record[f"{n}주 수익률(%)"]=np.nan
        out.append(record)
    return pd.DataFrame(out)


def summarize_events(events):
    rows=[]
    for n in [1,2,4,8]:
        s=events.get(f"{n}주 수익률(%)",pd.Series(dtype=float)).dropna()
        rows.append({"보유기간":f"{n}주","표본":len(s),"평균 수익률(%)":s.mean(),
                     "중앙값(%)":s.median(),"승률(%)":100*(s>0).mean() if len(s) else np.nan,
                     "최저 수익률(%)":s.min()})
    return pd.DataFrame(rows)

def qull_setup(d, base=15, impulse=30., width=20., adr_min=3., vol_min=1.5, near=3., turnover_min=1e9):
    """EOD approximation of momentum breakout; prior-only base and trigger.
    Prices are daily OHLCV. Thresholds are configurable research assumptions."""
    x = indicators(d)
    c=x.Close
    x["EMA10"]=ema(c,10)
    x["ADR"]=100*((x.High/x.Low).rolling(20,min_periods=20).mean()-1)
    x["Pivot"]=x.High.shift().rolling(base).max()
    x["BaseLow"]=x.Low.shift().rolling(base).min()
    x["BaseWidth"]=100*(x.Pivot/x.BaseLow-1)
    # Base starts after a prior impulse; use close immediately before base
    # vs minimum low in preceding 50 sessions (chronology preserved).
    x["Impulse"]=100*(c.shift(base+1)/x.Low.shift(base+1).rolling(50).min()-1)
    half=max(3,base//2)
    r1=x.High.shift(half+1).rolling(base-half).max()/x.Low.shift(half+1).rolling(base-half).min()-1
    r2=x.High.shift().rolling(half).max()/x.Low.shift().rolling(half).min()-1
    x["Tightening"]=(r2<=r1*.85) & (r1>0)
    x["HigherLow"]=x.Low.shift().rolling(half).min() >= x.Low.shift(half+1).rolling(base-half).min()
    x["Trend"]=(x.EMA10.shift()>x.EMA20.shift()) & (x.EMA20.shift()>x.EMA20.shift(6))
    x["NearPivot"]=100*(c/x.Pivot-1)
    x["GapPct"]=100*(x.Open/c.shift()-1)
    val=x.get("Value",pd.Series(np.nan,index=x.index))
    x["Turnover20"]=val.fillna(c*x.Volume).shift().rolling(20,min_periods=20).mean()
    x["Liquidity"]=x.Turnover20>=turnover_min
    x["ImpulseOK"]=x.Impulse>=impulse
    x["BaseOK"]=x.BaseWidth<=width
    x["ADROK"]=x.ADR.shift()>=adr_min
    x["VolOK"]=x.VolumeRatio>=vol_min
    x["Ready"]=x.ImpulseOK & x.BaseOK & x.Tightening & x.HigherLow & x.Trend & x.ADROK & x.Liquidity
    x["Breakout"]=x.Ready & (c>x.Pivot) & (c.shift()<=x.Pivot) & x.VolOK
    x["Watch"]=x.Ready & (x.NearPivot.between(-near,0))
    x["EP"]=x.Liquidity & (x.GapPct>=10) & (x.VolumeRatio>=2) & (c>=x.Open)
    x["Overheat"]=(c.pct_change(5)>=.30) | (c/x.EMA20>=1.30)
    x["QSignal"]=np.select([x.Breakout,x.EP,x.Watch,x.Ready,x.ImpulseOK],
        ["돌파 확인","EP 후보","돌파 임박","셋업 준비","조정 확인"],default="관망")
    x.loc[x.Impulse.isna()|x.ADR.isna(),"QSignal"]="데이터 부족"
    # Score 100 = impulse 20 / base 15 / contraction 15 / higher lows 10 /
    # trend 15 / ADR 10 / volume 10 / liquidity 5.
    x["QScore"]=(20*x.ImpulseOK.astype(int)+15*x.BaseOK.astype(int)+15*x.Tightening.astype(int)
                 +10*x.HigherLow.astype(int)+15*x.Trend.astype(int)+10*x.ADROK.astype(int)
                 +10*x.VolOK.astype(int)+5*x.Liquidity.astype(int))
    x.loc[x.QSignal=="데이터 부족","QScore"]=np.nan
    return x


def breakout_events(q, fee_bps=20):
    """Independent forward returns, next session open, exit at Nth session close."""
    rows=[]
    fee=fee_bps/10000
    for pos in np.flatnonzero(q.Breakout.to_numpy()):
        if pos+1>=len(q): continue
        entry=q.Open.iloc[pos+1]
        if entry<=0: continue
        row={"신호일":q.index[pos].date(),"진입일":q.index[pos+1].date(),"진입가":entry}
        for n in (5,10,20,40):
            row[f"{n}일 수익률(%)"] = (q.Close.iloc[pos+n]*(1-fee)/(entry*(1+fee))-1)*100 if pos+n<len(q) else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def breakout_trades(q, fee_bps=20, trail=10):
    """Single-stock, non-overlapping paper trades; next open entries,
    signal-low stop (gaps filled at open), close below EMA triggers next-open exit.
    Intraday path/slippage/partial exits are not simulated."""
    out=[]
    pos=0
    fee=fee_bps/10000
    while pos+1<len(q):
        if not q.Breakout.iloc[pos]:
            pos+=1; continue
        e=pos+1
        entry=q.Open.iloc[e]; stop=q.Low.iloc[pos]
        if entry<=stop:
            pos=e; continue
        exit_i=None; exit_px=None; reason=""
        for j in range(e,len(q)):
            if q.Open.iloc[j]<=stop:
                exit_i,exit_px,reason=j,q.Open.iloc[j],"갭 손절"; break
            if q.Low.iloc[j]<=stop:
                exit_i,exit_px,reason=j,stop,"초기 손절"; break
            if q.Close.iloc[j]<q[f"EMA{trail}"].iloc[j] and j+1<len(q):
                exit_i,exit_px,reason=j+1,q.Open.iloc[j+1],f"EMA{trail} 이탈"; break
        if exit_i is None: break
        out.append({"신호일":q.index[pos].date(),"진입일":q.index[e].date(),"청산일":q.index[exit_i].date(),
                    "진입가":entry,"초기 손절":stop,"청산가":exit_px,"청산 사유":reason,
                    "수익률(%)":100*(exit_px*(1-fee)/(entry*(1+fee))-1)})
        pos=exit_i
    return pd.DataFrame(out)
