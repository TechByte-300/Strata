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
    num_layers: int = Field(ge=1, le=512)
    hidden_size: int = Field(ge=16, le=65536)
    vocab_size: int = Field(ge=16, le=2_000_000)
    edge_sha256: str
    blocks: list[LayerBlock]


class SeedRegistration(BaseModel):
    node_id: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=512)
    public_key_b64: str = Field(min_length=1, max_length=256)
    model_id: str = Field(min_length=1, max_length=128)
    layer_start: int = Field(ge=0)
    layer_end: int = Field(ge=1)  # exclusive, e.g. [0, 2) means layers 0 and 1
    tee_enabled: bool = False
    latency_ms: float = Field(default=10.0, ge=0.0, le=60_000.0)
    power_limit_pct: int = Field(default=10, ge=5, le=100)
    vram_budget_mb: int = Field(default=2048, ge=0, le=2_000_000)
    weight_quant: str = Field(default="none", max_length=16)
    asn: str = Field(default="", max_length=64)
    # Optional Ed25519 identity binding (prevents node_id hijacking & spoofing)
    sign_pub_b64: str | None = None
    signature_b64: str | None = None
    timestamp: float | None = None


class HeartbeatRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=128)
    tokens_processed_delta: int = Field(default=0, ge=0, le=50_000)
    latency_ms: float | None = Field(default=None, ge=0.0, le=60_000.0)
    power_limit_pct: int | None = Field(default=None, ge=5, le=100)
    signature_b64: str | None = None
    timestamp: float | None = None


class RecommendSliceRequest(BaseModel):
    model_id: str
    slice_size: int = Field(default=6, ge=1, le=512)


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
    weight_quant: str = "none"
    asn: str = ""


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
    reporter_id: str = Field(min_length=1, max_length=128)
    target_node_id: str = Field(min_length=1, max_length=128)
    reference_node_id: str = Field(min_length=1, max_length=128)
    layer_start: int = Field(ge=0)
    layer_end: int = Field(ge=1)
    cosine_similarity: float = Field(ge=-1.01, le=1.01)
    reporter_pub_b64: str | None = None
    signature_b64: str | None = None
    timestamp: float | None = None


class OnionForwardRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    start_pos: int = Field(ge=0, le=65_536)
    is_prefill: bool = False
    onion_envelope: str
    # End-to-end encrypted tensor for the receiving hop (preferred, hides activations from eavesdroppers)
    encrypted_tensor: str | None = None
    # Legacy/plaintext fields (left empty when encrypted_tensor is populated)
    tensor_b64: str = ""
    tensor_shape: list[int] = Field(default_factory=list)
    tensor_dtype: str = "float16"
    # Optional sub-slice range [sub_layer_start, sub_layer_end) for Fast Edge Secret Sharing middle layers
    sub_layer_start: int | None = Field(default=None, ge=0, le=512)
    sub_layer_end: int | None = Field(default=None, ge=1, le=512)


class ForwardResponse(BaseModel):
    session_id: str
    # Reverse-onion encrypted tensor (wrapped by every hop so intermediate hops cannot inspect outputs)
    encrypted_tensor: str | None = None
    tensor_b64: str = ""
    tensor_shape: list[int] = Field(default_factory=list)
    tensor_dtype: str = "float16"
    hops_executed: int
    elapsed_ms: float


class LinearForwardRequest(BaseModel):
    """Single-hop encrypted linear projection request used for N-party Additive Secret Sharing."""

    layer_idx: int = Field(ge=0, le=512)
    proj: str = Field(min_length=1, max_length=32)
    include_bias: bool = True
    onion_envelope: str
    encrypted_tensor: str
    tensor_dtype: str = "float32"


class LinearForwardResponse(BaseModel):
    encrypted_tensor: str
    tensor_dtype: str = "float32"
    elapsed_ms: float


class ChatMessage(BaseModel):
    role: str
    content: str
