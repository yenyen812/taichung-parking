"""Offline regression tests for parking rankings and map reasons."""
import unittest
from itertools import permutations

import pandas as pd

from recommendations import CRITERIA, parking_recommendations


class ParkingRecommendations(unittest.TestCase):
    def setUp(self):
        # Each of the first three lots excels on exactly one criterion.
        self.lots = pd.DataFrame({
            "CarParkID": ["near", "cheap", "spacious", "full", "dominated"],
            "距離_m": [100, 200, 200, 10, 300],
            "預估費用": [80, 40, 80, 0, 100],
        }, index=[10, 20, 30, 40, 50])
        self.forecasts = {10: 4, 20: 4, 30: 10, 40: "0", 50: 1}

    def test_six_orders_and_overlapping_reasons(self):
        winners = dict(zip(CRITERIA, (10, 20, 30)))
        for order in permutations(CRITERIA):
            with self.subTest(order=order):
                ranks, reasons = parking_recommendations(self.lots, self.forecasts, order)
                self.assertEqual(ranks, {winners[k]: n for n, k in enumerate(order, 1)})
                self.assertEqual(set(reasons), {10, 20, 30})
                self.assertIn("距離最近", reasons[10])
                self.assertIn("費用最低", reasons[20])
                self.assertIn("抵達空位最多", reasons[30])

    def test_four_first_even_when_farther_and_more_expensive(self):
        for order in permutations(CRITERIA):
            ranks, reasons = parking_recommendations(
                self.lots, {10: "3", 20: 2, 30: 0, 40: None, 50: "4"}, order)
            self.assertEqual(ranks[50], 1)
            self.assertEqual(set(ranks), {10, 20, 50})
            self.assertEqual(set(reasons), set(ranks))
            self.assertEqual(len(reasons[50]), 4)

    def test_low_availability_fallback(self):
        ranks, reasons = parking_recommendations(self.lots, {10: 1, 20: 3, 30: 0, 40: 0, 50: 0})
        self.assertEqual(set(ranks), {10, 20})
        self.assertIn("距離最近", reasons[10])
        self.assertIn("費用最低", reasons[20])

    def test_all_full(self):
        self.assertEqual(parking_recommendations(self.lots, dict.fromkeys(self.lots.index, 0)), ({}, {}))

    def test_unknown_is_not_full(self):
        ranks, reasons = parking_recommendations(self.lots, {40: "無預測資料", 30: 0})
        self.assertNotIn(40, ranks)
        self.assertEqual(reasons[40], ["距離最近", "費用最低"])

    def test_equal_metrics_and_top_three_limit(self):
        self.lots["距離_m"] = 100
        self.lots["預估費用"] = 50
        ranks, _ = parking_recommendations(self.lots, dict.fromkeys(self.lots.index, 3))
        self.assertEqual(ranks, {20: 1, 50: 2, 40: 3})

    def test_single_eligible(self):
        ranks, _ = parking_recommendations(self.lots, {10: 1, 20: 0, 30: 0, 40: 0, 50: 1})
        self.assertEqual(ranks, {10: 1})


class ChargingRecommendations(unittest.TestCase):
    def test_arrival_overrides_live(self):
        from recommendations import ev_choice
        stations = pd.DataFrame({"距離_m": [300, 50, 100], "可用充電樁": [4, 2, 0]},
                                index=[30, 10, 20])
        self.assertEqual(ev_choice(stations, pd.Series({10: "0", 20: "1", 30: "4"})), 20)
        self.assertEqual(ev_choice(stations, pd.Series({10: "1", 20: "0"})), 10)
        self.assertIsNone(ev_choice(stations, pd.Series({10: "無對應時間紀錄", 20: "0"})))
        self.assertIsNone(ev_choice(stations, pd.Series({10: "缺少歷史資料"})))


class BikeRecommendations(unittest.TestCase):
    def test_nearest_for_each_action(self):
        from recommendations import bike_choice
        stations = pd.DataFrame({"距離_m": [150, 100, 50, 30, 20, 510],
                                 "營運中": [True, True, False, True, True, True],
                                 "StationUID": list("ABCDEF")})
        rent = ["8", "1", "9", "0", "無預估", "3"]
        free = ["3", "0", "9", "0", None, "3"]
        self.assertEqual(bike_choice(stations, pd.Series(rent), 500), 1)
        self.assertEqual(bike_choice(stations, pd.Series(free), 500), 0)
        self.assertIsNone(bike_choice(stations, pd.Series(free), 100))
        stations.loc[0, "距離_m"] = 100
        self.assertEqual(bike_choice(stations, pd.Series(rent), 500), 0)


class ParkingFareRegression(unittest.TestCase):
    def test_sogo_fee_and_ranking(self):
        from car import parse_fare, estimate_cost
        for currency in ("新臺幣", "新台幣"):
            fare = parse_fare(f"汽車臨時停車每小時{currency}50元，，以半小時計算收費。")
            self.assertEqual(estimate_cost(fare, 1.5), 75)
            cost = estimate_cost(fare, 2)
            self.assertEqual(cost, 100)
            lots = pd.DataFrame({"CarParkID": ["04P1C0031C", "other"], "距離_m": [42, 200],
                                 "預估費用": [cost, 60]})
            ranks, reasons = parking_recommendations(lots, {0: 341, 1: 20})
            self.assertEqual(ranks[0], 1)
            self.assertIn("抵達空位最多", reasons[0])
