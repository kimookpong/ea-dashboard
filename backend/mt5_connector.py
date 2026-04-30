"""
MT5 Connector — สามวิธีเชื่อมต่อ:
  1. live      — MetaTrader5 Python lib โดยตรง (Windows only)
  2. bridge    — เรียก mt5_bridge.py ที่รันบน Windows ผ่าน HTTP
  3. simulation— ข้อมูลจำลอง (ไม่ต้อง MT5, macOS/Linux)
"""

import json
import random
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from urllib import request as urllib_request
from urllib.error import URLError

# MT5 direct (Windows only)
try:
    import MetaTrader5 as mt5
    _MT5_AVAILABLE = True
except ImportError:
    mt5 = None
    _MT5_AVAILABLE = False

SYMBOLS = ["BTCUSDm", "ETCUSDm", "XAUUSDm"]

_SIM_BASE = {"BTCUSDm": 63420.0, "ETCUSDm": 18.42,  "XAUUSDm": 2324.8}
_SIM_STEP = {"BTCUSDm": 80.0,    "ETCUSDm": 0.08,   "XAUUSDm": 1.2}
_SIM_VOL  = {"BTCUSDm": 0.006,   "ETCUSDm": 0.005,  "XAUUSDm": 0.003}
_SIM_DEC  = {"BTCUSDm": 2,        "ETCUSDm": 2,       "XAUUSDm": 2}

TF_MINUTES = {
    "M1": 1, "M5": 5, "M15": 15, "M30": 30,
    "H1": 60, "H4": 240, "D1": 1440,
}

if _MT5_AVAILABLE:
    _MT5_TF = {
        "M1": mt5.TIMEFRAME_M1,  "M5":  mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
        "H1": mt5.TIMEFRAME_H1,  "H4":  mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1,
    }


# ── Bridge HTTP helper ────────────────────────────────────────────────────────

def _bridge_call(base_url: str, method: str, path: str,
                 body: Optional[dict] = None, params: str = "") -> dict:
    url = base_url.rstrip("/") + path
    if params:
        url += "?" + params
    data = json.dumps(body).encode() if body else None
    req = urllib_request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib_request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read())
    except URLError as e:
        raise ConnectionError(f"Bridge ไม่ตอบสนอง: {e.reason}") from e
    except Exception as e:
        raise ConnectionError(f"Bridge error: {e}") from e


# ── Connector ─────────────────────────────────────────────────────────────────

class MT5Connector:
    def __init__(self):
        self.connected  = False
        self.mode: str  = "simulation"   # "live" | "bridge" | "simulation"
        self._bridge_url: str = ""
        self._account_info: Dict = {}
        self._prices: Dict[str, float] = dict(_SIM_BASE)
        self._sim_positions: List[Dict] = self._make_sim_positions()

    # ── Connection ────────────────────────────────────────────────────────────

    def connect(self, account: int, password: str, server: str,
                bridge_url: str = "") -> Dict:
        if bridge_url:
            return self._bridge_connect(account, password, server, bridge_url)
        if _MT5_AVAILABLE:
            return self._live_connect(account, password, server)
        return self._sim_connect(account, server)

    def _bridge_connect(self, account: int, password: str,
                        server: str, bridge_url: str) -> Dict:
        try:
            result = _bridge_call(bridge_url, "POST", "/connect",
                                  {"account": account, "password": password, "server": server})
        except ConnectionError as e:
            return {"success": False, "error": str(e), "mode": "bridge"}

        if not result.get("success"):
            return {"success": False, "error": result.get("detail", "เชื่อมต่อล้มเหลว"), "mode": "bridge"}

        self.connected     = True
        self.mode          = "bridge"
        self._bridge_url   = bridge_url
        self._account_info = result.get("account", {})
        return {"success": True, "mode": "bridge", "account": self._account_info}

    def _live_connect(self, account: int, password: str, server: str) -> Dict:
        if not mt5.initialize():
            return {"success": False, "error": f"MT5 เริ่มต้นล้มเหลว: {mt5.last_error()[1]}", "mode": "live"}
        if not mt5.login(account, password=password, server=server):
            mt5.shutdown()
            return {"success": False, "error": f"เข้าสู่ระบบล้มเหลว: {mt5.last_error()[1]}", "mode": "live"}
        info = mt5.account_info()
        if info is None:
            mt5.shutdown()
            return {"success": False, "error": "ไม่สามารถอ่านข้อมูลบัญชีได้", "mode": "live"}
        self.connected     = True
        self.mode          = "live"
        self._account_info = {
            "login": info.login, "server": info.server, "name": info.name,
            "balance": info.balance, "equity": info.equity, "profit": info.profit,
            "margin": info.margin, "free_margin": info.margin_free,
            "margin_level": info.margin_level, "leverage": info.leverage,
            "currency": info.currency,
        }
        return {"success": True, "mode": "live", "account": self._account_info}

    def _sim_connect(self, account: int, server: str) -> Dict:
        self.connected     = True
        self.mode          = "simulation"
        self._account_info = {
            "login": account, "server": server, "name": "Demo Trader",
            "balance": 24850.0, "equity": 25134.0, "profit": 284.0,
            "margin": 6500.0, "free_margin": 18634.0,
            "margin_level": 386.68, "leverage": 100, "currency": "USD",
        }
        return {"success": True, "mode": "simulation", "account": self._account_info}

    def disconnect(self):
        if self.mode == "bridge" and self._bridge_url:
            try:
                _bridge_call(self._bridge_url, "POST", "/disconnect")
            except Exception:
                pass
        elif self.mode == "live" and _MT5_AVAILABLE:
            try:
                mt5.shutdown()
            except Exception:
                pass
        self.connected   = False
        self._bridge_url = ""

    # ── Account ───────────────────────────────────────────────────────────────

    def get_account(self) -> Dict:
        if self.mode == "bridge":
            try:
                data = _bridge_call(self._bridge_url, "GET", "/account")
                self._account_info.update(data)
                return dict(self._account_info)
            except Exception:
                return dict(self._account_info)

        if self.mode == "live" and _MT5_AVAILABLE:
            info = mt5.account_info()
            if info:
                self._account_info.update({
                    "balance": info.balance, "equity": info.equity,
                    "profit": info.profit, "margin": info.margin,
                    "free_margin": info.margin_free, "margin_level": info.margin_level,
                })
            return dict(self._account_info)

        # simulation — drift equity
        self._account_info["profit"] = round(
            self._account_info["profit"] + (random.random() - 0.45) * 12, 2
        )
        self._account_info["equity"] = round(
            self._account_info["balance"] + self._account_info["profit"], 2
        )
        self._account_info["free_margin"] = round(
            self._account_info["equity"] - self._account_info["margin"], 2
        )
        if self._account_info["margin"]:
            self._account_info["margin_level"] = round(
                self._account_info["equity"] / self._account_info["margin"] * 100, 2
            )
        return dict(self._account_info)

    # ── Ticks ─────────────────────────────────────────────────────────────────

    def get_ticks(self) -> Dict:
        if self.mode == "bridge":
            try:
                return _bridge_call(self._bridge_url, "GET", "/ticks")
            except Exception:
                pass  # fall through to simulation

        if self.mode == "live" and _MT5_AVAILABLE:
            result = {}
            for sym in SYMBOLS:
                tick = mt5.symbol_info_tick(sym)
                if tick:
                    result[sym] = {
                        "bid": tick.bid, "ask": tick.ask, "time": tick.time,
                        "change_pct": round((tick.bid - _SIM_BASE[sym]) / _SIM_BASE[sym] * 100, 3),
                    }
            return result

        # simulation
        result = {}
        for sym in SYMBOLS:
            self._prices[sym] += (random.random() - 0.49) * _SIM_STEP[sym]
            self._prices[sym]  = max(_SIM_BASE[sym] * 0.85, self._prices[sym])
            p = round(self._prices[sym], _SIM_DEC[sym])
            result[sym] = {
                "bid": p, "ask": round(p * 1.0001, _SIM_DEC[sym]),
                "time": int(time.time()),
                "change_pct": round((p - _SIM_BASE[sym]) / _SIM_BASE[sym] * 100, 3),
            }
        return result

    # ── Positions ─────────────────────────────────────────────────────────────

    def get_positions(self) -> List[Dict]:
        if self.mode == "bridge":
            try:
                return _bridge_call(self._bridge_url, "GET", "/positions")
            except Exception:
                return []

        if self.mode == "live" and _MT5_AVAILABLE:
            pos = mt5.positions_get()
            if pos:
                return [
                    {
                        "ticket": p.ticket, "symbol": p.symbol,
                        "type": "BUY" if p.type == 0 else "SELL",
                        "lots": p.volume, "open_price": p.price_open,
                        "current_price": p.price_current,
                        "sl": p.sl, "tp": p.tp, "profit": p.profit,
                        "magic": p.magic, "comment": p.comment,
                        "open_time": datetime.fromtimestamp(p.time).strftime("%H:%M"),
                    }
                    for p in pos
                ]
            return []

        # simulation — update prices
        for p in self._sim_positions:
            mv = (random.random() - 0.48) * _SIM_STEP[p["symbol"]] * 0.4
            p["current_price"] = round(p["current_price"] + mv, _SIM_DEC[p["symbol"]])
            pip = 1.0 if p["symbol"] == "BTCUSDm" else 0.01
            direction = 1 if p["type"] == "BUY" else -1
            p["profit"] = round(
                (p["current_price"] - p["open_price"]) * direction / pip * p["lots"] * 10, 2
            )
        return list(self._sim_positions)

    # ── History ───────────────────────────────────────────────────────────────

    def get_history(self, days: int = 7) -> List[Dict]:
        if self.mode == "bridge":
            try:
                return _bridge_call(self._bridge_url, "GET", "/history",
                                    params=f"days={days}")
            except Exception:
                return []

        if self.mode == "live" and _MT5_AVAILABLE:
            from_dt = datetime.now() - timedelta(days=days)
            deals = mt5.history_deals_get(from_dt, datetime.now())
            if deals:
                return [
                    {
                        "ticket": d.ticket, "symbol": d.symbol,
                        "type": "BUY" if d.type == 0 else "SELL",
                        "lots": d.volume, "price": d.price,
                        "profit": d.profit, "commission": d.commission,
                        "time": datetime.fromtimestamp(d.time).strftime("%d/%m %H:%M"),
                    }
                    for d in deals if d.symbol
                ]
            return []

        return self._gen_sim_history()

    # ── OHLCV ─────────────────────────────────────────────────────────────────

    def get_ohlcv(self, symbol: str, timeframe: str, count: int = 120) -> Dict:
        if self.mode == "bridge":
            try:
                return _bridge_call(self._bridge_url, "GET",
                                    f"/ohlcv/{symbol}/{timeframe}",
                                    params=f"count={count}")
            except Exception:
                pass  # fall through to simulation

        if self.mode == "live" and _MT5_AVAILABLE:
            tf = _MT5_TF.get(timeframe, mt5.TIMEFRAME_M15)
            rates = mt5.copy_rates_from_pos(symbol, tf, 0, count)
            if rates is not None and len(rates) > 0:
                return {
                    "labels":  [datetime.fromtimestamp(r["time"]).strftime("%H:%M") for r in rates],
                    "opens":   [float(r["open"])        for r in rates],
                    "closes":  [float(r["close"])       for r in rates],
                    "highs":   [float(r["high"])        for r in rates],
                    "lows":    [float(r["low"])         for r in rates],
                    "volumes": [float(r["tick_volume"]) for r in rates],
                }

        return self._gen_sim_ohlcv(symbol, timeframe, count)

    # ── Orders ────────────────────────────────────────────────────────────────

    def send_order(self, symbol: str, order_type: str, lots: float,
                   sl: float = 0, tp: float = 0, magic: int = 0,
                   comment: str = "") -> Dict:
        if self.mode == "bridge":
            try:
                return _bridge_call(self._bridge_url, "POST", "/order", {
                    "symbol": symbol, "order_type": order_type, "lots": lots,
                    "sl": sl, "tp": tp, "magic": magic, "comment": comment,
                })
            except Exception as e:
                return {"success": False, "error": str(e)}

        if self.mode == "live" and _MT5_AVAILABLE:
            tick = mt5.symbol_info_tick(symbol)
            if not tick:
                return {"success": False, "error": f"ไม่มีข้อมูลราคา: {symbol}"}
            price = tick.ask if order_type == "BUY" else tick.bid
            otype = mt5.ORDER_TYPE_BUY if order_type == "BUY" else mt5.ORDER_TYPE_SELL
            res = mt5.order_send({
                "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol,
                "volume": lots, "type": otype, "price": price,
                "sl": sl, "tp": tp, "magic": magic, "comment": comment,
                "type_time": mt5.ORDER_TIME_GTC, "type_filling": mt5.ORDER_FILLING_IOC,
            })
            if res.retcode == mt5.TRADE_RETCODE_DONE:
                return {"success": True, "ticket": res.order, "price": price}
            return {"success": False, "error": f"retcode {res.retcode}: {res.comment}"}

        # simulation
        price  = self._prices.get(symbol, _SIM_BASE.get(symbol, 1000))
        ticket = random.randint(10_000_000, 99_999_999)
        return {"success": True, "ticket": ticket, "price": price, "mode": "simulation"}

    def close_position(self, ticket: int) -> Dict:
        if self.mode == "bridge":
            try:
                return _bridge_call(self._bridge_url, "POST", f"/close/{ticket}")
            except Exception as e:
                return {"success": False, "error": str(e)}
        if self.mode == "live" and _MT5_AVAILABLE:
            pos = mt5.positions_get(ticket=ticket)
            if not pos:
                return {"success": False, "error": "Position ไม่พบ"}
            p = pos[0]
            tick = mt5.symbol_info_tick(p.symbol)
            close_price = tick.bid if p.type == 0 else tick.ask
            close_type  = mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY
            res = mt5.order_send({
                "action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol,
                "volume": p.volume, "type": close_type, "position": ticket,
                "price": close_price, "magic": p.magic, "comment": "close",
                "type_time": mt5.ORDER_TIME_GTC, "type_filling": mt5.ORDER_FILLING_IOC,
            })
            if res.retcode == mt5.TRADE_RETCODE_DONE:
                return {"success": True}
            return {"success": False, "error": res.comment}
        return {"success": True, "mode": "simulation"}

    # ── Simulation helpers ────────────────────────────────────────────────────

    def _gen_sim_ohlcv(self, symbol: str, timeframe: str, count: int) -> Dict:
        base    = _SIM_BASE.get(symbol, 1000.0)
        vol     = _SIM_VOL.get(symbol, 0.004)
        minutes = TF_MINUTES.get(timeframe, 15)
        labels, opens, closes, highs, lows = [], [], [], [], []
        price = base
        now   = datetime.now()
        for i in range(count, -1, -1):
            t = now - timedelta(minutes=i * minutes)
            labels.append(t.strftime("%H:%M"))
            drift = (random.random() - 0.48) * vol * price
            o = price; price += drift
            r = abs(drift) * 1.5 + price * 0.0008
            opens.append(round(o, 2)); closes.append(round(price, 2))
            highs.append(round(price + r * random.random(), 2))
            lows.append(round(max(price - r * random.random(), price * 0.98), 2))
        return {"labels": labels, "opens": opens, "closes": closes,
                "highs": highs, "lows": lows}

    def _make_sim_positions(self) -> List[Dict]:
        return [
            {"ticket": 19042001, "ea": "GoldScalper",  "symbol": "XAUUSDm", "type": "BUY",
             "lots": 0.20, "open_price": 2318.50, "current_price": 2324.80,
             "sl": 2305, "tp": 2340, "profit": 126, "magic": 11001, "comment": "GoldScalper", "open_time": "09:14"},
            {"ticket": 19042002, "ea": "BTCTrend",     "symbol": "BTCUSDm",  "type": "BUY",
             "lots": 0.10, "open_price": 62800, "current_price": 63420,
             "sl": 62000, "tp": 65000, "profit": 62, "magic": 11002, "comment": "BTCTrend", "open_time": "10:02"},
            {"ticket": 19042003, "ea": "CryptoRider",  "symbol": "ETCUSDm",  "type": "SELL",
             "lots": 0.10, "open_price": 18.80, "current_price": 18.42,
             "sl": 19.20, "tp": 17.80, "profit": 38, "magic": 11003, "comment": "CryptoRider", "open_time": "07:45"},
        ]

    def _gen_sim_history(self) -> List[Dict]:
        return [
            {"ticket": 19041980, "symbol": "XAUUSDm", "type": "BUY",  "lots": 0.10,
             "open": 2318.40, "close": 2325.20, "profit": 68,  "pips": 68,  "dur": "2h14m", "time": "28/04 23:58"},
            {"ticket": 19041981, "symbol": "BTCUSDm",  "type": "SELL", "lots": 0.10,
             "open": 64200,   "close": 63100,   "profit": 110, "pips": 110, "dur": "5h22m", "time": "28/04 22:10"},
            {"ticket": 19041982, "symbol": "ETCUSDm",  "type": "BUY",  "lots": 0.10,
             "open": 17.80,   "close": 18.40,   "profit": 60,  "pips": 60,  "dur": "3h05m", "time": "28/04 21:45"},
            {"ticket": 19041983, "symbol": "XAUUSDm", "type": "BUY",  "lots": 0.10,
             "open": 2325.00, "close": 2323.50, "profit": -15, "pips": -15, "dur": "45m",   "time": "28/04 21:00"},
            {"ticket": 19041984, "symbol": "BTCUSDm",  "type": "SELL", "lots": 0.05,
             "open": 63900,   "close": 63200,   "profit": 35,  "pips": 35,  "dur": "1h30m", "time": "28/04 20:30"},
        ]

    @staticmethod
    def is_available() -> bool:
        return _MT5_AVAILABLE
