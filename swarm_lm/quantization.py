"""Optional pure-PyTorch 4-bit NF4 and 8-bit weight quantization for Strata layer slices.

Quantization is strictly opt-in (`weight_quant="none"` by default):
- `"none"`: full FP16 (GPU) / FP32 (CPU) weights with zero precision loss.
- `"int8"`: per-row symmetric INT8 weights (~2x smaller than FP16).
- `"nf4"`: QLoRA 4-bit NormalFloat blockwise quantization packed 2 weights/byte (~3.5x smaller than FP16).
"""

from __future__ import annotations

from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

# Exact 16-level NormalFloat4 codebook (Dettmers et al., QLoRA)
_NF4_LEVELS = [
    -1.0,
    -0.6961928009986877,
    -0.5250730514526367,
    -0.39491748809814453,
    -0.28444138169288635,
    -0.18477343022823334,
    -0.09105003625154495,
    0.0,
    0.07958029955625534,
    0.16093020141124725,
    0.24611230194568634,
    0.33791524171829224,
    0.44070982933044434,
    0.5626170039176941,
    0.7229568362236023,
    1.0,
]

VALID_WEIGHT_QUANT_MODES = ("none", "int8", "nf4")


class Int8Linear(nn.Module):
    """Row-wise symmetric INT8 quantized linear layer (pure PyTorch, CPU & CUDA)."""

    def __init__(self, in_features: int, out_features: int, bias: bool = True) -> None:
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.register_buffer("qweight", torch.empty((out_features, in_features), dtype=torch.int8))
        self.register_buffer("scales", torch.empty((out_features, 1), dtype=torch.float16))
        if bias:
            self.bias = nn.Parameter(torch.empty(out_features, dtype=torch.float16))
        else:
            self.register_parameter("bias", None)

    @classmethod
    @torch.no_grad()
    def from_linear(cls, linear: nn.Linear) -> "Int8Linear":
        w = linear.weight.detach().float()
        device = linear.weight.device
        layer = cls(linear.in_features, linear.out_features, bias=linear.bias is not None).to(device)
        scales = w.abs().amax(dim=1, keepdim=True).clamp(min=1e-8) / 127.0
        q = torch.round(w / scales).clamp(-127, 127).to(torch.int8)
        layer.qweight.copy_(q)
        layer.scales.copy_(scales.to(torch.float16))
        if linear.bias is not None and layer.bias is not None:
            layer.bias.data.copy_(linear.bias.detach().to(dtype=torch.float16))
        return layer

    def memory_bytes(self) -> int:
        total = self.qweight.numel() * self.qweight.element_size()
        total += self.scales.numel() * self.scales.element_size()
        if self.bias is not None:
            total += self.bias.numel() * self.bias.element_size()
        return total

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.qweight.to(dtype=x.dtype) * self.scales.to(dtype=x.dtype)
        b = self.bias.to(dtype=x.dtype) if self.bias is not None else None
        return F.linear(x, w, b)


class NF4Linear(nn.Module):
    """4-bit NormalFloat (NF4) blockwise quantized linear layer packed 2 weights per uint8 byte."""

    def __init__(
        self,
        in_features: int,
        out_features: int,
        bias: bool = True,
        block_size: int = 64,
    ) -> None:
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.block_size = max(16, int(block_size))
        total_elems = out_features * in_features
        padded_elems = ((total_elems + self.block_size - 1) // self.block_size) * self.block_size
        if padded_elems % 2 != 0:
            padded_elems += 1
        self._total_elems = total_elems
        self._padded_elems = padded_elems
        num_blocks = padded_elems // self.block_size

        self.register_buffer("packed_weight", torch.empty(padded_elems // 2, dtype=torch.uint8))
        self.register_buffer("absmax", torch.empty(num_blocks, dtype=torch.float16))
        self.register_buffer("codebook", torch.tensor(_NF4_LEVELS, dtype=torch.float32))
        if bias:
            self.bias = nn.Parameter(torch.empty(out_features, dtype=torch.float16))
        else:
            self.register_parameter("bias", None)

    @classmethod
    @torch.no_grad()
    def from_linear(cls, linear: nn.Linear, block_size: int = 64) -> "NF4Linear":
        w = linear.weight.detach().float().reshape(-1)
        device = linear.weight.device
        layer = cls(
            linear.in_features,
            linear.out_features,
            bias=linear.bias is not None,
            block_size=block_size,
        ).to(device)

        pad = layer._padded_elems - w.numel()
        if pad > 0:
            w = F.pad(w, (0, pad))
        blocks = w.view(-1, layer.block_size)
        absmax = blocks.abs().amax(dim=1).clamp(min=1e-8)
        normed = (blocks / absmax.unsqueeze(1)).clamp(-1.0, 1.0)

        # Nearest NF4 level lookup
        cb = layer.codebook.to(device=device, dtype=torch.float32)
        flat = normed.reshape(-1)
        # Compute midpoints between sorted codebook entries for O(N) bucketize
        midpoints = 0.5 * (cb[:-1] + cb[1:])
        idx = torch.bucketize(flat, midpoints).to(torch.uint8)

        # Pack two 4-bit indices into each uint8 byte (high nibble = even, low nibble = odd)
        hi = idx[0::2] << 4
        lo = idx[1::2] & 0x0F
        layer.packed_weight.copy_(hi | lo)
        layer.absmax.copy_(absmax.to(torch.float16))
        if linear.bias is not None and layer.bias is not None:
            layer.bias.data.copy_(linear.bias.detach().to(dtype=torch.float16))
        return layer

    def memory_bytes(self) -> int:
        total = self.packed_weight.numel() * self.packed_weight.element_size()
        total += self.absmax.numel() * self.absmax.element_size()
        if self.bias is not None:
            total += self.bias.numel() * self.bias.element_size()
        return total

    def dequantize(self, dtype: torch.dtype) -> torch.Tensor:
        hi = ((self.packed_weight >> 4) & 0x0F).to(torch.long)
        lo = (self.packed_weight & 0x0F).to(torch.long)
        idx = torch.stack((hi, lo), dim=1).reshape(-1)
        cb = self.codebook.to(dtype=dtype)
        vals = cb[idx].view(-1, self.block_size)
        w = (vals * self.absmax.to(dtype=dtype).unsqueeze(1)).reshape(-1)
        return w[: self._total_elems].view(self.out_features, self.in_features)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.dequantize(x.dtype)
        b = self.bias.to(dtype=x.dtype) if self.bias is not None else None
        return F.linear(x, w, b)


def quantize_module_weights(
    module: nn.Module,
    weight_quant: str = "none",
    block_size: int = 64,
) -> dict[str, Any]:
    """Optionally quantize all nn.Linear submodules in-place to INT8 or 4-bit NF4."""
    mode = str(weight_quant or "none").strip().lower()
    if mode not in VALID_WEIGHT_QUANT_MODES:
        raise ValueError(f"Unsupported weight_quant mode {weight_quant!r}; expected one of {VALID_WEIGHT_QUANT_MODES}")
    if mode == "none":
        return {"mode": "none", "layers_quantized": 0, "orig_bytes": 0, "quant_bytes": 0, "compression_ratio": 1.0}

    layers_quantized = 0
    orig_bytes = 0
    quant_bytes = 0

    def _replace(parent: nn.Module) -> None:
        nonlocal layers_quantized, orig_bytes, quant_bytes
        for name, child in list(parent.named_children()):
            if isinstance(child, nn.Linear):
                w_bytes = child.weight.numel() * child.weight.element_size()
                if child.bias is not None:
                    w_bytes += child.bias.numel() * child.bias.element_size()
                q_layer = (
                    NF4Linear.from_linear(child, block_size=block_size)
                    if mode == "nf4"
                    else Int8Linear.from_linear(child)
                )
                setattr(parent, name, q_layer)
                layers_quantized += 1
                orig_bytes += w_bytes
                quant_bytes += q_layer.memory_bytes()
            else:
                _replace(child)

    _replace(module)
    ratio = round(orig_bytes / max(1, quant_bytes), 2) if layers_quantized else 1.0
    return {
        "mode": mode,
        "layers_quantized": layers_quantized,
        "orig_bytes": orig_bytes,
        "quant_bytes": quant_bytes,
        "compression_ratio": ratio,
    }
