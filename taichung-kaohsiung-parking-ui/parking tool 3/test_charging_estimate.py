from datetime import datetime
import unittest

from charging_estimate import estimate


class ChargingEstimate(unittest.TestCase):
    start = datetime(2026, 12, 15, 13)

    def test_energy_duration_and_both_fees(self):
        kwh, hours, charge, park = estimate(20,80,60,11,{1},"計度/固定/10元每度","20元/半小時 當日最高180元",self.start)
        self.assertEqual((kwh,charge,park),(36,360,140))
        self.assertAlmostEqual(hours,36/11)

    def test_zero_and_incomplete(self):
        self.assertEqual(estimate(80,80,60,None,None,"","",self.start),(0,0,0,0))
        self.assertEqual(estimate(20,80,60,None,None,"8元/度","依場域公告為準",self.start),(36,None,288,None))
        with self.assertRaises(ValueError):
            estimate(81,80,60,7,{1},"","",self.start)

    def test_connector_and_time_rates(self):
        self.assertEqual(estimate(20,80,60,7,{1},"計時/每1分鐘1.14元","免費",self.start)[2],309*1.14)
        self.assertEqual(estimate(0,50,40,10,{2},"AC:計度/固定/10元每度;DC:免費","免費",self.start)[2],0)
        rates = "計度/非尖峰/00:00-14:00/6元每度,計度/尖峰/14:00-00:00/10元每度"
        self.assertEqual(estimate(0,50,40,10,{2},rates,"免費",self.start)[2],160)
        self.assertIsNone(estimate(0,50,40,10,{2},"慢充每度5元","免費",self.start)[2])

    def test_fixed_dual_tariff_with_daily_cap(self):
        rates = "計度/固定/慢充10元每度/快充15元每度"
        parking = "計時/每日/40元每小時/每日最高/240元每日"
        for mode, expected in [(1,360),(2,540)]:
            self.assertEqual(estimate(20,80,60,30,{mode},rates,parking,self.start),
                             (36,1.2,expected,80))
        self.assertEqual(estimate(20,80,60,4,{1},rates,parking,self.start)[3],240)
