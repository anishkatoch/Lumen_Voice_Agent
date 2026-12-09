"""
One-time warm-up for the "livekit" turn-detection method
(app/voice/livekit_turn_detector_service.py).

Without this, the ~400MB multilingual model downloads lazily on the first
live call after switching turn_detection_method to "livekit" in the admin
panel - that first call's silence-timer decision falls back to "turn
complete" while the download/load runs in the background (safe, but that
first call gets no real benefit from the model). Run this once - locally
before deploying, or as a Docker build step - so the model is already
cached and every call gets real inference from the start.

Usage:
    uv run python scripts/download_livekit_turn_detector_model.py
"""
from livekit.plugins.turn_detector.base import _download_from_hf_hub, HG_MODEL, MODEL_REVISIONS, ONNX_FILENAME
from transformers import AutoTokenizer


def main():
    revision = MODEL_REVISIONS["multilingual"]

    print(f"Downloading {HG_MODEL} ({revision}) - onnx model...")
    onnx_path = _download_from_hf_hub(
        HG_MODEL, ONNX_FILENAME, subfolder="onnx", revision=revision, local_files_only=False,
    )
    print(f"  -> {onnx_path}")

    print(f"Downloading {HG_MODEL} ({revision}) - languages.json...")
    languages_path = _download_from_hf_hub(
        HG_MODEL, "languages.json", revision=revision, local_files_only=False,
    )
    print(f"  -> {languages_path}")

    print(f"Downloading {HG_MODEL} ({revision}) - tokenizer...")
    AutoTokenizer.from_pretrained(HG_MODEL, revision=revision, local_files_only=False, truncation_side="left")
    print("  -> cached")

    print("Done - the \"livekit\" turn_detection_method is now ready to use with no cold-start download.")


if __name__ == "__main__":
    main()
