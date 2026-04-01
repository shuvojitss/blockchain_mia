import hashlib
import json
import os
import pandas as pd
import requests
from datetime import datetime, timezone
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
import uvicorn
from config import WORKER_NODES

app = FastAPI()

# ---------------- Paths ----------------
EXCEL_PATH = "alerts.xlsx"
BACKUP_EXCEL = "alerts_backup.xlsx"
BLOCKCHAIN_FILE = "blockchain.json"

# ---------------- Shared Genesis (MUST MATCH WORKER) ----------------
GENESIS_INDEX = 0
GENESIS_TIMESTAMP = "2025-01-01 00:00:00"
GENESIS_EXCEL_HASH = "GENESIS"
GENESIS_PREV_HASH = "0"

# ---------------- Utility Functions ----------------
def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()

def ensure_excel_exists():
    if not os.path.exists(EXCEL_PATH):
        df = pd.DataFrame(columns=["Alert Message", "Time"])
        df.to_excel(EXCEL_PATH, index=False)

def hash_excel(path: str) -> str:
    df = pd.read_excel(path)
    df = df.sort_index(axis=1)  # ensure stable column order
    return compute_hash(df.to_csv(index=False))

# ---------------- Block ----------------
class Block:
    def __init__(self, index, timestamp, excel_hash, prev_hash, hash=None):
        self.index = index
        self.timestamp = timestamp
        self.excel_hash = excel_hash
        self.prev_hash = prev_hash
        self.hash = hash or self.calculate_hash()

    def calculate_hash(self):
        raw = f"{self.index}{self.timestamp}{self.excel_hash}{self.prev_hash}"
        return compute_hash(raw)

    def to_dict(self):
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "excel_hash": self.excel_hash,
            "prev_hash": self.prev_hash,
            "hash": self.hash
        }

    @staticmethod
    def from_dict(data):
        return Block(
            data["index"],
            data["timestamp"],
            data["excel_hash"],
            data["prev_hash"],
            data["hash"]
        )

# ---------------- Blockchain ----------------
class Blockchain:
    def __init__(self):
        self.chain = []
        self._baseline_signature = None
        self.load_chain()

    def _file_signature(self):
        if not os.path.exists(BLOCKCHAIN_FILE):
            return None

        with open(BLOCKCHAIN_FILE, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def reload_from_disk(self):
        if not os.path.exists(BLOCKCHAIN_FILE):
            self.chain = []
            return False

        try:
            with open(BLOCKCHAIN_FILE, "r") as f:
                data = json.load(f)
            self.chain = [Block.from_dict(b) for b in data]
            return True
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            self.chain = []
            return False

    def create_genesis(self):
        genesis = Block(
            GENESIS_INDEX,
            GENESIS_TIMESTAMP,
            GENESIS_EXCEL_HASH,
            GENESIS_PREV_HASH
        )
        self.chain = [genesis]
        self.save_chain()

    def load_chain(self):
        if not os.path.exists(BLOCKCHAIN_FILE):
            self.create_genesis()
            return True

        loaded = self.reload_from_disk()
        if loaded:
            self._baseline_signature = self._file_signature()
        return loaded

    def save_chain(self):
        with open(BLOCKCHAIN_FILE, "w") as f:
            json.dump([b.to_dict() for b in self.chain], f, indent=4)
        self._baseline_signature = self._file_signature()

    def file_changed(self):
        return self._file_signature() != self._baseline_signature

    def add_block(self, excel_hash):
        if not self.reload_from_disk():
            raise ValueError("Blockchain file is missing or invalid")

        if self.file_changed():
            raise ValueError("Blockchain file was modified externally")

        if not self.chain:
            raise ValueError("Blockchain is unavailable")

        prev = self.chain[-1]
        block = Block(
            prev.index + 1,
            datetime.now(timezone.utc).isoformat(),
            excel_hash,
            prev.hash
        )
        self.chain.append(block)
        self.save_chain()
        return block

    def verify_chain(self):
        if not self.reload_from_disk():
            return False

        for i in range(1, len(self.chain)):
            curr = self.chain[i]
            prev = self.chain[i - 1]

            if curr.prev_hash != prev.hash:
                return False

            if curr.hash != curr.calculate_hash():
                return False

        return True

    def verify_excel(self):
        if not self.reload_from_disk():
            return False

        if not self.chain:
            return False

        if not os.path.exists(EXCEL_PATH):
            return False
        return hash_excel(EXCEL_PATH) == self.chain[-1].excel_hash

blockchain = Blockchain()
ensure_excel_exists()

# ---------------- Backup ----------------
def backup_excel():
    if os.path.exists(EXCEL_PATH):
        df = pd.read_excel(EXCEL_PATH)
        df.to_excel(BACKUP_EXCEL, index=False)

# ---------------- Broadcast ----------------
def broadcast_block(block):
    for node in WORKER_NODES:
        try:
            r = requests.post(
                node + "/sync_block",
                json=block.to_dict(),
                timeout=10
            )
            if r.status_code == 200:
                print(f"✅ Synced with {node}")
            else:
                print(f"⚠️ Rejected by {node}")
        except Exception as e:
            print(f"❌ Failed to reach {node}: {e}")

# ---------------- API ----------------
@app.post("/add_alert")
async def add_alert(request: Request):
    data = await request.json()
    alert = data.get("alert")

    if not alert or " | " not in alert:
        return JSONResponse(content={"error": "Invalid alert format"}, status_code=400)

    message, time = alert.split(" | ")

    if not blockchain.reload_from_disk():
        return JSONResponse(content={"error": "Blockchain file is missing or invalid"}, status_code=500)

    if blockchain.file_changed():
        return JSONResponse(content={"error": "Blockchain file was modified externally"}, status_code=409)

    ensure_excel_exists()
    df = pd.read_excel(EXCEL_PATH)

    # Avoid duplicates
    if ((df["Alert Message"] == message) & (df["Time"] == time)).any():
        return {"status": "duplicate", "alert": alert}

    df = pd.concat(
        [df, pd.DataFrame([{"Alert Message": message, "Time": time}])],
        ignore_index=True
    )
    df.to_excel(EXCEL_PATH, index=False)

    excel_hash = hash_excel(EXCEL_PATH)
    try:
        block = blockchain.add_block(excel_hash)
    except ValueError as exc:
        return JSONResponse(content={"error": str(exc)}, status_code=500)

    backup_excel()
    broadcast_block(block)

    return {"status": "alert added", "block": block.to_dict()}

@app.get("/verify")
def verify():
    blockchain_valid = blockchain.verify_chain()
    file_changed = blockchain.file_changed()
    return {
        "blockchain_valid": blockchain_valid,
        "file_changed": file_changed,
        "integrity_ok": blockchain_valid and not file_changed,
        "excel_intact": blockchain.verify_excel(),
        "blocks": len(blockchain.chain)
    }

@app.get("/get_chain")
def get_chain():
    if not blockchain.reload_from_disk():
        return JSONResponse(content={"error": "Blockchain file is missing or invalid"}, status_code=500)

    return {"chain": [b.to_dict() for b in blockchain.chain]}

@app.get("/download_excel")
def download_excel():
    ensure_excel_exists()
    return FileResponse(EXCEL_PATH, filename=EXCEL_PATH)

@app.get("/")
def home():
    return PlainTextResponse("Leader Node Running (Stable Genesis)")

# ---------------- Run ----------------
if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=5000)
