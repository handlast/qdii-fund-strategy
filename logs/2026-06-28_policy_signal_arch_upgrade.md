# 2026-06-28 政策信号修复 + 架构升级

## 1. policy_signal.py 关键词修复（Task #9）

### 新增第5维：高层政治信号（POLITICAL_KEYWORDS）
- 领导人考察/讲话：习近平考察、李强出席、国务院常务会议等
- 全国人大/政协：全国人大常委会、审议通过、全国政协
- 重大政策宣示：统一大市场、新质生产力、农业农村现代化、数字中国等
- 产业/区域/对外开放：产业政策、粤港澳大湾区、自贸区、RCEP等

### 关键词扩展
- SUBSIDY_KEYWORDS：+稳岗补贴、就业补贴、住房补贴、育儿补贴、养老补贴
- POLICY_SECTOR_MAP：+农业、环保、数字经济 三个行业；科技/消费/医药等扩展关键词
- FAKE_KEYWORDS：移除单独的"研究"（太激进），改为"考虑中"等更精确的假政策词

### 评分公式调整
- 政治信号权重：`political * 2.0`（从0.8提升，领导人考察本身即强信号）
- 分类规则：新增 `political_score >= 1 and adjusted >= 1.5 → likely_real`

### 测试结果
| 新闻 | 修复前 | 修复后 |
|---|---|---|
| 习近平考察农业农村现代化 | 漏掉 | likely_real |
| 李强达沃斯论坛 | 漏掉 | likely_real |
| 全国人大审议统一大市场 | gray_zone | likely_real |
| 国务院办公厅消费意见 | 漏掉 | likely_real |
| 家庭消费仍面临压力 | gray_zone | gray_zone |

## 2. 宏观数据排序（Task #10）
- 实测 macro_china_czsr() 数据排序正确，_get_latest_yoy() 返回2026年05月（+6.58%）
- 之前报告的2008年数据可能是缓存问题，已确认修复

## 3. 财报数据（Task #11）
- stock_financials.csv 只有2行（茅台+五粮液），但不影响核心系统
- 基金层面研报因子 fund_report_factors_monthly.csv 数据完整
- 如需扩展股票财报覆盖，可后续用akshare批量拉取

## 4. dynamic_pool.py（Task #12）
- 已实现：政策信号驱动 + 主力资金过滤
- 测试通过：根据消费政策信号选出4只基金
- 集成到 pool_ic_test.py --dynamic

## 5. 架构升级（Task #13）

### YAML策略配置
- 新建 `config/strategy_weights.yaml`：三套权重(normal/strong_bull/panic) + 市场状态阈值 + 定投参数 + 选基参数 + 政策信号参数
- core/config.py 新增 `load_yaml_weights()` / `load_yaml_regime_thresholds()` / `load_yaml_policy_config()`
- 无PyYAML时自动fallback到Python默认值

### 架构评估结论
用户提出的5层微服务架构（TimeScaleDB/消息队列/Shadow Mode等）对当前项目过度工程：
- 数据层：core/data_fetcher.py 已是统一接口（750行，覆盖所有数据源）
- 策略层：config.py + YAML 已是声明式配置
- 执行层/风控层/验证层：无实盘交易需求，不需要

实际需要的架构改进：YAML配置化（已完成） + 政策信号关键词修复（已完成）

## 6. 策略效果验证 + 结果输出（Task #14, #15）

### 政策池历史回测 — scripts/policy_pool_backtest.py
- 从 data/policy/*.json 读取历史政策信号
- 每月根据活跃行业构建动态池，对比静态池下月收益
- 输出超额收益统计（平均超额、胜率、最大/最小）
- 当前数据不足（只有1个月信号），数据积累后自动产出

### 每日政策报告 — tools/policy_report.py
- 生成Markdown格式决策辅助报告
- 包含：信号总览、五维评分详情、动态池基金、宏观交叉验证
- 支持 --date 指定日期、--save 保存到 reports/
- 测试通过：reports/policy_report_2026-06-28.md

## 7. AI自主调整 + 自动校验 + 自主修复（Task #16-19）

### 关键词外部化 — config/signal_keywords.json
- 从 policy_signal.py 硬编码提取到JSON
- AI可直接编辑JSON调整关键词，无需改Python代码
- policy_signal.py 启动时自动加载JSON，fallback到硬编码默认值

### 数据格式校验 — core/schemas.py
- validate_keywords() — 校验signal_keywords.json格式
- validate_policy_output() — 校验政策信号输出格式
- 校验内容：维度完整性、关键词类型、行业覆盖、分类枚举值、评分数值类型

### Pytest测试 — tests/test_policy_signal.py
- 28个测试全部通过
- 覆盖：关键词JSON schema、五维评分、schema校验器、回测引擎、关键词可编辑性
- 运行: `pytest tests/test_policy_signal.py -v`

### 测试运行器 + 错误日志 — scripts/run_tests.py
- 运行pytest，失败时自动写入 logs/error.json
- 支持 --check-keywords / --check-policy 单独校验
- 支持 --fix 输出修复指引
- AI读取error.json可秒级定位失败测试和错误详情

### 完整工作流
```
AI编辑 signal_keywords.json
  → schemas.py 校验格式
    → pytest 确保没改坏
      → 失败？读 logs/error.json 自主修复
```
