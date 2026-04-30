"""
MT5 Bridge Server — รันบน Windows ที่ติดตั้ง MetaTrader5

วิธีใช้งาน:
  1. คัดลอกไฟล์นี้ไปยัง Windows PC ที่ติดตั้ง MetaTrader5
  2. pip install -r requirements.txt
  3. python mt5_bridge.py
  4. ใส่ URL ของ Bridge (เช่น http://192.168.1.100:8765) ในหน้าเชื่อมต่อ Dashboard
"""

import time
from datetime import datetime, timedelta
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

try:
    import MetaTrader5 as mt5
    _MT5_OK = True
except ImportError:
    _MT5_OK = False
    print("ERROR: MetaTrader5 ไม่พบ — ติดตั้งด้วย: pip install MetaTrader5")

# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(title="MT5 Bridge", version="2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_connected = False
_account_cache: dict = {}

SYMBOLS = ["BTCUSDm", "ETCUSDm", "XAUUSDm"]
_BASE_PRICES = {"BTCUSDm": 63420.0, "ETCUSDm": 18.42, "XAUUSDm": 2324.8}

if _MT5_OK:
    _TF_MAP = {
        "M1":  mt5.TIMEFRAME_M1,  "M5":  mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
        "H1":  mt5.TIMEFRAME_H1,  "H4":  mt5.TIMEFRAME_H4,
        "D1":  mt5.TIMEFRAME_D1,
    }
else:
    _TF_MAP = {}


# ── Models ────────────────────────────────────────────────────────────────────

class ConnectReq(BaseModel):
    account: int
    password: str
    server: str

class OrderReq(BaseModel):
    symbol: str
    order_type: str   # "BUY" or "SELL"
    lots: float
    sl: float = 0.0
    tp: float = 0.0
    magic: int = 0
    comment: str = ""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _require_connected():
    if not _connected:
        raise HTTPException(503, "ยังไม่ได้เชื่อมต่อ MT5")
    if not _MT5_OK:
        raise HTTPException(503, "MetaTrader5 ไม่ได้ติดตั้ง")


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {
        "service":       "MT5 Bridge",
        "mt5_installed": _MT5_OK,
        "connected":     _connected,
        "account":       _account_cache.get("login"),
    }


@app.post("/connect")
def connect(req: ConnectReq):
    global _connected, _account_cache

    if not _MT5_OK:
        raise HTTPException(500, "MetaTrader5 ไม่ได้ติดตั้งบนเครื่องนี้")

    if not mt5.initialize():
        code, msg = mt5.last_error()
        raise HTTPException(500, f"MT5 เริ่มต้นล้มเหลว ({code}): {msg}")

    if not mt5.login(req.account, password=req.password, server=req.server):
        code, msg = mt5.last_error()
        mt5.shutdown()
        raise HTTPException(401, f"เข้าสู่ระบบล้มเหลว ({code}): {msg}")

    info = mt5.account_info()
    if info is None:
        raise HTTPException(500, "ไม่สามารถอ่านข้อมูลบัญชีได้")

    _connected = True
    _account_cache = {
        "login":        info.login,
        "server":       info.server,
        "name":         info.name,
        "balance":      info.balance,
        "equity":       info.equity,
        "profit":       info.profit,
        "margin":       info.margin,
        "free_margin":  info.margin_free,
        "margin_level": info.margin_level,
        "leverage":     info.leverage,
        "currency":     info.currency,
    }
    return {"success": True, "mode": "live", "account": _account_cache}


@app.post("/disconnect")
def disconnect():
    global _connected, _account_cache
    if _MT5_OK:
        try:
            mt5.shutdown()
        except Exception:
            pass
    _connected = False
    _account_cache = {}
    return {"success": True}


@app.get("/account")
def account():
    _require_connected()
    info = mt5.account_info()
    if info is None:
        raise HTTPException(503, "ไม่สามารถอ่านข้อมูลบัญชีได้")
    return {
        "login":        info.login,
        "server":       info.server,
        "name":         info.name,
        "balance":      info.balance,
        "equity":       info.equity,
        "profit":       info.profit,
        "margin":       info.margin,
        "free_margin":  info.margin_free,
        "margin_level": info.margin_level,
        "leverage":     info.leverage,
        "currency":     info.currency,
    }


@app.get("/ticks")
def ticks():
    _require_connected()
    result = {}
    for sym in SYMBOLS:
        tick = mt5.symbol_info_tick(sym)
        if tick:
            base = _BASE_PRICES.get(sym, tick.bid)
            change_pct = round((tick.bid - base) / base * 100, 3) if base else 0
            result[sym] = {
                "bid":        tick.bid,
                "ask":        tick.ask,
                "time":       tick.time,
                "change_pct": change_pct,
            }
    return result


@app.get("/positions")
def positions():
    _require_connected()
    pos = mt5.positions_get()
    if not pos:
        return []
    return [
        {
            "ticket":        p.ticket,
            "symbol":        p.symbol,
            "type":          "BUY" if p.type == 0 else "SELL",
            "lots":          p.volume,
            "open_price":    p.price_open,
            "current_price": p.price_current,
            "sl":            p.sl,
            "tp":            p.tp,
            "profit":        p.profit,
            "swap":          p.swap,
            "magic":         p.magic,
            "comment":       p.comment,
            "open_time":     datetime.fromtimestamp(p.time).strftime("%H:%M"),
        }
        for p in pos
    ]


@app.get("/history")
def history(days: int = 7):
    _require_connected()
    from_dt = datetime.now() - timedelta(days=days)
    deals = mt5.history_deals_get(from_dt, datetime.now())
    if not deals:
        return []
    return [
        {
            "ticket":     d.ticket,
            "order":      d.order,
            "symbol":     d.symbol,
            "type":       "BUY" if d.type == 0 else "SELL",
            "lots":       d.volume,
            "price":      d.price,
            "profit":     d.profit,
            "commission": d.commission,
            "swap":       d.swap,
            "time":       datetime.fromtimestamp(d.time).strftime("%d/%m %H:%M"),
        }
        for d in deals
        if d.symbol  # skip non-trade deals
    ]


@app.get("/ohlcv/{symbol}/{timeframe}")
def ohlcv(symbol: str, timeframe: str, count: int = 120):
    _require_connected()
    tf = _TF_MAP.get(timeframe)
    if tf is None:
        raise HTTPException(400, f"Timeframe ไม่รองรับ: {timeframe}")

    rates = mt5.copy_rates_from_pos(symbol, tf, 0, count)
    if rates is None or len(rates) == 0:
        raise HTTPException(404, f"ไม่มีข้อมูล OHLCV สำหรับ {symbol} {timeframe}")

    return {
        "labels":  [datetime.fromtimestamp(r["time"]).strftime("%H:%M") for r in rates],
        "opens":   [float(r["open"])        for r in rates],
        "closes":  [float(r["close"])       for r in rates],
        "highs":   [float(r["high"])        for r in rates],
        "lows":    [float(r["low"])         for r in rates],
        "volumes": [float(r["tick_volume"]) for r in rates],
    }


@app.post("/order")
def send_order(req: OrderReq):
    _require_connected()
    tick = mt5.symbol_info_tick(req.symbol)
    if not tick:
        raise HTTPException(404, f"ไม่มีข้อมูลราคา: {req.symbol}")

    price = tick.ask if req.order_type == "BUY" else tick.bid
    otype = mt5.ORDER_TYPE_BUY if req.order_type == "BUY" else mt5.ORDER_TYPE_SELL

    request = {
        "action":       mt5.TRADE_ACTION_DEAL,
        "symbol":       req.symbol,
        "volume":       req.lots,
        "type":         otype,
        "price":        price,
        "sl":           req.sl,
        "tp":           req.tp,
        "magic":        req.magic,
        "comment":      req.comment,
        "type_time":    mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(request)
    if res.retcode == mt5.TRADE_RETCODE_DONE:
        return {"success": True, "ticket": res.order, "price": price}
    return {"success": False, "error": f"retcode {res.retcode}: {res.comment}"}


@app.post("/close/{ticket}")
def close_position(ticket: int):
    _require_connected()
    pos = mt5.positions_get(ticket=ticket)
    if not pos:
        raise HTTPException(404, f"ไม่พบ position #{ticket}")
    p = pos[0]
    tick = mt5.symbol_info_tick(p.symbol)
    close_price = tick.bid if p.type == 0 else tick.ask
    close_type  = mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY
    res = mt5.order_send({
        "action":       mt5.TRADE_ACTION_DEAL,
        "symbol":       p.symbol,
        "volume":       p.volume,
        "type":         close_type,
        "position":     ticket,
        "price":        close_price,
        "magic":        p.magic,
        "comment":      "close",
        "type_time":    mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    })
    if res.retcode == mt5.TRADE_RETCODE_DONE:
        return {"success": True}
    return {"success": False, "error": res.comment}


# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import socket
    ip = socket.gethostbyname(socket.gethostname())
    port = 8765

    print()
    print("  ╔════════════════════════════════════════╗")
    print("  ║   MT5 Bridge — Windows Server v2.0   ║")
    print("  ╚════════════════════════════════════════╝")
    print(f"  URL ท้องถิ่น : http://localhost:{port}")
    print(f"  URL เครือข่าย: http://{ip}:{port}")
    print(f"  MT5          : {'พร้อมใช้งาน ✓' if _MT5_OK else 'ไม่พบ! ติดตั้ง: pip install MetaTrader5'}")
    print()
    print("  วางรหัสนี้ในหน้าเชื่อมต่อของ Dashboard:")
    print(f"  Bridge URL → http://{ip}:{port}")
    print()

    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")
