from __future__ import annotations

import inspect
from datetime import date
from decimal import Decimal

import pytest

from scripts import run_b2_global_v1_2 as cli

TODAY = date(2026, 12, 17)


def _quotes(codes):
    return {
        code: (f"ETF{code}", TODAY, Decimal("10"), Decimal("9"), Decimal("8"), Decimal("12"))
        for code in codes
    }


def _zero_holdings(profile):
    return dict.fromkeys(cli.PROFILES[profile], 0)


def test_profiles_sum_to_one_and_role_groups_are_exact():
    for profile, weights in cli.PROFILES.items():
        assert sum(weights.values()) == Decimal("1")
        groups = cli.group_weight_percentages(weights)
        assert set(groups) == {
            "A 股宽基",
            "红利低波",
            "美股 QDII",
            "国债",
            "黄金",
        }
        if profile == "upgrade_a1":
            assert groups["A 股宽基"] == pytest.approx(30.0)
            assert groups["红利低波"] == pytest.approx(30.0)
            assert groups["美股 QDII"] == pytest.approx(0.0)
            assert groups["国债"] == pytest.approx(30.0)
            assert groups["黄金"] == pytest.approx(10.0)
        else:
            assert groups["A 股宽基"] == pytest.approx(25.0)
            assert groups["红利低波"] == pytest.approx(20.0)
            assert groups["美股 QDII"] == pytest.approx(15.0)
            assert groups["国债"] == pytest.approx(30.0)
            assert groups["黄金"] == pytest.approx(10.0)
    assert sum(groups.values()) == pytest.approx(100.0)


@pytest.mark.parametrize("premium", [1.0, 1.2, None])
@pytest.mark.parametrize("fallback", ["512890", "511010"])
def test_qdii_premium_guard_blocks_new_buy_and_redirects_fallback(premium, fallback):
    profile = "upgrade_b"
    codes = cli.PROFILES[profile]
    result = cli.plan(
        "1000000",
        _zero_holdings(profile),
        _quotes(codes),
        TODAY,
        profile=profile,
        qdii_premium_pct=premium,
        max_qdii_premium_pct=1.0,
        qdii_fallback_code=fallback,
        tranche_ratio=1.0,
    )
    assert result["qdii_guard"]["blocked"] is True
    assert result["qdii_guard"]["adjusted"] is True
    assert result["qdii_guard"]["redirected_buy_weight"] == pytest.approx(0.15)
    assert not any(
        order["side"] == "买入" and order["code"] == "513500"
        for order in result["orders"]
    )
    assert result["cash"] >= 0
    assert result["actual_weight_percent"]["513500"] == pytest.approx(0, abs=0.11)
    assert result["group_summary"]["美股 QDII"]["actual_pct"] == pytest.approx(
        0, abs=0.11
    )
    allowed = cli.plan(
        "1000000",
        _zero_holdings(profile),
        _quotes(codes),
        TODAY,
        profile=profile,
        qdii_premium_pct=0.5,
        max_qdii_premium_pct=1.0,
        qdii_fallback_code=fallback,
        tranche_ratio=1.0,
    )
    assert (
        result["actual_weight_percent"][fallback]
        > allowed["actual_weight_percent"][fallback] + 14.0
    )


def test_under_threshold_manual_premium_allows_qdii_buy():
    profile = "upgrade_b"
    result = cli.plan(
        "1000000",
        _zero_holdings(profile),
        _quotes(cli.PROFILES[profile]),
        TODAY,
        profile=profile,
        qdii_premium_pct=0.99,
        tranche_ratio=1.0,
    )
    assert result["qdii_guard"]["blocked"] is False
    assert any(
        order["side"] == "买入" and order["code"] == "513500"
        for order in result["orders"]
    )


def test_blocked_overweight_qdii_may_still_be_sold():
    profile = "upgrade_b"
    weights = cli.PROFILES[profile]
    holdings = {
        code: int(Decimal("1000000") * weight / Decimal("10"))
        for code, weight in weights.items()
    }
    holdings["513500"] = 30_000
    result = cli.plan(
        0,
        holdings,
        _quotes(weights),
        TODAY,
        profile=profile,
        qdii_premium_pct=None,
        tranche_ratio=1.0,
    )
    assert result["qdii_guard"]["blocked"] is True
    assert result["qdii_guard"]["adjusted"] is False
    qdii_orders = [order for order in result["orders"] if order["code"] == "513500"]
    assert qdii_orders and qdii_orders[0]["side"] == "卖出"
    assert result["cash"] >= 0


def test_tranche_and_deadband_keep_whole_lots_and_nonnegative_cash():
    profile = "upgrade_a1"
    codes = cli.PROFILES[profile]
    holdings = _zero_holdings(profile)
    holdings["510300"] = 20_000
    full = cli.plan(
        "100000",
        holdings,
        _quotes(codes),
        TODAY,
        profile=profile,
        tranche_ratio=1.0,
        deadband_pct=0.0,
    )
    half = cli.plan(
        "100000",
        holdings,
        _quotes(codes),
        TODAY,
        profile=profile,
        tranche_ratio=0.5,
        deadband_pct=0.03,
    )
    assert all(order["shares"] % 100 == 0 for order in half["orders"])
    assert half["cash"] >= 0
    for order in half["orders"]:
        assert (
            order["shares"]
            <= max(
                (
                    full_order["shares"]
                    for full_order in full["orders"]
                    if full_order["code"] == order["code"]
                ),
                default=0,
            )
        )

    near_target = {
        code: int(Decimal("1000000") * weight / Decimal("10"))
        for code, weight in codes.items()
    }
    unchanged = cli.plan(
        0,
        near_target,
        _quotes(codes),
        TODAY,
        profile=profile,
        tranche_ratio=1.0,
        deadband_pct=0.03,
    )
    assert unchanged["orders"] == []
    assert unchanged["cash"] == 0


def test_decimal_fee_rounding_and_no_external_curl_dependency():
    assert cli._rounded_fee(Decimal("10000")) == Decimal("5.00")
    assert cli._rounded_fee(Decimal("12345.67")) == Decimal("6.17")
    assert isinstance(cli._rounded_fee(Decimal("12345")), Decimal)
    source = inspect.getsource(cli)
    assert "curl.exe" not in source
    assert "subprocess" not in source
    assert "urllib.request.urlopen" in source


def test_quote_transport_is_offline_testable_with_urllib_only(monkeypatch):
    codes = tuple(cli.PROFILES["upgrade_a1"])
    lines = []
    for code in codes:
        fields = ["0"] * 49
        fields[1] = f"ETF{code}"
        fields[2] = code
        fields[3:5] = ["10", "9"]
        fields[30] = "20261217150000"
        fields[47:49] = ["8", "12"]
        lines.append(f'v_sh{code}="{"~".join(fields)}";')
    body = "\n".join(lines).encode("gb18030")
    requested_urls = []

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, size):
            assert size > len(body)
            return body

    def fake_urlopen(url, timeout):
        requested_urls.append((url, timeout))
        return FakeResponse()

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    quotes, quote_date = cli.fetch_quotes(codes)
    assert quote_date == TODAY
    assert set(quotes) == set(codes)
    assert all(quote[2] == Decimal("10") for quote in quotes.values())
    assert requested_urls[0][0] == (
        "https://qt.gtimg.cn/q=" + ",".join("sh" + code for code in codes)
    )


def test_render_markdown_shows_guard_and_all_roles():
    profile = "upgrade_b"
    result = cli.plan(
        "100000",
        _zero_holdings(profile),
        _quotes(cli.PROFILES[profile]),
        TODAY,
        qdii_premium_pct=1.0,
        tranche_ratio=0.5,
    )
    markdown = cli.render_markdown(result)
    assert "research_only=true" in markdown
    assert "gate_unlock=false" in markdown
    assert "513500 溢价率 1.0% >= 门槛 1.0%" in markdown
    for role in cli.ROLE_GROUPS:
        assert f"|{role}|" in markdown
