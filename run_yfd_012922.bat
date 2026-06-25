@echo off
setlocal EnableExtensions
pushd "%~dp0"

set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="
set "http_proxy="
set "https_proxy="
set "all_proxy="

set "COMMON_ARGS=--cash-budget 3000 --daily-purchase-limit 20 --anti-smile-guard --anti-smile-action min --anti-smile-min-drawdown -0.08 --anti-smile-trend-threshold 42 --anti-smile-resume-trend 48 --rolling-window 150 --drawdown-window 150 --signal-lag-days 1 --fund-nav-signal-lag-days 1 --pause-threshold 32.5 --pause-confirm-days 2 --resume-threshold 37.5 --normal-threshold 42.5"

echo Running fund 012922...
python "strategies\daily_strategy.py" --fund 012922 --fixed 20 --min-dynamic 10 --max-dynamic 20 --primary-strategy dynamic --output-prefix yfd_global_growth_c %COMMON_ARGS%
set "EXITCODE=%ERRORLEVEL%"

popd
exit /b %EXITCODE%
