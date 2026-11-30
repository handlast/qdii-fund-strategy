/**
 * 政策信号评分引擎 — 与Python news_pipeline.py / policy_signal.py 逻辑完全一致
 *
 * 规则评分（无LLM）：
 * - 多/空关键词计数 → sentiment
 * - 研报评级加减分
 * - EPS正向加成
 * - 行业关键词提取
 * - 每日聚合（direction修正、duration/speed权重）
 */

import type {
  ReportItem,
  NewsItem,
  DailyAggregate,
  ScoringResult,
} from "./types";

// ── 关键词词典 ─────────────────────────────────────────────────────────────

const BULLISH_KEYWORDS: readonly string[] = [
  "利好", "超预期", "上调", "增持", "买入", "推荐", "强烈推荐",
  "增长", "盈利改善", "业绩翻倍", "景气", "复苏", "放量", "突破",
  "创新高", "资金流入", "北向买入", "主力加仓",
];

const BEARISH_KEYWORDS: readonly string[] = [
  "利空", "低于预期", "下调", "减持", "卖出", "回避", "暴雷",
  "亏损", "违约", "债务", "处罚", "反垄断", "调查", "造假",
  "退市", "跌停", "资金流出", "北向卖出", "主力减仓",
];

const SECTOR_KEYWORDS: Readonly<Record<string, readonly string[]>> = {
  农林牧渔: ["农业", "种植", "养殖", "畜牧", "饲料", "种子", "农药", "化肥", "猪", "鸡", "水产", "牧原", "温氏", "新希望"],
  基础化工: ["化工", "化学", "化纤", "塑料", "橡胶", "氟化工", "钛白粉", "MDI", "PVC", "纯碱", "万华", "恒力", "荣盛"],
  钢铁: ["钢铁", "钢材", "螺纹", "铁矿", "特钢", "粗钢", "宝钢", "鞍钢"],
  有色金属: ["有色", "铜", "铝", "锌", "镍", "黄金", "白银", "稀土", "锂", "钴", "锡", "钨", "钼", "紫金", "洛阳钼业", "天齐锂业"],
  电子: ["半导体", "芯片", "集成电路", "面板", "LED", "消费电子", "PCB", "被动元件", "光模块", "光通信", "SiPh", "硅光", "封测", "存储", "DRAM", "NAND", "立讯精密", "歌尔股份", "舜宇光学", "iPhone", "Apple", "chip", "semiconductor"],
  汽车: ["汽车", "新能源车", "电动车", "充电桩", "智能驾驶", "车联网", "自动驾驶", "ADAS", "电池", "比亚迪", "特斯拉", "蔚来", "小鹏", "理想"],
  家用电器: ["家电", "空调", "冰箱", "洗衣机", "电视", "小家电", "扫地机器人", "美的", "格力", "海尔"],
  食品饮料: ["食品", "饮料", "白酒", "啤酒", "乳制品", "调味品", "预制菜", "餐饮", "茅台", "五粮液", "伊利"],
  纺织服饰: ["纺织", "服装", "服饰", "鞋帽"],
  轻工制造: ["造纸", "包装", "家具", "文具"],
  医药生物: ["医药", "生物", "制药", "创新药", "疫苗", "器械", "CXO", "中药", "诊断", "GLP-1", "减肥药", "ADC", "细胞治疗", "恒瑞", "药明", "迈瑞"],
  公用事业: ["电力", "水务", "燃气", "供暖", "垃圾处理", "核电", "水电", "火电", "长江电力"],
  交通运输: ["航运", "航空", "快递", "物流", "港口", "铁路", "公路", "集运", "油运", "顺丰", "中远海控"],
  房地产: ["房地产", "地产", "楼市", "房价", "公积金", "保障房", "住建", "商品房", "二手房", "万科", "保利", "碧桂园"],
  商贸零售: ["零售", "电商", "超市", "百货", "免税", "消费", "永辉", "苏宁", "京东", "拼多多"],
  社会服务: ["旅游", "酒店", "餐饮", "教育", "体育", "携程", "美团"],
  银行: ["银行", "存款", "贷款", "LPR", "降准", "降息", "信贷", "招商银行", "工商银行", "建设银行"],
  非银金融: ["保险", "证券", "券商", "基金", "信托", "期货", "金融", "中信证券", "东方财富", "中国平安", "earnings", "revenue", "profit", "margin", "growth", "outlook", "upgrade", "downgrade"],
  建筑材料: ["水泥", "玻璃", "陶瓷", "建材", "海螺水泥"],
  建筑装饰: ["建筑", "装饰", "装修", "基建", "工程"],
  电力设备: ["光伏", "风电", "储能", "电池", "逆变器", "变压器", "组件", "硅片", "隆基", "通威", "阳光电源", "宁德时代"],
  机械设备: ["机械", "工程机械", "自动化", "机器人", "数控", "工业母机", "三一重工", "中联重科"],
  国防军工: ["军工", "国防", "航天", "导弹", "航空", "武器", "卫星", "雷达", "中航", "航发"],
  计算机: ["AI", "人工智能", "云计算", "软件", "互联网", "算力", "大数据", "网络安全", "SaaS", "ERP", "信创", "用友", "金蝶", "中际旭创", "新易盛", "GPU", "CPU", "server", "data center"],
  传媒: ["传媒", "游戏", "影视", "广告", "出版", "IP", "短视频", "腾讯", "网易", "字节"],
  通信: ["5G", "通信", "光纤", "运营商", "物联网", "光模块", "800G", "1.6T", "数据中心", "IDC", "交换机", "路由器", "scale-up", "scale-out", "中际旭创", "新易盛", "天孚通信", "中兴", "optical", "pluggable", "transceiver"],
  煤炭: ["煤炭", "焦煤", "焦炭", "动力煤", "中国神华"],
  石油石化: ["石油", "原油", "石化", "天然气", "炼化", "中石油", "中石化", "中海油"],
  环保: ["环保", "环境", "污水", "固废", "碳中和", "碳达峰", "CCUS"],
  美容护理: ["美容", "化妆品", "医美", "护肤", "珀莱雅", "华熙生物"],
};

// ── 研报评级评分 ───────────────────────────────────────────────────────────

const RATING_POSITIVE = new Set(["买入", "强烈推荐", "增持"]);
const RATING_NEGATIVE = new Set(["减持", "卖出"]);

/**
 * 研报评级 → 数值调整
 * Python: +2 for 买入/强烈推荐/增持, -2 for 减持/卖出
 */
export function ratingAdjustment(rating: string): number {
  if (RATING_POSITIVE.has(rating)) return 2;
  if (RATING_NEGATIVE.has(rating)) return -2;
  return 0;
}

/**
 * 研报EPS → 数值调整
 * Python: +1 if eps > 0
 */
export function epsAdjustment(eps: number): number {
  return eps > 0 ? 1 : 0;
}

// ── 信号提取 ───────────────────────────────────────────────────────────────

const STOCK_CODE_RE = /[036]\d{5}/g;

/**
 * 从文本提取结构化信号（多/空计数、行业、股票代码）
 * 与Python _extract_signals() 完全一致
 */
export function extractSignals(text: string): ScoringResult {
  let bullish = 0;
  for (const k of BULLISH_KEYWORDS) {
    if (text.includes(k)) bullish++;
  }
  let bearish = 0;
  for (const k of BEARISH_KEYWORDS) {
    if (text.includes(k)) bearish++;
  }

  const sectors: string[] = [];
  for (const [sector, keywords] of Object.entries(SECTOR_KEYWORDS)) {
    if (keywords.some((k) => text.includes(k))) {
      sectors.push(sector);
    }
  }

  const codes = [...new Set(text.match(STOCK_CODE_RE) ?? [])];

  return {
    sentiment: bullish - bearish,
    bullish_count: bullish,
    bearish_count: bearish,
    sectors,
    stock_codes: codes,
  };
}

/**
 * 研报评分：sentiment原始 + 评级调整 + EPS调整
 * Python逻辑：(bullish_count - bearish_count) + rating_adj + eps_adj
 */
export function scoreReport(item: ReportItem): number {
  const base = item.bullish_count - item.bearish_count;
  const ratingAdj = ratingAdjustment(item.rating);
  const epsAdj = epsAdjustment(item.eps);
  return base + ratingAdj + epsAdj;
}

// ── 每日聚合 ───────────────────────────────────────────────────────────────

/**
 * direction修正系数
 * Python: negative → -1.0, 其他 → 1.0
 */
function dirMult(item: NewsItem): number {
  return item.direction === "negative" ? -1.0 : 1.0;
}

/**
 * 将一天的政策新闻聚合为数值因子
 * 与Python aggregate_daily() 完全一致
 */
export function aggregateDaily(items: NewsItem[]): DailyAggregate {
  if (items.length === 0) {
    return {
      policy_total_score: 0,
      policy_composite_score: 0,
      policy_real_count: 0,
      policy_fake_count: 0,
      policy_report_count: 0,
      active_sectors: "",
    };
  }

  // 旧文件可能含有研报伪政策项；研报因子在独立链路中计算。
  const policyItems = items.filter((it) => it.source !== "研报聚合");
  const real = policyItems.filter((it) => it.classification === "confirmed_real");
  const fake = policyItems.filter((it) => it.classification === "confirmed_fake");
  const reportItems = items.filter((it) => it.source === "研报聚合");

  const sectors = new Set<string>();
  for (const it of real) {
    for (const s of it.sectors) sectors.add(s);
  }

  const totalScore = real.reduce(
    (sum, it) => sum + dirMult(it) * (it.adjusted_score ?? 0),
    0
  );

  const composite = real.reduce(
    (sum, it) =>
      sum +
      dirMult(it) *
        (it.adjusted_score ?? 0) *
        (it.duration_weight ?? 0.7) *
        (it.speed_weight ?? 0.7),
    0
  );

  return {
    policy_total_score: round2(totalScore),
    policy_composite_score: round2(composite),
    policy_real_count: real.length,
    policy_fake_count: fake.length,
    policy_report_count: reportItems.length,
    active_sectors: [...sectors].sort().join("|"),
  };
}

// ── 工具函数 ───────────────────────────────────────────────────────────────

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}
