@echo off
rem Air France award seat search - waits for "re-check this date" requests from the phone app.
rem Checks GitHub every minute; searches only when a request arrives.
cd /d "%~dp0..\.."
start "" pythonw "%~dp0request_watcher.pyw"
