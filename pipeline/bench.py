"""Step 4: rows per second for 1 and 4 workers. Same code path as the real pipeline."""

import json
import time
from pathlib import Path

from pipeline import ingest

OUT = Path("outputs")
JSONF = OUT / "json"
ROWS = 278_192  # raw rows read from the feed


def main() -> None:
    results = {"handover_ref": "NOC-3393"}
    for workers in (1, 4):
        start = time.perf_counter()
        df = ingest.load(workers=workers)
        elapsed = time.perf_counter() - start
        results[f"workers_{workers}"] = {"seconds": round(elapsed, 2),
                                         "rows_per_sec": round(len(df) / elapsed)}
        print(f"workers={workers}: {len(df)} rows in {elapsed:.2f}s -> {len(df) / elapsed:.0f} rows/sec")
        assert len(df) == 272_795, "worker merge must match the single-worker result"

    results["note"] = "rows/sec is clean readings per second; raw feed has 278,192 rows"
    JSONF.mkdir(parents=True, exist_ok=True)
    (JSONF / "bench.json").write_text(json.dumps(results, indent=2))
    print(f"wrote {JSONF / 'bench.json'}")


if __name__ == "__main__":
    main()
