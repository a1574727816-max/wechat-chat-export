@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul || (
  echo 找不到 python，请先安装 Python 3.10+ 并加入 PATH
  pause & exit /b 1
)

if not exist "..\work\all_keys.json" (
  echo 缺少 ..\work\all_keys.json
  echo 请先用管理员身份运行 extract_key 取密钥：
  echo    cd scripts
  echo    python -m wxlog.extract_key
  pause & exit /b 1
)

echo [1/3] 解密数据库...
"%PY%" -m wxlog.decrypt --force || goto :err

echo [2/3] 合成分析库...
"%PY%" -m wxlog.build_db || goto :err

echo [3/3] 生成报告...
"%PY%" -m wxlog.analyze || goto :err

echo.
echo 完成。报告：..\reports\style_report.html
pause
exit /b 0

:err
echo.
echo 出错了。先确认微信在运行，且 ..\work\all_keys.json 对本机有效。
pause
exit /b 1