/**
 * 交叉验证：读取研报JSON，用TS评分，输出结果与Python对比
 *
 * 运行: npx tsx src/scoring/__test__/cross_validate.ts
 */

import { readFileSync } from "fs";
import { resolve } from "path";
import { scoreReport } from "../scoring";
import type { ReportItem } from "../types";

const DATA_DIR = resolve(__dirname, "../../../data");
const reportFile = resolve(DATA_DIR, "signal/report/2026-06-29.json");

const raw = JSON.parse(readFileSync(reportFile, "utf-8"));
const items: ReportItem[] = raw.items;

// 随机抽300条（固定seed=42模拟Python random.sample）
function seededSample<T>(arr: T[], n: number, seed = 42): T[] {
  const rng = mulberry32(seed);
  const copy = [...arr];
  const result: T[] = [];
  for (let i = 0; i < n && copy.length > 0; i++) {
    const idx = Math.floor(rng() * copy.length);
    result.push(copy.splice(idx, 1)[0]);
  }
  return result;
}

function mulberry32(seed: number) {
  return () => {
    seed |= 0; seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

const sample = seededSample(items, 300);

// TS评分
const tsScores = sample.map(scoreReport);

// 输出供Python对比
const output = sample.map((item, i) => ({
  stock_code: item.stock_code,
  rating: item.rating,
  eps: item.eps,
  bullish_count: item.bullish_count,
  bearish_count: item.bearish_count,
  ts_score: tsScores[i],
}));

// 统计
const distribution = new Map<number, number>();
for (const s of tsScores) {
  distribution.set(s, (distribution.get(s) ?? 0) + 1);
}

console.log("=== TS评分分布 ===");
for (const [score, count] of [...distribution.entries()].sort((a, b) => a[0] - b[0])) {
  const pct = ((count / tsScores.length) * 100).toFixed(1);
  console.log(`  ${score >= 0 ? "+" : ""}${score}: ${count} (${pct}%)`);
}

const avg = tsScores.reduce((a, b) => a + b, 0) / tsScores.length;
const positive = tsScores.filter((s) => s > 0).length;
const neutral = tsScores.filter((s) => s === 0).length;
const negative = tsScores.filter((s) => s < 0).length;

console.log(`\n统计: avg=${avg.toFixed(2)}  正面=${positive}  中性=${neutral}  负面=${negative}`);
console.log(`总数: ${tsScores.length}`);

// 输出JSON供Python对比
const outPath = resolve(__dirname, "../../../_ts_scores.json");
const { writeFileSync } = require("fs");
writeFileSync(outPath, JSON.stringify(output, null, 2), "utf-8");
console.log(`\n已写入: ${outPath}`);
