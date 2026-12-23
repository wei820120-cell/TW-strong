#!/usr/bin/env python3
"""把 index.html（Artifact 用的片段）包成完整網頁 dashboard/test.html，本機用瀏覽器或 Playwright 測試。
用法：python3 dashboard/dev/make_test.py && (cd dashboard && python3 -m http.server 8765)
測試：在暫存資料夾執行 NODE_PATH=$(npm root -g) node /path/to/dashboard/dev/t1.js（會把截圖寫到目前資料夾）。
"""
from pathlib import Path

D = Path(__file__).resolve().parent.parent
WRAP = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        '<style>:root{color-scheme:light;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}'
        'body{margin:0;font:14px system-ui}[hidden]{display:none!important}img{max-width:100%}</style></head><body>')
(D / "test.html").write_text(WRAP + (D / "index.html").read_text(encoding="utf-8") + "</body></html>", encoding="utf-8")
print("wrote", D / "test.html")
