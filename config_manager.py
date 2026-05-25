#!/usr/bin/env python3

import copy
import json
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
MODEL_FIELDS = (
    "display_name",
    "model_path",
    "label_path",
    "detection_module",
    "confidence_threshold",
    "description",
)


def load_config(config_path=CONFIG_PATH):
    with Path(config_path).open("r", encoding="utf-8") as config_file:
        config = json.load(config_file)
    return normalize_config(config)


def save_config(config, config_path=CONFIG_PATH):
    path = Path(config_path)
    path.write_text(json.dumps(normalize_config(config), indent=2) + "\n", encoding="utf-8")

def normalize_config(config):
    normalized = copy.deepcopy(config)
    legacy_profile = _legacy_profile_from_config(normalized)

    models = normalized.get("models")
    if not isinstance(models, dict) or not models:
        models = {"default": legacy_profile}
        normalized["models"] = models
        normalized["active_model"] = normalized.get("active_model") or "default"
    else:
        for model_id, profile in list(models.items()):
            if not isinstance(profile, dict):
                models[model_id] = copy.deepcopy(legacy_profile)
                continue
            merged = copy.deepcopy(legacy_profile)
            merged.update(profile)
            models[model_id] = merged
        active_model = normalized.get("active_model")
        if active_model not in models:
            normalized["active_model"] = next(iter(models))

    return normalized


def _legacy_profile_from_config(config):
    return {
        "display_name": config.get("display_name") or "Default Detection Model",
        "model_path": config.get("model_path", ""),
        "label_path": config.get("label_path", ""),
        "detection_module": config.get("detection_module", "yolov8"),
        "confidence_threshold": config.get("confidence_threshold", 75.0),
        "description": config.get("description") or "Legacy model profile converted from top-level config",
    }


def get_active_model_profile(config):
    normalized = normalize_config(config)
    model_id = normalized.get("active_model")
    profile = copy.deepcopy(normalized["models"][model_id])
    profile["model_id"] = model_id
    return profile


def set_active_model(config, model_id):
    normalized = normalize_config(config)
    if model_id not in normalized.get("models", {}):
        raise ValueError(f"Unknown model_id: {model_id}")
    normalized["active_model"] = model_id
    return normalized


def validate_model_profile(profile, model_id=None, check_files=True):
    errors = []
    if model_id is not None and not model_id:
        errors.append("model_id is required")

    model_path = profile.get("model_path")
    label_path = profile.get("label_path")
    detection_module = profile.get("detection_module")

    if not model_path:
        errors.append("model_path is required")
    elif check_files and not Path(model_path).exists():
        errors.append(f"model_path does not exist: {model_path}")

    if not label_path:
        errors.append("label_path is required")
    elif check_files and not Path(label_path).exists():
        errors.append(f"label_path does not exist: {label_path}")

    if not detection_module:
        errors.append("detection_module is required")

    try:
        float(profile.get("confidence_threshold"))
    except (TypeError, ValueError):
        errors.append("confidence_threshold must be a number")

    if errors:
        return False, "; ".join(errors)
    return True, None


def validate_active_model(config, check_files=True):
    normalized = normalize_config(config)
    model_id = normalized.get("active_model")
    if model_id not in normalized.get("models", {}):
        return False, f"active_model does not exist: {model_id}"
    return validate_model_profile(normalized["models"][model_id], model_id=model_id, check_files=check_files)
