# EA Dashboard — MT5 Monitor v2

แดชบอร์ดสำหรับ monitoring และ auto-trade EA ผ่าน MetaTrader 5  
รองรับทั้งเชื่อมต่อโดยตรง (Windows) และผ่าน Bridge (macOS/Linux)

---

## สถาปัตยกรรม

```
macOS / Linux                    Windows (MT5 installed)
┌──────────────────────┐         ┌──────────────────────────┐
│  python run.py       │──HTTP───│  python bridge/           │
│  localhost:8000      │         │  mt5_bridge.py :8765      │
│                      │         │                          │
│  FastAPI + WebSocket │         │  MetaTrader5 Terminal    │
│  SQLite (strategies) │         │  (Real / Demo account)   │
└──────────────────────┘         └──────────────────────────┘
         │
    Browser
    http://localhost:8000
```

---

## โครงสร้างโปรเจกต์

```
ea-dashboard/
├── run.py                    ← จุดเริ่มต้น — รันเซิร์ฟเวอร์หลัก
├── requirements.txt          ← Python dependencies (dashboard)
├── backend/
│   ├── main.py               ← FastAPI app, REST API, WebSocket
│   ├── mt5_connector.py      ← เชื่อมต่อ MT5 (live / bridge / simulation)
│   ├── indicators.py         ← ตัวชี้วัด: EMA, RSI, MACD, BB, ATR, 9K
│   ├── database.py           ← SQLite: strategies, accounts, trade log
│   └── strategy_engine.py   ← คำนวณสัญญาณ + auto-trade loop
├── bridge/
│   ├── mt5_bridge.py         ← Bridge server (รันบน Windows)
│   └── requirements.txt      ← deps สำหรับ bridge (ต้องมี MetaTrader5)
├── frontend/
│   └── index.html            ← Dashboard UI (single-page app)
└── data/                     ← SQLite database (สร้างอัตโนมัติ, gitignored)
```

---

## ติดตั้งและใช้งาน

### ความต้องการ

- Python 3.9+
- MetaTrader 5 Terminal (ถ้าต้องการเชื่อมต่อจริง — Windows เท่านั้น)

---

### 1. รันบน Windows (เชื่อมต่อ MT5 โดยตรง)

```bash
pip install -r requirements.txt
pip install MetaTrader5        # เพิ่มสำหรับ Windows
python run.py
```

เปิดเบราว์เซอร์ที่ `http://localhost:8000`  
ใส่บัญชี + รหัสผ่าน + เซิร์ฟเวอร์ → กด **เชื่อมต่อ MT5**

---

### 2. รันบน macOS / Linux (ผ่าน Bridge)

**ขั้นตอนที่ 1 — เซิร์ฟเวอร์ Bridge (บน Windows ที่มี MT5):**

```bash
cd bridge
pip install -r requirements.txt
python mt5_bridge.py
# แสดง IP เครือข่าย เช่น http://192.168.1.100:8765
```

**ขั้นตอนที่ 2 — Dashboard (บน Mac):**

```bash
pip3 install -r requirements.txt
python3 run.py
```

เปิด `http://localhost:8000`  
ใส่บัญชี + รหัสผ่าน + เซิร์ฟเวอร์  
ช่อง **Bridge URL** → `http://192.168.1.100:8765`

---

### 3. โหมดจำลอง (ไม่ต้องมี MT5)

กด **เข้าสู่ระบบทดลอง (Demo)** ในหน้าเชื่อมต่อ — ระบบจะสร้างข้อมูลราคาและ position จำลองอัตโนมัติ

---

## ฟีเจอร์หลัก

| ฟีเจอร์ | รายละเอียด |
|---------|-----------|
| **เชื่อมต่อ MT5** | Direct (Windows), Bridge (macOS), Demo simulation |
| **จัดการบัญชี** | บันทึกหลายบัญชี, เชื่อมต่อด้วยคลิกเดียว, ลบได้ |
| **ราคาสด** | BTCUSDm, ETCUSDm, XAUUSDm อัปเดตทุก 1 วินาที via WebSocket |
| **Strategies** | สร้าง/แก้ไข/ลบ, บันทึกใน SQLite |
| **ตัวชี้วัด** | EMA (9/21/50), 9K Indicator, RSI, MACD, Bollinger, ATR, Stochastic |
| **9K Indicator** | แถบ EMA9 + Momentum Oscillator (custom) |
| **Auto Trade** | วางออร์เดอร์อัตโนมัติเมื่อได้สัญญาณ (เปิด/ปิดได้ต่อ strategy) |
| **กราฟทุน** | Equity curve live, เลือก timeframe 1W/1M/3M/ALL |
| **Open Trades** | ตารางออร์เดอร์เปิดพร้อม P&L สด |
| **ประวัติ** | ประวัติการเทรดจาก MT5 |
| **Risk Panel** | Drawdown, Margin, exposure ต่อ symbol |
| **ภาษาไทย** | UI ภาษาไทยทั้งหมด |

---

## API Endpoints

| Method | Path | คำอธิบาย |
|--------|------|----------|
| `POST` | `/api/connect` | เชื่อมต่อ MT5 |
| `POST` | `/api/disconnect` | ตัดการเชื่อมต่อ |
| `GET`  | `/api/status` | สถานะการเชื่อมต่อ |
| `GET`  | `/api/accounts` | รายการบัญชีที่บันทึก |
| `POST` | `/api/accounts` | บันทึกบัญชีใหม่ |
| `DELETE` | `/api/accounts/{id}` | ลบบัญชี |
| `POST` | `/api/accounts/{id}/connect` | เชื่อมต่อด้วยบัญชีที่บันทึก |
| `GET`  | `/api/positions` | ออร์เดอร์เปิด |
| `GET`  | `/api/history` | ประวัติการเทรด |
| `GET`  | `/api/strategies` | รายการ strategies |
| `POST` | `/api/strategies` | สร้าง strategy |
| `PUT`  | `/api/strategies/{id}` | แก้ไข strategy |
| `DELETE` | `/api/strategies/{id}` | ลบ strategy |
| `POST` | `/api/strategies/{id}/toggle` | เปิด/ปิด strategy |
| `GET`  | `/api/strategies/{id}/chart` | ข้อมูล OHLCV + indicators |
| `WS`   | `/ws` | WebSocket stream (ticks, account, positions, signals) |

---

## WebSocket Messages

**Server → Browser:**

```json
{ "type": "tick",      "data": { "BTCUSDm": { "bid": 63420, "ask": 63421, "change_pct": 1.24 } } }
{ "type": "account",   "data": { "balance": 25000, "equity": 25134, "profit": 134 } }
{ "type": "positions", "data": [...] }
{ "type": "signal",    "strategy_id": 1, "signal": "BUY", "rsi": 42.1, "nk": { "osc": -30 } }
{ "type": "trade_opened", "symbol": "XAUUSDm", "order_type": "BUY", "price": 2324.8 }
```

---

## ตัวชี้วัด 9K

ตัวชี้วัด custom ที่คำนวณจาก EMA9 + ATR9:

```
Upper Band = EMA(9) + 1.5 × ATR(9)
Lower Band = EMA(9) - 1.5 × ATR(9)
Oscillator = (Close - EMA9) / (Upper - Lower) × 100
```

- **Oscillator > +60** → Overbought (สัญญาณ SELL)
- **Oscillator < -60** → Oversold (สัญญาณ BUY)
- ใช้ร่วมกับ RSI และ EMA crossover เพื่อยืนยันสัญญาณ

---

## สัญญาณ (Signal Logic)

คะแนนรวมจากตัวชี้วัดที่เลือก:

| ตัวชี้วัด | เงื่อนไข | คะแนน |
|----------|---------|------|
| 9K Osc > 60 | Overbought | −2 |
| 9K Osc < −60 | Oversold | +2 |
| RSI > 70 | Overbought | −2 |
| RSI < 30 | Oversold | +2 |
| EMA9 > EMA21 | Uptrend | +1 |
| MACD Hist > 0 | Bullish | +1 |

**คะแนน ≥ +2 → BUY, ≤ −2 → SELL, อื่น → NEUTRAL**

---

## Symbols ที่รองรับ

| Symbol | คำอธิบาย |
|--------|---------|
| `BTCUSDm` | Bitcoin / US Dollar |
| `ETCUSDm` | Ethereum Classic / US Dollar |
| `XAUUSDm` | Gold / US Dollar |

---

## หมายเหตุด้านความปลอดภัย

- รหัสผ่านบัญชีเก็บในไฟล์ SQLite ที่ `data/ea_dashboard.db` (เครื่องท้องถิ่น)
- ไฟล์ `data/` อยู่ใน `.gitignore` — ไม่ถูก commit
- Bridge server เปิด CORS แบบกว้าง (`*`) — ควรรันในเครือข่ายส่วนตัวเท่านั้น
- Auto Trade จะวางออร์เดอร์จริงเมื่อเปิดใช้และเชื่อมต่อ MT5 — ทดสอบด้วยบัญชี Demo ก่อนเสมอ
