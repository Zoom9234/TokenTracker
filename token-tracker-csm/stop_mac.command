#!/bin/bash
pkill -f "watcher.py" && \
  osascript -e 'display dialog "Token Tracker wurde gestoppt." buttons {"OK"} default button "OK"' || \
  osascript -e 'display dialog "Token Tracker lief nicht." buttons {"OK"} default button "OK"'
