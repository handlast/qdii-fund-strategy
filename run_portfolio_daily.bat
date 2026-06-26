@echo off
setlocal EnableExtensions
title QDII Portfolio Daily Run
pushd "%~dp0"

set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="
set "http_proxy="
set "https_proxy="
set "all_proxy="

set "LOG_DIR=%~dp0results"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
set "LOG_FILE=%LOG_DIR%\portfolio_daily_run.log"
set "YFD_RESULT=%LOG_DIR%\yfd_global_growth_c_012922_today_buy_amount.csv"
set "GUOFU_RESULT=%LOG_DIR%\guofu_global_tech_021842_today_buy_amount.csv"
set "PORTFOLIO_RESULT=%LOG_DIR%\portfolio_today_recommendation.csv"
echo [%date% %time%] portfolio daily run start > "%LOG_FILE%"

python --version >> "%LOG_FILE%" 2>&1
if errorlevel 1 (
    echo Python is not available. Please check Python PATH.
    echo Python is not available.>> "%LOG_FILE%"
    goto failed
)

echo This run may take several minutes because it fetches online market data.
echo Log: %LOG_FILE%

echo Running primary fund first...
call ".\run_yfd_012922.bat" >> "%LOG_FILE%" 2>&1
if errorlevel 1 goto failed
if not exist "%YFD_RESULT%" (
    echo Missing result file: %YFD_RESULT%
    echo Missing result file: %YFD_RESULT%>> "%LOG_FILE%"
    goto failed
)

timeout /t 5 /nobreak >nul

echo Running auxiliary fund second...
call ".\run_guofu_021842.bat" >> "%LOG_FILE%" 2>&1
if errorlevel 1 goto failed
if not exist "%GUOFU_RESULT%" (
    echo Missing result file: %GUOFU_RESULT%
    echo Missing result file: %GUOFU_RESULT%>> "%LOG_FILE%"
    goto failed
)

echo Building portfolio summary...
python "portfolio.py" >> "%LOG_FILE%" 2>&1
if errorlevel 1 goto failed
if not exist "%PORTFOLIO_RESULT%" (
    echo Missing result file: %PORTFOLIO_RESULT%
    echo Missing result file: %PORTFOLIO_RESULT%>> "%LOG_FILE%"
    goto failed
)

echo Updating DB snapshots and factors...
python "strategies\position_tracker.py" snapshot >> "%LOG_FILE%" 2>&1

echo [%date% %time%] portfolio daily run done>> "%LOG_FILE%"
echo Done. Log: %LOG_FILE%
echo Result: %PORTFOLIO_RESULT%
pause
popd
exit /b 0

:failed
set "EXITCODE=%ERRORLEVEL%"
echo Portfolio daily run failed with exit code %EXITCODE%.
echo [%date% %time%] failed with exit code %EXITCODE%>> "%LOG_FILE%"
echo See log: %LOG_FILE%
pause
popd
exit /b %EXITCODE%
