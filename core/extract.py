"""Turn raw documents into structured facts.

Primary path: one LLM call per case (Gemini, or any OpenAI-compatible endpoint).
Fallback path: a rule-based parser, used when no key is set or the LLM call fails.
The LLM only reads text. It never decides eligibility: that is done in resolve.py.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import httpx

PROMPT = """You read documents from a campus placement office and turn each one into structured JSON.
You do NOT decide eligibility. You only describe what each document says.

Question: {question}

Documents:
{docs}

Return JSON with this exact shape:
{{
  "target": {{"student": "<student name from the question>", "drive": "<company/drive name from the question>"}},
  "docs": [
    {{
      "id": "<id exactly as given>",
      "kind": "policy" | "record" | "correction" | "notice" | "message" | "other",
      "status": "final" | "draft" | "unknown",
      "authority": "official" | "unofficial",
      "drive": "<drive name or null>",
      "student": "<student name or null>",
      "requirements": [{{"attribute": "<key>", "op": ">=|<=|>|<|==|!=|in|not_in", "value": <number|string|list>}}],
      "facts": [{{"attribute": "<key>", "value": <number|string|bool>}}],
      "pending": ["<attribute key whose result is pending/awaited/not yet available>"],
      "supersedes": ["<ids of documents this one explicitly replaces or corrects>"]
    }}
  ]
}}

Rules:
- kind=policy: eligibility rules for a drive. status=final only if it says final/approved/official; draft/proposed/tentative -> draft; else unknown. Put each rule in "requirements".
- kind=record: an official record about a student (transcript, exam cell, registrar, placement office, department). authority=official.
- kind=correction: an OFFICIAL correction/revision/erratum of an earlier record or policy. Put the replaced ids in "supersedes" and the corrected values in "facts". A correction whose source is unofficial is kind=message.
- kind=notice: an official notice that a result is pending/withheld/under revaluation. Put the attribute in "pending".
- kind=message: anything from a student, senior, friend, chat group, email forward, rumour or claim without an official source. authority=unofficial. Still fill facts/requirements it claims.
- Use the SAME attribute key for the same concept in every document. Preferred keys: cgpa, active_backlogs, attendance_pct, branch, graduation_year, tenth_pct, twelfth_pct, gap_years, disciplinary_action, placed_already. Invent snake_case keys only when none fits.
- "no active backlogs" / "zero active backlogs" -> active_backlogs = 0 (fact) or active_backlogs == 0 (requirement). "at least 7.0" -> ">=" 7.0. "maximum 1 backlog" -> "<=" 1.
- Numbers as numbers. Names as written. Include every document id exactly once.
Return only JSON."""


def _docs_block(documents):
    return "\n".join(f"[{d['id']}] {d['text']}" for d in documents)


def _call_llm(question, documents):
    prompt = PROMPT.format(question=question, docs=_docs_block(documents))
    gemini_key = os.getenv("GEMINI_API_KEY")
    if gemini_key:
        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = httpx.post(
            url,
            params={"key": gemini_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
            },
            timeout=float(os.getenv("LLM_TIMEOUT", "40")),
        )
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    oa_key = os.getenv("OPENAI_API_KEY")
    if oa_key:
        base = os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
        # comma-separated list: OpenRouter tries them in order (fallback routing)
        models = [m.strip() for m in os.getenv("OPENAI_MODEL", "openai/gpt-4o-mini").split(",") if m.strip()]
        body = {
            "model": models[0],
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
        }
        if len(models) > 1 and "openrouter" in base:
            body["models"] = models
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {oa_key}"},
            json=body,
            timeout=float(os.getenv("LLM_TIMEOUT", "40")),
        )
        r.raise_for_status()
        return _parse_json(r.json()["choices"][0]["message"]["content"])
    raise RuntimeError("no LLM key configured")


def _parse_json(text):
    """Tolerate code fences or stray text around the JSON object."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        s, e = (text or "").find("{"), (text or "").rfind("}")
        if s == -1 or e <= s:
            raise
        return json.loads(text[s:e + 1])


# ---------------- rule-based fallback ----------------

NUM = r"(\d+(?:\.\d+)?)"
UNOFFICIAL = re.compile(r"\b(message|whatsapp|chat|senior|friend|heard|rumou?r|forward|says|claims?|told|dm|telegram|group)\b", re.I)
OFFICIAL = re.compile(r"\b(official|transcript|exam cell|registrar|placement (office|cell)|department|controller|hod|dean|academic section)\b", re.I)


def _parse_reqs(text):
    reqs = []
    t = text.lower()
    m = re.search(r"cgpa[^.;,]*?(?:at least|minimum(?: of)?|>=|of at least|not less than)\s*" + NUM, t) or \
        re.search(r"(?:minimum|min\.?)\s*cgpa\s*(?:of\s*)?" + NUM, t) or \
        re.search(r"cgpa\s*(?:of\s*)?" + NUM + r"\s*(?:or (?:above|more|higher)|\+)", t)
    if m:
        reqs.append({"attribute": "cgpa", "op": ">=", "value": float(m.group(1))})
    if re.search(r"(zero|no)\s+active\s+backlogs?", t):
        reqs.append({"attribute": "active_backlogs", "op": "==", "value": 0})
    else:
        m = re.search(r"(?:at most|maximum(?: of)?|up to|no more than)\s*(\d+)\s+active\s+backlogs?", t)
        if m:
            reqs.append({"attribute": "active_backlogs", "op": "<=", "value": int(m.group(1))})
    m = re.search(r"attendance[^.;,]*?(?:at least|minimum(?: of)?)\s*" + NUM, t)
    if m:
        reqs.append({"attribute": "attendance_pct", "op": ">=", "value": float(m.group(1))})
    return reqs


def _parse_facts(text):
    facts = []
    t = text.lower()
    if "pending" not in t or "cgpa" not in t:
        m = re.search(r"cgpa\s*(?:is|of|:|=)?\s*" + NUM, t) or re.search(r"cgpa[^.;]*?(?:to|is|=|:|of)\s*" + NUM, t)
        if m:
            facts.append({"attribute": "cgpa", "value": float(m.group(1))})
    if re.search(r"\b(no|zero|0)\s+active\s+backlogs?", t):
        facts.append({"attribute": "active_backlogs", "value": 0})
    else:
        m = re.search(r"(\d+|one|two|three)\s+active\s+backlogs?", t)
        if m:
            w = {"one": 1, "two": 2, "three": 3}.get(m.group(1), None)
            facts.append({"attribute": "active_backlogs", "value": w if w is not None else int(m.group(1))})
    m = re.search(r"attendance\s*(?:is|of|:)?\s*" + NUM, t)
    if m:
        facts.append({"attribute": "attendance_pct", "value": float(m.group(1))})
    return facts


def _heuristic(question, documents):
    q = question
    sm = re.search(r"(?i:does|is|can|will|should)\s+([A-Z][a-zA-Z]+)", q)
    dm = re.search(r"(?:for|in)\s+the\s+([A-Z][\w&.-]*)", q) or re.search(r"([A-Z][\w&.-]*)\s+drive", q)
    target = {"student": sm.group(1) if sm else None, "drive": dm.group(1) if dm else None}
    out = []
    for d in documents:
        text = d["text"]
        low = text.lower()
        name = re.search(r",\s*([A-Z][a-zA-Z]+)\s*[:(]", text) or re.search(r"\b(?:for|of)\s+([A-Z][a-zA-Z]+)\b", text)
        student = name.group(1) if name else (target["student"] if target["student"] and target["student"].lower() in low else None)
        doc = {"id": d["id"], "kind": "other", "status": "unknown", "authority": "official",
               "drive": None, "student": student, "requirements": [], "facts": [], "pending": [], "supersedes": []}
        unofficial = bool(UNOFFICIAL.search(text)) and not OFFICIAL.search(text.split(":")[0])
        if unofficial:
            doc.update(kind="message", authority="unofficial", facts=_parse_facts(text), requirements=_parse_reqs(text))
        elif "policy" in low or "criteria" in low or "eligibility rule" in low:
            doc["kind"] = "policy"
            doc["status"] = "draft" if re.search(r"draft|proposed|tentative", low) else ("final" if re.search(r"final|approved", low) else "unknown")
            doc["requirements"] = _parse_reqs(text)
            dn = re.search(r"([A-Z][\w&.-]*)\s+drive", text)
            doc["drive"] = dn.group(1) if dn else target["drive"]
            doc["student"] = None
            doc["supersedes"] = [x for x in re.findall(r"\b[A-Z]\d+\b", text) if x != d["id"]] if re.search(r"replac|supersed|revis", low) else []
        elif "correction" in low or "corrected" in low or "erratum" in low or "revised" in low:
            doc.update(kind="correction", facts=_parse_facts(text))
            doc["supersedes"] = [x for x in re.findall(r"\b[A-Z]\d+\b", text) if x != d["id"]]
        elif "pending" in low or "awaited" in low or "withheld" in low or "revaluation" in low:
            doc["kind"] = "notice"
            doc["pending"] = [a for a in ("cgpa", "active_backlogs", "attendance_pct") if a.split("_")[0] in low or (a == "active_backlogs" and "backlog" in low)] or ["result"]
            if "result" in low and doc["pending"] == ["result"]:
                doc["pending"] = ["cgpa", "active_backlogs"]
        else:
            facts = _parse_facts(text)
            if facts:
                doc.update(kind="record", facts=facts)
        out.append(doc)
    return {"target": target, "docs": out}


def extract(question, documents):
    """Returns (extraction, source) where source is 'llm' or 'heuristic'."""
    global LAST_ERROR
    LAST_ERROR = None
    try:
        # hard wall-clock deadline: OpenRouter keep-alive bytes defeat httpx's per-read timeout
        pool = ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(_call_llm, question, documents)
        pool.shutdown(wait=False)
        try:
            data = fut.result(timeout=float(os.getenv("LLM_DEADLINE", "20")))
        except FutureTimeout:
            raise TimeoutError("LLM exceeded deadline")
        ids = {d["id"] for d in documents}
        got = [x for x in data.get("docs", []) if x.get("id") in ids]
        if len(got) >= max(1, len(documents) // 2):
            # fill any doc the model skipped from the heuristic
            seen = {x["id"] for x in got}
            if len(seen) < len(ids):
                h = _heuristic(question, documents)
                got += [x for x in h["docs"] if x["id"] not in seen]
            data["docs"] = got
            return data, "llm"
        LAST_ERROR = f"LLM returned too few docs ({len(got)}/{len(documents)})"
    except httpx.HTTPStatusError as exc:
        LAST_ERROR = f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
    except Exception as exc:
        LAST_ERROR = f"{type(exc).__name__}: {str(exc)[:200]}"
    return _heuristic(question, documents), "heuristic"


LAST_ERROR = None
