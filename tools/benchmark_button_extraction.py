"""Compare both backends without overwriting any transcription or audit files."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_KEYS = ["kamui-mxm", "daisycutter-mxm", "bloomin-mxm", "dyscontrolled-galaxy-mxm",
                "bi-mxm", "akasha-mxm", "everlasting-message-ult", "feels-seasickness-mxm"]


def benchmark(key):
    root = PROJECT / "samples" / key
    extractor = root / "full/extract_buttons_full.py"
    if not extractor.exists():
        extractor = PROJECT / "samples/daisycutter-mxm/full/extract_buttons_full.py"
    spec = spec_from_file_location("benchmark_buttons", extractor)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.SOURCE = root / "source"
    cal = json.loads((root / "full/calibration-full.json").read_text(encoding="utf-8"))
    results = []
    timings = []
    with patch.object(Path, "write_text", return_value=0):
        for fast in (False, True):
            start = perf_counter()
            raw = module.raw_extract(use_numpy=fast)
            extracted = perf_counter()
            validation = module.validate_raw(raw)
            buttons = module.transcribe(raw, cal, validation)
            timings.append({"raw_seconds": round(extracted - start, 6),
                            "pipeline_seconds": round(perf_counter() - start, 6)})
            results.append((raw, validation, buttons))
    assert results[0] == results[1], "Backend results differ: " + key
    return {"chart": key, "outputs_identical": True, "pillow": timings[0], "numpy": timings[1],
            "raw_speedup": round(timings[0]["raw_seconds"] / timings[1]["raw_seconds"], 2),
            "pipeline_speedup": round(timings[0]["pipeline_seconds"] / timings[1]["pipeline_seconds"], 2),
            "chips": len(results[1][2]["chips"]), "holds": len(results[1][2]["holds"])}


if __name__ == "__main__":
    for key in sys.argv[1:] or DEFAULT_KEYS:
        print(json.dumps(benchmark(key)), flush=True)
