"""Explain the existing end-of-day breakout rule without changing its signals."""
import math
import pandas as pd

LABELS=["매수 검토","돌파 대기","관심 등록","관망","추격 보류","판단 보류"]
POINTS=[("ImpulseOK","조정 전 상승폭",20),("BaseOK","조정 구간의 폭",15),
        ("Tightening","가격 변동폭 축소",15),("HigherLow","저점 유지 또는 상승",10),
        ("Trend","단기 상승 추세",15),("ADROK","평소 하루 변동폭",10),
        ("Liquidity","평균 거래대금",5),("VolOK","돌파일 거래량",10)]
def explain(z,status,p,limit):
    def result(label,why,next_step):
        return {"매수 판단":label,"판단 근거":why,"다음 행동":next_step}
    if status!="일봉 확정":
        return result("판단 보류",status,"최근 거래일의 확정 종가와 거래량을 확인하세요.")
    if z is None or z.QSignal=="데이터 부족" or not all(math.isfinite(float(z[k])) for k in
            ["Close","Pivot","VolumeRatio","QScore","Turnover20","NearPivot","Volume"]) or min(z.Close,z.Pivot,z.Volume)<=0:
        return result("판단 보류","가격·거래량 또는 과거 자료가 부족합니다.","거래정지 여부와 가격 자료를 확인하세요.")
    price=f"{z.Pivot:,.0f}원"
    threshold=f"종가가 {price}보다 높고 거래량이 직전 20일 평균의 {p['vol_min']:g}배 이상인지 확인하세요."
    if z.Overheat or z.NearPivot>limit:
        return result("추격 보류","단기 과열 경고가 있습니다." if z.Overheat else f"종가가 기준선보다 {z.NearPivot:.2f}% 높아 앱 기준 {limit:g}%를 초과했습니다.","새로운 조정 구간이 만들어지는지 기다리세요.")
    if z.Breakout and z.Close>z.Pivot and z.Ready and z.VolOK:
        return result("매수 검토","조정 후 기준선을 넘었고 거래량도 충분했습니다.","다음 거래에서 기준선을 지키는지, 매수가와 손실 제한 가격의 차이를 감당할 수 있는지 확인하세요. 기준선 아래로 밀리면 재검토하세요.")
    if z.EP:
        return result("관망","거래량이 늘며 시가가 크게 뛰었습니다. 일반 돌파와 다른 유형입니다.","실적 발표나 공시 등 급등 원인을 먼저 확인하세요.")
    if not z.Ready:
        reasons=[
            "조정 전에 주가가 충분히 오르지 않았습니다.",
            "쉬어 가는 동안 고점과 저점 차이가 너무 큽니다.",
            "최근 가격 움직임이 충분히 좁아지지 않았습니다.",
            "최근 저점이 이전보다 낮아졌습니다.",
            "단기 상승 흐름이 뚜렷하지 않습니다.",
            "평소 하루 가격 변동폭이 설정 기준보다 작습니다.",
            "평균 거래대금이 설정 기준보다 적습니다."]
        missed=[reasons[i] for i,(key,_,_) in enumerate(POINTS[:-1]) if not z[key]]
        return result("관망"," ".join(missed[:2]),"지금은 기다리세요. 점수 내역에서 0점인 조건이 개선되는지 확인하세요.")
    if z.Close>z.Pivot:
        return result("돌파 대기","종가가 기준선을 넘었지만 거래량이 부족합니다." if not z.VolOK else "새 돌파 조건을 모두 충족하지 못했습니다.",threshold)
    if z.Watch:
        return result("돌파 대기","기준선에 닿았지만 넘지는 않았습니다." if z.Close==z.Pivot else "조정 모양은 갖췄지만 종가가 기준선 아래입니다.",threshold)
    return result("관심 등록","조정 조건을 갖췄지만 기준선까지 거리가 남았습니다.",f"종가가 {price} 아래 {p['near']:g}% 이내로 접근하는지 지켜보세요.")

def score_text(z):
    return " · ".join(f"{name} {pts if z[key] else 0}/{pts}" for key,name,pts in POINTS) if pd.notna(z.QScore) else "계산 자료 부족"

def show(st,r,p,limit):
    with st.container(border=True):
        st.caption(f"{r['종목명']}  ·  {r.get('기준일','날짜 미확인')}  ·  {r['상태']}")
        st.subheader(r["매수 판단"])
        st.write(r["판단 근거"])
        if r["매수 판단"]!="판단 보류":
            c,h,v=r["종가"],r["피벗"],r["거래량 배수"]
            diff=c-h
            st.markdown("**1. 주가가 이전 고점을 넘었나요?**")
            st.write(f"이전 {p['base']}거래일의 최고가 {h:,.0f}원이 돌파 기준선(피벗)입니다. 종가 {c:,.0f}원은 기준선과 같습니다." if diff==0 else
                     f"이전 {p['base']}거래일의 최고가 {h:,.0f}원이 돌파 기준선(피벗)입니다. 종가 {c:,.0f}원은 이보다 {abs(diff):,.0f}원({abs(diff/h)*100:.2f}%) "+("높습니다." if diff>0 else "낮습니다."))
            st.markdown("**2. 거래도 함께 늘었나요?**")
            st.write(f"거래량은 직전 20일 평균의 {v:.2f}배로, 설정한 {p['vol_min']:g}배 기준을 "+("충족했습니다." if v>=p["vol_min"] else "충족하지 못했습니다."))
            st.markdown("**3. 다음에 무엇을 확인할까요?**")
        st.info(r["다음 행동"])
        if r["매수 판단"]!="판단 보류":
            with st.expander(f"돌파 점수 {r['돌파 점수']:.0f}/100점은 어떻게 나왔나요?"):
                st.write("8가지 조건의 배점을 합한 값입니다. 승률이나 기대수익률을 뜻하지 않습니다. 기준선 돌파 여부는 점수에 들어가지 않아 100점이어도 기다릴 수 있습니다.")
                for item in r["점수 내역"].split(" · "): st.text(item)
                st.caption(f"기준선 위 {limit:g}% 초과 시 추격 보류로 표시합니다. 이 기준은 앱의 별도 설정입니다.")
