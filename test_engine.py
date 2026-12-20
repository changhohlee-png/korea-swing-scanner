import unittest
import numpy as np
import pandas as pd
from engine import *

class EngineTests(unittest.TestCase):
    def fixture(self, closes):
        c=np.array(closes,dtype=float)
        idx=pd.date_range("2022-01-03",periods=len(c),freq="B")
        return clean_daily(pd.DataFrame({"Open":c,"High":c*1.01,"Low":c*.99,"Close":c,"Volume":np.full(len(c),1e6)},index=idx))

    def test_ema_weekly(self):
        d=self.fixture(np.r_[np.linspace(130,80,80),np.linspace(80,170,100)])
        w=weekly_signals(d)
        expected=bars(d,"주봉").Close.ewm(span=3,adjust=False,min_periods=3).mean()
        pd.testing.assert_series_equal(w.EMA3,expected,check_names=False)
        self.assertTrue(w.GC.any())
        self.assertFalse((w.GC&w.DC).any())
        self.assertEqual(w.loc[w.GC,"CrossAge"].iloc[0],0)

    def test_confirm_holiday_and_missing(self):
        d=self.fixture(np.arange(50)+100)
        w=weekly_signals(d)
        dates={idx: date for idx,date in zip(w.index,w.LastSession)}
        self.assertTrue(week_closed(w,w.LastSession.iloc[-1],dates).all())
        dates[w.index[-1]]=w.LastSession.iloc[-1]+pd.Timedelta(days=1)
        self.assertFalse(week_closed(w,w.LastSession.iloc[-1],dates).iloc[-1])

    def test_pivot_no_lookahead(self):
        # The prior pivot must exclude today's breakout candle.
        d=self.fixture(np.r_[np.linspace(100,180,100),np.linspace(175,179,15),190])
        q=qull_setup(d)
        self.assertAlmostEqual(q.Pivot.iloc[-1],d.High.iloc[-16:-1].max())
        self.assertLess(q.Pivot.iloc[-1],d.High.iloc[-1])
        for col in ["Pivot","Impulse","BaseWidth","QScore","Breakout","QSignal"]:
            before=qull_setup(d.iloc[:-1])[col]
            pd.testing.assert_series_equal(q[col].iloc[:-1],before)

    def test_indicator_rsi_edges(self):
        d=self.fixture(np.arange(250)+100)
        self.assertAlmostEqual(indicators(d).RSI.iloc[-1],100.)
        flat=self.fixture(np.full(250,100))
        self.assertAlmostEqual(indicators(flat).RSI.iloc[-1],50.)

    def test_events_next_open(self):
        d=self.fixture(np.arange(130)+100)
        q=qull_setup(d)
        q["Breakout"]=False
        q.iloc[90,q.columns.get_loc("Breakout")]=True
        q.iloc[91,q.columns.get_loc("Open")]=250
        e=breakout_events(q,0)
        self.assertEqual(e.iloc[0]["진입가"],250)
        self.assertAlmostEqual(e.iloc[0]["5일 수익률(%)"],(q.Close.iloc[95]/250-1)*100)
        # Missing future returns must not be filled with zero.
        self.assertTrue(pd.isna(e.iloc[0]["40일 수익률(%)"]))

    def test_trade_gap(self):
        q=qull_setup(self.fixture(np.arange(130)+100))
        q["Breakout"]=False
        q.iloc[90,q.columns.get_loc("Breakout")]=True
        q.iloc[92,q.columns.get_loc("Open")]=100
        q.iloc[92,q.columns.get_loc("Low")]=99
        t=breakout_trades(q,0)
        self.assertEqual(len(t),1)
        self.assertEqual(t.iloc[0]["청산가"],100)
        self.assertEqual(t.iloc[0]["청산 사유"],"갭 손절")

    def test_score_missing(self):
        d=self.fixture(np.arange(300)+100)
        q=qull_setup(d)
        w=weekly_signals(d)
        score,maximum,detail=score_row(w.iloc[-1],q.iloc[-1],np.nan,None)
        self.assertLessEqual(score,maximum)
        self.assertNotIn("수급",detail)
        self.assertNotIn("상대강도",detail)

if __name__=="__main__": unittest.main(verbosity=2)
