@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在重建「公司 - 岗位」两级岗位库（合并三省全部来源）...
python -m jobkit.build --report
echo.
echo 完成。产物：
echo   岗位库\companies.json      合并索引（工作台与程序读这份）
echo   湖南\校内岗位\index.html    湖南按公司浏览页
echo   湖北\校内岗位\index.html    湖北按公司浏览页
echo   江西\校内岗位\index.html    江西按公司浏览页
echo.
pause
