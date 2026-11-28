"""Wire protocol schemas for SwarmLM v1.0 (Tracker, Seeds, Client, Manifest)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LayerBlock(BaseModel):
    index: int
    sha256: str
    size_bytes: int


class ModelManifest(BaseModel):
    model_id: str
    name: str
    architecture: str = "dense_transformer"
    num_layers: int
    hidden_size: int
    vocab_size: int
    edge_sha256: str
    blocks: list[LayerBlock]


class SeedRegistration(BaseModel):
    node_id: str
    url: str
    public_key_b64: str
    model_id: str
    layer_start: int
    layer_end: int  # exclusive, e.g. [0, 2) means layers 0 and 1
    tee_enabled: bool = False
    latency_ms: float = 10.0
    power_limit_pct: int = 10
    vram_budget_mb: int = 2048


class HeartbeatRequest(BaseModel):
    node_id: str
    tokens_processed_delta: int = 0
    latency_ms: float | None = None
    power_limit_pct: int | None = None


class RecommendSliceRequest(BaseModel):
    model_id: str
    slice_size: int = Field(default=6, ge=1)


class RecommendSliceResponse(BaseModel):
    model_id: str
    layer_start: int
    layer_end: int
    current_min_replicas: int


class HopInfo(BaseModel):
    node_id: str
    url: str
    public_key_b64: str
    layer_start: int
    layer_end: int
    tee_enabled: bool = False
    latency_ms: float = 10.0


class SegmentPlan(BaseModel):
    layer_start: int
    layer_end: int
    primary: HopInfo
    backups: list[HopInfo] = Field(default_factory=list)


class ChainRequest(BaseModel):
    client_id: str
    model_id: str
    require_tee: bool = False
    exclude_nodes: list[str] = Field(default_factory=list)


class ChainResponse(BaseModel):
    model_id: str
    segments: list[SegmentPlan]
    estimated_latency_ms: float
    client_credits: float
    priority_tier: str


class SpotCheckReport(BaseModel):
    reporter_id: str
    target_node_id: str
    reference_node_id: str
    layer_start: int
    layer_end: int
    cosine_similarity: float


class OnionForwardRequest(BaseModel):
    session_id: str
    start_pos: int
    is_prefill: bool = False
    onion_envelope: str
    tensor_b64: str
    tensor_shape: list[int]
    tensor_dtype: str = "float32"


class ForwardResponse(BaseModel):
    session_id: str
    tensor_b64: str
    tensor_shape: list[int]
    tensor_dtype: str
    hops_executed: int
    elapsed_ms: float


class ChatMessage(BaseModel):
    role: str
    content: str
