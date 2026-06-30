/**
 * 逐条对比：读取Python输出的300条样本，TS重新评分，逐条比对
 *
 * 运行: npx tsx src/scoring/__test__/compare_with_python.ts
 */

import { readFileSync } from "fs";
import { resolve } from "path";
import { ratingAdjustment, epsAdjustment } from "../scoring";

interface PyItem {
  stock_code: string;
  rating: string;
  eps: number;
  bullish_count: number;
  bearish_count: number;
  py_score: number;
}

const data: PyItem[] = JSON.parse(
  readFileSync(resolve(__dirname, "../../../_py_sample.json"), "utf-8")
);

let match = 0;
let mismatch = 0;

for (const item of data) {
  const base = item.bullish_count - item.bearish_count;
  const tsScore = base + ratingAdjustment(item.rating) + epsAdjustment(item.eps);

  if (tsScore === item.py_score) {
    match++;
  } else {
    mismatch++;
    console.error(
      `MISMATCH: ${item.stock_code} rating=${item.rating} eps=${item.eps} ` +
      `bull=${item.bullish_count} bear=${item.bearish_count} → py=${item.py_score} ts=${tsScore}`
    );
  }
}

console.log(`\n逐条对比: ${match}/${data.length} 匹配, ${mismatch} 不匹配`);
if (mismatch === 0) {
  console.log("TS评分逻辑与Python完全一致。");
} else {
  process.exit(1);
}
