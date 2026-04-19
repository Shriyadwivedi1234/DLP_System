"""Simulated blockchain layer — append-only, hash-chained blocks in MongoDB.

Every write (register, approve, upload, download, access change, delete) creates
a Transaction. Blocks are mined (sealed) on-demand when a minimum of MIN_TX_PER_BLOCK
pending transactions have been queued, or when explicitly mined.
"""
from __future__ import annotations
import json
import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

from models import Block, Transaction
from crypto_utils import keccak_like


GENESIS_HASH = "0x" + "0" * 64
MINER_ADDR = "0x0000000000000000000000000000000000000001"


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tx_hash(payload: Dict[str, Any], tx_type: str, from_wallet: str, ts: str, nonce: int) -> str:
    raw = json.dumps(
        {"t": tx_type, "f": from_wallet, "p": payload, "ts": ts, "n": nonce},
        sort_keys=True,
        default=str,
    )
    return keccak_like(raw)


def _merkle_root(tx_hashes: List[str]) -> str:
    if not tx_hashes:
        return GENESIS_HASH
    layer = list(tx_hashes)
    while len(layer) > 1:
        if len(layer) % 2 == 1:
            layer.append(layer[-1])
        nxt = []
        for i in range(0, len(layer), 2):
            h = hashlib.sha256((layer[i] + layer[i + 1]).encode()).hexdigest()
            nxt.append("0x" + h)
        layer = nxt
    return layer[0]


async def _next_nonce(db: AsyncIOMotorDatabase, from_wallet: str) -> int:
    count = await db.transactions.count_documents({"from_wallet": from_wallet})
    return count


async def _next_block_number(db: AsyncIOMotorDatabase) -> int:
    last = await db.blocks.find_one({}, sort=[("number", -1)], projection={"_id": 0})
    return (last["number"] + 1) if last else 0


async def ensure_genesis(db: AsyncIOMotorDatabase) -> None:
    if await db.blocks.count_documents({}) == 0:
        genesis = Block(
            number=0,
            hash=keccak_like("genesis"),
            parent_hash=GENESIS_HASH,
            timestamp=_iso(),
            miner=MINER_ADDR,
            tx_count=0,
            tx_hashes=[],
            merkle_root=GENESIS_HASH,
        )
        await db.blocks.insert_one(genesis.model_dump())


async def submit_tx(
    db: AsyncIOMotorDatabase,
    tx_type: str,
    from_wallet: str,
    payload: Dict[str, Any],
    to_wallet: str = "0x0000000000000000000000000000000000000000",
) -> Transaction:
    ts = _iso()
    nonce = await _next_nonce(db, from_wallet)
    th = _tx_hash(payload, tx_type, from_wallet, ts, nonce)
    tx = Transaction(
        tx_hash=th,
        tx_type=tx_type,
        from_wallet=from_wallet,
        to_wallet=to_wallet,
        payload=payload,
        gas=21000 + len(json.dumps(payload, default=str)) * 4,
        nonce=nonce,
        timestamp=ts,
    )
    await db.transactions.insert_one(tx.model_dump())
    # Mine a new block for each tx (simple model, mirrors Ganache auto-mine)
    await mine_block(db, [th])
    # Refresh tx with block_number
    updated = await db.transactions.find_one({"tx_hash": th}, {"_id": 0})
    return Transaction(**updated) if updated else tx


async def mine_block(db: AsyncIOMotorDatabase, tx_hashes: List[str]) -> Block:
    await ensure_genesis(db)
    parent = await db.blocks.find_one({}, sort=[("number", -1)], projection={"_id": 0})
    number = (parent["number"] + 1) if parent else 1
    parent_hash = parent["hash"] if parent else GENESIS_HASH
    ts = _iso()
    mroot = _merkle_root(tx_hashes)
    block_hash = keccak_like(f"{number}|{parent_hash}|{mroot}|{ts}")
    block = Block(
        number=number,
        hash=block_hash,
        parent_hash=parent_hash,
        timestamp=ts,
        miner=MINER_ADDR,
        tx_count=len(tx_hashes),
        tx_hashes=tx_hashes,
        merkle_root=mroot,
    )
    await db.blocks.insert_one(block.model_dump())
    # update txs with block number
    await db.transactions.update_many(
        {"tx_hash": {"$in": tx_hashes}},
        {"$set": {"block_number": number}},
    )
    return block


async def get_blocks(db: AsyncIOMotorDatabase, limit: int = 50) -> List[dict]:
    return await db.blocks.find({}, {"_id": 0}).sort("number", -1).to_list(limit)


async def get_transactions(db: AsyncIOMotorDatabase, limit: int = 100, wallet: Optional[str] = None) -> List[dict]:
    q: Dict[str, Any] = {}
    if wallet:
        q = {"$or": [{"from_wallet": wallet}, {"to_wallet": wallet}]}
    return await db.transactions.find(q, {"_id": 0}).sort("timestamp", -1).to_list(limit)


async def get_block(db: AsyncIOMotorDatabase, number: int) -> Optional[dict]:
    return await db.blocks.find_one({"number": number}, {"_id": 0})


async def get_tx(db: AsyncIOMotorDatabase, tx_hash: str) -> Optional[dict]:
    return await db.transactions.find_one({"tx_hash": tx_hash}, {"_id": 0})


async def chain_stats(db: AsyncIOMotorDatabase) -> dict:
    blocks = await db.blocks.count_documents({})
    txs = await db.transactions.count_documents({})
    last = await db.blocks.find_one({}, sort=[("number", -1)], projection={"_id": 0})
    return {
        "blocks": blocks,
        "transactions": txs,
        "last_block_hash": last["hash"] if last else GENESIS_HASH,
        "last_block_number": last["number"] if last else 0,
        "chain_id": 1337,
        "network": "ObsidianChain (Simulated)",
    }
