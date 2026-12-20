@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   teachlint 教学设计质量工作台
echo   ----------------------------------------------
echo.
echo   首次使用如果提示缺少依赖，先执行：
echo     pip install fastapi uvicorn
echo.
echo   正在启动，浏览器会自动打开 http://127.0.0.1:8100/
echo   停止服务：按 Ctrl+C
echo.
python -m teachlint.cli serve --port 8100
echo.
echo   服务已停止，按任意键关闭。
pause >nul
