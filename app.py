#!/usr/bin/env python3

from __future__ import annotations

import os
import json
import re
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from datetime import datetime, timedelta, timezone

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from config_manager import (
    get_active_mode_profile,
    load_config,
    normalize_config,
    save_config,
    set_active_mode,
    set_auto_restart,
    set_event_storage,
    set_preview_fps,
    set_source,
    set_wayland_display,
    validate_active_mode,
    validate_mode_profile,
)
from db import (
    clear_detection_events,
    delete_detection_events_by_ids,
    delete_detection_events_older_than,
    get_class_summary_today,
    get_event_count,
    get_event_count_today,
    get_event_management_summary,
    get_recent_events,
    init_db,
    query_detection_events,
)
from gst_worker import GstWorker
from rtsp_scanner import scan_rtsp_hosts


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_VERSION_DIR = BASE_DIR / ".config_versions"
MAX_FILE_MANAGER_BYTES = 4 * 1024 * 1024 * 1024

config = load_config(CONFIG_PATH)
model_switch_lock = threading.Lock()
db_path = BASE_DIR / config.get("db_path", "events.db")
snapshot_dir = BASE_DIR / config.get("snapshot_dir", "static/snapshots")
snapshot_dir.mkdir(parents=True, exist_ok=True)
if config.get("enable_event_db", True):
    init_db(db_path)
worker = GstWorker(config)
app = Flask(__name__)


def _configured_admin_token():
    return str(config.get("admin_api_token") or "").strip()


def _request_admin_token():
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        if isinstance(payload, dict) and payload.get("admin_api_token"):
            return str(payload.get("admin_api_token")).strip()
    return str(
        request.headers.get("X-Admin-Token")
        or request.form.get("admin_api_token", "")
        or request.args.get("admin_api_token", "")
    ).strip()


def _require_admin_token():
    expected = _configured_admin_token()
    if not expected:
        return None
    if _request_admin_token() == expected:
        return None
    return jsonify({"ok": False, "error": "admin token is required"}), 403


def reload_runtime_config():
    global config, db_path, snapshot_dir
    config = load_config(CONFIG_PATH)
    db_path = BASE_DIR / config.get("db_path", "events.db")
    snapshot_dir = BASE_DIR / config.get("snapshot_dir", "static/snapshots")
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    if config.get("enable_event_db", True):
        init_db(db_path)
    worker.update_config(config)
    return config


def _video_files():
    upload_dir = BASE_DIR / config.get("upload_dir", "static/uploads/videos")
    upload_dir.mkdir(parents=True, exist_ok=True)
    return [
        path.relative_to(BASE_DIR).as_posix()
        for path in sorted(upload_dir.glob("*"))
        if path.is_file() and path.suffix.lower() in {".mp4", ".mov", ".m4v", ".h264"}
    ]


def _payload_last(payload, key):
    if hasattr(payload, "getlist"):
        values = payload.getlist(key)
        return values[-1] if values else None
    return payload.get(key)


def _payload_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _event_storage_enabled():
    return bool(config.get("enable_event_db", True))


def _empty_event_summary():
    return {
        "total": 0,
        "with_snapshots": 0,
        "first_event": None,
        "last_event": None,
        "modes": [],
        "classes": [],
    }


FILE_MANAGER_EXTENSIONS = {
    "models": {".tflite", ".dlc", ".onnx", ".bin"},
    "labels": {".json", ".txt"},
    "videos": {".mp4", ".mov", ".m4v", ".h264"},
    "configs": {".json"},
}


def _file_manager_roots():
    return {
        "models": Path("/etc/models"),
        "labels": Path("/etc/labels"),
        "videos": BASE_DIR / config.get("upload_dir", "static/uploads/videos"),
        "configs": BASE_DIR,
    }


def _resolve_file_manager_path(root_key, subpath=""):
    roots = _file_manager_roots()
    if root_key not in roots:
        raise ValueError(f"Unknown file root: {root_key}")
    root = roots[root_key].resolve()
    target = (root / (subpath or "")).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Path is outside the selected root")
    return root, target


def _safe_file_target(root_key, subpath, filename, overwrite=False):
    if not filename:
        raise ValueError("filename is required")
    filename = secure_filename(filename)
    if not filename:
        raise ValueError("filename is invalid")
    allowed_extensions = FILE_MANAGER_EXTENSIONS.get(root_key, set())
    extension = Path(filename).suffix.lower()
    if allowed_extensions and extension not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"file extension must be one of: {allowed}")
    root, directory = _resolve_file_manager_path(root_key, subpath)
    if directory.exists() and not directory.is_dir():
        directory = directory.parent
    if not directory.exists():
        directory.mkdir(parents=True, exist_ok=True)
    target = (directory / filename).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Target is outside the selected root")
    if target.exists() and not overwrite:
        raise FileExistsError(f"File already exists: {filename}")
    return root, directory, target


def _file_entry(root, target, root_key=None):
    stat = target.stat()
    entry = {
        "name": target.name,
        "type": "file",
        "path": target.relative_to(root).as_posix(),
        "absolute_path": target.as_posix(),
        "size": stat.st_size,
        "modified": int(stat.st_mtime),
        "extension": target.suffix.lower(),
    }
    if root_key == "models" and target.is_file():
        entry["model_info"] = _inspect_model_file(target, stat)
    return entry


def _write_stream_to_target(source, target):
    temp_target = target.with_name(f".{target.name}.tmp")
    written = 0
    with temp_target.open("wb") as output:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_FILE_MANAGER_BYTES:
                raise ValueError("file is too large")
            output.write(chunk)
    temp_target.replace(target)
    return written


def _filename_from_url(url):
    parsed = urllib.parse.urlparse(url)
    filename = Path(urllib.parse.unquote(parsed.path or "")).name
    return secure_filename(filename)


def _quote_path_segments(value):
    return "/".join(urllib.parse.quote(part.strip(), safe="") for part in str(value).split("/") if part.strip())


def _huggingface_download_url(repo_id, file_path, revision="main"):
    repo = _quote_path_segments(repo_id)
    filename = _quote_path_segments(file_path)
    revision = urllib.parse.quote(str(revision or "main").strip(), safe="")
    if not repo or not filename:
        raise ValueError("Hugging Face repo_id and file path are required")
    return f"https://huggingface.co/{repo}/resolve/{revision}/{filename}"


def _filename_from_huggingface_path(file_path):
    filename = Path(str(file_path or "").strip()).name
    return secure_filename(filename)


TFLITE_TENSOR_TYPES = {
    0: "FLOAT32",
    1: "FLOAT16",
    2: "INT32",
    3: "UINT8",
    4: "INT64",
    5: "STRING",
    6: "BOOL",
    7: "INT16",
    8: "COMPLEX64",
    9: "INT8",
    10: "FLOAT64",
    11: "COMPLEX128",
    12: "UINT64",
    13: "RESOURCE",
    14: "VARIANT",
    15: "UINT32",
    16: "UINT16",
    17: "INT4",
    18: "BFLOAT16",
}
QUANTIZED_TENSOR_TYPES = {"INT8", "UINT8", "INT16", "INT4"}


def _fb_uoffset(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def _fb_soffset(data, offset):
    return struct.unpack_from("<i", data, offset)[0]


def _fb_field(data, table, field_index):
    vtable = table - _fb_soffset(data, table)
    if vtable < 0 or vtable + 4 > len(data):
        return None
    vtable_size = struct.unpack_from("<H", data, vtable)[0]
    slot = 4 + field_index * 2
    if slot + 2 > vtable_size:
        return None
    field_offset = struct.unpack_from("<H", data, vtable + slot)[0]
    return table + field_offset if field_offset else None


def _fb_string(data, field_offset):
    if field_offset is None:
        return None
    start = field_offset + _fb_uoffset(data, field_offset)
    length = _fb_uoffset(data, start)
    raw = data[start + 4:start + 4 + length]
    return raw.decode("utf-8", errors="replace")


def _fb_table(data, field_offset):
    if field_offset is None:
        return None
    return field_offset + _fb_uoffset(data, field_offset)


def _fb_vector_info(data, field_offset):
    if field_offset is None:
        return None, 0
    start = field_offset + _fb_uoffset(data, field_offset)
    if start + 4 > len(data):
        return None, 0
    return start + 4, _fb_uoffset(data, start)


def _fb_table_vector(data, field_offset):
    start, length = _fb_vector_info(data, field_offset)
    if start is None:
        return []
    values = []
    for index in range(length):
        item_offset = start + index * 4
        if item_offset + 4 <= len(data):
            values.append(item_offset + _fb_uoffset(data, item_offset))
    return values


def _fb_int_vector(data, field_offset):
    start, length = _fb_vector_info(data, field_offset)
    if start is None:
        return []
    values = []
    for index in range(length):
        item_offset = start + index * 4
        if item_offset + 4 <= len(data):
            values.append(struct.unpack_from("<i", data, item_offset)[0])
    return values


def _fb_float_vector_count(data, field_offset):
    start, length = _fb_vector_info(data, field_offset)
    return length if start is not None else 0


def _parse_tflite_tensor(data, tensor_table):
    shape = _fb_int_vector(data, _fb_field(data, tensor_table, 0))
    type_offset = _fb_field(data, tensor_table, 1)
    type_id = struct.unpack_from("<b", data, type_offset)[0] if type_offset is not None else None
    type_name = TFLITE_TENSOR_TYPES.get(type_id, f"TYPE_{type_id}" if type_id is not None else "UNKNOWN")
    name = _fb_string(data, _fb_field(data, tensor_table, 3)) or ""
    quant_table = _fb_table(data, _fb_field(data, tensor_table, 4))
    quant_scales = 0
    quant_dimension = None
    if quant_table is not None:
        quant_scales = _fb_float_vector_count(data, _fb_field(data, quant_table, 2))
        quant_dim_offset = _fb_field(data, quant_table, 5)
        if quant_dim_offset is not None:
            quant_dimension = struct.unpack_from("<i", data, quant_dim_offset)[0]
    return {
        "name": name,
        "shape": shape,
        "type": type_name,
        "quantized": type_name in QUANTIZED_TENSOR_TYPES or quant_scales > 0,
        "quantization_scales": quant_scales,
        "quantized_dimension": quant_dimension,
    }


def _parse_tflite_model_info(path, stat):
    if stat.st_size > 512 * 1024 * 1024:
        return {"format": "TFLite", "inspection_note": "模型檔案過大，略過詳細解析。"}
    data = path.read_bytes()
    if len(data) < 8:
        return {"format": "TFLite", "inspection_note": "模型檔案太小，無法解析。"}
    file_identifier = data[4:8].decode("ascii", errors="replace")
    root = _fb_uoffset(data, 0)
    version_offset = _fb_field(data, root, 0)
    version = struct.unpack_from("<I", data, version_offset)[0] if version_offset is not None else None
    description = _fb_string(data, _fb_field(data, root, 3))
    subgraphs = _fb_table_vector(data, _fb_field(data, root, 2))
    tensors = []
    inputs = []
    outputs = []
    if subgraphs:
        subgraph = subgraphs[0]
        tensor_tables = _fb_table_vector(data, _fb_field(data, subgraph, 0))
        tensors = [_parse_tflite_tensor(data, table) for table in tensor_tables]
        input_indexes = _fb_int_vector(data, _fb_field(data, subgraph, 1))
        output_indexes = _fb_int_vector(data, _fb_field(data, subgraph, 2))
        inputs = [tensors[index] for index in input_indexes if 0 <= index < len(tensors)]
        outputs = [tensors[index] for index in output_indexes if 0 <= index < len(tensors)]
    type_counts = {}
    for tensor in tensors:
        type_counts[tensor["type"]] = type_counts.get(tensor["type"], 0) + 1
    quantized_types = sorted(name for name in type_counts if name in QUANTIZED_TENSOR_TYPES)
    has_quantized_tensors = any(tensor.get("quantized") for tensor in tensors)
    has_float_tensors = any(tensor.get("type") in ("FLOAT32", "FLOAT16") for tensor in tensors)
    if quantized_types and has_float_tensors:
        quantization = "Mixed quantized / float"
    elif quantized_types or has_quantized_tensors:
        quantization = "Quantized"
    elif tensors:
        quantization = "Float / non-quantized"
    else:
        quantization = "Unknown"
    return {
        "format": "TFLite",
        "file_identifier": file_identifier,
        "version": version,
        "description": description,
        "subgraphs": len(subgraphs),
        "tensor_count": len(tensors),
        "tensor_types": type_counts,
        "quantized": bool(quantized_types or has_quantized_tensors),
        "quantization": quantization,
        "inputs": inputs[:6],
        "outputs": outputs[:6],
    }


def _inspect_model_file(path, stat):
    suffix = path.suffix.lower()
    info = {
        "format": suffix.lstrip(".").upper() or "UNKNOWN",
        "file_size": stat.st_size,
        "modified": int(stat.st_mtime),
        "quantized": None,
        "quantization": "Unknown",
    }
    try:
        if suffix == ".tflite":
            info.update(_parse_tflite_model_info(path, stat))
        elif suffix == ".dlc":
            info.update({"format": "DLC", "inspection_note": "DLC 深度模型資訊需 Qualcomm 工具解析。"})
        elif suffix == ".onnx":
            info.update({"format": "ONNX", "inspection_note": "ONNX 深度模型資訊需 ONNX parser 解析。"})
        elif suffix == ".bin":
            info.update({"format": "BIN", "inspection_note": "Binary model 無內建通用 metadata parser。"})
    except Exception as exc:
        info["inspection_error"] = str(exc)
    return info


def _list_file_manager_entries(root_key, subpath=""):
    root, target = _resolve_file_manager_path(root_key, subpath)
    allowed_extensions = FILE_MANAGER_EXTENSIONS.get(root_key, set())
    if not root.exists():
        return {
            "root": root_key,
            "root_path": root.as_posix(),
            "path": "",
            "parent": None,
            "exists": False,
            "entries": [],
        }
    if not target.exists():
        raise FileNotFoundError(f"Path does not exist: {subpath or '/'}")
    if not target.is_dir():
        target = target.parent

    entries = []
    for path in sorted(target.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())):
        if path.name.startswith("."):
            continue
        if path.is_file() and allowed_extensions and path.suffix.lower() not in allowed_extensions:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if path.is_file():
            entries.append(_file_entry(root, path, root_key=root_key))
        else:
            entries.append({
                "name": path.name,
                "type": "directory",
                "path": "" if path == root else path.relative_to(root).as_posix(),
                "absolute_path": path.as_posix(),
                "size": None,
                "modified": int(stat.st_mtime),
                "extension": "",
            })

    current_path = "" if target == root else target.relative_to(root).as_posix()
    parent_path = None if target == root else target.parent.relative_to(root).as_posix()
    return {
        "root": root_key,
        "root_path": root.as_posix(),
        "path": current_path,
        "parent": parent_path,
        "exists": True,
        "entries": entries,
    }


def _read_config_text():
    return CONFIG_PATH.read_text(encoding="utf-8", errors="replace")


def _request_config_text():
    payload = request.get_json(silent=True) if request.is_json else None
    if isinstance(payload, dict):
        return payload.get("config_text") or payload.get("config") or ""
    return request.get_data(as_text=True) or ""


def _line_context(config_text, line_number):
    if not line_number:
        return None
    lines = config_text.splitlines()
    if line_number < 1 or line_number > len(lines):
        return None
    return lines[line_number - 1].strip()


def _find_line_for_value(config_text, value):
    if not value:
        return None
    needle = str(value)
    for index, line in enumerate(config_text.splitlines(), start=1):
        if needle in line:
            return index
    return None


def _find_line_for_field(config_text, field):
    if not field:
        return None
    parts = str(field).split(".")
    lines = config_text.splitlines()
    if len(parts) > 1:
        parent, child = parts[0], parts[-1]
        parent_line = None
        parent_indent = None
        for index, line in enumerate(lines):
            if f'"{parent}"' in line:
                parent_line = index
                parent_indent = len(line) - len(line.lstrip())
                break
        if parent_line is not None:
            for index in range(parent_line + 1, len(lines)):
                line = lines[index]
                stripped = line.lstrip()
                indent = len(line) - len(stripped)
                if stripped.startswith('"') and indent <= parent_indent:
                    break
                if f'"{child}"' in line:
                    return index + 1
    key = parts[-1]
    for index, line in enumerate(lines, start=1):
        if f'"{key}"' in line:
            return index
    return None


def _validation_error_detail(config_text, error, line=None, column=None, field=None, path_value=None):
    detail = {"message": error}
    if field is None:
        match = re.search(r"([A-Za-z0-9_.]+) (?:does not exist|is required|must be)", error or "")
        if match:
            field = match.group(1)
        elif "source type" in (error or ""):
            field = "source.type"
        elif "camera id/width/height" in (error or ""):
            field = "source.camera_id"
    if path_value is None:
        match = re.search(r"does not exist:\s*([^;]+)", error or "")
        if match:
            path_value = match.group(1).strip()
    if line is None:
        line = _find_line_for_value(config_text, path_value) or _find_line_for_field(config_text, field)
    if line:
        detail["line"] = line
        detail["context"] = _line_context(config_text, line)
    if column:
        detail["column"] = column
    if field:
        detail["field"] = field
    if path_value:
        detail["path"] = path_value
    return detail


def _validate_config_text(config_text, check_files=True):
    if not config_text.strip():
        error = "config_json is required"
        return None, error, _validation_error_detail(config_text, error, line=1)
    try:
        parsed = json.loads(config_text)
    except json.JSONDecodeError as exc:
        error = f"JSON parse error at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        return None, error, _validation_error_detail(config_text, error, line=exc.lineno, column=exc.colno)
    normalized = normalize_config(parsed)
    ok, error = validate_active_mode(normalized, check_files=check_files)
    if not ok:
        return None, error, _validation_error_detail(config_text, error)
    return normalized, None, None


def _config_summary(config_value):
    normalized = normalize_config(config_value)
    source = normalized.get("source", {})
    active_mode = normalized.get("active_mode")
    active_profile = get_active_mode_profile(normalized)
    if active_mode == "PARALLEL":
        groups = ("object_detection", "classification", "segmentation", "mono_depth")
        sub_profiles = [active_profile.get(group, {}) for group in groups]
        model_path = ", ".join(profile.get("model_path", "") for profile in sub_profiles if profile.get("model_path"))
        label_path = ", ".join(profile.get("label_path", "") for profile in sub_profiles if profile.get("label_path"))
        module = ", ".join(profile.get("module", "") for profile in sub_profiles if profile.get("module"))
    else:
        model_path = active_profile.get("model_path")
        label_path = active_profile.get("label_path")
        module = active_profile.get("module")
    return {
        "active_mode": active_mode,
        "source_type": source.get("type"),
        "source": source,
        "model_path": model_path,
        "label_path": label_path,
        "module": module,
        "mode_count": len(normalized.get("modes", {})),
        "preview_fps": normalized.get("preview_fps", {}),
        "auto_restart": normalized.get("auto_restart", {}),
        "enable_event_db": normalized.get("enable_event_db"),
        "enable_snapshot": normalized.get("enable_snapshot"),
        "snapshot_interval_seconds": normalized.get("snapshot_interval_seconds"),
        "snapshot_modes": {mode_id: bool(profile.get("enable_snapshot", True)) for mode_id, profile in normalized.get("modes", {}).items()},
    }


def _validation_response(normalized, include_normalized=False):
    response = {
        "ok": True,
        "summary": _config_summary(normalized),
    }
    if include_normalized:
        response["normalized"] = normalized
    return response


def _utc_timestamp():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _version_file_for_id(version_id):
    version_id = str(version_id or "").strip()
    if not re.fullmatch(r"[0-9TZ\-]+", version_id):
        raise ValueError("Invalid config version id")
    path = (CONFIG_VERSION_DIR / f"{version_id}.json").resolve()
    if path.parent != CONFIG_VERSION_DIR.resolve():
        raise ValueError("Invalid config version path")
    return path


def _create_config_version(reason="manual"):
    if not CONFIG_PATH.exists():
        return None
    CONFIG_VERSION_DIR.mkdir(parents=True, exist_ok=True)
    created_at = _utc_timestamp()
    base_id = created_at.replace(":", "").replace("+", "")
    version_id = base_id
    version_path = _version_file_for_id(version_id)
    counter = 1
    while version_path.exists():
        version_id = f"{base_id}-{counter:03d}"
        version_path = _version_file_for_id(version_id)
        counter += 1
    config_text = _read_config_text()
    summary = None
    try:
        summary = _config_summary(json.loads(config_text))
    except Exception:
        summary = None
    payload = {
        "id": version_id,
        "created_at": created_at,
        "reason": reason,
        "config_path": CONFIG_PATH.name,
        "size": len(config_text.encode("utf-8")),
        "summary": summary,
        "config_text": config_text,
    }
    version_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {key: payload[key] for key in ("id", "created_at", "reason", "config_path", "size", "summary")}


def _read_config_version(version_id):
    version_path = _version_file_for_id(version_id)
    if not version_path.exists():
        raise FileNotFoundError("Config version does not exist")
    payload = json.loads(version_path.read_text(encoding="utf-8"))
    if not payload.get("config_text"):
        raise ValueError("Config version is missing config_text")
    return payload


def _list_config_versions(limit=20):
    limit = max(1, min(int(limit), 100))
    if not CONFIG_VERSION_DIR.exists():
        return []
    versions = []
    for path in sorted(CONFIG_VERSION_DIR.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            versions.append({
                "id": payload.get("id") or path.stem,
                "created_at": payload.get("created_at"),
                "reason": payload.get("reason") or "unknown",
                "config_path": payload.get("config_path") or CONFIG_PATH.name,
                "size": payload.get("size") or path.stat().st_size,
                "summary": payload.get("summary"),
            })
        except Exception:
            continue
        if len(versions) >= limit:
            break
    return versions


def _save_config_with_version(config_value, reason):
    version = _create_config_version(reason=reason)
    save_config(config_value, CONFIG_PATH)
    return version


def _snapshot_storage_stats():
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    total_files = 0
    total_bytes = 0
    for path in snapshot_dir.rglob("*"):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        total_files += 1
        total_bytes += stat.st_size
    return {"files": total_files, "bytes": total_bytes, "root": snapshot_dir.relative_to(BASE_DIR).as_posix() if snapshot_dir.is_relative_to(BASE_DIR) else snapshot_dir.as_posix()}


def _resolve_snapshot_file(snapshot_path_value):
    if not snapshot_path_value:
        return None
    snapshot_root = snapshot_dir.resolve()
    candidate = (BASE_DIR / str(snapshot_path_value).lstrip("/")).resolve()
    if candidate != snapshot_root and snapshot_root not in candidate.parents:
        return None
    if not candidate.is_file():
        return None
    return candidate


def _delete_snapshot_files(event_rows):
    deleted = 0
    bytes_deleted = 0
    seen = set()
    for row in event_rows:
        snapshot_path_value = row.get("snapshot_path") if isinstance(row, dict) else None
        target = _resolve_snapshot_file(snapshot_path_value)
        if target is None or target in seen:
            continue
        seen.add(target)
        try:
            size = target.stat().st_size
            target.unlink()
            deleted += 1
            bytes_deleted += size
        except OSError:
            continue
    return {"deleted_files": deleted, "deleted_bytes": bytes_deleted}


def _event_filters_from_request():
    snapshot_filter = request.args.get("snapshot", "all")
    has_snapshot = None
    if snapshot_filter == "with":
        has_snapshot = True
    elif snapshot_filter == "without":
        has_snapshot = False
    return {
        "mode_id": request.args.get("mode", ""),
        "class_name": request.args.get("class", ""),
        "created_from": request.args.get("from", ""),
        "created_to": request.args.get("to", ""),
        "has_snapshot": has_snapshot,
    }




def _read_sys_text(path, default=None):
    try:
        return Path(path).read_text(errors="replace").strip()
    except (OSError, ValueError):
        return default


def _read_sys_number(path, default=None):
    value = _read_sys_text(path)
    if value in (None, ""):
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _milli_c_to_c(value):
    if value is None:
        return None
    return round(float(value) / 1000.0, 1)


def _collect_hardware_temperature():
    zones = []
    for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        name = _read_sys_text(zone / "type")
        temp_c = _milli_c_to_c(_read_sys_number(zone / "temp"))
        if name and temp_c is not None:
            zones.append({"zone": zone.name, "name": name, "temp_c": temp_c})

    groups = {
        "soc": [z for z in zones if "soc" in z["name"].lower()],
        "gpu": [z for z in zones if "gpu" in z["name"].lower()],
        "mem": [z for z in zones if any(token in z["name"].lower() for token in ("mem", "ddr", "sdram"))],
        "nsp": [z for z in zones if "nsp" in z["name"].lower()],
    }
    summary = {}
    for key, items in groups.items():
        if items:
            hottest = max(items, key=lambda item: item["temp_c"])
            summary[key] = {"temp_c": hottest["temp_c"], "name": hottest["name"]}
    return {"summary": summary, "zones": zones}


def _collect_cpu_frequency():
    cores = []
    for cpu in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*")):
        cpufreq = cpu / "cpufreq"
        if not cpufreq.is_dir():
            continue
        cores.append({
            "cpu": cpu.name,
            "cur_khz": _read_sys_number(cpufreq / "scaling_cur_freq"),
            "min_khz": _read_sys_number(cpufreq / "scaling_min_freq"),
            "max_khz": _read_sys_number(cpufreq / "scaling_max_freq"),
            "governor": _read_sys_text(cpufreq / "scaling_governor"),
        })
    total_cur_khz = sum(core["cur_khz"] for core in cores if core["cur_khz"] is not None)
    return {"cores": cores, "total_cur_khz": total_cur_khz}


def _collect_hardware_metrics():
    return {
        "temperature": _collect_hardware_temperature(),
        "cpu_freq": _collect_cpu_frequency(),
    }

def _restart_process():
    try:
        worker.stop()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable] + sys.argv)


def _schedule_restart(delay=0.5):
    timer = threading.Timer(delay, _restart_process)
    timer.daemon = True
    timer.start()


@app.route("/")
def index():
    if _event_storage_enabled():
        recent_events = get_recent_events(10, db_path=db_path)
        event_count_today = get_event_count_today(db_path=db_path)
        class_summary_today = get_class_summary_today(db_path=db_path)
    else:
        recent_events = []
        event_count_today = 0
        class_summary_today = []
    active_profile = get_active_mode_profile(config)
    return render_template(
        "dashboard.html",
        running=worker.is_running(),
        last_error=worker.get_last_error(),
        recent_events=recent_events,
        event_count_today=event_count_today,
        class_summary_today=class_summary_today,
        active_mode=config.get("active_mode"),
        active_profile=active_profile,
        modes=config.get("modes", {}),
        source=config.get("source", {}),
        enable_wayland_display=config.get("enable_wayland_display", True),
        enable_event_db=_event_storage_enabled(),
        preview_fps=config.get("preview_fps", {}),
        auto_restart=config.get("auto_restart", {}),
        video_files=_video_files(),
        model_switch_error=worker.get_status().get("model_switch_error"),
    )



@app.route("/api/system/hardware-metrics")
def api_system_hardware_metrics():
    return jsonify(_collect_hardware_metrics())

@app.route("/model-settings")
def model_settings_page():
    roots = [
        {"key": key, "path": root.as_posix(), "exists": root.exists()}
        for key, root in _file_manager_roots().items()
    ]
    try:
        config_text = _read_config_text()
        config_error = None
    except OSError as exc:
        config_text = ""
        config_error = str(exc)
    return render_template(
        "model_settings.html",
        config_text=config_text,
        config_error=config_error,
        active_mode=config.get("active_mode"),
        running=worker.is_running(),
        roots=roots,
    )


@app.route("/api/config/current")
def api_config_current():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    try:
        current_config = load_config(CONFIG_PATH)
        return jsonify({
            "ok": True,
            "config_text": _read_config_text(),
            "summary": _config_summary(current_config),
            "running": worker.is_running(),
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/config/versions")
def api_config_versions():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        limit = 20
    return jsonify({"ok": True, "versions": _list_config_versions(limit=limit)})


@app.route("/api/config/versions/<version_id>")
def api_config_version_detail(version_id):
    token_error = _require_admin_token()
    if token_error:
        return token_error
    try:
        payload = _read_config_version(version_id)
        return jsonify({
            "ok": True,
            "id": payload.get("id"),
            "created_at": payload.get("created_at"),
            "reason": payload.get("reason"),
            "summary": payload.get("summary"),
            "config_text": payload.get("config_text"),
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@app.route("/api/config/versions/rollback", methods=["POST"])
def api_config_version_rollback():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) or {}
    version_id = payload.get("version_id")
    check_files = _payload_bool(payload.get("check_files"), default=True)
    try:
        version = _read_config_version(version_id)
        normalized, error, error_detail = _validate_config_text(version.get("config_text") or "", check_files=check_files)
        if error:
            return jsonify({"ok": False, "error": error, "error_detail": error_detail}), 400
        with model_switch_lock:
            was_running = worker.is_running()
            if was_running:
                worker.stop()
            rollback_backup = _create_config_version(reason=f"pre_rollback_to_{version_id}")
            save_config(normalized, CONFIG_PATH)
            reload_runtime_config()
            if was_running:
                worker.start()
            worker.set_model_switch_error(None)
        return jsonify({
            "ok": True,
            "rolled_back_to": version_id,
            "backup": rollback_backup,
            "running": worker.is_running(),
            "summary": _config_summary(config),
            "versions": _list_config_versions(limit=20),
        })
    except Exception as exc:
        worker.set_model_switch_error(str(exc))
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/config/validate", methods=["POST"])
def api_config_validate():
    payload = request.get_json(silent=True) if request.is_json else {}
    check_files = _payload_bool(payload.get("check_files") if isinstance(payload, dict) else None, default=True)
    include_normalized = _payload_bool(payload.get("include_normalized") if isinstance(payload, dict) else None, default=False)
    config_text = _request_config_text()
    normalized, error, error_detail = _validate_config_text(config_text, check_files=check_files)
    if error:
        return jsonify({"ok": False, "error": error, "error_detail": error_detail}), 400
    return jsonify(_validation_response(normalized, include_normalized=include_normalized))


@app.route("/api/config/apply", methods=["POST"])
def api_config_apply():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else {}
    check_files = _payload_bool(payload.get("check_files") if isinstance(payload, dict) else None, default=True)
    config_text = _request_config_text()
    normalized, error, error_detail = _validate_config_text(config_text, check_files=check_files)
    if error:
        return jsonify({"ok": False, "error": error, "error_detail": error_detail}), 400

    with model_switch_lock:
        try:
            was_running = worker.is_running()
            if was_running:
                worker.stop()
            _save_config_with_version(normalized, reason="online_apply")
            reload_runtime_config()
            if was_running:
                worker.start()
            worker.set_model_switch_error(None)
            return jsonify({
                "ok": True,
                "active_mode": config.get("active_mode"),
                "running": worker.is_running(),
                "summary": _config_summary(config),
            })
        except Exception as exc:
            worker.set_model_switch_error(str(exc))
            return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/files")
def api_files():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    root_key = request.args.get("root", "models")
    subpath = request.args.get("path", "")
    try:
        return jsonify({"ok": True, **_list_file_manager_entries(root_key, subpath)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/files/upload", methods=["POST"])
def api_files_upload():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    root_key = request.form.get("root", "models")
    subpath = request.form.get("path", "")
    overwrite = _payload_bool(request.form.get("overwrite"), default=False)
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return jsonify({"ok": False, "error": "file is required"}), 400
    try:
        root, directory, target = _safe_file_target(root_key, subpath, uploaded.filename, overwrite=overwrite)
        _write_stream_to_target(uploaded.stream, target)
        return jsonify({"ok": True, "entry": _file_entry(root, target, root_key=root_key), **_list_file_manager_entries(root_key, directory.relative_to(root).as_posix() if directory != root else "")})
    except FileExistsError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/files/download", methods=["POST"])
def api_files_download():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) or {}
    root_key = payload.get("root", "models")
    subpath = payload.get("path", "")
    provider = str(payload.get("provider") or "url").strip().lower()
    overwrite = _payload_bool(payload.get("overwrite"), default=False)
    headers = {"User-Agent": "rtsp-ai-dashboard/1.0"}

    try:
        if provider == "huggingface":
            hf_file = str(payload.get("hf_file") or payload.get("file_path") or "").strip()
            url = _huggingface_download_url(
                payload.get("repo_id"),
                hf_file,
                payload.get("revision") or "main",
            )
            token = str(payload.get("token") or "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            filename = payload.get("filename") or _filename_from_huggingface_path(hf_file)
        else:
            url = str(payload.get("url") or "").strip()
            if not url:
                return jsonify({"ok": False, "error": "url is required"}), 400
            filename = payload.get("filename") or _filename_from_url(url)

        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return jsonify({"ok": False, "error": "url must start with http:// or https://"}), 400
        root, directory, target = _safe_file_target(root_key, subpath, filename, overwrite=overwrite)
        request_obj = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request_obj, timeout=30) as response:
            _write_stream_to_target(response, target)
        return jsonify({"ok": True, "provider": provider, "source_url": url, "entry": _file_entry(root, target, root_key=root_key), **_list_file_manager_entries(root_key, directory.relative_to(root).as_posix() if directory != root else "")})
    except FileExistsError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except urllib.error.URLError as exc:
        return jsonify({"ok": False, "error": f"download failed: {exc}"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/files/delete", methods=["POST", "DELETE"])
def api_files_delete():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) or {}
    root_key = payload.get("root", "models")
    subpath = payload.get("path", "")
    try:
        root, target = _resolve_file_manager_path(root_key, subpath)
        if target == root:
            raise ValueError("Cannot delete root directory")
        if target.resolve() == CONFIG_PATH.resolve():
            raise ValueError("Cannot delete active config.json")
        if not target.exists():
            raise FileNotFoundError(f"File does not exist: {subpath}")
        if not target.is_file():
            raise ValueError("Only files can be deleted")
        parent = target.parent
        target.unlink()
        parent_path = parent.relative_to(root).as_posix() if parent != root else ""
        return jsonify({"ok": True, "deleted": subpath, **_list_file_manager_entries(root_key, parent_path)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/video_feed")
def video_feed():
    def generate():
        last_sequence = 0
        while True:
            frame, last_sequence = worker.wait_for_next_jpeg(last_sequence)
            if frame is None:
                time.sleep(0.05)
                continue
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(frame)).encode("ascii") + b"\r\n\r\n"
                + frame
                + b"\r\n"
            )

    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/latest_frame.jpg")
def latest_frame():
    frame = worker.get_latest_jpeg()
    if not frame:
        return Response(status=204)
    response = Response(frame, mimetype="image/jpeg")
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@app.route("/start", methods=["GET", "POST"])
def start():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    reload_runtime_config()
    worker.start()
    if request.is_json:
        return jsonify(worker.get_status())
    return redirect(url_for("index"))


@app.route("/stop", methods=["GET", "POST"])
def stop():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    worker.stop()
    if request.is_json:
        return jsonify(worker.get_status())
    return redirect(url_for("index"))


@app.route("/admin/restart", methods=["POST"])
def restart_flask():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    _schedule_restart()
    return jsonify({"ok": True, "restarting": True})


@app.route("/api/modes")
def api_modes():
    return jsonify({"active_mode": config.get("active_mode"), "modes": config.get("modes", {})})


@app.route("/models")
def models_page():
    return redirect(url_for("index"))


@app.route("/api/models")
def api_models():
    return api_modes()


@app.route("/modes/switch", methods=["POST"])
@app.route("/models/switch", methods=["POST"])
def switch_mode():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    requested_mode_id = request.form.get("mode_id") or request.form.get("model_id")
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        requested_mode_id = payload.get("mode_id") or payload.get("model_id") or requested_mode_id

    with model_switch_lock:
        try:
            current_config = load_config(CONFIG_PATH)
            modes = current_config.get("modes", {})
            if requested_mode_id not in modes:
                raise ValueError(f"Unknown mode_id: {requested_mode_id}")
            ok, error = validate_mode_profile(modes[requested_mode_id], mode_id=requested_mode_id, check_files=True)
            if not ok:
                raise ValueError(error)
            was_running = worker.is_running()
            if was_running:
                worker.stop()
            updated_config = set_active_mode(current_config, requested_mode_id)
            _save_config_with_version(updated_config, reason="mode_switch")
            reload_runtime_config()
            if was_running:
                worker.start()
            worker.set_model_switch_error(None)
        except Exception as exc:
            worker.set_model_switch_error(str(exc))
            if request.is_json:
                return jsonify({"ok": False, "error": str(exc)}), 400
            return redirect(url_for("index"))

    if request.is_json:
        return jsonify({"ok": True, "active_mode": requested_mode_id})
    return redirect(url_for("index"))


@app.route("/source", methods=["POST"])
def update_source():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else request.form
    source_type = payload.get("source_type") or payload.get("type")
    rtsp_url = payload.get("rtsp_url")
    video_path = payload.get("video_path")
    video_once = _payload_last(payload, "video_once")
    video_loop_value = _payload_last(payload, "video_loop")
    if video_once is not None:
        video_loop = not _payload_bool(video_once)
    elif video_loop_value is not None:
        video_loop = _payload_bool(video_loop_value, default=True)
    else:
        video_loop = None
    try:
        was_running = worker.is_running()
        if was_running:
            worker.stop()
        updated_config = set_source(
            load_config(CONFIG_PATH),
            source_type=source_type,
            rtsp_url=rtsp_url,
            video_path=video_path,
            video_loop=video_loop,
            camera_id=payload.get("camera_id"),
            camera_width=payload.get("camera_width"),
            camera_height=payload.get("camera_height"),
            camera_framerate=payload.get("camera_framerate"),
            rtsp_latency=payload.get("rtsp_latency"),
            rtsp_protocol=payload.get("rtsp_protocol"),
        )
        _save_config_with_version(updated_config, reason="source_update")
        reload_runtime_config()
        if was_running:
            worker.start()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "source": config.get("source")})
    return redirect(url_for("index"))


@app.route("/settings/preview", methods=["POST"])
def update_preview_settings():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else request.form
    try:
        updated_config = set_preview_fps(
            load_config(CONFIG_PATH),
            video=payload.get("preview_fps_video"),
            rtsp=payload.get("preview_fps_rtsp"),
            heavy=payload.get("preview_fps_heavy"),
        )
        _save_config_with_version(updated_config, reason="preview_update")
        reload_runtime_config()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "preview_fps": config.get("preview_fps", {})})
    return redirect(url_for("index"))


@app.route("/settings/auto-restart", methods=["POST"])
def update_auto_restart_settings():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else request.form
    enabled_value = payload.get("auto_restart_enabled")
    if not request.is_json:
        enabled_value = _payload_last(payload, "auto_restart_enabled")
    try:
        updated_config = set_auto_restart(
            load_config(CONFIG_PATH),
            enabled=_payload_bool(enabled_value, default=False),
            max_attempts=payload.get("auto_restart_max_attempts"),
            initial_delay_seconds=payload.get("auto_restart_initial_delay"),
            max_delay_seconds=payload.get("auto_restart_max_delay"),
        )
        _save_config_with_version(updated_config, reason="auto_restart_update")
        reload_runtime_config()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "auto_restart": config.get("auto_restart", {})})
    return redirect(url_for("index"))


@app.route("/settings/events", methods=["POST"])
def update_event_storage_settings():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else request.form
    enabled_value = payload.get("enable_event_db")
    if not request.is_json:
        enabled_value = _payload_last(payload, "enable_event_db")
    try:
        updated_config = set_event_storage(
            load_config(CONFIG_PATH),
            enabled=_payload_bool(enabled_value, default=False),
        )
        _save_config_with_version(updated_config, reason="event_storage_update")
        reload_runtime_config()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "enable_event_db": _event_storage_enabled()})
    return redirect(url_for("index"))


@app.route("/settings/wayland-display", methods=["POST"])
def update_wayland_display_settings():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else request.form
    payload = payload or {}
    if request.is_json:
        disabled_value = payload.get("disable_wayland_display")
        enabled_value = payload.get("enable_wayland_display")
    else:
        disabled_value = _payload_last(payload, "disable_wayland_display")
        enabled_value = _payload_last(payload, "enable_wayland_display")
    if disabled_value is not None:
        enabled = not _payload_bool(disabled_value, default=False)
    else:
        enabled = _payload_bool(enabled_value, default=False)
    try:
        was_running = worker.is_running()
        if was_running:
            worker.stop()
        updated_config = set_wayland_display(
            load_config(CONFIG_PATH),
            enabled=enabled,
        )
        _save_config_with_version(updated_config, reason="wayland_display_update")
        reload_runtime_config()
        if was_running:
            worker.start()
    except Exception as exc:
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if request.is_json:
        return jsonify({"ok": True, "enable_wayland_display": config.get("enable_wayland_display", True)})
    return redirect(url_for("index"))


@app.route("/api/source/config")
def api_source_config():
    return jsonify({"source": config.get("source", {}), "video_files": _video_files()})


@app.route("/upload", methods=["POST"])
def upload_video():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    file = request.files.get("video")
    if not file or not file.filename:
        return redirect(url_for("index"))
    filename = secure_filename(file.filename)
    if not filename:
        return redirect(url_for("index"))
    upload_dir = BASE_DIR / config.get("upload_dir", "static/uploads/videos")
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / filename
    file.save(target)
    relative = target.relative_to(BASE_DIR).as_posix()
    updated_config = set_source(load_config(CONFIG_PATH), "video", video_path=relative, video_loop=True)
    _save_config_with_version(updated_config, reason="video_upload_source_update")
    reload_runtime_config()
    return redirect(url_for("index"))


@app.route("/api/rtsp/scan", methods=["GET", "POST"])
def api_rtsp_scan():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) if request.is_json else request.values
    subnet = payload.get("subnet") or config.get("rtsp_scan_subnet") or None
    timeout = payload.get("timeout") or 8
    try:
        result = scan_rtsp_hosts(subnet=subnet, timeout=int(timeout))
        return jsonify({"ok": True, **result})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/events")
def events_page():
    return render_template(
        "events.html",
        active_mode=config.get("active_mode"),
        running=worker.is_running(),
        modes=config.get("modes", {}),
    )


@app.route("/api/events/manage")
def api_events_manage():
    if not _event_storage_enabled():
        return jsonify({
            "ok": True,
            "disabled": True,
            "events": [],
            "total": 0,
            "summary": _empty_event_summary(),
            "snapshot_storage": {"files": 0, "bytes": 0, "root": snapshot_dir.relative_to(BASE_DIR).as_posix() if snapshot_dir.is_relative_to(BASE_DIR) else snapshot_dir.as_posix()},
        })
    try:
        limit = int(request.args.get("limit", 50))
    except ValueError:
        limit = 50
    try:
        offset = int(request.args.get("offset", 0))
    except ValueError:
        offset = 0
    result = query_detection_events(
        limit=limit,
        offset=offset,
        filters=_event_filters_from_request(),
        db_path=db_path,
    )
    return jsonify({
        "ok": True,
        **result,
        "summary": get_event_management_summary(db_path=db_path),
        "snapshot_storage": _snapshot_storage_stats(),
    })


@app.route("/api/events/delete", methods=["POST", "DELETE"])
def api_events_delete():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) or {}
    if not _event_storage_enabled():
        return jsonify({
            "ok": True,
            "disabled": True,
            "deleted": 0,
            "snapshots": {"deleted_files": 0, "deleted_bytes": 0},
            "summary": _empty_event_summary(),
            "snapshot_storage": {"files": 0, "bytes": 0, "root": snapshot_dir.relative_to(BASE_DIR).as_posix() if snapshot_dir.is_relative_to(BASE_DIR) else snapshot_dir.as_posix()},
        })
    ids = payload.get("ids") or []
    delete_snapshots = _payload_bool(payload.get("delete_snapshots"), default=False)
    try:
        deleted_rows = delete_detection_events_by_ids(ids, db_path=db_path)
        snapshot_result = _delete_snapshot_files(deleted_rows) if delete_snapshots else {"deleted_files": 0, "deleted_bytes": 0}
        return jsonify({
            "ok": True,
            "deleted": len(deleted_rows),
            "snapshots": snapshot_result,
            "summary": get_event_management_summary(db_path=db_path),
            "snapshot_storage": _snapshot_storage_stats(),
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/events/cleanup", methods=["POST"])
def api_events_cleanup():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    payload = request.get_json(silent=True) or {}
    if not _event_storage_enabled():
        return jsonify({
            "ok": True,
            "disabled": True,
            "cutoff": None,
            "deleted": 0,
            "snapshots": {"deleted_files": 0, "deleted_bytes": 0},
            "summary": _empty_event_summary(),
            "snapshot_storage": {"files": 0, "bytes": 0, "root": snapshot_dir.relative_to(BASE_DIR).as_posix() if snapshot_dir.is_relative_to(BASE_DIR) else snapshot_dir.as_posix()},
        })
    delete_snapshots = _payload_bool(payload.get("delete_snapshots"), default=True)
    try:
        older_than_days = int(payload.get("older_than_days", 30))
        older_than_days = max(1, min(older_than_days, 3650))
        cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
        cutoff_text = cutoff.isoformat()
        deleted_rows = delete_detection_events_older_than(cutoff_text, db_path=db_path)
        snapshot_result = _delete_snapshot_files(deleted_rows) if delete_snapshots else {"deleted_files": 0, "deleted_bytes": 0}
        return jsonify({
            "ok": True,
            "cutoff": cutoff_text,
            "deleted": len(deleted_rows),
            "snapshots": snapshot_result,
            "summary": get_event_management_summary(db_path=db_path),
            "snapshot_storage": _snapshot_storage_stats(),
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/events")
def api_events():
    if not _event_storage_enabled():
        return jsonify(
            {
                "disabled": True,
                "events": [],
                "event_count_today": 0,
                "event_count": 0,
                "class_summary_today": [],
            }
        )
    try:
        limit = int(request.args.get("limit", 10))
    except ValueError:
        limit = 10
    limit = max(1, min(limit, 200))
    return jsonify(
        {
            "events": get_recent_events(limit, db_path=db_path),
            "event_count_today": get_event_count_today(db_path=db_path),
            "event_count": get_event_count(db_path=db_path),
            "class_summary_today": get_class_summary_today(db_path=db_path),
        }
    )


@app.route("/api/events/clear", methods=["POST", "DELETE"])
def api_events_clear():
    token_error = _require_admin_token()
    if token_error:
        return token_error
    if not _event_storage_enabled():
        deleted = 0
    else:
        deleted = clear_detection_events(db_path=db_path)
    return jsonify({
        "ok": True,
        "disabled": not _event_storage_enabled(),
        "deleted": deleted,
        "events": [],
        "event_count_today": 0,
        "event_count": 0,
        "class_summary_today": [],
    })




@app.route("/status")
def status():
    return jsonify(worker.get_status())


if __name__ == "__main__":
    app.run(
        host=config.get("flask_host", "0.0.0.0"),
        port=int(config.get("flask_port", 5000)),
        debug=bool(config.get("flask_debug", False)),
        use_reloader=False,
        threaded=True,
    )
