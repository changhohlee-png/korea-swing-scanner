import unittest
import pandas as pd
from watch import command,shortlist

class WatchTest(unittest.TestCase):
    def test_filter(self):
        d=pd.DataFrame([{"시장":"KOSPI","코드":"005930","종목명":"테스트","상태":"일봉 확정","시그널":"돌파 임박","과열필터":False,"종가":99,"피벗":100,"평균수량":1000,"돌파 점수":88,"피벗 거리(%)":-1,"기준일":"2026-12-18"}]*6)
        d.loc[1,"시장"]="ETF"
        d.loc[2,"상태"]="잠정"
        d.loc[3,"과열필터"]=True
        d.loc[4,"종가"]=101
        d.loc[5,"시그널"]="관망"
        x=shortlist(d,30)
        self.assertEqual(len(x),1)
        self.assertEqual(command(x,'2026-12-18',1.5),"/watch 20261221 0900 1530 1.5 005930,테스트,100,1000.00")
