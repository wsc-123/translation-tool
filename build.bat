@echo off
chcp 65001 >nul
title 打包翻译助手
cd /d "%~dp0"

set "SPEC=build.spec"
set "OUTPUT=dist\TranslationTool.exe"
if /I "%~1"=="onedir" (
    set "SPEC=build_onedir.spec"
    set "OUTPUT=dist\TranslationTool\"
)

echo ========================================
echo         打包一键翻译助手
echo ========================================
echo.

echo [1/4] 安装打包依赖...
py -3 -m pip install -r requirements-build.txt
if errorlevel 1 goto error

echo.
echo [2/4] 运行测试与静态检查...
py -3 -m pytest
if errorlevel 1 goto error
py -3 -m ruff check .
if errorlevel 1 goto error
py -3 -m mypy
if errorlevel 1 goto error

echo.
echo [3/4] 开始打包 (%SPEC%)...
py -3 -m PyInstaller --noconfirm --clean "%SPEC%"
if errorlevel 1 goto error

echo.
echo [4/4] 打包完成: %OUTPUT%
echo ========================================
pause
exit /b 0

:error
echo.
echo 打包失败，请查看上方错误信息。
pause
exit /b 1
