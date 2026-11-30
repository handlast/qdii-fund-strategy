"""全行业 -> 纯暴露基金池 构建 v1（研究级）。

方法：为 THS 90 行业逐一配置名称关键词 + 排除词（复用农业/汽车框架），
从本地净值库 data/historical/nav + data/fund_names.json 解析基金池：
- 全局排除（EXCLUDED_FUND_KEYWORDS，移除"黄金"以允许黄金股主题池）；
- 份额去重（normalize_share_class_name，保留净值行数最多者）；
- 池为空 = 该行业无可投基金（IC/回测跳过）。
输出: data/research/industry_fund_pool.json
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.research_tfr_a_share_sector_policy import (  # noqa: E402
    EXCLUDED_FUND_KEYWORDS,
    NAV_DIR,
    count_csv_rows,
    load_fund_names,
    normalize_share_class_name,
)

OUT_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
MIN_NAV_ROWS = 250

# 全局排除（黄金主题权益基金允许入池，故剔除"黄金"）
GLOBAL_EXCLUDE = tuple(k for k in EXCLUDED_FUND_KEYWORDS if k != "黄金")

# THS 行业 -> 基金名称关键词。空 kw 表示该行业无可投基金主题。
INDUSTRY_POOL_MAP: dict[str, dict] = {
    # 农业（种植/养殖/农产品加工 共用农业产业链池）
    "881101": {"kw": ["农业", "养殖", "畜牧", "粮食", "农牧", "种业", "种植", "乡村振兴"], "exclude": ["港股", "香港", "沪港深"]},
    "881102": {"kw": ["农业", "养殖", "畜牧", "粮食", "农牧", "种业", "种植", "乡村振兴"], "exclude": ["港股", "香港", "沪港深"]},
    "881103": {"kw": ["农业", "养殖", "畜牧", "粮食", "农牧", "种业", "种植", "乡村振兴"], "exclude": ["港股", "香港", "沪港深"]},
    # 资源
    "881105": {"kw": ["煤炭"], "exclude": []},
    "881107": {"kw": ["石油", "油气", "天然气"], "exclude": ["标普", "道琼斯"]},
    "881108": {"kw": ["化工", "化学"], "exclude": []},
    "881109": {"kw": ["化工", "化学"], "exclude": []},
    "881112": {"kw": ["钢铁"], "exclude": []},
    "881114": {"kw": ["新材料", "稀有金属", "稀土"], "exclude": []},
    "881167": {"kw": ["建材", "水泥", "玻璃"], "exclude": []},
    "881168": {"kw": ["有色", "金属"], "exclude": []},
    "881169": {"kw": ["黄金股", "贵金属", "黄金产业"], "exclude": []},
    "881170": {"kw": ["稀有金属", "稀土"], "exclude": []},
    "881180": {"kw": ["石油", "油气"], "exclude": ["标普", "道琼斯"]},
    "881263": {"kw": ["化工", "化学", "化肥", "农化", "农药"], "exclude": []},
    "881264": {"kw": ["化工", "化学", "化纤"], "exclude": []},
    "881265": {"kw": ["化工", "化学", "塑料"], "exclude": []},
    "881266": {"kw": ["化工", "化学", "橡胶", "轮胎"], "exclude": []},
    "881267": {"kw": ["有色", "稀有金属", "金属", "锂"], "exclude": []},
    # 电力设备
    "881278": {"kw": ["电网", "电力设备"], "exclude": []},
    "881279": {"kw": ["光伏"], "exclude": []},
    "881280": {"kw": ["风电"], "exclude": []},
    "881281": {"kw": ["电池", "储能", "新能源车", "锂"], "exclude": []},
    "881282": {"kw": ["储能", "电源设备"], "exclude": []},
    # 机械
    "881117": {"kw": ["机器人", "智能制造", "通用设备", "工业母机"], "exclude": []},
    "881118": {"kw": ["装备", "专用设备"], "exclude": []},
    "881171": {"kw": ["机器人", "智能制造", "自动化"], "exclude": []},
    "881268": {"kw": ["工程机械", "机械"], "exclude": []},
    # 电子
    "881121": {"kw": ["半导体", "芯片", "集成电路"], "exclude": []},
    "881122": {"kw": ["电子", "光学", "光电", "消费电子"], "exclude": ["沪港深", "港股", "香港"]},
    "881123": {"kw": ["电子", "光学", "光电", "消费电子"], "exclude": ["沪港深", "港股", "香港"]},
    "881124": {"kw": ["电子", "光学", "光电", "消费电子"], "exclude": ["沪港深", "港股", "香港"]},
    "881270": {"kw": ["电子", "光学", "光电", "消费电子"], "exclude": ["沪港深", "港股", "香港"]},
    # 计算机 / 通信
    "881130": {"kw": ["计算机", "软件", "云计算", "大数据", "人工智能", "信创"], "exclude": ["建信", "百发", "安信", "申万菱信", "创金合信", "长信", "沪港深"]},
    "881271": {"kw": ["计算机", "软件", "云计算", "大数据", "人工智能", "信创"], "exclude": ["建信", "百发", "安信", "申万菱信", "创金合信", "长信", "沪港深"]},
    "881272": {"kw": ["计算机", "软件", "云计算", "大数据", "人工智能", "信创"], "exclude": ["建信", "百发", "安信", "申万菱信", "创金合信", "长信", "沪港深"]},
    "881129": {"kw": ["通信", "5G"], "exclude": []},
    "881162": {"kw": ["通信", "5G"], "exclude": []},
    # 传媒
    "881164": {"kw": ["传媒", "影视", "游戏", "动漫", "文化"], "exclude": []},
    "881274": {"kw": ["影视", "传媒", "文化"], "exclude": []},
    "881275": {"kw": ["游戏", "动漫", "传媒"], "exclude": []},
    # 军工
    "881166": {"kw": ["军工", "国防", "航天"], "exclude": []},
    "881276": {"kw": ["军工", "国防", "航天"], "exclude": []},
    # 汽车（排除新能源车，避免电池暴露混入）
    "881125": {"kw": ["汽车", "汽配", "智能汽车"], "exclude": ["新能源", "氢能"]},
    "881126": {"kw": ["汽车", "汽配", "智能汽车"], "exclude": ["新能源", "氢能"]},
    "881128": {"kw": ["汽车", "汽配", "智能汽车"], "exclude": ["新能源", "氢能"]},
    # 家电 / 家居
    "881131": {"kw": ["家电", "家用电器"], "exclude": []},
    "881132": {"kw": ["家电", "家用电器"], "exclude": []},
    "881173": {"kw": ["家电", "家用电器"], "exclude": []},
    "881174": {"kw": ["家电", "家用电器"], "exclude": []},
    "881139": {"kw": ["家居"], "exclude": []},
    # 食品饮料
    "881133": {"kw": ["酒", "饮料", "食品饮料"], "exclude": []},
    "881134": {"kw": ["食品", "食品饮料", "酒", "饮料"], "exclude": []},
    "881273": {"kw": ["酒", "白酒", "食品饮料"], "exclude": []},
    # 医药（六细分行业共用医药池）
    "881140": {"kw": ["医药", "医疗", "中药", "创新药", "制药"], "exclude": []},
    "881141": {"kw": ["医药", "医疗", "中药", "创新药", "制药"], "exclude": []},
    "881142": {"kw": ["医药", "医疗", "中药", "创新药", "制药"], "exclude": []},
    "881143": {"kw": ["医药", "医疗", "中药", "创新药", "制药"], "exclude": []},
    "881144": {"kw": ["医药", "医疗", "中药", "创新药", "制药"], "exclude": []},
    "881175": {"kw": ["医药", "医疗", "中药", "创新药", "制药"], "exclude": []},
    # 金融
    "881155": {"kw": ["银行"], "exclude": ["农银行业", "香港", "港股"]},
    "881156": {"kw": ["保险"], "exclude": []},
    "881157": {"kw": ["证券"], "exclude": ["中银证券"]},
    # 地产 / 建筑 / 电力
    "881153": {"kw": ["房地产", "地产"], "exclude": ["美国", "QDII"]},
    "881115": {"kw": ["建材", "水泥", "玻璃"], "exclude": []},
    "881116": {"kw": ["基建", "建筑", "装饰"], "exclude": ["能源"]},
    "881145": {"kw": ["电力", "绿色电力", "公用事业"], "exclude": []},
    "881160": {"kw": ["旅游", "酒店", "免税"], "exclude": []},
    # 交运
    "881148": {"kw": ["交通运输", "交运", "运输", "港口", "航运", "铁路", "公路"], "exclude": []},
    "881149": {"kw": ["交通运输", "交运", "运输", "港口", "航运", "铁路", "公路"], "exclude": []},
    "881151": {"kw": ["航空", "机场"], "exclude": []},
    "881152": {"kw": ["物流", "交通运输", "交运"], "exclude": []},
    # 环保
    "881181": {"kw": ["环保", "环境"], "exclude": []},
    "881284": {"kw": ["环保", "环境"], "exclude": []},
}


def resolve_pool(kw: list[str], exclude: list[str], names: dict, rows_by_code: dict) -> list[str]:
    picked: dict[str, str] = {}
    for code, row_count in rows_by_code.items():
        if row_count < MIN_NAV_ROWS:
            continue
        name = names.get(code, "")
        if not name:
            continue
        if any(k in name for k in GLOBAL_EXCLUDE):
            continue
        if not any(k in name for k in kw):
            continue
        if any(k in name for k in exclude):
            continue
        base = normalize_share_class_name(name, code)
        # 同份额保留净值行数最多者
        if base not in picked or row_count > rows_by_code[picked[base]]:
            picked[base] = code
    return sorted(picked.values())


def main():
    ths = json.loads((ROOT / "data" / "reports" / "ths_industry_list.json").read_text(encoding="utf-8"))["industries"]
    names = load_fund_names(ROOT / "data")
    rows_by_code = {p.stem.zfill(6): count_csv_rows(p) for p in NAV_DIR.glob("*.csv")}

    pools: dict[str, dict] = {}
    for code in sorted(ths):
        spec = INDUSTRY_POOL_MAP.get(code, {"kw": [], "exclude": []})
        funds = resolve_pool(spec["kw"], spec["exclude"], names, rows_by_code) if spec["kw"] else []
        pools[code] = {
            "name": ths[code],
            "kw": spec["kw"],
            "exclude": spec["exclude"],
            "funds": funds,
            "fund_names": {c: names.get(c, "") for c in funds},
        }

    n_pool = sum(1 for v in pools.values() if v["funds"])
    n_fund_total = len({c for v in pools.values() for c in v["funds"]})
    print("THS 行业: %d | 有池行业: %d | 去重后基金数: %d" % (len(ths), n_pool, n_fund_total))
    print("\n%-6s %-8s %3s  %s" % ("code", "name", "n", "funds"))
    for code, v in pools.items():
        if v["funds"]:
            print("%-6s %-8s %3d  %s" % (code, v["name"], len(v["funds"]), " | ".join(v["fund_names"].values())[:120]))
    empty = [code for code, v in pools.items() if not v["funds"]]
    print("\n无池行业(%d): %s" % (len(empty), ", ".join("%s%s" % (c, ths[c]) for c in empty)))

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(pools, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()

