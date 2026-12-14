"""Check outputs/answers.json against the expected values. Prints PASS or FAIL per line."""

import json
from pathlib import Path

EXPECTED = {
    "A1": 272795,
    "A2": 67244.7,
    "A3": 18,
    "A4": 42.09,
    "A5": "MH4611-1,MH5903-3,MH6251-1,MH7863-3,MH9867-2",
    "A6": 67254.42,
    "A7": 16,
    "handover_ref": "NOC-3393",
}


def main() -> int:
    got = json.loads(Path("outputs/answers.json").read_text())
    ok = True
    for key, want in EXPECTED.items():
        have = got.get(key, "<missing>")
        good = have == want
        ok = ok and good
        print(f"{'PASS' if good else 'FAIL'} {key}: expected {want}, got {have}")
    print("ALL PASS" if ok else "FAILURES ABOVE")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
