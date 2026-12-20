import re

from . import extract as _extract_mod
from .extract import extract
from .resolve import resolve, finalize


def answer(case):
    docs = [{"id": str(d.get("id")), "text": str(d.get("text", ""))} for d in case.get("documents") or []]
    question = str(case.get("question", ""))
    if not docs:
        return {"case_id": case.get("case_id"), "decision": "insufficient_info", "evidence": []}, {}
    try:
        ext, source = extract(question, docs)
        decision, evidence, trace = resolve(question, docs, ext)
    except Exception as exc:  # never fail the contract
        source, decision, evidence, trace = "error", "insufficient_info", [], [f"error: {exc}"]
    decision, evidence = finalize(decision, evidence, docs)
    meta = {"extraction_source": source, "reasoning": trace}
    if source == "heuristic" and _extract_mod.LAST_ERROR:
        # strip URLs (provider errors can embed account/key identifiers) before exposing publicly
        meta["llm_error"] = re.sub(r"https?://\S+", "[link removed]", _extract_mod.LAST_ERROR)
    return (
        {"case_id": case.get("case_id"), "decision": decision, "evidence": evidence},
        meta,
    )
