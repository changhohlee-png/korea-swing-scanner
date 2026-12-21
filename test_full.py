import unittest
from unittest.mock import patch
import pandas as pd
from streamlit.testing.v1 import AppTest
import market_data as m

def sample(n):
    return pd.DataFrame(dict(Code=[f"{i+1:06}" for i in range(n)],Market=["KOSPI","KOSDAQ"]*(n//2),Name=["test"]*n,Marcap=[1e12,1e11]*(n//2),Open=100,High=105,Low=98,Close=101,Volume=300000))

class FullTest(unittest.TestCase):
    def test_units(self):
        x=sample(4)
        x["Marcap"]=["10,000","9999",None,None]
        x["Stocks"]=[None,None,1e10,None]
        u=m.normalize_listing(x,unit=1e8)
        self.assertEqual(list(m.cap_filter(u,10000).Code),["000001","000003"])
        self.assertEqual(len(m.cap_filter(u,10000,True)),3)
        self.assertEqual(len(m.cap_filter(u,0)),4)
    def test_panel(self):
        with patch.object(m,"snapshot",return_value=sample(3000)):
            p=m.panel(["2026-01-05","2026-01-06"],lambda n:None)
            self.assertEqual(len(p),3000)
            self.assertEqual(len(p["003000"]),2)
    def test_app(self):
        u=m.normalize_listing(sample(8))
        dates=pd.bdate_range(end="2026-02-27",periods=130)
        h=sample(130).set_index(dates)
        with patch.object(m,"universe",return_value=(u,[])),patch.object(m,"calendar_info",return_value=(dates[-1],{},True)),patch.object(m,"history",return_value=(h,"mock")):
            a=AppTest.from_file("app.py",default_timeout=25).run()
            def button(t): return next(b for b in a.button if t in b.label)
            def cap(): return next(b for b in a.number_input if "시가총액" in b.label)
            cap().set_value(10000).run()
            button("양 시장").click().run()
            if a.session_state["running"]: a.run()
            assert not a.exception,a.exception
            assert len(a.session_state["scan_rows"])==8
            assert a.dataframe[1].value.shape[0]==4
            cap().set_value(0).run()
            assert a.dataframe[1].value.shape[0]==8
    def test_offline(self):
        raw=pd.concat([sample(8).assign(Date=d) for d in ["20261216","20261217"]])
        u,p,t=m.offline(raw)
        assert len(u)==len(p)==8 and str(t.date())=="2026-12-17"
        assert len(m.clean_daily(p["000001"]))==2
    def test_bulk_app(self):
        u=m.normalize_listing(sample(122))
        dates=pd.bdate_range(end="2026-02-27",periods=130)
        h=sample(130).set_index(dates)
        with patch.object(m,"universe",return_value=(u,[])),patch.object(m,"calendar_info",return_value=(dates[-1],{},True)),patch.object(m,"history",return_value=(h,"mock")),patch.object(m,"panel",return_value={k:h for k in u.Code}):
            import streamlit as st
            st.cache_data.clear()
            a=AppTest.from_file("app.py",default_timeout=35).run()
            next(b for b in a.button if "양 시장" in b.label).click().run()
            for _ in range(3):
                if a.session_state["running"]: a.run()
            assert not a.exception,a.exception
            assert len(a.session_state["scan_rows"])==122
            assert a.dataframe[1].value.shape[0]==122
            assert a.dataframe[1].value["출처"].eq("FDR 일별").all()
