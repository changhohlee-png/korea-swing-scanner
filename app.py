from guide import explain, score_text, show, LABELS
LIMIT=3.0
from watch import shortlist,command
import hashlib
from market_data import cap_filter,panel,fdr,offline
from engine import clean_daily
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from engine import (bars,indicators,weekly_signals,week_closed,relative_strength,
                    score_row,event_study,summarize_events,qull_setup,breakout_events,breakout_trades)
from market_data import universe,normalize_listing,history,calendar_info,get_flow,flow_totals

st.set_page_config(page_title="Korea Swing Scanner",page_icon="📈",layout="wide",initial_sidebar_state="collapsed")
st.markdown("""<style>
.block-container{max-width:1440px;padding:1rem clamp(.65rem,2.8vw,2rem) 2rem}
h1{font-size:clamp(1.5rem,3vw,2.25rem)!important}
[data-testid=stMetric]{border:1px solid #33415555;padding:.6rem .8rem;border-radius:12px}
.stButton button,.stDownloadButton button{min-height:44px;border-radius:9px}
[data-testid=stMetricValue]{font-size:clamp(1.1rem,2.6vw,1.7rem)}
@media(max-width:850px){.block-container{padding-top:1rem}.stDataFrame{font-size:.85rem}}
</style>""",unsafe_allow_html=True)

@st.cache_data(ttl=21600,show_spinner=False)
def listing(): return universe()

@st.cache_data(ttl=900,max_entries=600,show_spinner=False)
def prices(code,start,end): return history(code,start,end)

@st.cache_data(ttl=3600,max_entries=50,show_spinner=False)
def flows(code): return get_flow(code)

@st.cache_data(ttl=900,show_spinner=False)
def get_calendar(start,end,stamp): return calendar_info(start,end,stamp)

def fmt(x,dec=2):
    return f"{x:,.{dec}f}" if pd.notna(x) else "—"

def csv_download(df,name,label="CSV 다운로드"):
    st.download_button(label,df.to_csv(index=False).encode("utf-8-sig"),name,"text/csv",width="stretch")

now=datetime.now(ZoneInfo("Asia/Seoul"))
end=now.date().isoformat()
start=(pd.Timestamp(end)-pd.DateOffset(years=5)).date().isoformat()
# Cache key rounded to a 15-minute boundary, always KST.
slot=now.replace(minute=(now.minute//15)*15,second=0,microsecond=0)
last_closed,week_map,calendar_ok=get_calendar(start,end,slot)
st.title("Korea Swing Scanner · v4")
st.caption("Qullamaggie 돌파 셋업 연구용 스캐너 · 주봉 EMA 3·9 보조 신호 · KST")
st.caption(f"조회 시각 {now:%Y-%m-%d %H:%M} KST · 확인 가능한 최근 거래일: {last_closed.date() if last_closed is not None else '확인 불가'}")
if not calendar_ok:
    st.warning("KRX 휴장일 달력 조회 실패: 이전 금요일 주봉만 보수적으로 확인합니다. 현재 주는 잠정입니다.")
with st.sidebar:
    st.header("전략 설정")
    base=st.slider("조정 기간 (거래일)",10,40,15,5)
    impulse=st.slider("선행 상승 최소 (%)",15,100,30,5)
    width=st.slider("조정 박스 최대 폭 (%)",5,40,20,1)
    adr_min=st.slider("최소 ADR 20일 (%)",0.,10.,3.,.5)
    vol_min=st.slider("돌파 거래량 배수",1.,4.,1.5,.25)
    near=st.slider("피벗 아래 접근 범위 (%)",.5,8.,3.,.5)
    turnover=st.number_input("20일 평균 거래대금 최소 (억원)",0.,10000.,10.,1.)
    ema_near=st.slider("주봉 EMA 돌파 임박 거리 (%)",.25,5.,1.,.25)
    provisional=st.toggle("진행 중 일봉 포함 (잠정)",False)
    st.caption("기본 수치는 국내 시장용 정량화 가설이며 원전의 고정 공식이 아닙니다.")
    if st.button("데이터 캐시 새로고침",width="stretch"):
        st.cache_data.clear()
        for k in ["scan_rows","scan_key","scan_batches"]: st.session_state.pop(k,None)
        st.rerun()
params=dict(base=base,impulse=float(impulse),width=float(width),adr_min=float(adr_min),
            vol_min=float(vol_min),near=float(near),turnover_min=float(turnover)*1e8)

page=st.radio("화면",["스캐너","종목 상세","백테스트","전략·사용법"],horizontal=True,label_visibility="collapsed")
if page=="전략·사용법":
    st.subheader("Qullamaggie 돌파 셋업")
    st.markdown("""**주력 전략**: 과거 강한 상승을 보여 준 종목이 짧고 정돈된 조정을 거친 뒤
이전 고점을 넘어서는 구조를 찾습니다. 원전은 장중 opening range high (ORH)를 이용할 수 있지만,
이 앱은 무료 일봉 자료로 조정 박스의 이전 고점 돌파만 탐지합니다.

- 선행 상승: 조정 시작 직전 종가 / 직전 50거래일 최저가 − 1
- 조정: 이전 10~40 거래일 박스 폭, 후반 범위 수축 및 저점 상승 여부
- 이동평균: 일봉 EMA10·20 상승 정렬, 주봉 EMA3·9 별도 확인
- ADR: 최근 20일 고가/저가 비율 평균에서 1을 뺀 백분율
- 거래량: 당일 / 이전 20일 평균. 거래대금: 실제 값 우선, 없으면 종가 × 거래량 근사
- 피벗: 오늘을 제외한 조정 기간 고가의 최대치
- 돌파 확인: 셋업 조건 + 종가가 피벗 위 + 거래량 배수 충족 (장중이면 잠정)

**EP 후보**: 전일 종가 대비 시가 갭 +10% 이상, 거래량 2배 및 종가 시가 이상.
실적·뉴스 같은 촉매는 자동 검증하지 않습니다. 실제 EP가 아니라 확인 후보입니다.

**과열 경고**: 5일 수익률 +30% 이상 또는 EMA20 대비 +30% 이상. 공매도 권유가 아닙니다.

**주봉 EMA 신호**: 실제 주봉 종가의 EMA3과 EMA9를 계산합니다. 확정봉은 거래소 달력의 마지막
예정 세션이 종료되고 데이터가 확인된 주만, 잠정봉은 아직 완료되지 않았거나 데이터가 빠진 주입니다.
두 신호는 별개이며 주봉 EMA가 돌파 조건을 강제로 필터링하지 않습니다.

**점수**: 선행 상승 20 / 조정폭 15 / 수축 15 / 저점 상승 10 / EMA 추세 15 / ADR 10 / 거래량 10 / 유동성 5.
보조 EMA 점수는 별도 산출하고 수급 등 미확인 항목은 가능한 배점에서 제외합니다.

**주의**: 무료 데이터는 지연·누락·가격 조정 오류·호출 제한이 발생할 수 있습니다. 신호는 투자 권유가 아닙니다.
국내 가격 제한폭·정지·수수료·세금·유동성·슬리피지 및 기업행동은 별도 검증이 필요합니다.
백테스트는 개별 종목의 과거 이벤트/간소화된 전략 검증으로 실거래 수익을 보장하지 않습니다.
""")
    st.markdown("[Qullamaggie 공개 셋업 설명](https://qullamaggie.com/my-3-timeless-setups-that-have-made-me-tens-of-millions/) · [공식 FAQ](https://qullamaggie.com/faq/) · [FinanceDataReader](https://github.com/FinanceData/FinanceDataReader)")
    st.stop()

latest_session=last_closed
local=None
local_key=""
manual=st.checkbox("CSV 전용 모드 · 자동 목록 조회 생략")
if manual:
    univ,warnings=normalize_listing(pd.DataFrame(columns=["Code"])),[]
else:
    with st.spinner("국내 종목 목록 조회 중..."):
        univ,warnings=listing()
for msg in warnings: st.caption(msg)
if st.checkbox("ETF 목록 추가 조회"):
    try:
        et=normalize_listing(fdr.StockListing("ETF/KR"),"ETF")
        et["Marcap"]=np.nan
        et["Basis"]="미확인"
        univ=pd.concat([univ,et]).drop_duplicates("Code",keep="last").reset_index(drop=True)
    except Exception: st.warning("ETF 목록 조회 실패")
with st.expander("종목 목록 CSV / 직접 입력",expanded=manual or univ.empty):
    st.caption("전체 목록 조회 실패 시 CSV (Code, Name, Market; Industry, Marcap 선택)를 업로드할 수 있습니다. 시가총액은 원 단위.")
    upload=st.file_uploader("종목 목록 CSV",type=["csv"])
    if upload:
        hist=st.checkbox("전 종목 일봉 통합 CSV로 분석 (스캐너 전용)")
        try:
            unit=st.selectbox("CSV 시가총액 단위 (단위 없는 열)",["원","백만원","억원"])
            try: raw=pd.read_csv(upload,dtype=str)
            except UnicodeDecodeError:
                upload.seek(0)
                raw=pd.read_csv(upload,dtype=str,encoding="cp949")
            scale={"원":1,"백만원":1e6,"억원":1e8}[unit]
            if hist and page=="스캐너":
                local_key=hashlib.sha256(upload.getvalue()).hexdigest()
                @st.cache_resource(max_entries=1,ttl=900)
                def load_history(digest,scale,_raw):
                    return offline(_raw,scale)
                u,local,cut=load_history(local_key,scale,raw)
                if last_closed is not None and cut>last_closed:
                    st.error("확정 거래일까지의 일봉만 업로드하세요."); st.stop()
                last_closed=cut
                st.info(f"파일 기준일 {cut.date()} · 이 날짜의 코드 사용 · 지수 RS 제외")
            else: u=normalize_listing(raw,unit=scale)
            if u.empty: st.error("유효한 Code, Name, Market(KOSPI/KOSDAQ/ETF)이 없습니다."); st.stop()
            else:
                univ=u
                st.success(f"업로드 목록 {len(u):,}개 사용 중")
        except Exception as exc: st.error(f"CSV 읽기 실패: {type(exc).__name__} · 열 이름과 단위를 확인하세요."); st.stop()
    extra=st.text_input("추가 종목코드 (6자리, 쉼표로 구분)")
    exmarket=st.selectbox("추가 종목 시장",["KOSPI","KOSDAQ","ETF"])
    if extra and local is None:
        x=normalize_listing(pd.DataFrame({"Code":extra.replace(" ","").split(","),"Market":exmarket}))
        univ=pd.concat([univ,x],ignore_index=True).drop_duplicates("Code")
if univ.empty:
    st.error("종목 목록이 없습니다. CSV를 업로드하세요."); st.stop()

def weekly_state(d):
    w=weekly_signals(d,ema_near)
    confirmed=week_closed(w,last_closed,week_map)
    return w,confirmed

def available_daily(d):
    if last_closed is None: return d.iloc[0:0]
    return d.loc[d.index<=last_closed]

def benchmark(market):
    code="KQ11" if market=="KOSDAQ" else "KS11"
    return prices(code,start,end)[0]

def analyze(row):
    bulk=st.session_state.get("bulk")
    d=clean_daily(bulk[row.Code]) if bulk is not None and row.Code in bulk else pd.DataFrame()
    source="CSV" if local is not None else "FDR 일별"
    if local is None and (d.empty or d.index[-1]!=last_closed or row.Market=="ETF"):
        d,source=prices(row.Code,start,end)
    rec={"코드":row.Code,"종목명":row.Name,"시장":row.Market,"업종":row.Industry,
         "시총(억원)":row.Marcap/1e8,"출처":source}
    if d.empty:
        return dict(rec,상태="데이터 없음")
    closed=available_daily(d)
    active=d if provisional else closed
    if active.empty: return dict(rec,상태="확정 일봉 없음")
    q=qull_setup(active,**params); z=q.iloc[-1]
    w,confirmed=weekly_state(d)
    wc=w.loc[confirmed]; lastw=wc.iloc[-1] if len(wc) else None
    latest=w.iloc[-1]
    rs=np.nan if local is not None else relative_strength(active,benchmark(row.Market))
    s,m,_=score_row(lastw,z,rs) if lastw is not None else (0,0,{})
    stale=last_closed is not None and closed.index.max()!=last_closed
    is_prov=last_closed is None or active.index[-1]>last_closed
    status="데이터 지연/누락" if stale else "잠정" if is_prov else "일봉 확정"
    gate=status if calendar_ok and latest_session==last_closed else "과거 자료 또는 거래일 미확인"
    rec.update(explain(z,gate,params,LIMIT))
    rec["점수 내역"]=score_text(z)
    return dict(rec,상태=status,기준일=active.index[-1].date().isoformat(),
        평균수량=active.Volume.tail(20).mean() if active.Volume.tail(20).count()==20 else np.nan,과열필터=bool(z.Overheat),종가=z.Close,시그널=("돌파 잠정" if is_prov and z.QSignal=="돌파 확인" else z.QSignal),**{"돌파 점수":z.QScore,"과열 경고":"주의" if z.Overheat else "",
        "EP 후보":"예" if z.EP else "", "피벗":z.Pivot,"피벗 거리(%)":z.NearPivot,"선행 상승(%)":z.Impulse,
        "조정폭(%)":z.BaseWidth,"ADR(%)":z.ADR,"거래량 배수":z.VolumeRatio,"평균 거래대금(억원)":z.Turnover20/1e8,
        "RS20(%)":rs,"RS 기준":"KOSDAQ" if row.Market=="KOSDAQ" else "KOSPI",
        "주봉 EMA 확정":lastw.Signal if lastw is not None else "미확인",
        "확정 주":lastw.name.date().isoformat() if lastw is not None else "",
        "골든크로스 경과(주)":lastw.CrossAge if lastw is not None else np.nan,
        "주봉 EMA 잠정":latest.Signal if not bool(confirmed.iloc[-1]) else "",
        "EMA3/9 간격(%)":latest.Gap,"보조 점수":f"{s}/{m}" if m else "미확인"})

if page=="스캐너":
    st.subheader("코스피 · 코스닥 전 종목")
    ss=st.session_state
    stocks=univ[univ.Market.isin(["KOSPI","KOSDAQ"])]
    counts=stocks.Market.value_counts()
    a,b,c=st.columns(3)
    a.metric("KOSPI",int(counts.get("KOSPI",0)))
    b.metric("KOSDAQ",int(counts.get("KOSDAQ",0)))
    c.metric("시총 미확인",int(stocks.Marcap.isna().sum()))
    if len(stocks)<1800 or len(counts)<2 or upload or extra:
        st.warning("목록 범위 확인 필요 · 사용자 목록 또는 일부 종목입니다. 등록된 코드만 분석합니다.")
    st.caption("제공 목록 기준 · 입력 단위 억원 · 1조원 = 10,000억원. 전 종목 스캔은 아래 필터와 무관하게 양 시장을 모두 분석합니다.")
    cap=st.number_input("최소 시가총액 (억원)",0,100000000,0,100)
    keep=st.checkbox("시총 미확인 종목도 별도로 포함",False)
    markets=st.multiselect("결과 시장",["KOSPI","KOSDAQ","ETF"],default=["KOSPI","KOSDAQ"])
    selected=univ[univ.Market.isin(markets)]
    search=st.text_input("종목명 또는 코드 검색").strip()
    if search: selected=selected[selected.Name.str.contains(search,case=False,regex=False)|selected.Code.str.contains(search,case=False,regex=False)]
    sectors=st.multiselect("업종",sorted(selected.Industry.astype(str).unique()))
    if sectors: selected=selected[selected.Industry.isin(sectors)]
    missing=int(selected.Marcap.isna().sum())
    maxcap=selected.Marcap.max()/1e8
    selected=cap_filter(selected,cap,keep)
    st.caption(f"필터 통과 {len(selected):,}개 · 필터 전 시총 최고 {fmt(maxcap,0)}억원 · 미확인 {missing}개")
    if cap and missing: st.warning(f"시총 미확인 {missing}개를 "+("포함했습니다." if keep else "제외했습니다. 포함 옵션이나 시총 CSV를 이용하세요."))
    if selected.empty: st.info("현재 표시 조건에 해당하는 종목이 없습니다. 시장·검색어·시총 단위를 확인하세요.")
    with st.expander("스캔 전 대상 목록 및 시총 확인"):
        st.dataframe(selected.assign(시총억원=selected.Marcap/1e8).sort_values("Marcap",ascending=False),hide_index=True)
    key=(local_key,str(params),ema_near,provisional,str(last_closed),end,hashlib.sha256(univ.to_csv(index=False).encode()).hexdigest())
    if ss.get("scan_key")!=key:
        ss.update(scan_key=key,scan_rows={},queue=[],running=False,bulk=None)
    st.caption("처음 실행 시 수 분 이상 걸릴 수 있습니다. 완료 전 이 화면을 유지하세요. 필터 변경은 결과를 보존하며 전략 변경은 초기화합니다.")
    quick=st.checkbox("확정 일봉 일괄 수집 (최근 125거래일 · 비수정주가)",value=True,disabled=provisional)
    a,b=st.columns(2)
    allrun=a.button("양 시장 전 종목 스캔",type="primary",disabled=ss.running or stocks.empty,width="stretch")
    subset=b.button("필터 통과 종목만 스캔",disabled=ss.running or selected.empty,width="stretch")
    if allrun or subset:
        target=stocks if allrun else selected
        ss.queue=target.sort_values("Marcap",ascending=False).Code.tolist()
        ss.scan_rows={}
        ss.bulk=local
        ss.running=True
        if local is None and quick and not provisional and calendar_ok and last_closed is not None and len(target)>100:
            progress=st.progress(0,text="거래일별 전 종목 시세 수집")
            try:
                import exchange_calendars as xc
                dates=xc.get_calendar("XKRX",start=pd.Timestamp(start)-pd.Timedelta(days=7),end=pd.Timestamp(end)+pd.Timedelta(days=14)).sessions_in_range(pd.Timestamp(start),last_closed)[-125:]
                ss.bulk=panel([str(v.date()) for v in dates],lambda x:progress.progress(x,text=f"일괄 수집 {x:.0%}"))
            except Exception:
                ss.bulk=None
            progress.empty()
    if ss.queue:
        if local is None: st.caption("일괄 일봉 사용 · 수정주가 및 장기 EMA는 상세 화면과 다를 수 있습니다." if ss.bulk is not None else "개별 시세 조회 중 또는 완료 · 일괄 자료 미지원·누락 시 자동 전환")
        if ss.running:
            if st.button("일시정지"): ss.running=False; st.rerun()
        elif any(k not in ss.scan_rows for k in ss.queue):
            if st.button("이어하기"): ss.running=True; st.rerun()
        errors=[k for k,v in ss.scan_rows.items() if v["상태"] not in ["일봉 확정","잠정"]]
        if local is None and errors and not ss.running and st.button(f"실패·지연 {len(errors)}개 개별 재조회"):
            for k in errors: del ss.scan_rows[k]
            ss.bulk=None
            ss.running=True
            st.rerun()
        @st.fragment(run_every=2 if ss.running else None)
        def work():
            pending=[k for k in ss.queue if k not in ss.scan_rows]
            total=len(ss.queue)
            progress=st.progress(len(ss.scan_rows)/total,text=f"처리 {len(ss.scan_rows):,} / {total:,}")
            if not ss.running: return
            rows=univ.set_index("Code",drop=False)
            for code in pending[:60 if ss.bulk is not None else 6]:
                row=rows.loc[code]
                try: result=analyze(row)
                except Exception as exc:
                    result={"코드":code,"종목명":row.Name,"시장":row.Market,"상태":f"오류: {type(exc).__name__}"}
                result["조회 시각(KST)"]=datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M")
                ss.scan_rows[code]=result
                progress.progress(len(ss.scan_rows)/total,text=f"{len(ss.scan_rows):,} / {total:,} · {row.Name}")
            if len(ss.scan_rows)==total:
                ss.running=False
                st.rerun()
        work()
    if ss.running: st.stop()
    if ss.scan_rows:
        data=pd.DataFrame(ss.scan_rows.values())
        for col,default in [("매수 판단","판단 보류"),("판단 근거","가격 자료 조회 실패"),("다음 행동","시세를 재조회하세요.")]:
            if col not in data: data[col]=default
            else: data[col]=data[col].fillna(default)
        ok=data.상태.isin(["일봉 확정","잠정"]) & data.get("시그널",pd.Series(index=data.index,dtype=str)).fillna("데이터 부족").ne("데이터 부족")
        st.write(f"처리 {len(data):,} / {len(ss.queue):,} · 신호 계산 가능 {ok.sum():,} · 실패·지연·부족 {(~ok).sum():,} · 양 시장 미처리 {len(set(stocks.Code)-set(data.코드)):,}")
        if not ok.all():
            with st.expander("실패·지연·데이터 부족 확인"):
                st.dataframe(data[~ok],hide_index=True)
        view=data[data.코드.isin(selected.Code)].copy()
        if st.checkbox("실패·지연·데이터 부족 숨기기",True): view=view[ok.reindex(view.index)]
        st.caption(f"현재 표시 범위 {len(view)}개 · 아래 통계는 추가 신호 필터 적용 전 기준")
        sig=view.get("시그널",pd.Series(index=view.index,dtype=str))
        a,b1,c,d1=st.columns(4)
        a.metric("조회 종목",len(view)); b1.metric("돌파 확인",int(((sig=="돌파 확인") & (view.상태=="일봉 확정")).sum()))
        c.metric("돌파 임박",int((sig=="돌파 임박").sum())); d1.metric("EP 후보",int((view.get("EP 후보",pd.Series(dtype=str))=="예").sum()))
        if "시그널" in data:
            filter_sig=st.multiselect("돌파 시그널 필터",sorted(data.시그널.dropna().unique()))
            if filter_sig: view=view[view.시그널.isin(filter_sig)]
            filter_ema=st.multiselect("확정 주봉 EMA 시그널",sorted(data["주봉 EMA 확정"].dropna().unique()))
            if filter_ema: view=view[view["주봉 EMA 확정"].isin(filter_ema)]
            rs_pos=st.checkbox("시장 대비 상대강도 양수만",False)
            if rs_pos: view=view[view["RS20(%)"]>0]
            minimum=st.number_input("최소 돌파 점수",0,100,0)
            if minimum: view=view[view["돌파 점수"]>=minimum]
            view=view.sort_values("돌파 점수",ascending=False,na_position="last")
        st.subheader("오늘의 매수 판단")
        st.caption("관망 → 관심 등록 → 돌파 대기 → 매수 검토 순으로 조건이 갖춰집니다. 추격 보류와 판단 보류는 별도 경고입니다. 확정 일봉 기준이며 현재가와 다를 수 있습니다.")
        stages=st.multiselect("보고 싶은 판단만 선택",LABELS)
        if stages: view=view[view["매수 판단"].isin(stages)]
        view=view.sort_values("매수 판단",key=lambda x:x.map({k:i for i,k in enumerate(LABELS)}),kind="stable")
        counts=view["매수 판단"].value_counts()
        st.write("  ·  ".join(f"{k} {counts[k]}개" for k in LABELS if counts.get(k,0)) or "해당 종목 없음")
        if len(view):
            labels={r["코드"]:f"{r['종목명']} ({r['코드']}) · {r['매수 판단']}" for r in view[["코드","종목명","매수 판단"]].to_dict("records")}
            focus=st.selectbox("쉽게 설명할 종목",list(labels),format_func=labels.get)
            show(st,view[view.코드==focus].iloc[0],params,LIMIT)
        st.write(f"검색 결과 {len(view):,}개")
        with st.expander("다음 거래일 감시 · 아이폰 알림",expanded=True):
            st.caption("현재 결과 중 일봉 확정 · 돌파 임박/셋업 준비 · 피벗 이하 · 과열 제외. 점수와 피벗 근접 순입니다.")
            limit=st.slider("감시 후보 수 상한",1,30,15)
            picks=shortlist(view,limit)
            if len(data)!=len(ss.queue): st.warning("일시정지한 부분 결과입니다.")
            if picks.empty:
                st.info("조건에 맞는 후보가 없습니다. 기존 감시는 텔레그램에서 /stop 으로 해제할 수 있습니다.")
            elif not calendar_ok or last_closed is None:
                st.warning("거래소 달력을 확인할 수 없어 감시 등록을 중지했습니다.")
            else:
                try:
                    cmd=command(picks,last_closed,vol_min)
                    st.write(f"감시일 {cmd.split()[1]} · {len(picks)}종목 · 5분 간격")
                    st.dataframe(picks[["종목명","코드","피벗","종가","돌파 점수","피벗 거리(%)"]],hide_index=True,width="stretch")
                    st.caption("아래 명령 전체를 복사해 본인의 텔레그램 봇에게 보내세요. 등록 완료 답장을 확인하세요. 봇 최초 설치는 README를 참조하세요.")
                    st.code(cmd,language=None,wrap_lines=True)
                    st.caption(f"피벗 초과 관측 → 당일 누적 거래량이 직전 20일 평균의 {vol_min:g}배 이상 → 피벗 복귀 경고. 장중 알림은 잠정이며 5분봉 종가 신호가 아닙니다.")
                except Exception: st.warning("감시일을 산출할 수 없습니다. 기준일과 거래소 달력을 확인하세요.")
        important=["종목명","매수 판단","판단 근거","다음 행동","코드","시총(억원)","시그널","상태","돌파 점수","피벗 거리(%)","주봉 EMA 확정","주봉 EMA 잠정","EP 후보","과열 경고","RS20(%)","ADR(%)","거래량 배수","평균 거래대금(억원)","기준일"]
        order=[c for c in important if c in view]+[c for c in view if c not in important]
        st.dataframe(view[order],hide_index=True,width="stretch",height=min(600,44+len(view)*36))
        csv_download(view,"korea_swing_scan.csv")
        csv_download(data,"korea_swing_scan_all_batches.csv","필터 전 처리 결과 CSV")
        if "업종" in data and "돌파 점수" in data:
            with st.expander("업종별 강도 (검색한 종목만)"):
                sec=data.groupby("업종",dropna=False).agg(종목수=("코드","count"),평균점수=("돌파 점수","mean"),돌파수=("시그널",lambda s:(s=="돌파 확인").sum())).sort_values("평균점수",ascending=False)
                st.dataframe(sec,width="stretch")
    else:
        st.info("양 시장 전 종목 스캔을 누르면 등록된 코드를 자동으로 순회합니다.")
    st.stop()

# Detail / historical test: one security, avoids scanning whole universe on every rerun.
lookup=st.text_input("종목명 또는 코드",value="")
matches=univ[univ.Name.str.contains(lookup,case=False,regex=False)|univ.Code.str.contains(lookup,case=False,regex=False)] if lookup else univ
if matches.empty: st.warning("검색 결과가 없습니다. 직접 종목코드를 추가하세요."); st.stop()
codes=matches.Code.tolist()
names=matches.set_index("Code").Name.to_dict()
code=st.selectbox("종목 선택",codes,format_func=lambda x:f"{names[x]} ({x})")
row=matches[matches.Code==code].iloc[0]
d,source=prices(code,start,end)
if d.empty: st.error("시세 조회에 실패했습니다. 잠시 후 다시 시도하거나 다른 종목을 선택하세요."); st.stop()
closed=available_daily(d)
active=d if provisional and page=="종목 상세" else closed
if active.empty: st.error("확정 일봉 데이터 부족"); st.stop()
q=qull_setup(active,**params)
z=q.iloc[-1]; w,confirmed=weekly_state(d)
st.caption(f"{row.Name} · {row.Market} · {source} · 마지막 가격 데이터 {d.index[-1].date()} · 분석 기준 {active.index[-1].date()}")
if closed.empty or closed.index[-1]!=last_closed:
    st.warning("최근 예정 거래일 데이터가 없거나 달력을 확인하지 못했습니다. 신호는 지연됐을 수 있습니다.")

if page=="백테스트":
    st.subheader("과거 신호 검증")
    st.caption("현재 선택한 규칙을 과거 데이터에 적용합니다. 확정 일봉만 사용하고 미래 정보를 사용하지 않습니다. 거래 비용은 편도 bps입니다.")
    fee=st.number_input("편도 총 비용 (bps; 수수료·슬리피지 근사)",0,200,20)
    trail=st.radio("추세 청산 기준",[10,20],horizontal=True,format_func=lambda x:f"EMA{x}")
    st.markdown("**Qullamaggie 돌파: 다음 거래일 시가 진입, 신호일 저가 초기 손절, 일봉 EMA 이탈 시 다음 시가 청산**")
    trades=breakout_trades(q,fee,trail)
    if len(trades):
        ret=trades["수익률(%)"]/100
        e=(1+ret).cumprod()
        peak=pd.Series(np.r_[1,e]).cummax().iloc[1:].to_numpy()
        c1,c2,c3=st.columns(3); c1.metric("완료 거래",len(trades)); c2.metric("승률",f"{(ret>0).mean()*100:.1f}%"); c3.metric("거래 복리",f"{(e.iloc[-1]-1)*100:.1f}%")
        st.caption(f"거래 종료시점 기준 MDD {(e.to_numpy()/peak-1).min()*100:.1f}% (일별 평가손익 제외). 미청산 거래 제외.")
        st.line_chart(pd.DataFrame({"거래 종료 기준 누적":e.values}))
        st.dataframe(trades,hide_index=True,width="stretch"); csv_download(trades,"qull_trades.csv")
    else: st.info("현재 조건에서 완료된 돌파 거래가 없습니다.")
    events=breakout_events(q,fee)
    if len(events):
        summary=[]
        for n in (5,10,20,40):
            ret=events[f"{n}일 수익률(%)"].dropna()
            summary.append({"보유기간":f"{n}일","표본":len(ret),"평균 수익률(%)":ret.mean(),"중앙값(%)":ret.median(),"승률(%)":(ret>0).mean()*100 if len(ret) else np.nan})
        st.markdown("**신호 발생 이후 독립 이벤트 수익률 (중복 보유 가능)**")
        st.dataframe(pd.DataFrame(summary),hide_index=True,width="stretch"); csv_download(events,"qull_events.csv")
    st.divider()
    st.markdown("**확정 주봉 EMA3·9 골든크로스 이벤트**")
    ew=event_study(closed,w,confirmed,fee)
    st.dataframe(summarize_events(ew),hide_index=True,width="stretch")
    if len(ew): csv_download(ew,"weekly_ema_events.csv")
    st.caption("상장폐지·생존편향, 액면분할/배당 검증, 체결 가능성·가격제한·거래정지·부분익절은 반영하지 않습니다. 규칙을 여러 번 수정하면 과최적화될 수 있습니다.")
    st.stop()

state="거래일 미확인" if not calendar_ok else "잠정" if last_closed is None or active.index[-1]>last_closed else "데이터 지연/누락" if closed.empty or closed.index[-1]!=last_closed else "일봉 확정"
show(st,dict(explain(z,state,params,LIMIT),종목명=row.Name,상태=state,기준일=active.index[-1].date(),종가=z.Close,피벗=z.Pivot,**{"돌파 점수":z.QScore,"점수 내역":score_text(z),"거래량 배수":z.VolumeRatio}),params,LIMIT)
st.subheader("Qullamaggie 셋업 분석")
a,b,c,dcol=st.columns(4)
a.metric("종가",fmt(z.Close,0)); b.metric("돌파 점수",fmt(z.QScore,0)); c.metric("시그널","돌파 잠정" if (last_closed is None or active.index[-1]>last_closed) and z.QSignal=="돌파 확인" else z.QSignal); dcol.metric("피벗 거리",f"{fmt(z.NearPivot)}%")
if last_closed is None or active.index[-1]>last_closed: st.warning("진행 중 일봉: 신호는 잠정이며 종가 전 바뀔 수 있습니다.")
if z.EP: st.info("EP 후보: 실제 실적·뉴스 등 촉매 확인 필요.")
if z.Overheat: st.warning("단기 과열 경고 — 공매도 신호가 아닙니다.")
table=pd.DataFrame([{"조건":k,"측정값":v,"통과":"✓" if ok else "—"} for k,v,ok in [
    ("선행 상승",f"{fmt(z.Impulse)}%",z.ImpulseOK),("조정폭",f"{fmt(z.BaseWidth)}%",z.BaseOK),
    ("범위 수축","후반 범위 ≤ 전반 85%",z.Tightening),("저점 상승","후반 저점 ≥ 전반",z.HigherLow),
    ("EMA 추세","EMA10 > EMA20 및 EMA20 상승",z.Trend),("ADR20",f"{fmt(q.ADR.shift().iloc[-1])}%",z.ADROK),
    ("거래량",f"{fmt(z.VolumeRatio)}배",z.VolOK),("거래대금",f"{fmt(z.Turnover20/1e8)}억원",z.Liquidity)]])
st.dataframe(table,hide_index=True,width="stretch")
st.subheader("기술적 차트")
tf=st.radio("봉 기준",["일봉","주봉","월봉"],horizontal=True)
plot=indicators(bars(active,tf))
if tf=="일봉": plot=q
if tf=="주봉": plot=w
count=st.select_slider("표시할 봉 수",options=[30,60,120,250,500],value=120)
p=plot.tail(count)
fig=make_subplots(rows=3,cols=1,shared_xaxes=True,row_heights=[.68,.16,.16],vertical_spacing=.04)
fig.add_trace(go.Candlestick(x=p.index,open=p.Open,high=p.High,low=p.Low,close=p.Close,name="가격",increasing_line_color="#ef4444",decreasing_line_color="#3b82f6"),row=1,col=1)
for col in (["EMA10","EMA20","EMA50"] if tf=="일봉" else ["EMA3","EMA9","EMA20"]):
    fig.add_trace(go.Scatter(x=p.index,y=p[col],mode="lines",name=col),row=1,col=1)
if tf=="일봉":
    fig.add_trace(go.Scatter(x=p.index,y=p.Pivot,name="이전 피벗",line={"dash":"dot","color":"#f59e0b"}),row=1,col=1)
    sig=p[p.Breakout]
    fig.add_trace(go.Scatter(x=sig.index,y=sig.High,mode="markers",marker={"symbol":"triangle-up","size":10,"color":"#22c55e"},name="돌파"),row=1,col=1)
if tf=="주봉":
    for name,mask,color in [("확정 골든크로스",p.GC & confirmed.reindex(p.index), "#22c55e"),("확정 데드크로스",p.DC & confirmed.reindex(p.index),"#ef4444"),("잠정 교차",(p.GC|p.DC)&~confirmed.reindex(p.index),"#f59e0b")]:
        s=p[mask]; fig.add_trace(go.Scatter(x=s.index,y=s.EMA3,mode="markers",marker={"size":9,"color":color},name=name),row=1,col=1)
fig.add_trace(go.Bar(x=p.index,y=p.Volume,name="거래량",marker_color="#64748b"),row=2,col=1)
fig.add_trace(go.Scatter(x=p.index,y=p.RSI,name="RSI14"),row=3,col=1)
fig.add_hline(y=70,line_dash="dot",row=3,col=1); fig.add_hline(y=30,line_dash="dot",row=3,col=1)
fig.update_layout(height=630,xaxis_rangeslider_visible=False,margin=dict(l=5,r=5,t=20,b=5),legend={"orientation":"h","y":1.02})
fig.update_yaxes(range=[0,100],row=3,col=1)
st.plotly_chart(fig,width="stretch")
rs=np.nan if local is not None else relative_strength(active,benchmark(row.Market))
x1,x2,x3,x4=st.columns(4); x1.metric("RSI14",fmt(z.RSI)); x2.metric("ADX14",fmt(z.ADX)); x3.metric("ATR14",fmt(z.ATR)); x4.metric("상대강도 20일",f"{fmt(rs)}%")
st.caption(f"상대강도는 {'KOSDAQ' if row.Market=='KOSDAQ' else 'KOSPI'} 대비 가격수익률 비율입니다. ETF도 KOSPI를 기본 비교지수로 사용합니다. MACD {fmt(z.MACD)} / Signal {fmt(z.MACDSignal)}.")
st.subheader("주봉 EMA 3·9 신호")
wc=w.loc[confirmed]
if not wc.empty:
    v=wc.iloc[-1]; st.write(f"**확정:** {v.Signal} · {v.name.date()} · 간격 {fmt(v.Gap)}% · 골든크로스 경과 {fmt(v.CrossAge,0)}주")
    s,m,detail=score_row(v,z,rs); st.caption(f"보조 EMA 점수 {s}/{m} (수급 미포함)")
if not bool(confirmed.iloc[-1]):
    v=w.iloc[-1]; st.write(f"**잠정:** {v.Signal} · 주말 기준일 {v.name.date()} · 간격 {fmt(v.Gap)}%")
st.subheader("매매 기준 (연구용)")
a,b,c=st.columns(3); a.metric("이전 박스 고점",fmt(z.Pivot,0)); b.metric("신호일 저가",fmt(z.Low,0)); c.metric("EMA10",fmt(z.EMA10,0))
st.caption("실제 진입가·손절 보장값이 아닙니다. ORH 및 체결 판단은 장중 별도 확인이 필요합니다.")
if st.button("무료 외국인·기관 수급 조회",width="stretch"):
    f=flows(code)
    if f.empty: st.info("무료 수급 조회 실패 또는 미지원. 점수에서 제외합니다.")
    else:
        st.dataframe(f.head(20),width="stretch")
        total=flow_totals(f,closed.index)
        if total is not None and not wc.empty:
            s,m,_=score_row(wc.iloc[-1],z,rs,total); st.metric("수급 포함 보조 점수",f"{s}/{m}")
        else: st.caption("최근 5거래일 수급 열·날짜를 검증하지 못해 점수에 포함하지 않습니다.")
csv_download(q.reset_index(names="Date"),"asset_technical_data.csv","종목 지표 CSV")
