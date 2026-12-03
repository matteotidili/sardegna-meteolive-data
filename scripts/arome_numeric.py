#!/usr/bin/env python3
"""Loss-bounded native-grid numeric frame packs for AROME HD.

Each parameter pack is a concatenation of independent gzip members (one per
lead). The public manifest records byte offsets, so the browser can issue an
HTTP Range request for one lead rather than downloading a GRIB package or the
whole run. Quantization is explicit and bounded; missing cells keep a sentinel.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import numpy as np

MISSING_U16 = 65535
MISSING_U8 = 255
TILE_SIZE = 256

# Values are stored as round((physical - offset) / scale). The maximum
# quantization error is scale/2; no clipping or per-frame normalization occurs.
ENCODINGS: dict[str, dict[str, Any]] = {
    "t2m": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "tmaxrun": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "tminrun": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "windchill": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "humidex": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "td2m": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "rh2m": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "wind10": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "winddir10": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "gust10": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "gustmaxrun": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "cape": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
    "pressure_sfc": {"dtype": "<u2", "scale": 0.02, "offset": 0.0, "missing": MISSING_U16},
    "cloud_low": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "cloud_mid": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "cloud_high": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "sim_refl": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    "rain_acc": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
    "rain_liquid_acc": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
    "rain_1h": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "snow_1h": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "graupel_1h": {"dtype": "<u2", "scale": 0.01, "offset": 0.0, "missing": MISSING_U16},
    "snow_acc": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
    "graupel_acc": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
    "frozen_acc": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
    "precip_phase": {"dtype": "u1", "scale": 1.0, "offset": 0.0, "missing": MISSING_U8},
    "sim_ir": {"dtype": "<u2", "scale": 0.01, "offset": -100.0, "missing": MISSING_U16},
    # This is the displayed total (liquid + snow + graupel) for the previous hour.
    "precip_1h": {"dtype": "<u2", "scale": 0.1, "offset": 0.0, "missing": MISSING_U16},
}


def encode_grid(key: str, values: np.ndarray) -> bytes:
    """Encode a grid with fixed scale; reject out-of-range data, never clip."""
    if key not in ENCODINGS:
        raise ValueError(f"AROME numeric: unsupported field {key}")
    spec = ENCODINGS[key]
    values = np.asarray(values, dtype=np.float32)
    valid = np.isfinite(values)
    dtype = str(spec["dtype"])
    maximum = MISSING_U8 - 1 if dtype == "u1" else MISSING_U16 - 1
    output = np.full(values.shape, int(spec["missing"]), dtype=dtype)
    if not valid.any():
        raise ValueError(f"AROME numeric: {key} has no valid cells")
    code = np.rint((values[valid] - float(spec["offset"])) / float(spec["scale"]))
    if np.any(code < 0) or np.any(code > maximum):
        low = float(np.nanmin(values))
        high = float(np.nanmax(values))
        raise ValueError(f"AROME numeric: {key} exceeds fixed encoding range ({low}..{high})")
    output[valid] = code.astype(dtype)
    return output.tobytes(order="C")


def encode_tile(key: str, values: np.ndarray) -> bytes:
    """Pack a tile as validity bits, row origins and horizontal int16 deltas."""
    spec = ENCODINGS[key]
    values = np.asarray(values, dtype=np.float32)
    if values.ndim != 2 or not values.size:
        raise ValueError(f"AROME numeric: invalid tile for {key}")
    valid = np.isfinite(values)
    dtype = str(spec["dtype"])
    if dtype == "u1":
        codes = np.full(values.shape, int(spec["missing"]), dtype=np.uint8)
        q = np.rint((values[valid] - float(spec["offset"])) / float(spec["scale"]))
        if np.any(q < 0) or np.any(q > MISSING_U8 - 1):
            raise ValueError(f"AROME numeric: {key} exceeds fixed tile encoding range")
        codes[valid] = q.astype(np.uint8)
        return np.packbits(valid.reshape(-1), bitorder="little").tobytes() + codes.tobytes(order="C")
    maximum = MISSING_U16 - 1
    q = np.rint((values[valid] - float(spec["offset"])) / float(spec["scale"]))
    if np.any(q < 0) or np.any(q > maximum):
        raise ValueError(f"AROME numeric: {key} exceeds fixed tile encoding range")
    codes = np.full(values.shape, int(spec["missing"]), dtype=np.uint16)
    codes[valid] = q.astype(np.uint16)

    height, width = values.shape
    circular = key == "winddir10"
    period = int(round(360.0 / float(spec["scale"])))
    x_index = np.broadcast_to(np.arange(width, dtype=np.int32), values.shape)
    last_valid = np.maximum.accumulate(np.where(valid, x_index, -1), axis=1)
    first_valid = np.argmax(valid, axis=1)
    source_index = np.where(last_valid >= 0, last_valid, first_valid[:, None])
    row_index = np.arange(height)[:, None]
    filled = codes[row_index, source_index].astype(np.int32)
    row_has_data = np.any(valid, axis=1)
    filled[~row_has_data] = 0
    deltas = np.zeros(values.shape, dtype=np.int32)
    if width > 1:
        horizontal = np.diff(filled, axis=1)
        if circular:
            horizontal = (horizontal + period // 2) % period - period // 2
        deltas[:, 1:] = horizontal
    # Most tiles fit signed int16; only sharp real gradients need int32.
    wide = bool(np.any(deltas < -32767) or np.any(deltas > 32767))
    delta_dtype = "<i4" if wide else "<i2"
    mask = np.packbits(valid.reshape(-1), bitorder="little").tobytes()
    row_origins = np.ascontiguousarray(filled[:, 0], dtype="<u2").tobytes()
    delta_bytes = np.ascontiguousarray(deltas, dtype=delta_dtype).tobytes()
    return bytes([4 if wide else 2]) + mask + row_origins + delta_bytes


def decode_tile(raw: bytes, shape: tuple[int, int], key: str) -> np.ndarray:
    """Rebuild the tile's quantized uint16 codes and restore missing cells."""
    height, width = shape
    mask_bytes = (height * width + 7) // 8
    if ENCODINGS[key]["dtype"] == "u1":
        expected = mask_bytes + height * width
        if len(raw) != expected:
            raise ValueError("AROME numeric: invalid byte count for categorical tile")
        mask = np.unpackbits(np.frombuffer(raw[:mask_bytes], dtype=np.uint8), bitorder="little")[:height * width].reshape(shape).astype(bool)
        result = np.frombuffer(raw[mask_bytes:], dtype=np.uint8).copy().reshape(shape)
        result[~mask] = MISSING_U8
        return result
    if not raw or raw[0] not in (2, 4):
        raise ValueError("AROME numeric: unsupported delta tile version")
    delta_bytes_per_cell = raw[0]
    expected = 1 + mask_bytes + height * 2 + height * width * delta_bytes_per_cell
    if len(raw) != expected:
        raise ValueError("AROME numeric: invalid byte count for delta tile")
    mask = np.unpackbits(np.frombuffer(raw[1:1 + mask_bytes], dtype=np.uint8), bitorder="little")[:height * width].reshape(shape).astype(bool)
    cursor = 1 + mask_bytes
    origins = np.frombuffer(raw[cursor:cursor + height * 2], dtype="<u2").astype(np.int32)
    cursor += height * 2
    deltas = np.frombuffer(raw[cursor:], dtype="<i2" if delta_bytes_per_cell == 2 else "<i4").astype(np.int32).reshape(shape)
    codes = origins[:, None] + np.cumsum(deltas, axis=1)
    if key == "winddir10":
        codes %= int(round(360.0 / float(ENCODINGS[key]["scale"])))
    if np.any(codes < 0) or np.any(codes > MISSING_U16 - 1):
        raise ValueError("AROME numeric: decoded tile is outside uint16 physical range")
    result = codes.astype(np.uint16)
    result[~mask] = MISSING_U16
    return result


def decode_grid(key: str, raw: bytes, shape: tuple[int, int]) -> np.ndarray:
    """Decode the public numeric encoding, preserving missing cells as NaN."""
    spec = ENCODINGS[key]
    dtype = str(spec["dtype"])
    values = np.frombuffer(raw, dtype=dtype)
    if values.size != shape[0] * shape[1]:
        raise ValueError("AROME numeric: byte count does not match grid dimensions")
    values = values.reshape(shape)
    valid = values != int(spec["missing"])
    result = np.full(shape, np.nan, dtype=np.float32)
    result[valid] = values[valid].astype(np.float32) * float(spec["scale"]) + float(spec["offset"])
    return result


class NumericRunWriter:
    """Write one tiled, range-addressable pack per parameter and run."""

    def __init__(self, directory: Path, run_time: str, shard_id: str | None = None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.run_id = run_time.replace("-", "").replace(":", "").replace("Z", "Z")
        self.shard_id = shard_id
        self._files: dict[str, Any] = {}
        self._frames: dict[str, list[dict[str, Any]]] = {key: [] for key in ENCODINGS}
        self._shape: tuple[int, int] | None = None

    def add(self, key: str, values: np.ndarray, lead: int) -> None:
        if key not in ENCODINGS:
            raise ValueError(f"AROME numeric: unsupported field {key}")
        if any(f["lead_hours"] == int(lead) for f in self._frames[key]):
            raise ValueError(f"AROME numeric: duplicate {key} H+{lead:02d}")
        values = np.asarray(values, dtype=np.float32)
        if values.ndim != 2:
            raise ValueError(f"AROME numeric: {key} must be a 2-D grid")
        if self._shape is None:
            self._shape = values.shape
        if values.shape != self._shape:
            raise ValueError(f"AROME numeric: inconsistent grid shape for {key}")
        handle = self._files.get(key)
        if handle is None:
            suffix = f"-{self.shard_id}" if self.shard_id else ""
            filename = self.directory / f"arome-{key}-{self.run_id}{suffix}.pack"
            handle = filename.open("wb")
            self._files[key] = handle
        height, width = values.shape
        tiles: list[dict[str, int]] = []
        for y in range(0, height, TILE_SIZE):
            for x in range(0, width, TILE_SIZE):
                tile = values[y:min(y + TILE_SIZE, height), x:min(x + TILE_SIZE, width)]
                raw = encode_tile(key, tile)
                compressed = gzip.compress(raw, compresslevel=1, mtime=0)
                offset = handle.tell()
                handle.write(compressed)
                tiles.append({"x": x, "y": y, "width": tile.shape[1], "height": tile.shape[0],
                              "offset": offset, "compressed_bytes": len(compressed), "raw_bytes": len(raw)})
        self._frames[key].append({"lead_hours": int(lead), "tiles": tiles})

    def finish(self, release_base: str, grid: dict[str, Any], expected_leads: list[int] | None = None) -> dict[str, Any]:
        for handle in self._files.values():
            handle.flush()
            handle.close()
        self._files.clear()
        fields: dict[str, Any] = {}
        for key, spec in ENCODINGS.items():
            frames = self._frames[key]
            leads = [x["lead_hours"] for x in frames]
            if not leads or leads != sorted(set(leads)):
                raise ValueError(f"AROME numeric: {key} has no frames or duplicate/out-of-order leads")
            if expected_leads is not None and leads != expected_leads:
                raise ValueError(f"AROME numeric: {key} does not contain the expected leads {expected_leads}")
            if expected_leads is None and leads != list(range(1, 52)):
                raise ValueError(f"AROME numeric: {key} does not contain H+01..51")
            suffix = f"-{self.shard_id}" if self.shard_id else ""
            name = f"arome-{key}-{self.run_id}{suffix}.pack"
            path = self.directory / name
            if not path.is_file() or path.stat().st_size != frames[-1]["tiles"][-1]["offset"] + frames[-1]["tiles"][-1]["compressed_bytes"]:
                raise ValueError(f"AROME numeric: incomplete pack {name}")
            index_name = f"arome-{key}-{self.run_id}{suffix}.index.json"
            index_path = self.directory / index_name
            index_path.write_text(json.dumps({
                "schema_version": 1, "parameter": key, "run_time": self.run_id,
                "tile_size": TILE_SIZE, "grid": grid,
                "frames": frames,
            }, separators=(",", ":")) + "\n", encoding="utf-8")
            fields[key] = {
                "url": f"{release_base.rstrip('/')}/{name}",
                "index_url": f"{release_base.rstrip('/')}/{index_name}",
                "encoding": ("gzip_member_range_masked_uint8" if spec["dtype"] == "u1"
                             else "gzip_member_range_adaptive_horizontal_delta_i16_i32_with_mask"),
                "dtype": spec["dtype"], "scale": spec["scale"],
                "offset": spec["offset"], "missing": spec["missing"],
                **({"circular_period": 360.0} if key == "winddir10" else {}),
                "max_quantization_error": (0.0 if spec["dtype"] == "u1" else float(spec["scale"]) / 2),
                "tile_size": TILE_SIZE, "grid": grid,
                "frames": [{"lead_hours": frame["lead_hours"]} for frame in frames],
            }
        return fields

    def close(self) -> None:
        for handle in self._files.values():
            handle.close()
        self._files.clear()


def write_index(path: Path, document: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
