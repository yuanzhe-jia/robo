import unittest

from robo_advisor.notices import analyze_notice_rows, merge_llm_notice_insights, select_focus_notice_rows, LLMNoticeInsight


class NoticeTests(unittest.TestCase):
    def test_positive_notice_generates_positive_bias_and_earnings(self):
        insights = analyze_notice_rows(
            [
                {"代码": "002415", "公告标题": "关于签订重大订单暨业绩预增的公告", "公告类型": "重大事项"},
            ]
        )
        item = insights["002415"]
        self.assertGreater(item.bias, 0)
        self.assertGreater(item.earnings_signal, 0)
        self.assertTrue(any(keyword in item.summary for keyword in ("业绩预增", "签订")))

    def test_negative_notice_generates_negative_bias(self):
        insights = analyze_notice_rows(
            [
                {"代码": "600678", "公告标题": "关于控股股东减持及风险提示的公告", "公告类型": "风险提示"},
            ]
        )
        item = insights["600678"]
        self.assertLess(item.bias, 0)
        self.assertIn("减持", item.summary)

    def test_focus_screen_selects_only_high_priority_notices(self):
        selected = select_focus_notice_rows(
            [
                {"代码": "002415", "名称": "海康威视", "公告标题": "关于签订重大订单暨业绩预增的公告", "公告类型": "重大事项", "公告日期": "2026-03-17"},
                {"代码": "002415", "名称": "海康威视", "公告标题": "关于召开股东大会的通知", "公告类型": "信息变更", "公告日期": "2026-03-17"},
                {"代码": "600678", "名称": "四川金顶", "公告标题": "关于控股股东减持及风险提示的公告", "公告类型": "风险提示", "公告日期": "2026-03-17"},
            ]
        )
        self.assertIn("002415", selected)
        self.assertIn("600678", selected)
        self.assertEqual(len(selected["002415"]), 1)

    def test_st_keyword_does_not_double_penalise(self):
        """ST is already handled by st_flag; no additional notice penalty."""
        from robo_advisor.notices import NEGATIVE_KEYWORDS
        self.assertNotIn("ST", NEGATIVE_KEYWORDS)

        insights = analyze_notice_rows(
            [{"代码": "000666", "公告标题": "关于公司股票实施其他风险警示的公告", "公告类型": "风险提示"}]
        )
        item = insights["000666"]
        self.assertLess(item.bias, 0)
        # 风险提示 (-0.20) + 风险提示 type (-0.20) = -0.40, without the -0.60 ST double-hit
        self.assertGreater(item.bias, -0.5)

    def test_merge_llm_notice_insights_prefers_llm_summary(self):
        base = analyze_notice_rows(
            [{"代码": "002415", "公告标题": "关于签订重大订单的公告", "公告类型": "重大事项"}]
        )
        merged = merge_llm_notice_insights(
            base,
            {
                "002415": LLMNoticeInsight(
                    ticker="002415",
                    bias=0.9,
                    earnings_signal=0.4,
                    summary="大订单落地",
                    confidence=0.8,
                )
            },
        )
        self.assertEqual(merged["002415"].summary, "大订单落地")
        self.assertGreater(merged["002415"].bias, base["002415"].bias)


if __name__ == "__main__":
    unittest.main()
