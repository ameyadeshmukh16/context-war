"""Deterministic eligibility resolver. No LLM here: same extraction in, same answer out."""


def _norm(s):
    return (s or "").strip().lower()


def _num(v):
    if isinstance(v, bool):
        return int(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _same(a, b):
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-9
    return _norm(str(a)) == _norm(str(b))


def check(op, actual, expected):
    a, e = _num(actual), _num(expected)
    if op in (">=", ">", "<=", "<") and a is not None and e is not None:
        return {">=": a >= e, ">": a > e, "<=": a <= e, "<": a < e}[op]
    if op in ("in", "not_in"):
        pool = expected if isinstance(expected, list) else [expected]
        hit = any(_same(actual, p) for p in pool)
        return hit if op == "in" else not hit
    if op == "!=":
        return not _same(actual, expected)
    return _same(actual, expected)


def _matches_student(doc, student):
    s = _norm(doc.get("student"))
    t = _norm(student)
    if not s or not t:
        return not s and not t
    return s == t or s.split()[0] == t.split()[0]


def _matches_drive(doc, drive):
    d, t = _norm(doc.get("drive")), _norm(drive)
    return not d or not t or d == t or d in t or t in d


def resolve(question, documents, ext):
    order = {d["id"]: i for i, d in enumerate(documents)}
    docs = sorted(ext["docs"], key=lambda x: order.get(x["id"], 999))
    target = ext.get("target") or {}
    student, drive = target.get("student"), target.get("drive")
    trace = []

    superseded = set()
    for d in docs:
        if d.get("authority") == "official" and d.get("kind") in ("policy", "correction", "record", "notice"):
            superseded.update(x for x in d.get("supersedes") or [] if x != d["id"])

    # ---- 1. pick the governing policy
    policies = [d for d in docs if d.get("kind") == "policy" and d.get("authority", "official") == "official"
                and _matches_drive(d, drive) and d["id"] not in superseded]
    finals = [d for d in policies if d.get("status") == "final"]
    unknown = [d for d in policies if d.get("status") == "unknown"]
    policy = (finals or unknown or [None])[-1]
    if policy is None or not policy.get("requirements"):
        drafts = [d["id"] for d in policies] or [documents[0]["id"]]
        trace.append("No final policy with requirements found.")
        return "insufficient_info", drafts[:1], trace
    trace.append(f"Governing policy: {policy['id']} ({policy.get('status')}).")
    ignored = [d["id"] for d in docs if d.get("kind") == "policy" and d["id"] != policy["id"]]
    if ignored:
        trace.append(f"Ignored other policies: {', '.join(ignored)}.")
    msgs = [d["id"] for d in docs if d.get("authority") == "unofficial"]
    if msgs:
        trace.append(f"Ignored unofficial messages: {', '.join(msgs)}.")

    # ---- 2. official, current facts about the student
    evidence_docs = [d for d in docs if d.get("authority") == "official"
                     and d.get("kind") in ("record", "correction") and d["id"] not in superseded
                     and _matches_student(d, student)]
    notices = [d for d in docs if d.get("authority") == "official" and d.get("kind") == "notice"
               and d["id"] not in superseded and _matches_student(d, student)]

    fails, conflicts, missing, passes = [], [], [], []
    for req in policy["requirements"]:
        attr = _norm(req.get("attribute"))
        hits = [(d, f["value"]) for d in evidence_docs for f in d.get("facts") or [] if _norm(f.get("attribute")) == attr]
        pend = [d for d in notices if attr in [_norm(p) for p in d.get("pending") or []]]
        if not hits:
            missing.append((req, pend))
            trace.append(f"{attr}: no official record" + (f" (pending: {', '.join(p['id'] for p in pend)})." if pend else "."))
            continue
        values = []
        for d, v in hits:
            if not any(_same(v, x) for _, x in values):
                values.append((d, v))
        if len(values) > 1:
            conflicts.append((req, [d for d, _ in values]))
            trace.append(f"{attr}: official records conflict ({', '.join(d['id'] for d, _ in values)}).")
            continue
        d, v = hits[0]
        if pend:
            # a pending notice against an existing value means the value is not settled
            missing.append((req, pend))
            trace.append(f"{attr}: {v} in {d['id']} but marked pending in {', '.join(p['id'] for p in pend)}.")
            continue
        ok = check(req.get("op", "=="), v, req.get("value"))
        trace.append(f"{attr}: {v} {'meets' if ok else 'fails'} {req.get('op')} {req.get('value')} ({d['id']}).")
        (passes if ok else fails).append((req, d))

    pid = policy["id"]
    if fails:
        return "ineligible", [pid, fails[0][1]["id"]], trace
    if conflicts:
        req, ds = conflicts[0]
        return "insufficient_info", [pid] + [d["id"] for d in ds], trace
    if missing:
        ev = [pid]
        for _, pend in missing:
            ev += [p["id"] for p in pend]
        return "insufficient_info", ev, trace
    return "eligible", [pid] + [d["id"] for _, d in passes], trace


def finalize(decision, evidence, documents):
    """Enforce the output contract: 1-5 distinct ids, exactly as given."""
    valid = [d["id"] for d in documents]
    out = []
    for e in evidence:
        if e in valid and e not in out:
            out.append(e)
    if not out and valid:
        out = [valid[0]]
    if decision not in ("eligible", "ineligible", "insufficient_info"):
        decision = "insufficient_info"
    return decision, out[:5]
