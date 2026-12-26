@echo off
rem Chrome Native Messaging host for Windows. Chrome passes the caller origin as arguments.
"%~dp0..\.venv\Scripts\python.exe" -P -X utf8 -m kiterecall.native_host %*
