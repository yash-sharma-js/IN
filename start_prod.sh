#!/bin/bash
cd "$(dirname "$0")"
source venv/bin/activate
gunicorn -w 4 -b 0.0.0.0:5000 --timeout 120 app:app
