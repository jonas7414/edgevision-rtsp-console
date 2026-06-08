#!/usr/bin/env python3

import copy
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

MODE_DEFAULTS = {
    "OBJECT_DETECTION": {
        "display_name": "Object Detection",
        "display_name_zh": "物件偵測",
        "model_path": "/etc/models/yolox_quantized.tflite",
        "label_path": "/etc/labels/yolox.json",
        "module": "yolov8",
        "confidence_threshold": 75.0,
        "results": 4,
        "metadata_events": True,
        "enable_snapshot": True,
        "description": "Detect objects and parse JSON metadata events.",
        "description_zh": "偵測物件並解析 JSON metadata events。",
    },
    "CLASSIFICATION": {
        "display_name": "Classification",
        "display_name_zh": "影像分類",
        "model_path": "/etc/models/inception_v3_quantized.tflite",
        "label_path": "/etc/labels/classification.json",
        "module": "mobilenet-softmax",
        "confidence_threshold": 40.0,
        "results": 2,
        "metadata_events": False,
        "enable_snapshot": True,
        "description": "Classify the scene and keep metadata parsing disabled.",
        "description_zh": "分類影像場景，不啟用 metadata parser。",
    },
    "POSE_DETECTION": {
        "display_name": "Pose Detection",
        "display_name_zh": "姿態偵測",
        "model_path": "/etc/models/hrnet_pose_quantized.tflite",
        "label_path": "/etc/labels/hrnet_pose.json",
        "settings_path": "/etc/labels/hrnet_pose_settings.json",
        "module": "hrnet",
        "confidence_threshold": None,
        "results": 2,
        "metadata_events": False,
        "enable_snapshot": True,
        "description": "Run HRNet pose detection overlay.",
        "description_zh": "執行 HRNet 姿態偵測 overlay。",
    },
    "SEGMENTATION": {
        "display_name": "Segmentation",
        "display_name_zh": "語意分割",
        "model_path": "/etc/models/deeplabv3_plus_mobilenet_quantized.tflite",
        "label_path": "labels/deeplabv3_resnet50_overlay.json",
        "module": "deeplab-argmax",
        "confidence_threshold": None,
        "results": None,
        "metadata_events": False,
        "enable_snapshot": True,
        "description": "Run semantic segmentation overlay.",
        "description_zh": "執行語意分割 overlay。",
    },
    "MONO_DEPTH": {
        "display_name": "Mono Depth",
        "display_name_zh": "單目深度",
        "model_path": "/etc/models/midas_quantized.tflite",
        "label_path": "labels/monodepth_grayscale.json",
        "module": "midas-v2",
        "confidence_threshold": None,
        "results": None,
        "metadata_events": False,
        "enable_snapshot": True,
        "description": "Estimate depth from a single video stream using MiDaS.",
        "description_zh": "使用 MiDaS 從單一影像串流估測深度。",
    },
    "PARALLEL": {
        "display_name": "Parallel Inference",
        "display_name_zh": "並行推論",
        "metadata_events": False,
        "enable_snapshot": True,
        "description": "Run object detection, classification, semantic segmentation, and mono depth side by side.",
        "description_zh": "以四分割畫面同時執行物件偵測、分類、語意分割與單目深度。",
        "object_detection": {
            "model_path": "/etc/models/yolox_quantized.tflite",
            "label_path": "/etc/labels/yolox.json",
            "module": "yolov8",
            "confidence_threshold": 40.0,
            "results": 10,
        },
        "classification": {
            "model_path": "/etc/models/inception_v3_quantized.tflite",
            "label_path": "/etc/labels/classification.json",
            "module": "mobilenet-softmax",
            "confidence_threshold": 40.0,
            "results": 2,
        },
        "segmentation": {
            "model_path": "/etc/models/deeplabv3_plus_mobilenet_quantized.tflite",
            "label_path": "labels/deeplabv3_resnet50_overlay.json",
            "module": "deeplab-argmax",
        },
        "mono_depth": {
            "model_path": "/etc/models/midas_quantized.tflite",
            "label_path": "labels/monodepth_grayscale.json",
            "module": "midas-v2",
        },
    },
}

PREVIEW_FPS_DEFAULT = {
    "video": 20,
    "rtsp": 12,
    "heavy": 5,
}

AUTO_RESTART_DEFAULT = {
    "enabled": True,
    "max_attempts": 0,
    "initial_delay_seconds": 1.0,
    "max_delay_seconds": 10.0,
}

SOURCE_DEFAULT = {
    "type": "rtsp",
    "rtsp_url": "rtsp://192.168.7.161/ch01/1",
    "rtsp_latency": 100,
    "rtsp_protocol": "tcp",
    "video_path": "",
    "video_loop": True,
    "camera_id": 0,
    "camera_width": 1280,
    "camera_height": 720,
    "camera_framerate": "30/1",
}

TOP_LEVEL_DEFAULTS = {
    "active_mode": "OBJECT_DETECTION",
    "source": SOURCE_DEFAULT,
    "enable_wayland_display": True,
    "enable_flask_stream": True,
    "enable_event_db": True,
    "db_path": "events.db",
    "enable_snapshot": True,
    "snapshot_dir": "static/snapshots",
    "event_cooldown_seconds": 2.0,
    "snapshot_interval_seconds": 10.0,
    "max_events_per_metadata": 20,
    "flask_host": "0.0.0.0",
    "flask_port": 5000,
    "flask_debug": False,
    "admin_api_token": "",
    "upload_dir": "static/uploads/videos",
    "rtsp_scan_subnet": "",
    "preview_fps": PREVIEW_FPS_DEFAULT,
    "auto_restart": AUTO_RESTART_DEFAULT,
}

LEGACY_MODE_MAP = {
    "detection": "OBJECT_DETECTION",
    "classification": "CLASSIFICATION",
    "pose": "POSE_DETECTION",
    "segmentation": "SEGMENTATION",
    "mono_depth": "MONO_DEPTH",
    "monodepth": "MONO_DEPTH",
    "depth": "MONO_DEPTH",
    "detection_pose": "PARALLEL",
    "parallel": "PARALLEL",
}


def load_config(config_path=CONFIG_PATH):
    path = Path(config_path)
    if not path.exists():
        config = normalize_config({})
        save_config(config, path)
        return config
    with path.open("r", encoding="utf-8") as config_file:
        return normalize_config(json.load(config_file))


def save_config(config, config_path=CONFIG_PATH):
    path = Path(config_path)
    path.write_text(json.dumps(normalize_config(config), indent=2) + "\n", encoding="utf-8")


def normalize_config(config):
    normalized = copy.deepcopy(config or {})
    for key, value in TOP_LEVEL_DEFAULTS.items():
        normalized.setdefault(key, copy.deepcopy(value))

    normalized["active_mode"] = _normalize_mode_id(normalized.get("active_mode") or normalized.get("active_model"))
    normalized["enable_event_db"] = _normalize_bool(normalized.get("enable_event_db"), True)
    normalized["enable_snapshot"] = _normalize_bool(normalized.get("enable_snapshot"), True)
    normalized["snapshot_interval_seconds"] = _normalize_nonnegative_float(
        normalized.get("snapshot_interval_seconds"),
        TOP_LEVEL_DEFAULTS["snapshot_interval_seconds"],
    )

    source = normalized.get("source") if isinstance(normalized.get("source"), dict) else {}
    if normalized.get("rtsp_url") and not source.get("rtsp_url"):
        source["rtsp_url"] = normalized.get("rtsp_url")
    for key, value in SOURCE_DEFAULT.items():
        source.setdefault(key, value)
    if source.get("type") == "file":
        source["type"] = "video"
    if source.get("type") not in ("rtsp", "video", "camera"):
        source["type"] = "rtsp"
    source["video_loop"] = _normalize_bool(source.get("video_loop"), True)
    source["rtsp_protocol"] = _normalize_rtsp_protocol(source.get("rtsp_protocol"))
    normalized["source"] = source
    normalized["rtsp_url"] = source.get("rtsp_url", "")
    normalized["preview_fps"] = _normalize_preview_fps(normalized.get("preview_fps"))
    normalized["auto_restart"] = _normalize_auto_restart(normalized.get("auto_restart"))

    incoming_modes = normalized.get("modes") if isinstance(normalized.get("modes"), dict) else {}
    incoming_models = normalized.get("models") if isinstance(normalized.get("models"), dict) else {}
    modes = {}
    for mode_id, defaults in MODE_DEFAULTS.items():
        profile = copy.deepcopy(defaults)
        for incoming_key in (mode_id, mode_id.lower(), _legacy_key(mode_id)):
            if incoming_key in incoming_modes and isinstance(incoming_modes[incoming_key], dict):
                profile.update(incoming_modes[incoming_key])
            if incoming_key in incoming_models and isinstance(incoming_models[incoming_key], dict):
                profile.update(_legacy_profile(incoming_models[incoming_key]))
        profile["enable_snapshot"] = _normalize_bool(profile.get("enable_snapshot"), defaults.get("enable_snapshot", True))
        profile["mode_id"] = mode_id
        modes[mode_id] = profile
    normalized["modes"] = modes
    normalized["models"] = modes
    normalized["active_model"] = normalized["active_mode"]
    return normalized


def _normalize_preview_fps(value):
    incoming = value if isinstance(value, dict) else {}
    normalized = {}
    for key, default in PREVIEW_FPS_DEFAULT.items():
        try:
            fps = float(incoming.get(key, default))
        except (TypeError, ValueError):
            fps = float(default)
        normalized[key] = max(1.0, min(30.0, fps))
    return normalized


def _normalize_auto_restart(value):
    incoming = value if isinstance(value, dict) else {}
    normalized = {}
    normalized["enabled"] = _normalize_bool(
        incoming.get("enabled"),
        AUTO_RESTART_DEFAULT["enabled"],
    )
    try:
        max_attempts = int(incoming.get("max_attempts", AUTO_RESTART_DEFAULT["max_attempts"]))
    except (TypeError, ValueError):
        max_attempts = int(AUTO_RESTART_DEFAULT["max_attempts"])
    normalized["max_attempts"] = max(0, max_attempts)
    normalized["initial_delay_seconds"] = _normalize_nonnegative_float(
        incoming.get("initial_delay_seconds"),
        AUTO_RESTART_DEFAULT["initial_delay_seconds"],
    )
    normalized["max_delay_seconds"] = _normalize_nonnegative_float(
        incoming.get("max_delay_seconds"),
        AUTO_RESTART_DEFAULT["max_delay_seconds"],
    )
    if normalized["max_delay_seconds"] < normalized["initial_delay_seconds"]:
        normalized["max_delay_seconds"] = normalized["initial_delay_seconds"]
    return normalized


def _normalize_rtsp_protocol(value):
    text = str(value or SOURCE_DEFAULT["rtsp_protocol"]).strip().lower()
    if text not in ("tcp", "udp"):
        return SOURCE_DEFAULT["rtsp_protocol"]
    return text


def _normalize_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return bool(default)


def _normalize_nonnegative_float(value, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    return max(0.0, number)


def _normalize_mode_id(mode_id):
    if not mode_id:
        return "OBJECT_DETECTION"
    text = str(mode_id)
    if text in MODE_DEFAULTS:
        return text
    return LEGACY_MODE_MAP.get(text.lower(), "OBJECT_DETECTION")


def _legacy_key(mode_id):
    for old, new in LEGACY_MODE_MAP.items():
        if new == mode_id:
            return old
    return mode_id.lower()


def _legacy_profile(profile):
    converted = copy.deepcopy(profile)
    if "detection_module" in converted and "module" not in converted:
        converted["module"] = converted["detection_module"]
    return converted


def get_active_mode_profile(config):
    normalized = normalize_config(config)
    mode_id = normalized.get("active_mode")
    profile = copy.deepcopy(normalized["modes"][mode_id])
    profile["mode_id"] = mode_id
    return profile


def get_active_model_profile(config):
    return get_active_mode_profile(config)


def set_active_mode(config, mode_id):
    normalized = normalize_config(config)
    mode_id = _normalize_mode_id(mode_id)
    if mode_id not in normalized.get("modes", {}):
        raise ValueError(f"Unknown mode_id: {mode_id}")
    normalized["active_mode"] = mode_id
    normalized["active_model"] = mode_id
    return normalized


def set_active_model(config, model_id):
    return set_active_mode(config, model_id)


def set_source(config, source_type=None, rtsp_url=None, video_path=None, video_loop=None, camera_id=None, camera_width=None, camera_height=None, camera_framerate=None, rtsp_latency=None, rtsp_protocol=None):
    normalized = normalize_config(config)
    source = copy.deepcopy(normalized.get("source", {}))
    if source_type:
        if source_type == "file":
            source_type = "video"
        if source_type not in ("rtsp", "video", "camera"):
            raise ValueError("source type must be rtsp, video, or camera")
        source["type"] = source_type
    if rtsp_url is not None:
        source["rtsp_url"] = str(rtsp_url).strip()
    if video_path is not None:
        source["video_path"] = str(video_path).strip()
    if video_loop is not None:
        source["video_loop"] = _normalize_bool(video_loop, True)
    if camera_id not in (None, ""):
        source["camera_id"] = int(camera_id)
    if camera_width not in (None, ""):
        source["camera_width"] = int(camera_width)
    if camera_height not in (None, ""):
        source["camera_height"] = int(camera_height)
    if camera_framerate not in (None, ""):
        source["camera_framerate"] = str(camera_framerate).strip()
    if rtsp_latency not in (None, ""):
        source["rtsp_latency"] = int(rtsp_latency)
    if rtsp_protocol not in (None, ""):
        source["rtsp_protocol"] = _normalize_rtsp_protocol(rtsp_protocol)
    normalized["source"] = source
    normalized["rtsp_url"] = source.get("rtsp_url", "")
    return normalized


def set_preview_fps(config, video=None, rtsp=None, heavy=None):
    normalized = normalize_config(config)
    current = copy.deepcopy(normalized.get("preview_fps", PREVIEW_FPS_DEFAULT))
    for key, value in (("video", video), ("rtsp", rtsp), ("heavy", heavy)):
        if value not in (None, ""):
            current[key] = value
    normalized["preview_fps"] = _normalize_preview_fps(current)
    return normalized


def set_auto_restart(config, enabled=None, max_attempts=None, initial_delay_seconds=None, max_delay_seconds=None):
    normalized = normalize_config(config)
    current = copy.deepcopy(normalized.get("auto_restart", AUTO_RESTART_DEFAULT))
    if enabled is not None:
        current["enabled"] = enabled
    if max_attempts not in (None, ""):
        current["max_attempts"] = max_attempts
    if initial_delay_seconds not in (None, ""):
        current["initial_delay_seconds"] = initial_delay_seconds
    if max_delay_seconds not in (None, ""):
        current["max_delay_seconds"] = max_delay_seconds
    normalized["auto_restart"] = _normalize_auto_restart(current)
    return normalized


def set_event_storage(config, enabled=None):
    normalized = normalize_config(config)
    if enabled is not None:
        normalized["enable_event_db"] = _normalize_bool(enabled, True)
    return normalized


def set_wayland_display(config, enabled=None):
    normalized = normalize_config(config)
    if enabled is not None:
        normalized["enable_wayland_display"] = _normalize_bool(enabled, True)
    return normalized


def validate_mode_profile(profile, mode_id=None, check_files=True):
    mode_id = _normalize_mode_id(mode_id or profile.get("mode_id"))
    errors = []
    if mode_id == "PARALLEL":
        for group in ("object_detection", "classification", "segmentation", "mono_depth"):
            sub_profile = profile.get(group, {})
            _require_file(errors, sub_profile.get("model_path"), f"{group}.model_path", check_files)
            _require_file(errors, sub_profile.get("label_path"), f"{group}.label_path", check_files)
    else:
        _require_file(errors, profile.get("model_path"), "model_path", check_files)
        _require_file(errors, profile.get("label_path"), "label_path", check_files)
        if mode_id == "POSE_DETECTION":
            _require_file(errors, profile.get("settings_path"), "settings_path", check_files)
        if not profile.get("module"):
            errors.append("module is required")
    threshold = profile.get("confidence_threshold")
    if threshold not in (None, ""):
        try:
            float(threshold)
        except (TypeError, ValueError):
            errors.append("confidence_threshold must be a number")
    return (False, "; ".join(errors)) if errors else (True, None)


def validate_model_profile(profile, model_id=None, check_files=True):
    return validate_mode_profile(profile, mode_id=model_id, check_files=check_files)


def validate_active_mode(config, check_files=True):
    normalized = normalize_config(config)
    profile = get_active_mode_profile(normalized)
    ok, error = validate_mode_profile(profile, profile.get("mode_id"), check_files=check_files)
    if not ok:
        return ok, error
    return validate_source(normalized, check_files=check_files)


def validate_active_model(config, check_files=True):
    return validate_active_mode(config, check_files=check_files)


def validate_source(config, check_files=True):
    source = normalize_config(config).get("source", {})
    if source.get("type") == "rtsp":
        if not source.get("rtsp_url"):
            return False, "rtsp_url is required"
    elif source.get("type") == "video":
        video_path = source.get("video_path")
        if not video_path:
            return False, "video_path is required"
        if check_files and not Path(video_path).exists():
            return False, f"video_path does not exist: {video_path}"
    elif source.get("type") == "camera":
        try:
            int(source.get("camera_id", 0))
            int(source.get("camera_width", 1280))
            int(source.get("camera_height", 720))
        except (TypeError, ValueError):
            return False, "camera id/width/height must be integers"
        if not source.get("camera_framerate"):
            return False, "camera_framerate is required"
    else:
        return False, "source type must be rtsp, video, or camera"
    return True, None


def _require_file(errors, path_value, field, check_files):
    if not path_value:
        errors.append(f"{field} is required")
    elif check_files and not Path(path_value).exists():
        errors.append(f"{field} does not exist: {path_value}")
