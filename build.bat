@echo off
chcp 65001 >nul
title 打包翻译助手
cd /d "%~dp0"

echo ========================================
echo         打包一键翻译助手
echo ========================================
echo.

echo [1/2] 安装打包依赖...
py -3 -m pip install -r requirements-build.txt
if errorlevel 1 goto error

echo.
echo [2/2] 开始打包...
py -3 -m PyInstaller --noconfirm --clean build.spec
if errorlevel 1 goto error

echo.
echo ========================================
echo 打包完成: dist\TranslationTool.exe
echo ========================================
pause
exit /b 0

:error
echo.
echo 打包失败，请查看上方错误信息。
pause
exit /b 1
