from datetime import datetime
import unittest

import pandas as pd

import car
from fares import quote
from recommendations import parking_recommendations

NIGHT = datetime(2026,12,14,23,3)


class VisitorRates(unittest.TestCase):
    def test_subscriptions(self):
        for text in ("全月租場1600元/月，年繳優惠一個月停車費免費", "每月3,500元", "夜間月票1200元", "月租收費每月1800元。電動汽車充電專用停車位充電費率每度8元"):
            self.assertTrue(car.is_monthly_only({"FareDescription":text}), text)
        for text, price in [("月租3000元。臨停每小時40元",80), ("10/半小時，月租1200元",40), ("汽車40元/0.5hr，月租6000元",160)]:
            self.assertFalse(car.is_monthly_only({"FareDescription":text}), text)
            self.assertEqual(quote(text,2,NIGHT.replace(hour=13))[0],price)

    def test_monthly_never_wins(self):
        df = pd.DataFrame({"CarParkID":["a","b"],"僅月租":[True,False],"預估費用":[0,100],"距離_m":[1,50]})
        ranks, reasons = parking_recommendations(df,{0:100,1:5})
        self.assertEqual(ranks,{1:1})
        self.assertEqual(list(reasons),[1])
        self.assertEqual(parking_recommendations(df.iloc[:1],{0:100}),({},{}))

    def test_daily_blocks(self):
        rate = "計次30元/6小時 當日上限60元"
        self.assertEqual(quote(rate,2,NIGHT)[0],30)
        self.assertEqual(quote(rate,2,NIGHT.replace(hour=22,minute=0))[0],30)
        self.assertEqual(quote(rate,13,NIGHT.replace(hour=0))[0],60)
        self.assertEqual(quote("計次30元/6小時",2,NIGHT)[0],30)

    def test_minimum_hour(self):
        rate = "每小時50元，每半小時25元【未滿一小時以一小時計費；逾一小時以上，未滿半小時以半小時計費】"
        start = NIGHT.replace(hour=13)
        for hours, price in [(0.5,50),(1,50),(1.5,75)]:
            self.assertEqual(quote(rate,hours,start)[0],price)
        self.assertIsNone(quote("15元/半小時或50元/次",2,start)[0])

    def test_short_stay_and_reset(self):
        self.assertEqual(quote("每半小時20元",29/60,NIGHT)[0],40)
        self.assertEqual(quote("每半小時20元",0.5,NIGHT)[0],20)
        self.assertEqual(quote("計次30元/6小時，隔日另計",2,NIGHT)[0],60)
        text = "平日10元/半小時，假日15元/半小時(30分鐘內離場免費，當日上限100元)"
        for day in (15,19):
            self.assertEqual(quote(text,.5,NIGHT.replace(day=day))[0],0)

    def test_elapsed_limits(self):
        rate = "每半小時40元(進場每12小時內連續停放最高收費300元)"
        for hours, expected in [(2,160),(12,300),(12.5,340),(24,600)]:
            self.assertEqual(quote(rate,hours,NIGHT)[0],expected)
        self.assertIsNone(quote(rate.replace("進場每","進場"),13,NIGHT)[0])

    def test_night_and_tiers(self):
        for rate,hours,value in [
            ("平日及假日都是50元/半小時",2,200),
            ("交通局免費",2,0),
            ("15元/半小時或50元/次",2,None),
            ("平日15元/半小時，當日最高120元；假日15元/半小時，當日最高150元；夜間優惠:20:00~8:00 最高上限 80元",5,80),
            ("第一小時20元，第二小時起10元/半小時，當日上限200元",2,40),
            ("前半小時20元，後續每半小時10元（當日最高收費150元）",2,50),
            ("觀眾：30元/時。非來館觀眾：【8~19時】平日40元/時，假日及寒暑假50元/時【19時至翌日8時】50元/次",2,50),
            ("計時30元、月票1500元",2,None),
            ("24小時170元",2,None)]:
            self.assertEqual(quote(rate,hours,NIGHT)[0],value,rate)


class CarSearchEligibility(unittest.TestCase):
    def test_entry_boundary_and_vehicle_suffix(self):
        rate = "汽車每半小時20元。機車每次10元。(22:00~隔日06:00車輛只出不進)"
        for hour, minute, expected in [(21,59,80),(22,0,None),(0,0,None),(5,59,None),(6,0,80)]:
            self.assertEqual(quote(rate,2,NIGHT.replace(hour=hour,minute=minute))[0],expected)
        self.assertIsNone(quote(rate,2)[0])
        self.assertIsNone(quote(rate,2,NIGHT,{"hourly":40})[0])
        self.assertIsNone(quote("每小時20元，12:30至13:30禁止入場",2,NIGHT.replace(hour=13))[0])
        self.assertEqual(quote("每小時20元，12:30至13:30禁止入場",2,NIGHT.replace(hour=13,minute=30))[0],40)

    def test_mixed_ev_lot_retained(self):
        parks = [{"CarParkID":str(i), "CarParkName":{"Zh_tw":name},
                  "CarParkPosition":{"PositionLat":24.15,"PositionLon":120.67},
                  "EVRechargingAvailable":1,"FareDescription":"每小時30元"}
                 for i,name in enumerate(["電動車充電站(非停車場)","純充電站","附充電站停車場"])]
        self.assertEqual(car.build_table(parks,[])["CarParkID"].tolist(),["2"])
        self.assertTrue(car.nearby(car.build_table(parks[:2],[])).empty)

    def test_filter_before_map_and_ranking(self):
        rate = "每小時30元 (22:00~隔日06:00車輛只出不進)"
        df = pd.DataFrame({"CarParkID":list("abcdefg"),"距離_m":[1,2,3,4,5,6,7],
                           "收費說明":["","計時30元","當日最高50元","汽車30元/小時，60元/小時",
                                   rate,"免費",rate]},index=range(11,18))
        arrivals = dict.fromkeys(df.index,NIGHT)
        arrivals[17] = NIGHT.replace(hour=6)
        result = car.apply_fares(df,2,arrivals)
        self.assertEqual(result["預估費用"].to_dict(),{16:0,17:60})
        _, reasons = parking_recommendations(df,dict.fromkeys(df.index,9))
        self.assertEqual(set(reasons),{16})
        self.assertTrue(car.apply_fares(df.iloc[:5].copy(),2,arrivals).empty)


class SharedCapRules(unittest.TestCase):
    def test_midnight_does_not_start_a_billing_unit(self):
        for price in (10,15,35):
            for window in ("20:00~08:00","21:30~07:15"):
                rate = f"每半小時{price}元，當日上限500元；{window}最高上限200元"
                for minute in (31,40,59):
                    start = NIGHT.replace(minute=minute)
                    self.assertEqual(quote(rate,.5,start)[0],price)
                    self.assertEqual(quote(rate,2,start)[0],4*price)

    def test_day_labels_and_night_budget(self):
        for weekday,sunday,limit in [(60,80,100),(40,90,120)]:
            rate = f"{weekday}/H（平日）{sunday}/H（日）；21:30~07:15最高上限{limit}元"
            self.assertEqual(quote(rate,2,NIGHT.replace(day=20,hour=13))[0],2*sunday)
            self.assertEqual(quote(rate,2,NIGHT.replace(hour=13))[0],2*weekday)
            self.assertEqual(quote(rate,3,NIGHT)[0],min(limit,3*weekday))
