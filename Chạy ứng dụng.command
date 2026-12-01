#!/bin/bash
cd "$(dirname "$0")" || exit 1
exec ./.venv/bin/python3 main.py
