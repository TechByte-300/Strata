"""Tests for layered X25519 + AES-256-GCM onion routing encryption and INT8 tensor compression."""

import pytest
import torch
import torch.nn.functional as F
from cryptography.exceptions import InvalidTag

from swarm_lm.crypto import (
    NodeKeyPair,
    deserialize_tensor,
    peel_onion,
    serialize_tensor,
    wrap_onion,
)


def test_onion_three_hops_isolation():
    k1 = NodeKeyPair.generate()
    k2 = NodeKeyPair.generate()
    k3 = NodeKeyPair.generate()

    hops = [
        ("http://seed1:5001", k1.public_key_b64),
        ("http://seed2:5002", k2.public_key_b64),
        ("http://seed3:5003", k3.public_key_b64),
    ]
    envelope = wrap_onion(hops, final_meta={"tag": "secret-end"})

    with pytest.raises(InvalidTag):
        peel_onion(k2.private_key, envelope)

    layer1 = peel_onion(k1.private_key, envelope)
    assert layer1["next_url"] == "http://seed2:5002"
    assert "seed3" not in layer1["next_envelope"]
    assert "meta" not in layer1

    layer2 = peel_onion(k2.private_key, layer1["next_envelope"])
    assert layer2["next_url"] == "http://seed3:5003"
    assert "meta" not in layer2

    layer3 = peel_onion(k3.private_key, layer2["next_envelope"])
    assert layer3["next_url"] is None
    assert layer3["next_envelope"] is None
    assert layer3["meta"] == {"tag": "secret-end"}


def test_int8_activation_compression_accuracy_and_size():
    torch.manual_seed(0)
    x = torch.randn(1, 16, 256, dtype=torch.float32)

    b64_fp16, shape_fp16, _ = serialize_tensor(x, dtype="float16")
    b64_int8, shape_int8, dtype_int8 = serialize_tensor(x, dtype="int8")

    assert shape_int8 == shape_fp16 == [1, 16, 256]
    assert dtype_int8 == "int8"
    # INT8 payload must be ~50% of FP16 size
    assert len(b64_int8) < len(b64_fp16) * 0.55

    recovered = deserialize_tensor(b64_int8, shape_int8, dtype="int8")
    cos_sim = float(F.cosine_similarity(x.flatten().unsqueeze(0), recovered.flatten().unsqueeze(0)).item())
    assert cos_sim > 0.998
