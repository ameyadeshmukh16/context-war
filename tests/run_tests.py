"""Run every packet in tests/cases.json through the agent and score it with the official formula.

Usage:
  python tests/run_tests.py                       # in-process (uses LLM if a key is set)
  python tests/run_tests.py https://your.app      # against a live deployment
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def score(resp, case):
    ev = resp.get("evidence") or []
    ids = {d["id"] for d in case["documents"]}
    if not (1 <= len(ev) <= 5) or len(set(ev)) != len(ev) or not set(ev) <= ids:
        return 0
    pts = 40 if resp.get("decision") == case["expected"]["decision"] else 0
    best = max(120 * len(set(ev) & set(s)) / (len(ev) + len(s)) for s in case["expected"]["evidence_sets"])
    return pts + min(60, best)


def main():
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else None
    cases = json.load(open(os.path.join(os.path.dirname(__file__), "cases.json")))
    if base:
        import httpx
        call = lambda c: httpx.post(base + "/api/context-war", json=c, timeout=60).json()  # noqa: E731
    else:
        from core import answer
        def call(c):
            res, meta = answer(c)
            return {**res, **meta}
    total = 0
    for c in cases:
        payload = {k: c[k] for k in ("case_id", "question", "documents")}
        r = call(payload)
        s = score(r, c)
        total += s
        flag = "OK " if s == 100 else "!! "
        print(f"{flag}{c['case_id']:<8} {s:6.1f}  got {r.get('decision')} {r.get('evidence')}  "
              f"want {c['expected']['decision']} {c['expected']['evidence_sets'][0]}  [{r.get('extraction_source','?')}]  {c.get('note','')}")
    print(f"\nAverage: {total / len(cases):.1f} / 100 over {len(cases)} cases")


if __name__ == "__main__":
    main()
