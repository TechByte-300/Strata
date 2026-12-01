"""Lightweight SwarmLM v1.0 Tracker: Ed25519 seed identity, constant-time auth, WAL SQLite persistence, and hardened Spot-Check."""

from __future__ import annotations

import hmac
import ipaddress
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException

from swarm_lm.asn_lookup import derive_verified_operator_from_url, is_private_or_loopback_peer_url
from swarm_lm.crypto import verify_obj_signature
from swarm_lm.protocol import (
    ChainRequest,
    ChainResponse,
    HeartbeatRequest,
    HopInfo,
    ModelManifest,
    RecommendSliceRequest,
    RecommendSliceResponse,
    SeedRegistration,
    SegmentPlan,
    SpotCheckReport,
)

MAX_SIGNATURE_SKEW_SEC = 300.0


def _validate_seed_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=422, detail="Seed URL must use http:// or https://")
    if not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(status_code=422, detail="Invalid seed URL host or credentials")
    host = parsed.hostname.lower()
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise HTTPException(status_code=422, detail="Disallowed seed IP range")
    except ValueError:
        pass
    return url


@dataclass
class SeedRecord:
    node_id: str
    url: str
    public_key_b64: str
    model_id: str
    layer_start: int
    layer_end: int
    tee_enabled: bool = False
    latency_ms: float = 10.0
    power_limit_pct: int = 10
    vram_budget_mb: int = 2048
    weight_quant: str = "none"
    asn: str = ""
    registered_at: float = field(default_factory=time.time)
    last_heartbeat: float = field(default_factory=time.time)
    tokens_processed: int = 0
    credits: float = 0.0
    last_credit_update: float = field(default_factory=time.time)
    strikes: int = 0
    banned: bool = False
    sign_pub_b64: str | None = None


class TrackerDB:
    """Thread-safe WAL SQLite persistence for node quotas, Ed25519 keys, tokens, strikes, and bans."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seed_ledger (
                    node_id TEXT PRIMARY KEY,
                    tokens_processed INTEGER NOT NULL DEFAULT 0,
                    credits REAL NOT NULL DEFAULT 0.0,
                    last_credit_update REAL NOT NULL,
                    strikes INTEGER NOT NULL DEFAULT 0,
                    banned INTEGER NOT NULL DEFAULT 0,
                    sign_pub_b64 TEXT
                )
                """
            )
            # Migrate existing DBs that lack sign_pub_b64
            cols = {row[1] for row in self._conn.execute("PRAGMA table_info(seed_ledger)").fetchall()}
            if "sign_pub_b64" not in cols:
                self._conn.execute("ALTER TABLE seed_ledger ADD COLUMN sign_pub_b64 TEXT")
            self._conn.commit()

    def load_node(self, node_id: str) -> dict[str, Any] | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT tokens_processed, credits, last_credit_update, strikes, banned, sign_pub_b64 "
                "FROM seed_ledger WHERE node_id = ?",
                (node_id,),
            )
            row = cur.fetchone()
        if not row:
            return None
        return {
            "tokens_processed": int(row[0]),
            "credits": float(row[1]),
            "last_credit_update": float(row[2]),
            "strikes": int(row[3]),
            "banned": bool(row[4]),
            "sign_pub_b64": row[5],
        }

    def save_record(self, rec: SeedRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO seed_ledger (node_id, tokens_processed, credits, last_credit_update, strikes, banned, sign_pub_b64)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    tokens_processed = excluded.tokens_processed,
                    credits = excluded.credits,
                    last_credit_update = excluded.last_credit_update,
                    strikes = excluded.strikes,
                    banned = excluded.banned,
                    sign_pub_b64 = COALESCE(seed_ledger.sign_pub_b64, excluded.sign_pub_b64)
                """,
                (
                    rec.node_id,
                    rec.tokens_processed,
                    rec.credits,
                    rec.last_credit_update,
                    rec.strikes,
                    1 if rec.banned else 0,
                    rec.sign_pub_b64,
                ),
            )
            self._conn.commit()

    def rebind_local_key(self, node_id: str, new_sign_pub_b64: str) -> None:
        """Migrate an orphaned local-cluster node_id in SQLite to its newly persisted Ed25519 keypair."""
        with self._lock:
            self._conn.execute(
                "UPDATE seed_ledger SET sign_pub_b64 = ? WHERE node_id = ? AND banned = 0",
                (new_sign_pub_b64, node_id),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class QuotaLedger:
    """Non-transferable, uptime-multiplied, capped & decaying Compute Credits."""

    def __init__(
        self,
        credit_cap: float = 100_000.0,
        daily_decay_rate: float = 0.10,
    ) -> None:
        self.credit_cap = credit_cap
        self.daily_decay_rate = daily_decay_rate

    @staticmethod
    def uptime_multiplier(uptime_seconds: float) -> float:
        if uptime_seconds >= 43_200:  # 12+ hours
            return 2.0
        if uptime_seconds >= 14_400:  # 4-12 hours
            return 1.6
        if uptime_seconds >= 3_600:  # 1-4 hours
            return 1.25
        return 1.0

    @staticmethod
    def scarcity_multiplier(replicas: int) -> float:
        if replicas <= 1:
            return 1.5
        if replicas == 2:
            return 1.25
        return 1.0

    def apply_decay(self, credits: float, elapsed_seconds: float) -> float:
        if elapsed_seconds <= 0 or credits <= 0:
            return max(0.0, credits)
        days = elapsed_seconds / 86_400.0
        return credits * ((1.0 - self.daily_decay_rate) ** days)

    def award(
        self,
        record: SeedRecord,
        tokens_delta: int,
        replicas: int,
        now: float | None = None,
    ) -> float:
        now = now if now is not None else time.time()
        elapsed = now - record.last_credit_update
        decayed = self.apply_decay(record.credits, elapsed)

        safe_delta = max(0, int(tokens_delta))
        uptime_sec = max(0.0, now - record.registered_at)
        m_up = self.uptime_multiplier(uptime_sec)
        m_sc = self.scarcity_multiplier(replicas)
        layer_weight = max(1, record.layer_end - record.layer_start)

        earned = safe_delta * layer_weight * m_up * m_sc
        record.credits = min(self.credit_cap, decayed + earned)
        record.tokens_processed += safe_delta
        record.last_credit_update = now
        return record.credits

    @staticmethod
    def priority_tier(credits: float) -> str:
        if credits >= 500.0:
            return "Priority"
        if credits >= 50.0:
            return "Standard"
        return "Basic"


class TrackerState:
    def __init__(
        self,
        heartbeat_timeout_sec: float = 30.0,
        db_path: str | Path | None = None,
        secret: str | None = None,
        admin_token: str | None = None,
        spot_check_quorum: int = 1,
        max_seeds_per_subnet: int = 8,
        allow_private_seeds: bool = True,
    ) -> None:
        self.heartbeat_timeout_sec = heartbeat_timeout_sec
        self.secret = secret
        self.admin_token = admin_token
        self.spot_check_quorum = max(1, int(spot_check_quorum))
        self.max_seeds_per_subnet = max(1, int(max_seeds_per_subnet))
        self.allow_private_seeds = bool(allow_private_seeds)
        self.db = TrackerDB(db_path) if db_path else None
        self.manifests: dict[str, ModelManifest] = {}
        self.lobby_meta: dict[str, dict[str, Any]] = {}
        self.seeds: dict[str, SeedRecord] = {}
        self.ledger = QuotaLedger()
        self.audit_log: list[dict[str, Any]] = []
        # Track distinct reporters that flagged a target node (anti-griefing quorum + dedup)
        self._spot_reporters: dict[str, dict[str, float]] = {}

    @staticmethod
    def missing_layer_ranges(health: list[int]) -> list[list[int]]:
        ranges: list[list[int]] = []
        start: int | None = None
        for idx, cnt in enumerate(health):
            if cnt == 0 and start is None:
                start = idx
            elif cnt > 0 and start is not None:
                ranges.append([start, idx])
                start = None
        if start is not None:
            ranges.append([start, len(health)])
        return ranges

    def is_alive(self, rec: SeedRecord, now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        return (not rec.banned) and ((now - rec.last_heartbeat) <= self.heartbeat_timeout_sec)

    def layer_health(self, model_id: str) -> list[int]:
        manifest = self.manifests.get(model_id)
        if not manifest:
            return []
        counts = [0] * manifest.num_layers
        now = time.time()
        for rec in self.seeds.values():
            if rec.model_id == model_id and self.is_alive(rec, now):
                for layer_idx in range(rec.layer_start, min(rec.layer_end, manifest.num_layers)):
                    counts[layer_idx] += 1
        return counts

    def remove_manifest(self, model_id: str) -> bool:
        """Remove a model manifest and detach any seeds currently serving it."""
        removed = self.manifests.pop(model_id, None) is not None
        self.lobby_meta.pop(model_id, None)
        stale_seeds = [nid for nid, rec in self.seeds.items() if rec.model_id == model_id]
        for nid in stale_seeds:
            self.seeds.pop(nid, None)
        return removed or bool(stale_seeds)

    def recommend_slice(self, req: RecommendSliceRequest) -> RecommendSliceResponse:
        manifest = self.manifests.get(req.model_id)
        if not manifest:
            raise HTTPException(status_code=404, detail=f"Unknown model_id: {req.model_id}")

        health = self.layer_health(req.model_id)
        n = manifest.num_layers
        size = min(max(1, req.slice_size), n)

        best_start = 0
        best_score = (10**9, 10**9)
        for start in range(0, n - size + 1):
            window = health[start : start + size]
            score = (min(window), sum(window))
            if score < best_score:
                best_score = score
                best_start = start

        return RecommendSliceResponse(
            model_id=req.model_id,
            layer_start=best_start,
            layer_end=best_start + size,
            current_min_replicas=best_score[0],
        )

    def plan_chain(self, req: ChainRequest) -> ChainResponse:
        manifest = self.manifests.get(req.model_id)
        if not manifest:
            raise HTTPException(status_code=404, detail=f"Unknown model_id: {req.model_id}")

        now = time.time()
        excluded = set(req.exclude_nodes)
        candidates = [
            rec
            for rec in self.seeds.values()
            if rec.model_id == req.model_id
            and self.is_alive(rec, now)
            and rec.node_id not in excluded
            and (not req.require_tee or rec.tee_enabled)
        ]

        n_layers = manifest.num_layers
        INF = (10**9, float("inf"))
        dp: list[tuple[int, float]] = [INF] * (n_layers + 1)
        parent: list[tuple[int, SeedRecord] | None] = [None] * (n_layers + 1)
        dp[0] = (0, 0.0)

        for start in range(n_layers):
            if dp[start] == INF:
                continue
            hops_so_far, lat_so_far = dp[start]
            for rec in candidates:
                if rec.layer_start == start and rec.layer_end <= n_layers:
                    cand_cost = (hops_so_far + 1, lat_so_far + rec.latency_ms)
                    if cand_cost < dp[rec.layer_end]:
                        dp[rec.layer_end] = cand_cost
                        parent[rec.layer_end] = (start, rec)

        if dp[n_layers] == INF:
            raise HTTPException(
                status_code=503,
                detail="Insufficient active seeds to cover all model layers",
            )

        chosen: list[SeedRecord] = []
        cur = n_layers
        while cur > 0:
            step = parent[cur]
            assert step is not None
            prev, rec = step
            chosen.append(rec)
            cur = prev
        chosen.reverse()

        segments: list[SegmentPlan] = []
        for prim in chosen:
            backups = [
                HopInfo(
                    node_id=b.node_id,
                    url=b.url,
                    public_key_b64=b.public_key_b64,
                    layer_start=b.layer_start,
                    layer_end=b.layer_end,
                    tee_enabled=b.tee_enabled,
                    latency_ms=b.latency_ms,
                    weight_quant=b.weight_quant,
                    asn=b.asn,
                )
                for b in candidates
                if b.node_id != prim.node_id
                and b.layer_start == prim.layer_start
                and b.layer_end == prim.layer_end
            ]
            backups.sort(key=lambda h: h.latency_ms)
            segments.append(
                SegmentPlan(
                    layer_start=prim.layer_start,
                    layer_end=prim.layer_end,
                    primary=HopInfo(
                        node_id=prim.node_id,
                        url=prim.url,
                        public_key_b64=prim.public_key_b64,
                        layer_start=prim.layer_start,
                        layer_end=prim.layer_end,
                        tee_enabled=prim.tee_enabled,
                        latency_ms=prim.latency_ms,
                        weight_quant=prim.weight_quant,
                        asn=prim.asn,
                    ),
                    backups=backups,
                )
            )

        client_rec = self.seeds.get(req.client_id)
        credits = client_rec.credits if client_rec else 0.0
        return ChainResponse(
            model_id=req.model_id,
            segments=segments,
            estimated_latency_ms=dp[n_layers][1],
            client_credits=round(credits, 2),
            priority_tier=self.ledger.priority_tier(credits),
        )


def _reg_sign_payload(reg: SeedRegistration) -> dict[str, Any]:
    return {
        "op": "register_seed",
        "node_id": reg.node_id,
        "url": reg.url.strip().rstrip("/"),
        "public_key_b64": reg.public_key_b64,
        "model_id": reg.model_id,
        "layer_start": reg.layer_start,
        "layer_end": reg.layer_end,
        "timestamp": reg.timestamp,
    }


def _hb_sign_payload(hb: HeartbeatRequest) -> dict[str, Any]:
    return {
        "op": "heartbeat",
        "node_id": hb.node_id,
        "tokens_processed_delta": hb.tokens_processed_delta,
        "latency_ms": hb.latency_ms,
        "power_limit_pct": hb.power_limit_pct,
        "timestamp": hb.timestamp,
    }


def _spot_sign_payload(report: SpotCheckReport) -> dict[str, Any]:
    return {
        "op": "spot_check",
        "reporter_id": report.reporter_id,
        "target_node_id": report.target_node_id,
        "reference_node_id": report.reference_node_id,
        "layer_start": report.layer_start,
        "layer_end": report.layer_end,
        "cosine_similarity": round(report.cosine_similarity, 6),
        "timestamp": report.timestamp,
    }


def create_tracker_app(state: TrackerState | None = None) -> FastAPI:
    tracker = state or TrackerState()

    async def verify_secret(x_swarm_secret: str | None = Header(default=None)) -> None:
        if tracker.secret:
            if not x_swarm_secret or not hmac.compare_digest(x_swarm_secret, tracker.secret):
                raise HTTPException(status_code=401, detail="Invalid or missing X-Swarm-Secret")

    def _require_admin(x_tracker_admin_token: str | None) -> None:
        if tracker.admin_token:
            if not x_tracker_admin_token or not hmac.compare_digest(x_tracker_admin_token, tracker.admin_token):
                raise HTTPException(status_code=403, detail="Invalid or missing X-Tracker-Admin-Token")

    app = FastAPI(title="SwarmLM Tracker v1.0", dependencies=[Depends(verify_secret)])
    app.state.tracker = tracker

    @app.post("/manifests")
    async def register_manifest(manifest: ModelManifest) -> dict[str, str]:
        existing = tracker.manifests.get(manifest.model_id)
        if existing is not None and (
            existing.num_layers != manifest.num_layers or existing.hidden_size != manifest.hidden_size
        ):
            raise HTTPException(status_code=409, detail="Manifest conflict for existing model_id")
        tracker.manifests[manifest.model_id] = manifest
        tracker.lobby_meta.setdefault(
            manifest.model_id,
            {"host_label": "@swarm", "announced_at": time.time()},
        )
        return {"status": "ok", "model_id": manifest.model_id}

    @app.post("/lobby/announce")
    async def lobby_announce(payload: dict[str, Any]) -> dict[str, Any]:
        manifest_data = payload.get("manifest")
        if not manifest_data:
            raise HTTPException(status_code=422, detail="Missing 'manifest' field")
        manifest = ModelManifest.model_validate(manifest_data)
        existing = tracker.manifests.get(manifest.model_id)
        if existing is not None and (
            existing.num_layers != manifest.num_layers or existing.hidden_size != manifest.hidden_size
        ):
            raise HTTPException(status_code=409, detail="Manifest conflict for existing model_id")
        host_label = str(payload.get("host_label") or "@host").strip()[:48]
        tracker.manifests[manifest.model_id] = manifest
        tracker.lobby_meta[manifest.model_id] = {
            "host_label": host_label,
            "announced_at": time.time(),
        }
        return {"status": "announced", "model_id": manifest.model_id, "host_label": host_label}

    @app.get("/manifests")
    async def list_manifests() -> list[ModelManifest]:
        return list(tracker.manifests.values())

    @app.delete("/manifests/{model_id:path}")
    async def delete_manifest(
        model_id: str,
        x_tracker_admin_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_admin(x_tracker_admin_token)
        removed = tracker.remove_manifest(model_id)
        return {"status": "removed" if removed else "not_found", "model_id": model_id, "removed": removed}

    @app.post("/recommend_slice", response_model=RecommendSliceResponse)
    async def recommend_slice(req: RecommendSliceRequest) -> RecommendSliceResponse:
        return tracker.recommend_slice(req)

    @app.post("/register_seed")
    async def register_seed(reg: SeedRegistration) -> dict[str, Any]:
        if reg.layer_start >= reg.layer_end:
            raise HTTPException(status_code=422, detail="layer_start must be less than layer_end")
        clean_url = _validate_seed_url(reg.url)
        if not tracker.allow_private_seeds and is_private_or_loopback_peer_url(clean_url, resolve_dns=True):
            raise HTTPException(
                status_code=422,
                detail="Private/loopback seed URLs are disallowed on this public tracker",
            )
        now = time.time()

        existing = tracker.seeds.get(reg.node_id)
        persisted = tracker.db.load_node(reg.node_id) if tracker.db else None

        is_banned = (existing.banned if existing else False) or (
            persisted["banned"] if persisted else False
        )
        if is_banned:
            raise HTTPException(status_code=403, detail="Node is banned")

        # Anti-Sybil subnet cap: limit concurrent active registrations from the same public /24 subnet
        if existing is None:
            from swarm_lm.secret_sharing import subnet_key

            skey = subnet_key(clean_url)
            if not skey.startswith(("loopback:", "local:")):
                active_same_subnet = sum(
                    1
                    for nid, r in tracker.seeds.items()
                    if nid != reg.node_id and tracker.is_alive(r, now) and subnet_key(r.url) == skey
                )
                if active_same_subnet >= tracker.max_seeds_per_subnet:
                    raise HTTPException(
                        status_code=429,
                        detail=f"Anti-Sybil limit reached: max {tracker.max_seeds_per_subnet} active nodes per subnet ({skey})",
                    )

        # Ed25519 ownership check: prevent hijacking an existing node_id!
        bound_pub = (existing.sign_pub_b64 if existing else None) or (
            persisted.get("sign_pub_b64") if persisted else None
        )
        if bound_pub is not None:
            if not reg.sign_pub_b64 or not hmac.compare_digest(reg.sign_pub_b64, bound_pub):
                raise HTTPException(status_code=403, detail="Node ID is already bound to another identity key")
            if (
                not reg.signature_b64
                or reg.timestamp is None
                or abs(now - reg.timestamp) > MAX_SIGNATURE_SKEW_SEC
                or not verify_obj_signature(bound_pub, _reg_sign_payload(reg), reg.signature_b64)
            ):
                raise HTTPException(status_code=403, detail="Invalid Ed25519 signature for node registration")
        elif reg.sign_pub_b64:
            if (
                not reg.signature_b64
                or reg.timestamp is None
                or abs(now - reg.timestamp) > MAX_SIGNATURE_SKEW_SEC
                or not verify_obj_signature(reg.sign_pub_b64, _reg_sign_payload(reg), reg.signature_b64)
            ):
                raise HTTPException(status_code=403, detail="Invalid Ed25519 signature for node registration")
            bound_pub = reg.sign_pub_b64

        tokens = existing.tokens_processed if existing else (persisted["tokens_processed"] if persisted else 0)
        credits = existing.credits if existing else (persisted["credits"] if persisted else 0.0)
        last_cu = existing.last_credit_update if existing else (persisted["last_credit_update"] if persisted else now)
        strikes = existing.strikes if existing else (persisted["strikes"] if persisted else 0)

        # Anti-Sybil: NEVER trust self-reported `reg.asn`; derive verified ASN/operator strictly from peer URL/IP!
        verified_asn = derive_verified_operator_from_url(clean_url, resolve_dns=False)

        rec = SeedRecord(
            node_id=reg.node_id,
            url=clean_url,
            public_key_b64=reg.public_key_b64,
            model_id=reg.model_id,
            layer_start=reg.layer_start,
            layer_end=reg.layer_end,
            tee_enabled=reg.tee_enabled,
            latency_ms=reg.latency_ms,
            power_limit_pct=reg.power_limit_pct,
            vram_budget_mb=reg.vram_budget_mb,
            weight_quant=reg.weight_quant,
            asn=verified_asn,
            registered_at=existing.registered_at if existing else now,
            last_heartbeat=now,
            tokens_processed=tokens,
            credits=credits,
            last_credit_update=last_cu,
            strikes=strikes,
            banned=False,
            sign_pub_b64=bound_pub,
        )
        tracker.seeds[reg.node_id] = rec
        if tracker.db:
            tracker.db.save_record(rec)
        return {"status": "registered", "node_id": rec.node_id, "credits": round(rec.credits, 2)}

    @app.post("/heartbeat")
    async def heartbeat(hb: HeartbeatRequest) -> dict[str, Any]:
        rec = tracker.seeds.get(hb.node_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Unknown node_id")
        if rec.banned:
            raise HTTPException(status_code=403, detail="Node is banned")

        now = time.time()
        if rec.sign_pub_b64 is not None:
            if (
                not hb.signature_b64
                or hb.timestamp is None
                or abs(now - hb.timestamp) > MAX_SIGNATURE_SKEW_SEC
                or not verify_obj_signature(rec.sign_pub_b64, _hb_sign_payload(hb), hb.signature_b64)
            ):
                raise HTTPException(status_code=403, detail="Invalid Ed25519 heartbeat signature")

        # Anti-farming rate cap: bound self-reported token delta by realistic throughput per elapsed time
        elapsed_hb = max(0.25, now - rec.last_heartbeat)
        max_plausible_delta = max(256, int(elapsed_hb * 1500))
        effective_delta = min(hb.tokens_processed_delta, max_plausible_delta)

        rec.last_heartbeat = now
        if hb.latency_ms is not None:
            rec.latency_ms = hb.latency_ms
        if hb.power_limit_pct is not None:
            rec.power_limit_pct = hb.power_limit_pct

        health = tracker.layer_health(rec.model_id)
        min_replicas = (
            min(health[rec.layer_start : rec.layer_end])
            if health and rec.layer_end <= len(health)
            else 1
        )
        credits = tracker.ledger.award(rec, effective_delta, min_replicas, now=now)
        if tracker.db:
            tracker.db.save_record(rec)
        uptime_sec = now - rec.registered_at
        return {
            "status": "ok",
            "credits": round(credits, 2),
            "uptime_sec": round(uptime_sec, 1),
            "uptime_multiplier": tracker.ledger.uptime_multiplier(uptime_sec),
            "priority_tier": tracker.ledger.priority_tier(credits),
        }

    @app.post("/plan_chain", response_model=ChainResponse)
    async def plan_chain(req: ChainRequest) -> ChainResponse:
        return tracker.plan_chain(req)

    @app.get("/peers", response_model=list[HopInfo])
    async def list_peers(model_id: str | None = None, require_tee: bool = False) -> list[HopInfo]:
        """Return full active peer catalog so clients can plan chains and secret shares locally via CSPRNG."""
        now = time.time()
        out: list[HopInfo] = []
        for rec in tracker.seeds.values():
            if not tracker.is_alive(rec, now):
                continue
            if model_id and rec.model_id != model_id:
                continue
            if require_tee and not rec.tee_enabled:
                continue
            out.append(
                HopInfo(
                    node_id=rec.node_id,
                    url=rec.url,
                    public_key_b64=rec.public_key_b64,
                    layer_start=rec.layer_start,
                    layer_end=rec.layer_end,
                    tee_enabled=rec.tee_enabled,
                    latency_ms=rec.latency_ms,
                    weight_quant=rec.weight_quant,
                    asn=rec.asn,
                )
            )
        return out

    @app.post("/spot_check")
    async def report_spot_check(report: SpotCheckReport) -> dict[str, Any]:
        now = time.time()
        if report.target_node_id == report.reference_node_id:
            raise HTTPException(status_code=422, detail="target_node_id and reference_node_id must differ")

        rec = tracker.seeds.get(report.target_node_id)
        ref = tracker.seeds.get(report.reference_node_id)
        if rec is None or ref is None:
            raise HTTPException(status_code=404, detail="Unknown target or reference node_id")
        if rec.model_id != ref.model_id:
            raise HTTPException(status_code=422, detail="Target and reference nodes serve different models")

        if report.reporter_pub_b64:
            if (
                not report.signature_b64
                or report.timestamp is None
                or abs(now - report.timestamp) > MAX_SIGNATURE_SKEW_SEC
                or not verify_obj_signature(report.reporter_pub_b64, _spot_sign_payload(report), report.signature_b64)
            ):
                raise HTTPException(status_code=403, detail="Invalid Ed25519 spot-check signature")

        action = "passed"
        if report.cosine_similarity < 0.98:
            # Deduplicate per reporter within a 60s window & enforce quorum when configured
            reporter_key = report.reporter_pub_b64 or report.reporter_id
            bucket = tracker._spot_reporters.setdefault(report.target_node_id, {})
            # Prune expired reports (> 600s)
            bucket = {k: ts for k, ts in bucket.items() if (now - ts) <= 600.0}
            tracker._spot_reporters[report.target_node_id] = bucket
            prev_ts = bucket.get(reporter_key)
            if prev_ts is not None and (now - prev_ts) < 5.0:
                action = "duplicate_ignored"
            else:
                bucket[reporter_key] = now
                if len(bucket) < tracker.spot_check_quorum:
                    action = "pending_quorum"
                else:
                    rec.strikes += 1
                    rec.credits = 0.0
                    if report.cosine_similarity < 0.90 or rec.strikes >= 2:
                        rec.banned = True
                        action = "banned"
                    else:
                        action = "strike_warning"
                    if tracker.db:
                        tracker.db.save_record(rec)

        entry = {
            "timestamp": now,
            "target": report.target_node_id,
            "reference": report.reference_node_id,
            "layers": f"{report.layer_start}-{report.layer_end}",
            "cosine_similarity": round(report.cosine_similarity, 5),
            "action": action,
        }
        tracker.audit_log.append(entry)
        tracker.audit_log = tracker.audit_log[-50:]
        return {"status": "recorded", "action": action, "entry": entry}

    @app.get("/status")
    async def swarm_status() -> dict[str, Any]:
        now = time.time()
        seeds_out = []
        for rec in tracker.seeds.values():
            uptime_sec = max(0.0, now - rec.registered_at)
            alive = tracker.is_alive(rec, now)
            seeds_out.append(
                {
                    "node_id": rec.node_id,
                    "url": rec.url,
                    "model_id": rec.model_id,
                    "layer_start": rec.layer_start,
                    "layer_end": rec.layer_end,
                    "tee_enabled": rec.tee_enabled,
                    "latency_ms": rec.latency_ms,
                    "power_limit_pct": rec.power_limit_pct,
                    "vram_budget_mb": rec.vram_budget_mb,
                    "uptime_sec": round(uptime_sec, 1),
                    "uptime_multiplier": tracker.ledger.uptime_multiplier(uptime_sec),
                    "tokens_processed": rec.tokens_processed,
                    "credits": round(rec.credits, 2),
                    "credit_cap": tracker.ledger.credit_cap,
                    "priority_tier": tracker.ledger.priority_tier(rec.credits),
                    "strikes": rec.strikes,
                    "banned": rec.banned,
                    "alive": alive,
                }
            )

        models_out = []
        for m in tracker.manifests.values():
            health = tracker.layer_health(m.model_id)
            covered = sum(1 for c in health if c > 0)
            missing = tracker.missing_layer_ranges(health)
            active_seeds = sum(
                1 for rec in tracker.seeds.values() if rec.model_id == m.model_id and tracker.is_alive(rec, now)
            )
            meta = tracker.lobby_meta.get(m.model_id, {})
            models_out.append(
                {
                    "manifest": m.model_dump(),
                    "layer_health": health,
                    "covered_layers": covered,
                    "total_layers": m.num_layers,
                    "missing_ranges": missing,
                    "active_seeds": active_seeds,
                    "status": "ready" if (m.num_layers > 0 and covered >= m.num_layers) else "waiting",
                    "host_label": meta.get("host_label", "@swarm"),
                    "announced_at": meta.get("announced_at", now),
                }
            )

        return {
            "models": models_out,
            "seeds": seeds_out,
            "audit_log": tracker.audit_log,
            "server_info": {
                "requires_secret": bool(tracker.secret),
                "online_seeds": sum(1 for s in seeds_out if s["alive"]),
                "total_seeds": len(seeds_out),
            },
        }

    return app


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Run SwarmLM Tracker v1.0")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--db", default=None, help="SQLite DB path for quota persistence")
    parser.add_argument("--secret", default=None, help="Optional X-Swarm-Secret room key (or STRATA_SWARM_SECRET env)")
    parser.add_argument("--spot-check-quorum", type=int, default=1, help="Distinct reporters required before banning")
    args = parser.parse_args()

    secret = args.secret or os.environ.get("STRATA_SWARM_SECRET")
    admin_tok = os.environ.get("STRATA_TRACKER_ADMIN_TOKEN")
    st = TrackerState(
        db_path=args.db,
        secret=secret,
        admin_token=admin_tok,
        spot_check_quorum=args.spot_check_quorum,
    )
    uvicorn.run(create_tracker_app(st), host=args.host, port=args.port, log_level="warning")
