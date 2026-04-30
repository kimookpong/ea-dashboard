"""
Strategy Engine — manages enabled strategies, computes signals,
and optionally places orders via the MT5 connector.
"""

import asyncio
import json
import logging
import random
from datetime import datetime
from typing import Dict, Optional, Callable, Awaitable

from .indicators import compute_all, compute_signal, inds_to_json
from .database import (
    get_all_strategies, get_strategy, update_strategy,
    log_trade_open, log_trade_close,
)

logger = logging.getLogger(__name__)

BroadcastFn = Callable[[dict], Awaitable[None]]

# Timeframe → poll interval in seconds
_TF_POLL = {
    "M1": 10, "M5": 20, "M15": 30, "M30": 60,
    "H1": 120, "H4": 300, "D1": 600,
}


class StrategyEngine:
    def __init__(self, connector):
        self.connector = connector
        self._tasks: Dict[int, asyncio.Task] = {}
        self._signals: Dict[int, dict] = {}
        self._broadcast: Optional[BroadcastFn] = None
        # Track open sim positions per strategy
        self._open_trades: Dict[int, list] = {}

    def set_broadcast(self, fn: BroadcastFn):
        self._broadcast = fn

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def start_enabled(self):
        """Re-enable all strategies that were running before restart."""
        for s in get_all_strategies():
            if s["enabled"]:
                await self._start(s["id"])

    async def enable(self, strategy_id: int):
        if strategy_id in self._tasks:
            return
        await self._start(strategy_id)

    async def disable(self, strategy_id: int):
        task = self._tasks.pop(strategy_id, None)
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        update_strategy(strategy_id, {"enabled": 0, "status": "stopped"})
        self._signals.pop(strategy_id, None)

    def is_running(self, strategy_id: int) -> bool:
        return strategy_id in self._tasks

    def get_signal(self, strategy_id: int) -> Optional[dict]:
        return self._signals.get(strategy_id)

    async def _start(self, strategy_id: int):
        task = asyncio.create_task(self._run(strategy_id))
        self._tasks[strategy_id] = task
        update_strategy(strategy_id, {"enabled": 1, "status": "running"})

    # ── Main strategy loop ────────────────────────────────────────────────────

    async def _run(self, strategy_id: int):
        try:
            while True:
                s = get_strategy(strategy_id)
                if s is None:
                    break

                indicators = (
                    s["indicators"] if isinstance(s["indicators"], list)
                    else json.loads(s["indicators"])
                )
                params = (
                    s["params"] if isinstance(s["params"], dict)
                    else json.loads(s["params"])
                )

                # Fetch OHLCV
                ohlcv = self.connector.get_ohlcv(s["symbol"], s["timeframe"], 120)

                # Compute indicators
                inds = compute_all(ohlcv, indicators)

                # Compute signal
                signal = compute_signal(inds, indicators, ohlcv["closes"])

                # Build signal payload
                last = len(ohlcv["closes"]) - 1
                sig_data: dict = {
                    "strategy_id": strategy_id,
                    "signal": signal,
                    "symbol": s["symbol"],
                    "timeframe": s["timeframe"],
                    "timestamp": datetime.now().isoformat(),
                }

                if "9k" in indicators and "nineK" in inds:
                    nk = inds["nineK"]
                    sig_data["nk"] = {
                        "osc":    round(float(nk["osc"][last]),    2),
                        "center": round(float(nk["center"][last]), 4),
                        "upper":  round(float(nk["upper"][last]),  4),
                        "lower":  round(float(nk["lower"][last]),  4),
                    }
                if "rsi" in indicators and "rsi" in inds:
                    rsi_arr = inds["rsi"]
                    rs = next(
                        (float(v) for v in reversed(rsi_arr.tolist()) if v == v),
                        50.0,
                    )
                    sig_data["rsi"] = round(rs, 2)
                if "ema" in indicators and "ema9" in inds:
                    sig_data["ema9"]  = round(float(inds["ema9"][last]),  4)
                    sig_data["ema21"] = round(float(inds["ema21"][last]), 4)

                self._signals[strategy_id] = sig_data
                update_strategy(strategy_id, {"signal": signal})

                # Auto-trade logic (only when connector is live or simulation)
                if s["enabled"] and params.get("auto_trade", False):
                    await self._maybe_trade(strategy_id, s, params, signal, ohlcv)

                # Broadcast
                if self._broadcast:
                    await self._broadcast({"type": "signal", **sig_data})

                poll = _TF_POLL.get(s["timeframe"], 30)
                await asyncio.sleep(poll)

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Strategy %d crashed: %s", strategy_id, exc)
            update_strategy(strategy_id, {"status": "error", "enabled": 0})
            if self._broadcast:
                await self._broadcast({
                    "type": "strategy_error",
                    "strategy_id": strategy_id,
                    "error": str(exc),
                })
            self._tasks.pop(strategy_id, None)

    # ── Auto-trade ────────────────────────────────────────────────────────────

    async def _maybe_trade(self, strategy_id: int, s: dict, params: dict,
                           signal: str, ohlcv: dict):
        if signal == "NEUTRAL":
            return

        open_count = len(self._open_trades.get(strategy_id, []))
        max_trades = int(params.get("max_trades", 3))
        if open_count >= max_trades:
            return

        lot  = float(params.get("lot", 0.01))
        sl   = float(params.get("sl", 30))
        tp   = float(params.get("tp", 60))
        magic = int(s.get("magic_number", 0))

        # Determine SL/TP prices from current price
        current = ohlcv["closes"][-1]
        pip = 1.0 if s["symbol"] == "BTCUSDm" else 0.01
        if signal == "BUY":
            sl_price = round(current - sl * pip, 2)
            tp_price = round(current + tp * pip, 2)
        else:
            sl_price = round(current + sl * pip, 2)
            tp_price = round(current - tp * pip, 2)

        result = self.connector.send_order(
            symbol=s["symbol"], order_type=signal, lots=lot,
            sl=sl_price, tp=tp_price, magic=magic, comment=s["name"],
        )

        if result.get("success"):
            ticket = result.get("ticket", 0)
            log_id = log_trade_open(
                strategy_id, s["symbol"], signal, lot,
                result.get("price", current), sl_price, tp_price, ticket,
            )
            self._open_trades.setdefault(strategy_id, []).append({
                "log_id": log_id, "ticket": ticket, "signal": signal,
                "open_price": result.get("price", current),
                "sl": sl_price, "tp": tp_price,
            })
            if self._broadcast:
                await self._broadcast({
                    "type": "trade_opened",
                    "strategy_id": strategy_id,
                    "ticket": ticket,
                    "symbol": s["symbol"],
                    "order_type": signal,
                    "lots": lot,
                    "price": result.get("price", current),
                })
