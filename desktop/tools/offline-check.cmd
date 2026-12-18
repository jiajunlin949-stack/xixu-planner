@echo off
setlocal
chcp 65001 >nul
set "report=%TEMP%\xixu-check-%RANDOM%-%RANDOM%.json"
if exist "%report%" exit /b 3
start "" /wait "%~dp0Xixu.exe" --self-test "%report%"
set "result=%ERRORLEVEL%"
if not exist "%report%" set "result=2"
if exist "%report%" type "%report%"
echo.
if "%result%"=="0" (echo 自检通过。已验证只读问句、15:30-16:30 冲突建议、通知拦截、离线检索、确认回读、撤销与两条变更记录。) else (echo 自检未通过。请检查是否完整解压，保留上面的错误信息。)
if exist "%report%" echo 结果文件 "%report%"
if /i not "%~1"=="--quiet" pause
exit /b %result%
