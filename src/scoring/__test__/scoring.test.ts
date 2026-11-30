/**
 * 评分逻辑验证测试 — 确保TS与Python输出完全一致
 *
 * 运行: npx tsx src/scoring/__test__/scoring.test.ts
 */

import {
  extractSignals,
  scoreReport,
  ratingAdjustment,
  epsAdjustment,
  aggregateDaily,
} from "../scoring";
import type { ReportItem, NewsItem } from "../types";

let passed = 0;
let failed = 0;

function assert(condition: boolean, msg: string): void {
  if (condition) {
    passed++;
  } else {
    failed++;
    console.error(`  FAIL: ${msg}`);
  }
}

function assertEq<T>(actual: T, expected: T, msg: string): void {
  if (actual === expected) {
    passed++;
  } else {
    failed++;
    console.error(`  FAIL: ${msg} — expected ${expected}, got ${actual}`);
  }
}

// ── extractSignals ─────────────────────────────────────────────────────────

console.log("=== extractSignals ===");

{
  const r = extractSignals("利好政策出台，增持买入推荐，资金流入创新高");
  assertEq(r.bullish_count, 6, "bullish_count");
  assertEq(r.bearish_count, 0, "bearish_count");
  assertEq(r.sentiment, 6, "sentiment");
}

{
  const r = extractSignals("利空暴雷，减持卖出，资金流出退市");
  assertEq(r.bullish_count, 0, "bearish bullish=0");
  assertEq(r.bearish_count, 6, "bearish bearish=6");
  assertEq(r.sentiment, -6, "bearish sentiment=-6");
}

{
  const r = extractSignals("半导体芯片光模块800G数据中心");
  assert(r.sectors.includes("电子"), "电子 sector");
  assert(r.sectors.includes("通信"), "通信 sector");
  assertEq(r.sectors.length, 2, "2 sectors");
}

{
  const r = extractSignals("招商银行LPR降准降息信贷");
  assert(r.sectors.includes("银行"), "银行 sector");
}

{
  const r = extractSignals("股票代码600036和000001");
  assert(r.stock_codes.includes("600036"), "code 600036");
  assert(r.stock_codes.includes("000001"), "code 000001");
  assertEq(r.stock_codes.length, 2, "2 codes");
}

// ── ratingAdjustment ───────────────────────────────────────────────────────

console.log("=== ratingAdjustment ===");

assertEq(ratingAdjustment("买入"), 2, "买入=+2");
assertEq(ratingAdjustment("强烈推荐"), 2, "强烈推荐=+2");
assertEq(ratingAdjustment("增持"), 2, "增持=+2");
assertEq(ratingAdjustment("减持"), -2, "减持=-2");
assertEq(ratingAdjustment("卖出"), -2, "卖出=-2");
assertEq(ratingAdjustment("中性"), 0, "中性=0");
assertEq(ratingAdjustment(""), 0, "empty=0");

// ── epsAdjustment ──────────────────────────────────────────────────────────

console.log("=== epsAdjustment ===");

assertEq(epsAdjustment(31.43), 1, "eps>0 → +1");
assertEq(epsAdjustment(0.01), 1, "eps=0.01 → +1");
assertEq(epsAdjustment(0), 0, "eps=0 → 0");
assertEq(epsAdjustment(-1.5), 0, "eps<0 → 0");

// ── scoreReport ────────────────────────────────────────────────────────────

console.log("=== scoreReport ===");

{
  // 买入 + EPS正 → 2+1+2 = 5
  const item: ReportItem = {
    source: "东方财富", stock_code: "300308", title: "test",
    rating: "买入", broker: "太平洋", date: "2026-06-24",
    pdf_url: "", eps: 31.43, pe: 41.68,
    sentiment: 5, bullish_count: 2, bearish_count: 0,
    sectors: [], stock_codes: [],
  };
  assertEq(scoreReport(item), 5, "买入+eps>0: 2+1+2=5");
}

{
  // 中性 + EPS正 → 0+1+0 = 1
  const item: ReportItem = {
    source: "东方财富", stock_code: "000001", title: "test",
    rating: "中性", broker: "中信", date: "2026-06-24",
    pdf_url: "", eps: 0.5, pe: 10,
    sentiment: 1, bullish_count: 0, bearish_count: 0,
    sectors: [], stock_codes: [],
  };
  assertEq(scoreReport(item), 1, "中性+eps>0: 0+1+0=1");
}

{
  // 减持 + EPS负 → 0-2+0 = -2
  const item: ReportItem = {
    source: "东方财富", stock_code: "000001", title: "test",
    rating: "减持", broker: "中信", date: "2026-06-24",
    pdf_url: "", eps: -0.3, pe: 10,
    sentiment: -2, bullish_count: 0, bearish_count: 0,
    sectors: [], stock_codes: [],
  };
  assertEq(scoreReport(item), -2, "减持+eps<0: 0-2+0=-2");
}

{
  // 买入 + 无EPS + 多空各1 → 1-1+2+0 = 2
  const item: ReportItem = {
    source: "东方财富", stock_code: "000001", title: "test",
    rating: "买入", broker: "中信", date: "2026-06-24",
    pdf_url: "", eps: 0, pe: 10,
    sentiment: 2, bullish_count: 1, bearish_count: 1,
    sectors: [], stock_codes: [],
  };
  assertEq(scoreReport(item), 2, "买入+eps=0+bull-bear=1-1: 0+2+0=2");
}

// ── aggregateDaily ─────────────────────────────────────────────────────────

console.log("=== aggregateDaily ===");

{
  const agg = aggregateDaily([]);
  assertEq(agg.policy_total_score, 0, "empty total=0");
  assertEq(agg.policy_real_count, 0, "empty real=0");
  assertEq(agg.active_sectors, "", "empty sectors");
}

{
  const items: NewsItem[] = [
    {
      source: "央视新闻", date: "2026-06-28", title: "t1",
      sentiment: 3, bullish_count: 3, bearish_count: 0,
      sectors: ["银行"], stock_codes: [],
      classification: "confirmed_real", adjusted_score: 5,
      direction: "positive", duration_weight: 1.0, speed_weight: 0.8,
    },
    {
      source: "央视新闻", date: "2026-06-28", title: "t2",
      sentiment: -1, bullish_count: 0, bearish_count: 1,
      sectors: ["电子"], stock_codes: [],
      classification: "confirmed_real", adjusted_score: 2,
      direction: "negative", duration_weight: 0.7, speed_weight: 0.7,
    },
    {
      source: "研报聚合", date: "2026-06-28", title: "legacy report",
      sentiment: 0, bullish_count: 0, bearish_count: 0,
      sectors: ["不应进入政策行业"], stock_codes: [],
      classification: "confirmed_real", adjusted_score: 99,
      direction: "positive", duration_weight: 1.0, speed_weight: 1.0,
    },
  ];
  const agg = aggregateDaily(items);
  // total = 1*5 + (-1)*2 = 3
  assertEq(agg.policy_total_score, 3, "total=5-2=3");
  // composite = 1*5*1.0*0.8 + (-1)*2*0.7*0.7 = 4.0 - 0.98 = 3.02
  assertEq(agg.policy_composite_score, 3.02, "composite=4.0-0.98=3.02");
  assertEq(agg.policy_real_count, 2, "real=2");
  assertEq(agg.policy_fake_count, 0, "fake=0");
  assertEq(agg.policy_report_count, 1, "legacy report diagnostic=1");
  assert(agg.active_sectors.includes("银行"), "has 银行");
  assert(agg.active_sectors.includes("电子"), "has 电子");
  assert(!agg.active_sectors.includes("不应进入政策行业"), "legacy report sector excluded");
}

// ── 报告 ───────────────────────────────────────────────────────────────────

console.log("");
console.log(`Results: ${passed} passed, ${failed} failed`);
if (failed > 0) {
  process.exit(1);
} else {
  console.log("All tests passed — TS scoring matches Python logic.");
}
