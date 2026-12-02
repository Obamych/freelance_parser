@echo off
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo Нужна папка .venv. Как её создать, написано в README.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -m scripts.run
set "parser_exit=%errorlevel%"
if not "%parser_exit%"=="0" (
    echo Программа не запустилась. Посмотри ошибку выше или в папке logs.
    pause
)
exit /b %parser_exit%
