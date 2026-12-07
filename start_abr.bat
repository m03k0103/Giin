@echo off
chcp 65001 >nul
setlocal
set "ROOT_DIR=%~dp0"
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python "%ROOT_DIR%scripts\start_abr_server.py" %*
    exit /b %ERRORLEVEL%
)
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py "%ROOT_DIR%scripts\start_abr_server.py" %*
    exit /b %ERRORLEVEL%
)
echo [ERROR] Python is not installed. >&2
exit /b 1
