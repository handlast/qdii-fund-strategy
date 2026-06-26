# 2026-06-26 Web 仪表盘

## 改动概述

创建零依赖 Web 操作面板，用于每日持仓查看、策略运行、投资建议、交易记录查询。

## 新增文件

- **新建** `tools/dashboard.py` — HTTP 服务器 + API + 嵌入式 HTML 前端
- **新建** `run_dashboard.bat` — Windows 启动脚本

## 功能

1. **持仓总览**: 全部基金的市值、成本、盈亏、评分一览表
2. **每日操作**: 一键运行每日策略（dry-run），返回所有基金建议
3. **投资建议**: 基于近期 DB 数据的趋势分析和建议
4. **最近交易**: 最近 10 条交易记录
5. **收益走势**: 近 30 天累计收益率折线图（Canvas 绘制）
6. **系统状态**: DB 大小、记录数、最后交易/快照日期

## 技术选型

- Python 内建 `http.server`，零依赖
- 嵌入式 HTML/CSS/JS，单文件部署
- 深色主题，响应式布局

## 用法

```bash
python tools/dashboard.py
# 或双击 run_dashboard.bat
# 访问 http://localhost:8899
```
