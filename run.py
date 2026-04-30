#!/usr/bin/env python3
"""EA Dashboard launcher."""

import sys
import os
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

# Ensure data directory exists
(ROOT / "data").mkdir(exist_ok=True)

def check_deps():
    missing = []
    for pkg in ("fastapi", "uvicorn", "numpy"):
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)
    if missing:
        print(f"Missing packages: {', '.join(missing)}")
        print("Run: pip install -r requirements.txt")
        sys.exit(1)

if __name__ == "__main__":
    check_deps()
    import uvicorn

    try:
        import MetaTrader5 as mt5
        mt5_status = "พร้อมใช้งาน ✓ (เทรดสดเปิดใช้แล้ว)"
    except ImportError:
        mt5_status = "ไม่ได้ติดตั้ง — ทำงานในโหมดจำลอง"

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 8000))

    print()
    print("  ╔══════════════════════════════════════╗")
    print("  ║   EA แดชบอร์ด  —  MT5 มอนิเตอร์ v2  ║")
    print("  ╚══════════════════════════════════════╝")
    print(f"  URL    : http://localhost:{port}")
    print(f"  ข้อมูล : {ROOT / 'data'}")
    print(f"  MT5    : {mt5_status}")
    print()

    uvicorn.run(
        "backend.main:app",
        host=host,
        port=port,
        reload=False,
        log_level="warning",
    )
