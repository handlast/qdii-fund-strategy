@echo off
setlocal EnableExtensions
pushd "%~dp0"

set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="
set "http_proxy="
set "https_proxy="
set "all_proxy="

set "COMMON_ARGS=--cash-budget 3000 --daily-purchase-limit 100 --anti-smile-guard --anti-smile-action pause --anti-smile-min-drawdown -0.08 --anti-smile-trend-threshold 42 --anti-smile-resume-trend 48 --optimization-objective-mode stable --rolling-window 250 --drawdown-window 150 --signal-lag-days 1 --fund-nav-signal-lag-days 1 --pause-threshold 35 --pause-confirm-days 2 --resume-threshold 40 --normal-threshold 45"

echo Running fund 021842...
python "strategies\daily_strategy.py" --fund 021842 --fixed 20 --min-dynamic 10 --max-dynamic 20 --primary-strategy pause_dynamic --output-prefix guofu_global_tech %COMMON_ARGS%
set "EXITCODE=%ERRORLEVEL%"

if %EXITCODE% equ 0 (
    echo Recording DCA to ledger...
    python "strategies\position_tracker.py" record-dca --prefix guofu_global_tech_021842
)

popd
exit /b %EXITCODE%
