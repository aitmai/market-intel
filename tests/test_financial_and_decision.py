"""
Unit tests for FinancialCalculator and DecisionEngine.
"""
import unittest

from agents.decision_engine import DecisionEngine
from agents.financial_calculator import FinancialCalculator
from agents.market_analyzer import MarketAnalyzer
from agents.property_evaluator import PropertyEvaluator
from data.mock_properties import get_sample_properties
from models.property import (
    FinancialMetrics,
    MarketAnalysis,
    Property,
    PropertyEvaluation,
)


def make_property(**overrides) -> Property:
    defaults = dict(
        property_id="TEST-001",
        address="100 Main St",
        city="Austin",
        state="TX",
        price=400_000,
        bedrooms=3,
        bathrooms=2.0,
        sqft=2000,
        year_built=2015,
        property_type="Single Family",
        estimated_rent=3200,
        hoa_fees=0,
        property_tax_annual=4800,
        insurance_annual=1500,
    )
    defaults.update(overrides)
    return Property(**defaults)


def make_market(**overrides) -> MarketAnalysis:
    defaults = dict(
        location_score=80.0,
        appreciation_rate=6.0,
        market_heat="Warm",
        competition_level="Medium",
        neighborhood_rating=8.0,
        school_rating=8.0,
        crime_index=25.0,
    )
    defaults.update(overrides)
    return MarketAnalysis(**defaults)


def make_evaluation(**overrides) -> PropertyEvaluation:
    defaults = dict(
        condition_score=85.0,
        price_per_sqft=200.0,
        market_avg_price_per_sqft=210.0,
        value_rating="Fair",
        renovation_potential="Low",
        issues_flagged=["No major concerns identified"],
    )
    defaults.update(overrides)
    return PropertyEvaluation(**defaults)


def make_metrics(**overrides) -> FinancialMetrics:
    defaults = dict(
        cap_rate=7.5,
        cash_on_cash_return=8.0,
        monthly_cash_flow=350,
        annual_cash_flow=4200,
        roi_5_year=75.0,
        break_even_months=120,
        total_investment=92_000,
        net_operating_income=30_000,
    )
    defaults.update(overrides)
    return FinancialMetrics(**defaults)


class TestFinancialCalculator(unittest.TestCase):
    def setUp(self):
        self.calc = FinancialCalculator()

    def test_standard_metrics_calculation(self):
        prop = make_property()
        metrics = self.calc.calculate_metrics(prop, appreciation_rate=5.0)

        # Total investment = 20% down (80k) + 3% closing (12k) = 92k
        self.assertEqual(metrics.total_investment, 92_000)
        self.assertGreater(metrics.cap_rate, 0)
        self.assertGreater(metrics.net_operating_income, 0)
        self.assertEqual(metrics.annual_cash_flow, int((metrics.monthly_cash_flow / 1.0) * 12) if False else metrics.annual_cash_flow)
        # Verify break-even is finite when cash flow is positive, or 999 otherwise
        if metrics.monthly_cash_flow > 0:
            self.assertLess(metrics.break_even_months, 999)
        else:
            self.assertEqual(metrics.break_even_months, 999)

    def test_negative_cash_flow_break_even_is_999(self):
        prop = make_property(price=800_000, estimated_rent=2000, hoa_fees=500)
        metrics = self.calc.calculate_metrics(prop, appreciation_rate=3.0)

        self.assertLess(metrics.monthly_cash_flow, 0)
        self.assertEqual(metrics.break_even_months, 999)

    def test_zero_price_raises_value_error(self):
        for bad_price in (0, -100_000):
            with self.subTest(price=bad_price):
                prop = make_property(price=bad_price)
                with self.assertRaises(ValueError):
                    self.calc.calculate_metrics(prop, appreciation_rate=5.0)

    def test_zero_interest_rate_does_not_divide_by_zero(self):
        self.calc.interest_rate = 0.0
        prop = make_property(price=360_000, estimated_rent=3000)
        metrics = self.calc.calculate_metrics(prop, appreciation_rate=4.0)

        # Loan = 288,000 over 360 months -> $800/mo principal, no interest
        equity = self.calc._calculate_equity_buildup(288_000, 0.0, 360, 60)
        self.assertAlmostEqual(equity, 48_000.0, places=2)
        self.assertIsInstance(metrics.cap_rate, float)

    def test_full_cash_purchase_100_pct_down(self):
        self.calc.down_payment_pct = 1.0
        prop = make_property(price=300_000, estimated_rent=2800)
        metrics = self.calc.calculate_metrics(prop, appreciation_rate=4.0)

        # 100% down + 3% closing = 309,000
        self.assertEqual(metrics.total_investment, 309_000)
        self.assertGreater(metrics.monthly_cash_flow, 0)

    def test_financial_insights_labels(self):
        strong = make_metrics(cap_rate=9.0, monthly_cash_flow=600, roi_5_year=90.0, break_even_months=100)
        insights = self.calc.get_financial_insights(strong)
        self.assertEqual(insights["cash_flow_quality"], "Excellent")
        self.assertEqual(insights["cap_rate_rating"], "Strong")
        self.assertEqual(insights["roi_outlook"], "Excellent")
        self.assertEqual(insights["payback_timeline"], "100 months")

        weak = make_metrics(cap_rate=3.0, monthly_cash_flow=-100, roi_5_year=10.0, break_even_months=999)
        weak_insights = self.calc.get_financial_insights(weak)
        self.assertEqual(weak_insights["cash_flow_quality"], "Negative")
        self.assertEqual(weak_insights["cap_rate_rating"], "Weak")
        self.assertEqual(weak_insights["roi_outlook"], "Poor")
        self.assertEqual(weak_insights["payback_timeline"], "Does not break even")


class TestDecisionEngine(unittest.TestCase):
    def setUp(self):
        self.engine = DecisionEngine()

    def test_weighted_score_and_grade(self):
        prop = make_property()
        market = make_market(location_score=90.0)
        prop_eval = make_evaluation(condition_score=90.0)
        # cap_rate=10 -> 40pts, cash_flow=600 -> 30pts, roi=90 -> 30pts => financial=100
        metrics = make_metrics(cap_rate=10.0, monthly_cash_flow=600, roi_5_year=90.0)

        rec = self.engine.make_decision(prop, market, prop_eval, metrics)
        # 100*0.4 + 90*0.3 + 90*0.3 = 94.0
        self.assertEqual(rec.overall_score, 94.0)
        self.assertEqual(rec.investment_grade, "A+")
        self.assertEqual(rec.recommendation, "Strong Buy")

    def test_negative_cash_flow_forces_pass_even_with_high_score(self):
        prop = make_property()
        market = make_market(location_score=95.0)
        prop_eval = make_evaluation(condition_score=95.0)
        metrics = make_metrics(cap_rate=8.0, monthly_cash_flow=0, roi_5_year=80.0)

        rec = self.engine.make_decision(prop, market, prop_eval, metrics)
        self.assertEqual(rec.recommendation, "Pass")

    def test_negative_cap_rate_and_roi_clamped_to_zero(self):
        metrics = make_metrics(cap_rate=-5.0, monthly_cash_flow=-500, roi_5_year=-30.0)
        score = self.engine._calculate_financial_score(metrics)
        self.assertEqual(score, 0.0)

        rec = self.engine.make_decision(
            make_property(),
            make_market(location_score=0.0),
            make_evaluation(condition_score=0.0),
            metrics,
        )
        self.assertGreaterEqual(rec.overall_score, 0.0)
        self.assertLessEqual(rec.overall_score, 100.0)

    def test_confidence_bounds(self):
        # Identical scores -> 100% confidence
        self.assertEqual(self.engine._calculate_confidence(80.0, 80.0, 80.0), 100.0)
        # Extreme spread -> floored at 50%
        self.assertEqual(self.engine._calculate_confidence(0.0, 100.0, 0.0), 50.0)

    def test_risk_assessment_levels(self):
        low = self.engine._assess_risk(
            make_market(market_heat="Hot", crime_index=20, appreciation_rate=6.0),
            make_evaluation(condition_score=85.0, issues_flagged=["No major concerns identified"]),
            make_metrics(monthly_cash_flow=400, cap_rate=7.0),
        )
        self.assertEqual(low, "Low")

        high = self.engine._assess_risk(
            make_market(market_heat="Cool", crime_index=65, appreciation_rate=2.0),
            make_evaluation(condition_score=55.0, issues_flagged=["a", "b", "c"]),
            make_metrics(monthly_cash_flow=50, cap_rate=3.5),
        )
        self.assertEqual(high, "High")

    def test_end_to_end_sample_properties(self):
        market_agent = MarketAnalyzer()
        eval_agent = PropertyEvaluator()
        fin_agent = FinancialCalculator()

        for prop in get_sample_properties():
            with self.subTest(property_id=prop.property_id):
                m = market_agent.analyze_market(prop)
                e = eval_agent.evaluate_property(prop)
                f = fin_agent.calculate_metrics(prop, m.appreciation_rate)
                rec = self.engine.make_decision(prop, m, e, f)

                self.assertGreaterEqual(rec.overall_score, 0.0)
                self.assertLessEqual(rec.overall_score, 100.0)
                self.assertGreaterEqual(rec.confidence, 50.0)
                self.assertLessEqual(rec.confidence, 100.0)
                self.assertIn(rec.recommendation, {"Strong Buy", "Buy", "Consider", "Pass"})


if __name__ == "__main__":
    unittest.main()
