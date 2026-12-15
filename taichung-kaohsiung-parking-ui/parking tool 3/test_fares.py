import unittest
from datetime import datetime
from fares import quote

MON = datetime(2026, 12, 14, 13)
SAT = datetime(2026, 12, 19, 13)
HOLIDAY = datetime(2026, 12, 25, 13)


class VisitorFees(unittest.TestCase):
    def test_calendar_and_separate_caps(self):
        text = "平日15元/半小時，平日當日最高150元，假日20元/半小時，假日當日最高200元。月票2200元/月"
        for day, rate, cap in [(MON,60,150), (SAT,80,200), (HOLIDAY,80,200)]:
            self.assertEqual(quote(text,2,day)[0], rate)
            self.assertEqual(quote(text,8,day)[0], cap)
        self.assertIsNone(quote(text,2)[0])
        self.assertIsNone(quote(text,2,MON.replace(year=2030))[0])
        self.assertEqual(quote(text,2,MON.replace(hour=23))[0], 60)

    def test_visitor_over_student(self):
        text = "本校生：10元/半小時，當日上限100元。校外人士：平日25元/半小時(上限250元)，假日30元(上限300元)。"
        self.assertEqual(quote(text,2,MON)[0],100)
        self.assertEqual(quote(text,2,SAT)[0],120)
        self.assertEqual(quote(text,8,SAT)[0],300)
        self.assertIsNone(quote("會員每小時10元",2,MON)[0])

    def test_concessions_and_other_vehicles(self):
        text = "汽車每半小時15元【當日連續停放最高收費120元；優惠本館上課學員每半小時10元；持有身心障礙者專用停車位識別證者，前4小時免費】。機車每次10元"
        self.assertEqual(quote(text,2,SAT)[0],60)
        self.assertEqual(quote(text,8,SAT)[0],120)
        self.assertEqual(quote("大型車:每小時90元。小型車:每小時40元。機車每次20元",2,MON)[0],80)
        self.assertEqual(quote("會員每小時10元，非會員每小時30元",2,MON)[0],60)

    def test_time_window(self):
        text = "汽車：12:00-20:00每小時40元，20:00-12:00每小時30元。機車：每次30元"
        self.assertEqual(quote(text,2,MON)[0],80)
        self.assertEqual(quote(text,2,MON.replace(hour=20))[0],60)
        self.assertEqual(quote(text,2,MON.replace(hour=19))[0],70)

    def test_fixed_and_tier(self):
        self.assertEqual(quote("每小時新臺幣50元，以半小時計算收費",1.5)[0],75)
        self.assertEqual(quote("計次30元/6小時",7)[0],60)
        self.assertEqual(quote("第一小時20元，第二小時起10元/半小時，當日上限200元。",2,MON)[0],40)
        self.assertEqual(quote("未收費",2)[0],0)
        self.assertEqual(quote("40元/半小時，例假日50元/半小時。",2,MON)[0],160)
        self.assertEqual(quote("40元/半小時，例假日50元/半小時。",2,SAT)[0],200)

    def test_friday_pricing(self):
        text = "週一~週四:每半小時15元。週五~周日及國定例假日:每半小時25元。"
        self.assertEqual(quote(text,2,MON)[0],60)
        self.assertEqual(quote(text,2,MON.replace(day=18))[0],100)

    def test_price_changes_cheapest(self):
        import car, recommendations, pandas as pd
        df = pd.DataFrame({"CarParkID":["A","B"],"距離_m":[150,200],
                           "收費說明":["平日每小時30元，假日每小時60元","每小時40元"]})
        for day, winner in [(MON,0),(SAT,1)]:
            car.apply_fares(df,2,{0:day,1:day})
            self.assertEqual(recommendations.choices(df,{0:6,1:7})["cheapest"],winner)

    def test_midnight_daily_cap(self):
        text = "每半小時30元，當日連續停放最高收費120元"
        start = MON.replace(hour=21)
        self.assertEqual(quote(text,3,start)[0],120)
        self.assertEqual(quote(text,4,start)[0],180)
        self.assertEqual(quote(text,6,start)[0],240)
        self.assertEqual(quote(text,28,start)[0],300)
        self.assertEqual(quote(text,2,MON.replace(hour=23, minute=3))[0],120)
        self.assertEqual(quote("",4,start,{"half_hour":30,"daily_cap":120})[0],180)

    def test_midnight_change_of_tariff(self):
        text = "平日每半小時15元，當日上限60元；假日每半小時25元，當日上限100元"
        for date in (18, 24):  # Friday to Saturday, and Christmas Eve to holiday
            start = MON.replace(day=date,hour=21)
            self.assertEqual(quote(text,4,start)[0],110)
            self.assertEqual(quote(text,6,start)[0],160)
        self.assertIsNone(quote(text,4,datetime(2027,12,31,21))[0])

    def test_no_midnight_grace_period(self):
        text = "每半小時20元，進場後30分鐘內離場者免費，當日最高收費120元"
        self.assertEqual(quote(text,1,MON.replace(hour=23,minute=30))[0],40)

    def test_non_daily_caps_do_not_reset(self):
        for cap in ("連續停放最高收費",):
            self.assertIsNone(quote("每半小時20元，"+cap+"100元",4,MON.replace(hour=21))[0])
        self.assertEqual(quote("每半小時20元",2,MON.replace(hour=23,minute=3))[0],80)

    def test_paired_daily_caps(self):
        text = "平日15元/半小時，假日20元/半小時，平日/假日當日最高150元/200元"
        self.assertEqual(quote(text,12,MON.replace(day=18,hour=18))[0],350)

    def test_24_hour_cycles(self):
        text = "每小時50元，連續24小時收費上限200元"
        for hours, price in [(2,100),(12,200),(24,200),(24.5,250),(26,300),(48,400),(49,450)]:
            with self.subTest(hours=hours):
                self.assertEqual(quote(text,hours,MON.replace(hour=20))[0],price)
        self.assertEqual(quote("每小時5元，24小時上限200元",26)[0],130)

    def test_24_hour_local_forms(self):
        for text, price in [("每半小時20元【24小時連續停放最高收費300元】",300),
                            ("半小時10元，24小時最高120元",120),
                            ("小型車每半小時20元，最高24小時200元。",200),
                            ("每半小時25元(24小時最高收費150元)",150)]:
            self.assertEqual(quote(text,12,MON.replace(hour=20))[0],price)
        self.assertEqual(quote("每半小時15元，24小時最高120元",24.5)[0],135)

    def test_24_hour_incomplete_or_ambiguous(self):
        for text in ("24小時最高300元", "40元/半小時 24小時170元",
                     "每小時50元，當日上限100元，24小時最高200元"):
            self.assertIsNone(quote(text,6,MON)[0])

    def test_one_cap_for_entire_stay(self):
        for term in ("當次上限", "單次最高收費", "每次停車最高"):
            text = f"每半小時20元，{term}100元"
            for duration, amount in [(1,40),(2.5,100),(4,100),(26,100)]:
                self.assertEqual(quote(text,duration,MON.replace(hour=23))[0], amount)

    def test_entry_day_cap(self):
        text = "30元/半小時，平日當次上限150元、假日當次上限240元。月票4000元。"
        self.assertEqual(quote(text,2,MON.replace(hour=23))[0],120)
        self.assertEqual(quote(text,6,MON.replace(day=18,hour=23))[0],150)
        self.assertEqual(quote(text,6,SAT.replace(hour=23))[0],240)
        self.assertIsNone(quote(text,6)[0])
        self.assertIsNone(quote("當次上限100元",3,MON)[0])
        self.assertIsNone(quote("每小時50元，當日當次上限100元",4,MON.replace(hour=23))[0])

    def test_first_hour_and_following_half_hours(self):
        text = "第一小時40元，爾後每半小時20元。"
        for minutes, cost in [(1,40),(60,40),(61,60),(90,60),(91,80),(150,100)]:
            self.assertEqual(quote(text,minutes/60,MON)[0],cost)
        self.assertEqual(quote("第一小時20元，第二小時起10元/半小時，當日上限50元",4,MON)[0],50)

    def test_tier_units(self):
        self.assertEqual(quote("第一小時20元;第二小時起30元。",2.5,MON)[0],80)
        self.assertEqual(quote("臨時停車每小時20元,第二小時起以半小時計費,",1.5,MON)[0],30)
        self.assertEqual(quote("第1小時半小時計費,50元/半小時;第2小時起15分鐘計費,25元/15分鐘;",1.25,MON)[0],125)
        self.assertEqual(quote("前4小時每小時30元,第5小時起每小時10元",5,MON)[0],130)
        self.assertIsNone(quote("第一小時20元，第二小時40元",3,MON)[0])

    def test_exit_only_or_free_prefix(self):
        for minutes, full, discounted in [(29,0,0),(30,0,0),(31,40,20),(60,40,20),(90,60,40)]:
            for rule, amount in [("30分鐘內離場者免費",full), ("前30分鐘免費",discounted),
                                 ("前半小時免費，超過從進場時間計費",full),
                                 ("前30分鐘免費，僅計超出部分",discounted)]:
                with self.subTest(minutes=minutes,rule=rule):
                    self.assertEqual(quote("每半小時20元，"+rule,minutes/60,MON)[0],amount)

    def test_exclusive_free_limit_and_daily_reset(self):
        self.assertEqual(quote("未滿30分鐘免費，20元/半小時",.5,MON)[0],20)
        self.assertEqual(quote("前二十分鐘免費，20元/半小時",.75,MON)[0],20)
        text = "前30分鐘免費，每半小時20元，當日上限60元"
        self.assertEqual(quote(text,2,MON.replace(hour=23,minute=30))[0],60)
        self.assertEqual(quote(text,3,MON.replace(hour=23))[0],80)

    def test_arena_first_and_later_grace(self):
        text = "每小時50元【進場後30分鐘內離場者免費，逾30分鐘未滿1小時以1小時計費，每逾1小時者，停車時數未滿半小時免費，逾半小時以上者以1小時計費】"
        for minutes, cost in [(30,0),(31,50),(60,50),(89,50),(90,100),(120,100)]:
            self.assertEqual(quote(text,minutes/60,MON)[0],cost)

    def test_window_overlap_and_midnight(self):
        text = "15元/半小時(時段08-22),5元/半小時(時段22-08)"
        for h, m, duration, expected in [(21,30,1,20),(21,45,1,25),(22,0,1,10),
                                         (23,45,1,10),(7,30,1,20),(8,0,1,30)]:
            with self.subTest(h=h,m=m):
                self.assertEqual(quote(text,duration,MON.replace(hour=h,minute=m))[0],expected)
        self.assertIsNone(quote(text,1)[0])

    def test_window_shared_daily_cap(self):
        text = "08時至19時10元/半小時,夜間19時至08時5元/半小時。當日上限80元。"
        self.assertEqual(quote(text,2,MON.replace(hour=18))[0],30)
        self.assertEqual(quote(text,6,MON.replace(hour=15))[0],80)
        self.assertEqual(quote(text,10,MON.replace(hour=15))[0],90)

    def test_window_separate_caps(self):
        text = "06:00~18:00:每半小時15元(本時段連續停放最高收費50元)。18:00~06:00:每半小時25元(本時段連續停放最高收費150元)。"
        self.assertEqual(quote(text,6,MON.replace(hour=16))[0],200)
        self.assertEqual(quote(text,8,MON.replace(hour=21))[0],150)

    def test_window_gaps_and_conflicts(self):
        for stop in ("17:00","19:00"):
            text = f"08:00-{stop}每小時30元，18:00-08:00每小時20元"
            self.assertIsNone(quote(text,4,MON.replace(hour=16))[0])

    def test_separate_daily_limits_and_24_hour_window(self):
        text = "08:00~23:00每半小時20元(當日連續停放最高收費320元)。23:00~08:00每半小時20元(當日連續停放最高收費80元)。"
        self.assertEqual(quote(text,5,MON.replace(hour=22))[0],160)
        self.assertEqual(quote(text,5,MON.replace(hour=1))[0],80)
        text = "15元/半小時(00~18時),25元/半小時(18~24時)。入場 24 小時內上限 300 元。"
        self.assertEqual(quote(text,12,MON.replace(hour=17))[0],300)

    def test_weekday_windows_to_weekend_flat_rate(self):
        text = "平日18:00~22:00:每半小時25元,22:00~翌日18:00:每半小時20元。(當日最高收費160元)假日每半小時30元(當日最高收費200元)。"
        self.assertEqual(quote(text,2,MON.replace(day=18,hour=23))[0],100)
        self.assertEqual(quote(text,2,MON.replace(hour=21))[0],90)

    def test_explicit_weekdays_and_missing_friday(self):
        text = "平日(週一~週四)15元/半小時,週六~週日及國定假日20元/半小時"
        self.assertEqual(quote(text,2,MON)[0],60)
        self.assertIsNone(quote(text,2,MON.replace(day=18))[0])
        self.assertEqual(quote(text,2,SAT)[0],80)
        self.assertEqual(quote(text,2,HOLIDAY)[0],80)
        self.assertIsNone(quote(text,2)[0])

    def test_weekday_list_and_conflicts(self):
        text = "週一至週五計次30元/6小時(當日上限60元) 週六、日及國定假日計時15元/半小時(當日上限120元)"
        self.assertEqual(quote(text,2,MON)[0],30)
        self.assertEqual(quote(text,2,SAT)[0],60)
        self.assertEqual(quote(text,2,HOLIDAY)[0],60)
        self.assertIsNone(quote("週一至週五每小時20元，週五至週日每小時40元",2,MON.replace(day=18))[0])
        self.assertEqual(quote("禮拜五到禮拜一每小時20元",2,MON)[0],40)

    def test_cross_day_without_cap(self):
        text = "週一至週四每小時30元，週五至週日每小時50元"
        self.assertEqual(quote(text,2,MON.replace(day=17,hour=23))[0],80)
        self.assertEqual(quote(text,2,MON.replace(hour=23,minute=3))[0],60)
        self.assertEqual(quote("平日每小時30元，假日每小時40元",2,MON.replace(day=18,hour=23))[0],70)

    def test_special_weekday_and_cap(self):
        text = "平日30元/時,週五至週日:第一小時30元,第二小時起70元。"
        self.assertEqual(quote(text,2,MON)[0],60)
        self.assertEqual(quote(text,2,MON.replace(day=18))[0],100)
        text = "30元/半小時，當日最高收費上限：週一至週五150元，例假日200元。"
        self.assertEqual(quote(text,5,MON)[0],150)
        self.assertEqual(quote(text,5,HOLIDAY)[0],200)

    def test_passenger_tariff_after_other_monthly_plan(self):
        text = "大型車：20元/半小時，月票：3,200元/月；一般汽車：10元/半小時，月票：1,600元/月。身障優惠"
        self.assertEqual(quote(text,2,MON)[0],40)
        self.assertEqual(quote("大車每小時90元，小車每小時30元，機車每次10元",2,MON)[0],60)
        self.assertEqual(quote("小型車計時(15元/半小時)當日最高120元，大車計時(30元/半小時)當日最高240元",6,MON)[0],120)
        self.assertIsNone(quote("大型汽車每小時80元，機車每次10元",2,MON)[0])

    def test_label_after_fee_and_special_rate(self):
        self.assertEqual(quote("每30分鐘收費30元(汽車)，每次70元(機車)",2,MON)[0],120)
        self.assertEqual(quote("會員每小時10元；一般汽車每小時40元",2,MON)[0],80)
        self.assertEqual(quote("10元/半小時(大型車輛加倍計收)",2,MON)[0],40)

    def test_car_type_filter(self):
        import car
        self.assertFalse(car.is_motorcycle_lot({"FareDescription":"小車計次30元/6小時；機車10元/日"},None))
        self.assertTrue(car.is_motorcycle_lot({"CarParkName":"大型車專用停車場"},None))
        live={"Availabilities":[{"SpaceType":2,"AvailableSpaces":60,"NumberOfSpaces":80},
                                {"SpaceType":1,"AvailableSpaces":3,"NumberOfSpaces":15}]}
        self.assertEqual(car._car_spaces(live),(15,3))
