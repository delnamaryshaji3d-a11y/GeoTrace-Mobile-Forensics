"""Core evidence parsing, validation, reconstruction, analysis, and SHA-256 utilities."""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_SOURCES = ("SIMULATED", "LIVE_GPS")
CSV_COLUMNS = ("id", "timestamp", "latitude", "longitude", "location", "source")
EARTH_RADIUS_KM = 6371.0
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_coordinates(latitude: Any, longitude: Any) -> tuple[float, float]:
    """Validate and convert latitude and longitude values.

    Rejects booleans, non-numeric values, NaN/Inf, and out-of-range coordinates.
    """
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise ValueError("Coordinates must be numeric, not boolean.")

    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError) as exc:
        raise ValueError("Coordinates must be valid numbers.") from exc

    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Coordinates must be finite numbers.")
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Latitude {lat} is out of valid range [-90, 90].")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Longitude {lon} is out of valid range [-180, 180].")

    return lat, lon


def parse_timestamp(timestamp_str: Any) -> datetime:
    """Parse and validate a timezone-aware ISO-8601 timestamp string."""
    if not isinstance(timestamp_str, str):
        raise ValueError("Timestamp must be a string.")

    cleaned = timestamp_str.strip()
    if not cleaned:
        raise ValueError("Timestamp cannot be empty.")

    if "T" not in cleaned and " " not in cleaned:
        raise ValueError("Timestamp must include both date and time components.")

    normalized = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO-8601 timestamp: {timestamp_str!r}") from exc

    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"Timestamp must include timezone offset or 'Z': {timestamp_str!r}")

    return dt


def normalize_timestamp_utc(timestamp_str: str) -> datetime:
    """Return a UTC-normalized datetime for chronological sorting and elapsed-time calculations."""
    return parse_timestamp(timestamp_str).astimezone(timezone.utc)


def _parse_record_id(raw_id: Any) -> int:
    if isinstance(raw_id, bool):
        raise ValueError("Record ID must be an integer, not boolean.")
    if isinstance(raw_id, int):
        if raw_id < 0:
            raise ValueError("Record ID must be non-negative.")
        return raw_id
    if isinstance(raw_id, str) and raw_id.strip().isdigit():
        return int(raw_id.strip())
    raise ValueError(f"Invalid record ID: {raw_id!r}")


def validate_evidence_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate an evidence record dictionary and return a canonical copy.

    Original timestamp and source labels are preserved.
    """
    if not isinstance(payload, dict):
        raise ValueError("Evidence record must be a JSON object.")

    missing = [col for col in CSV_COLUMNS if col not in payload]
    if missing:
        raise ValueError(f"Missing required evidence fields: {', '.join(missing)}")

    record_id = _parse_record_id(payload["id"])

    raw_ts = payload["timestamp"]
    parse_timestamp(raw_ts)
    timestamp = raw_ts.strip()

    lat, lon = validate_coordinates(payload["latitude"], payload["longitude"])

    raw_location = payload["location"]
    if not isinstance(raw_location, str) or not raw_location.strip():
        raise ValueError("Location label must be a non-empty string.")
    location = raw_location.strip()

    raw_source = payload["source"]
    if not isinstance(raw_source, str) or raw_source.strip() not in VALID_SOURCES:
        raise ValueError(
            f"Unsupported source label {raw_source!r}; expected one of {VALID_SOURCES}."
        )
    source = raw_source.strip()

    return {
        "id": record_id,
        "timestamp": timestamp,
        "latitude": lat,
        "longitude": lon,
        "location": location,
        "source": source,
    }


def _parse_optional_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, not boolean.")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer for {field_name}: {value!r}") from exc


def parse_serial_line(raw_line: str) -> dict[str, Any]:
    """Parse a single newline-delimited JSON line from the ESP32-S3.

    Returns a dictionary with ``kind`` equal to ``"evidence"``, ``"status"``, or ``"invalid"``.
    """
    if not isinstance(raw_line, str):
        return {"kind": "invalid", "error": "Input line is not a string.", "raw_line": str(raw_line)}

    line = raw_line.strip()
    if not line:
        return {"kind": "invalid", "error": "Empty line.", "raw_line": raw_line}

    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        return {"kind": "invalid", "error": f"Malformed JSON: {exc.msg}", "raw_line": line}

    if not isinstance(payload, dict):
        return {"kind": "invalid", "error": "JSON payload must be an object.", "raw_line": line}

    evidence_keys = {"latitude", "longitude", "timestamp"}
    is_status_message = "status" in payload or (
        "mode" in payload and not evidence_keys.issubset(payload.keys())
    )

    if is_status_message:
        status_val = payload.get("status")
        mode_val = payload.get("mode")
        if status_val is not None and (not isinstance(status_val, str) or not status_val.strip()):
            return {"kind": "invalid", "error": "Status field must be a non-empty string.", "raw_line": line}
        if mode_val is not None and (not isinstance(mode_val, str) or not mode_val.strip()):
            return {"kind": "invalid", "error": "Mode field must be a non-empty string.", "raw_line": line}

        try:
            satellites = _parse_optional_int(payload.get("satellites"), "satellites")
            gps_chars = _parse_optional_int(payload.get("gps_chars"), "gps_chars")
        except ValueError as exc:
            return {"kind": "invalid", "error": str(exc), "raw_line": line}

        return {
            "kind": "status",
            "status": status_val.strip() if isinstance(status_val, str) else None,
            "mode": mode_val.strip() if isinstance(mode_val, str) else None,
            "satellites": satellites,
            "gps_chars": gps_chars,
            "raw": payload,
        }

    try:
        record = validate_evidence_record(payload)
    except ValueError as exc:
        return {"kind": "invalid", "error": str(exc), "raw_line": line}

    return {"kind": "evidence", "record": record}


def simulated_dedup_key(record: dict[str, Any]) -> tuple[datetime, float, float, str]:
    """Build the deduplication key for simulated records using timestamp, coordinates, and source."""
    return (
        normalize_timestamp_utc(record["timestamp"]),
        round(float(record["latitude"]), 6),
        round(float(record["longitude"]), 6),
        record["source"],
    )


def deduplicate_simulated_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate SIMULATED records by timestamp, coordinates, and source (ignoring ID).

    LIVE_GPS records are preserved without applying simulated-cycle deduplication.
    """
    seen_simulated: set[tuple[datetime, float, float, str]] = set()
    result: list[dict[str, Any]] = []

    for record in records:
        if record.get("source") == "SIMULATED":
            key = simulated_dedup_key(record)
            if key in seen_simulated:
                continue
            seen_simulated.add(key)
        result.append(record)

    return result


def filter_records_by_source(records: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    """Return only records matching the requested source (SIMULATED or LIVE_GPS).

    Never substitutes simulated records when live GPS records are absent.
    """
    if source not in VALID_SOURCES:
        raise ValueError(f"Invalid source {source!r}; expected one of {VALID_SOURCES}.")
    return [record for record in records if record.get("source") == source]


def sort_records_chronologically(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort records chronologically using UTC-normalized timestamps without altering original strings."""
    return sorted(
        records,
        key=lambda r: (normalize_timestamp_utc(r["timestamp"]), int(r["id"])),
    )


def prepare_analysis_records(records: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    """Filter by source, deduplicate simulated records, and sort chronologically."""
    filtered = filter_records_by_source(records, source)
    if source == "SIMULATED":
        filtered = deduplicate_simulated_records(filtered)
    return sort_records_chronologically(filtered)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate straight-line great-circle distance in kilometers using the Haversine formula."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def format_duration(seconds: float) -> str:
    """Format an elapsed duration in seconds into a clear human-readable string."""
    total_seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours} hr {minutes} min {secs} s"
    if minutes > 0:
        return f"{minutes} min {secs} s"
    return f"{secs} s"


def analyze_movement(records: list[dict[str, Any]], source: str) -> dict[str, Any]:
    """Run chronological reconstruction and basic forensic distance/time analysis for one source."""
    ordered = prepare_analysis_records(records, source)
    count = len(ordered)

    if count == 0:
        source_desc = "simulated" if source == "SIMULATED" else "live GPS"
        return {
            "source": source,
            "ordered_records": [],
            "record_count": 0,
            "first_timestamp": None,
            "last_timestamp": None,
            "start_location": None,
            "end_location": None,
            "total_elapsed_seconds": 0.0,
            "total_elapsed_formatted": "0 s",
            "cumulative_distance_km": 0.0,
            "cumulative_distance_m": 0.0,
            "segments": [],
            "interpretation": (
                f"No {source_desc} location records are currently available for analysis. "
                "Simulated records are never substituted for missing live GPS records."
            ),
        }

    first = ordered[0]
    last = ordered[-1]
    first_utc = normalize_timestamp_utc(first["timestamp"])
    last_utc = normalize_timestamp_utc(last["timestamp"])
    total_elapsed = max(0.0, (last_utc - first_utc).total_seconds())

    segments: list[dict[str, Any]] = []
    cumulative_km = 0.0

    for idx in range(count - 1):
        prev_rec = ordered[idx]
        next_rec = ordered[idx + 1]
        dist_km = haversine_km(
            prev_rec["latitude"],
            prev_rec["longitude"],
            next_rec["latitude"],
            next_rec["longitude"],
        )
        prev_utc = normalize_timestamp_utc(prev_rec["timestamp"])
        next_utc = normalize_timestamp_utc(next_rec["timestamp"])
        seg_elapsed = max(0.0, (next_utc - prev_utc).total_seconds())

        cumulative_km += dist_km
        segments.append(
            {
                "segment": idx + 1,
                "from_id": prev_rec["id"],
                "to_id": next_rec["id"],
                "from_location": prev_rec["location"],
                "to_location": next_rec["location"],
                "from_timestamp": prev_rec["timestamp"],
                "to_timestamp": next_rec["timestamp"],
                "distance_km": dist_km,
                "distance_m": dist_km * 1000.0,
                "elapsed_seconds": seg_elapsed,
                "elapsed_formatted": format_duration(seg_elapsed),
            }
        )

    source_label = "simulated" if source == "SIMULATED" else "live GPS"
    if count == 1:
        interpretation = (
            f"The selected {source_label} dataset contains 1 unique location record at "
            f"{first['location']} ({first['latitude']:.6f}, {first['longitude']:.6f}) "
            f"recorded at {first['timestamp']}. At least two chronologically distinct records "
            "are required to estimate movement distance or elapsed travel time. "
            "Geolocation records indicate approximate device position only and cannot, by themselves, "
            "establish the identity of the person carrying the device."
        )
    else:
        longest_seg = max(segments, key=lambda s: s["distance_km"])
        interpretation = (
            f"The selected {source_label} dataset contains {count} unique chronological location records "
            f"spanning {format_duration(total_elapsed)}, from {first['location']} ({first['timestamp']}) "
            f"to {last['location']} ({last['timestamp']}). The estimated cumulative straight-line distance "
            f"across {len(segments)} consecutive intervals is {cumulative_km:.3f} km "
            f"({cumulative_km * 1000.0:.1f} m), with the largest single interval occurring between "
            f"{longest_seg['from_location']} and {longest_seg['to_location']} "
            f"({longest_seg['distance_km']:.3f} km over {longest_seg['elapsed_formatted']}). "
            "All distance values are straight-line Haversine estimates between recorded coordinates and "
            "do not represent confirmed road distances or actual paths taken between points. "
            "Furthermore, GPS coordinates indicate device position only and cannot alone establish "
            "the identity of the individual carrying the device."
        )

    return {
        "source": source,
        "ordered_records": ordered,
        "record_count": count,
        "first_timestamp": first["timestamp"],
        "last_timestamp": last["timestamp"],
        "start_location": first["location"],
        "end_location": last["location"],
        "total_elapsed_seconds": total_elapsed,
        "total_elapsed_formatted": format_duration(total_elapsed),
        "cumulative_distance_km": cumulative_km,
        "cumulative_distance_m": cumulative_km * 1000.0,
        "segments": segments,
        "interpretation": interpretation,
    }


def export_records_to_csv_bytes(records: list[dict[str, Any]]) -> bytes:
    """Serialize evidence records to deterministic UTF-8 CSV bytes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for rec in records:
        validated = validate_evidence_record(rec)
        writer.writerow(
            [
                validated["id"],
                validated["timestamp"],
                f"{validated['latitude']:.6f}",
                f"{validated['longitude']:.6f}",
                validated["location"],
                validated["source"],
            ]
        )
    return buffer.getvalue().encode("utf-8")


def load_records_from_csv_bytes(csv_bytes: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Load and validate evidence records from UTF-8 CSV bytes."""
    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return [], [f"File is not valid UTF-8 text: {exc}"]

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["CSV file is empty or missing a header row."]

    missing_cols = [col for col in CSV_COLUMNS if col not in reader.fieldnames]
    if missing_cols:
        return [], [f"CSV header is missing required columns: {', '.join(missing_cols)}"]

    valid_records: list[dict[str, Any]] = []
    errors: list[str] = []

    for row_num, row in enumerate(reader, start=2):
        try:
            valid_records.append(validate_evidence_record(row))
        except ValueError as exc:
            errors.append(f"Row {row_num}: {exc}")

    return valid_records, errors


def load_records_from_csv_file(file_path: str | Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Read and validate evidence records from a CSV file on disk."""
    path = Path(file_path)
    return load_records_from_csv_bytes(path.read_bytes())


def compute_sha256_bytes(data: bytes) -> str:
    """Compute the lowercase hexadecimal SHA-256 hash of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def normalize_sha256_input(expected_hash: str) -> str:
    """Normalize and validate a user-provided SHA-256 hash string.

    Accepts either a bare 64-character hex digest or standard '<hash>  <filename>' format.
    """
    if not isinstance(expected_hash, str) or not expected_hash.strip():
        raise ValueError("Expected SHA-256 hash cannot be empty.")

    token = expected_hash.strip().split()[0].lower()
    if not _HEX64_RE.match(token):
        raise ValueError("Expected SHA-256 hash must be a valid 64-character hexadecimal string.")
    return token


def verify_sha256_bytes(data: bytes, expected_hash: str) -> dict[str, Any]:
    """Compare the SHA-256 hash of uploaded bytes against an expected hash."""
    normalized_expected = normalize_sha256_input(expected_hash)
    actual_hash = compute_sha256_bytes(data)
    return {
        "match": hmac.compare_digest(actual_hash, normalized_expected),
        "actual_hash": actual_hash,
        "expected_hash": normalized_expected,
    }


def format_sha256_file_content(digest: str, filename: str) -> str:
    """Format a SHA-256 checksum text file in standard sha256sum format."""
    return f"{digest}  {filename}\n"
