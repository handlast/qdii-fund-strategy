@echo off
setlocal EnableExtensions
pushd "%~dp0"

set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="
set "http_proxy="
set "https_proxy="
set "all_proxy="

set "COMMON_ARGS=--cash-budget 3000 --daily-purchase-limit 10 --anti-smile-guard --anti-smile-action min --anti-smile-min-drawdown -0.08 --anti-smile-trend-threshold 42 --anti-smile-resume-trend 48 --rolling-window 150 --drawdown-window 150 --signal-lag-days 1 --fund-nav-signal-lag-days 1 --pause-threshold 32.5 --pause-confirm-days 2 --resume-threshold 37.5 --normal-threshold 42.5"

echo Running fund 012922...
python "strategies\daily_strategy.py" --fund 012922 --fixed 10 --min-dynamic 5 --max-dynamic 10 --primary-strategy dynamic --output-prefix yfd_global_growth_c %COMMON_ARGS%
set "EXITCODE=%ERRORLEVEL%"

if %EXITCODE% equ 0 (
    echo Recording DCA to ledger...
    python "strategies\position_tracker.py" record-dca --prefix yfd_global_growth_c_012922
)

popd
exit /b %EXITCODE%
