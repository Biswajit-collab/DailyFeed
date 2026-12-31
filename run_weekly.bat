@echo off
cd /d "D:\AI\DailyFeed"
"C:\Users\jenab\AppData\Local\Programs\Python\Python312\python.exe" "D:\AI\DailyFeed\dailyfeed.py" %*
exit /b %ERRORLEVEL%
