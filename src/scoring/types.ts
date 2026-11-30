/** 研报/新闻评分相关类型定义 */

export interface ReportItem {
  source: string;
  stock_code: string;
  title: string;
  rating: string;
  broker: string;
  date: string;
  pdf_url: string;
  eps: number;
  pe: number;
  sentiment: number;
  bullish_count: number;
  bearish_count: number;
  sectors: string[];
  stock_codes: string[];
  processing_log?: ProcessingLogEntry[];
}

export interface ProcessingLogEntry {
  pipeline: string;
  steps: string[];
  at: string;
}

export interface NewsItem {
  source: string;
  date: string;
  title: string;
  content?: string;
  sentiment: number;
  bullish_count: number;
  bearish_count: number;
  sectors: string[];
  stock_codes: string[];
  classification?: string;
  adjusted_score?: number;
  direction?: "positive" | "negative";
  duration_weight?: number;
  speed_weight?: number;
}

export interface DailyAggregate {
  policy_total_score: number;
  policy_composite_score: number;
  policy_real_count: number;
  policy_fake_count: number;
  /** Legacy mixed-file diagnostic only; never part of policy scores. */
  policy_report_count: number;
  active_sectors: string;
  policy_subsidy_hits?: number;
  policy_tax_hits?: number;
  policy_bond_hits?: number;
  policy_soe_hits?: number;
  policy_political_hits?: number;
}

export interface ScoringResult {
  sentiment: number;
  bullish_count: number;
  bearish_count: number;
  sectors: string[];
  stock_codes: string[];
}
