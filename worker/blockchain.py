import hashlib
import json
import os
import pandas as pd
from datetime import datetime
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
import uvicorn

app = FastAPI()

# ---------------- Configuration ----------------
BLOCKCHAIN_FILE = "worker_blockchain.json"
EXCEL_BACKUP = "alerts_worker_backup.xlsx"

GENESIS_BLOCK = {
    "index": 0,
    "timestamp": "2025-01-01 00:00:00",
    "excel_hash": "GENESIS",
    "prev_hash": "0",
    "hash": "1301cfea5156f7ad5befde096452c7152bb9ae9813ca9a9da555e40cc355fb54",
}

# ---------------- Utility ----------------
def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()

# ---------------- Block ----------------
class Block:
    def __init__(self, index, timestamp, excel_hash, prev_hash, block_hash=None):
        self.index = index
        self.timestamp = timestamp
        self.excel_hash = excel_hash
        self.prev_hash = prev_hash
        self.hash = block_hash or self.calculate_hash()

    def calculate_hash(self) -> str:
        raw = f"{self.index}{self.timestamp}{self.excel_hash}{self.prev_hash}"
        return compute_hash(raw)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "excel_hash": self.excel_hash,
            "prev_hash": self.prev_hash,
            "hash": self.hash
        }

    @staticmethod
    def from_dict(data: dict):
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
        genesis = Block.from_dict(GENESIS_BLOCK)
        self.chain = [genesis]
        self.save_chain()

    def load_chain(self):
        if not os.path.exists(BLOCKCHAIN_FILE):
            self.create_genesis()
            return True

        loaded = self.reload_from_disk()

        # Enforce a deterministic genesis block at position 0.
        if loaded and (not self.chain or self.chain[0].to_dict() != GENESIS_BLOCK):
            self.create_genesis()
            loaded = True

        if loaded:
            self._baseline_signature = self._file_signature()

        return loaded

    def save_chain(self):
        with open(BLOCKCHAIN_FILE, "w") as f:
            json.dump([b.to_dict() for b in self.chain], f, indent=4)
        self._baseline_signature = self._file_signature()

    def file_changed(self):
        return self._file_signature() != self._baseline_signature

    def add_block_from_leader(self, data: dict):
        if not self.reload_from_disk():
            return False, "Blockchain file is missing or invalid"

        if self.file_changed():
            return False, "Blockchain file was modified externally"

        last = self.chain[-1]

        # ---- Strict validation ----
        if data["index"] != last.index + 1:
            return False, "Invalid block index"

        if data["prev_hash"] != last.hash:
            return False, "Previous hash mismatch"

        block = Block(
            data["index"],
            data["timestamp"],
            data["excel_hash"],
            data["prev_hash"],
            data["hash"]
        )

        if block.hash != block.calculate_hash():
            return False, "Invalid block hash"

        self.chain.append(block)
        self.save_chain()
        return True, block.index

    def verify_chain(self) -> bool:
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

# ---------------- Initialize ----------------
blockchain = Blockchain()

# ---------------- Worker API ----------------

@app.post("/sync_block")
async def sync_block(request: Request):
    data = await request.json()
    ok, result = blockchain.add_block_from_leader(data)

    if not ok:
        return JSONResponse(content={"status": "rejected", "reason": result}, status_code=400)

    # Ensure Excel placeholder exists
    if not os.path.exists(EXCEL_BACKUP):
        df = pd.DataFrame(columns=["Alert Message", "Time"])
        df.to_excel(EXCEL_BACKUP, index=False)

    print(f"📦 Worker accepted block #{result}")
    return {"status": "block synced", "index": result}

@app.get("/status")
def status():
    if not blockchain.reload_from_disk() or not blockchain.chain:
        return JSONResponse(content={"error": "Blockchain file is missing or invalid"}, status_code=500)

    last = blockchain.chain[-1]
    return {
        "node": "worker",
        "chain_length": len(blockchain.chain),
        "last_index": last.index,
        "last_hash": last.hash
    }

@app.get("/verify")
def verify():
    chain_valid = blockchain.verify_chain()
    file_changed = blockchain.file_changed()
    return {
        "chain_valid": chain_valid,
        "file_changed": file_changed,
        "integrity_ok": chain_valid and not file_changed,
    }

@app.get("/")
def home():
    return PlainTextResponse("Worker Node Running (Persistent Blockchain)")

# ---------------- Run ----------------
if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=5001)
