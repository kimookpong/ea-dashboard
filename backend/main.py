"""
EA Dashboard — FastAPI backend.
Serves the frontend at / and exposes /api/* + /ws.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Optional, Set

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .database import (
    init_db, get_all_strategies, get_strategy,
    create_strategy, update_strategy, delete_strategy,
    get_trade_log, get_setting, set_setting,
    get_all_accounts, save_account, touch_account, delete_account,
)
from .mt5_connector import MT5Connector
from .strategy_engine import StrategyEngine
from .indicators import compute_all, compute_signal, inds_to_json

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"

app = FastAPI(title="EA Dashboard", version="2.0")

# Core singletons
connector = MT5Connector()
engine    = StrategyEngine(connector)


# ── WebSocket manager ─────────────────────────────────────────────────────────

class WSManager:
    def __init__(self):
        self._clients: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._clients.add(ws)
        logger.info("WS client connected — total: %d", len(self._clients))

    def disconnect(self, ws: WebSocket):
        self._clients.discard(ws)
        logger.info("WS client disconnected — total: %d", len(self._clients))

    async def broadcast(self, data: dict):
        if not self._clients:
            return
        text = json.dumps(data, default=str)
        dead: Set[WebSocket] = set()
        for ws in list(self._clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.add(ws)
        self._clients -= dead

ws_manager = WSManager()
engine.set_broadcast(ws_manager.broadcast)


# ── Background polling loop ───────────────────────────────────────────────────

async def _poll_loop():
    tick = 0
    while True:
        try:
            if connector.connected and ws_manager._clients:
                tick += 1

                ticks = connector.get_ticks()
                await ws_manager.broadcast({"type": "tick", "data": ticks})

                if tick % 5 == 0:
                    account = connector.get_account()
                    await ws_manager.broadcast({"type": "account", "data": account})

                if tick % 3 == 0:
                    positions = connector.get_positions()
                    await ws_manager.broadcast({"type": "positions", "data": positions})

        except Exception as exc:
            logger.exception("Poll loop error: %s", exc)

        await asyncio.sleep(1)


@app.on_event("startup")
async def _startup():
    init_db()
    asyncio.create_task(_poll_loop())
    await engine.start_enabled()
    logger.info("EA Dashboard started — MT5 available: %s", MT5Connector.is_available())


# ── Pydantic models ───────────────────────────────────────────────────────────

class ConnectReq(BaseModel):
    account: int
    password: str
    server: str
    bridge_url: str = ""
    nickname:   str = ""
    save:       bool = True   # บันทึกบัญชีนี้ไว้ใช้ครั้งต่อไป

class StrategyCreateReq(BaseModel):
    name: str
    symbol: str
    timeframe: str = "M15"
    direction: str = "Both"
    indicators: list = []
    params: dict = {}

class StrategyUpdateReq(BaseModel):
    name: Optional[str] = None
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    direction: Optional[str] = None
    indicators: Optional[list] = None
    params: Optional[dict] = None


# ── API routes ────────────────────────────────────────────────────────────────

@app.post("/api/connect")
async def api_connect(req: ConnectReq):
    result = connector.connect(req.account, req.password, req.server,
                               bridge_url=req.bridge_url)
    if result["success"]:
        set_setting("last_account",    str(req.account))
        set_setting("last_server",     req.server)
        set_setting("last_bridge_url", req.bridge_url)
        if req.save:
            acct_id = save_account({
                "account":    req.account,
                "password":   req.password,
                "server":     req.server,
                "bridge_url": req.bridge_url,
                "nickname":   req.nickname,
            })
            result["account_id"] = acct_id
        await engine.start_enabled()
    return result


@app.post("/api/disconnect")
async def api_disconnect():
    for s in get_all_strategies():
        if s["enabled"]:
            await engine.disable(s["id"])
    connector.disconnect()
    return {"success": True}


@app.get("/api/status")
async def api_status():
    return {
        "connected":      connector.connected,
        "mode":           connector.mode,
        "mt5_available":  MT5Connector.is_available(),
        "last_account":   get_setting("last_account"),
        "last_server":    get_setting("last_server"),
        "last_bridge_url": get_setting("last_bridge_url", ""),
    }


@app.get("/api/account")
async def api_account():
    if not connector.connected:
        raise HTTPException(503, "ยังไม่ได้เชื่อมต่อ MT5")
    return connector.get_account()


@app.get("/api/ticks")
async def api_ticks():
    if not connector.connected:
        raise HTTPException(503, "ยังไม่ได้เชื่อมต่อ MT5")
    return connector.get_ticks()


@app.get("/api/positions")
async def api_positions():
    if not connector.connected:
        raise HTTPException(503, "Not connected")
    return connector.get_positions()


@app.get("/api/history")
async def api_history(days: int = 7):
    if not connector.connected:
        raise HTTPException(503, "Not connected")
    return connector.get_history(days)


# ── Account management ────────────────────────────────────────────────────────

@app.get("/api/accounts")
async def api_list_accounts():
    accounts = get_all_accounts()
    # Mask password — send only last 2 chars
    for a in accounts:
        pw = a.get("password", "")
        a["password_hint"] = ("•" * max(0, len(pw) - 2)) + pw[-2:] if pw else ""
        a["password"] = ""   # never send plaintext to frontend
    return accounts


@app.post("/api/accounts")
async def api_save_account(data: dict):
    id_ = save_account(data)
    return {"success": True, "id": id_}


@app.delete("/api/accounts/{id_}")
async def api_delete_account(id_: int):
    delete_account(id_)
    return {"success": True}


@app.post("/api/accounts/{id_}/connect")
async def api_connect_saved(id_: int):
    """เชื่อมต่อโดยใช้บัญชีที่บันทึกไว้ (password ดึงจาก DB)"""
    conn = __import__('sqlite3').connect(str(__import__('pathlib').Path(__file__).parent.parent / "data" / "ea_dashboard.db"))
    conn.row_factory = __import__('sqlite3').Row
    row = conn.execute("SELECT * FROM accounts WHERE id=?", (id_,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "ไม่พบบัญชี")
    a = dict(row)
    result = connector.connect(a["account"], a["password"], a["server"],
                               bridge_url=a.get("bridge_url", ""))
    if result["success"]:
        touch_account(id_)
        set_setting("last_account",    str(a["account"]))
        set_setting("last_server",     a["server"])
        set_setting("last_bridge_url", a.get("bridge_url", ""))
        await engine.start_enabled()
    return result


# ── Strategy CRUD ─────────────────────────────────────────────────────────────

@app.get("/api/strategies")
async def api_list_strategies():
    rows = get_all_strategies()
    result = []
    for s in rows:
        s["is_running"] = engine.is_running(s["id"])
        sig = engine.get_signal(s["id"])
        if sig:
            s["signal"]      = sig["signal"]
            s["signal_data"] = sig
        result.append(s)
    return result


@app.post("/api/strategies")
async def api_create_strategy(req: StrategyCreateReq):
    id_ = create_strategy(req.model_dump())
    return {"success": True, "id": id_}


@app.put("/api/strategies/{id_}")
async def api_update_strategy(id_: int, req: StrategyUpdateReq):
    s = get_strategy(id_)
    if not s:
        raise HTTPException(404, "Strategy not found")
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    update_strategy(id_, patch)
    return {"success": True}


@app.delete("/api/strategies/{id_}")
async def api_delete_strategy(id_: int):
    if engine.is_running(id_):
        await engine.disable(id_)
    delete_strategy(id_)
    return {"success": True}


@app.post("/api/strategies/{id_}/toggle")
async def api_toggle_strategy(id_: int):
    s = get_strategy(id_)
    if not s:
        raise HTTPException(404, "Strategy not found")
    if s["enabled"]:
        await engine.disable(id_)
        return {"enabled": False, "status": "stopped"}
    if not connector.connected:
        raise HTTPException(400, "Connect to MT5 first")
    await engine.enable(id_)
    return {"enabled": True, "status": "running"}


@app.get("/api/strategies/{id_}/chart")
async def api_strategy_chart(id_: int, count: int = 120):
    s = get_strategy(id_)
    if not s:
        raise HTTPException(404, "Strategy not found")
    indicators = s["indicators"] if isinstance(s["indicators"], list) else []
    ohlcv  = connector.get_ohlcv(s["symbol"], s["timeframe"], count)
    inds   = compute_all(ohlcv, indicators)
    signal = compute_signal(inds, indicators, ohlcv["closes"])
    return {
        "ohlcv":      ohlcv,
        "indicators": inds_to_json(inds),
        "signal":     signal,
    }


@app.get("/api/strategies/{id_}/trades")
async def api_strategy_trades(id_: int):
    return get_trade_log(strategy_id=id_)


@app.post("/api/strategies/{id_}/params")
async def api_update_params(id_: int, params: dict):
    s = get_strategy(id_)
    if not s:
        raise HTTPException(404, "Strategy not found")
    existing = s["params"] if isinstance(s["params"], dict) else {}
    existing.update(params)
    update_strategy(id_, {"params": existing})
    return {"success": True}


# ── WebSocket ─────────────────────────────────────────────────────────────────

@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    # Send current state immediately
    if connector.connected:
        await websocket.send_text(json.dumps({
            "type":    "connected",
            "mode":    connector.mode,
            "account": connector.get_account(),
        }))
        await websocket.send_text(json.dumps({
            "type": "positions",
            "data": connector.get_positions(),
        }))
    try:
        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=25.0)
                msg = json.loads(raw)
                # Handle client → server messages if needed
                if msg.get("type") == "ping":
                    await websocket.send_text('{"type":"pong"}')
            except asyncio.TimeoutError:
                await websocket.send_text('{"type":"ping"}')
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


# ── Static / Frontend ─────────────────────────────────────────────────────────

@app.get("/")
async def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


# Mount frontend assets (CSS, JS, images if any)
if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="assets")
