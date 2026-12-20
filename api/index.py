import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402

from core import answer  # noqa: E402

app = FastAPI(title="Context War")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

COMMIT = os.getenv("VERCEL_GIT_COMMIT_SHA", "local")[:7]


@app.post("/api/context-war")
async def context_war(request: Request):
    try:
        case = await request.json()
    except Exception:
        return JSONResponse({"case_id": None, "decision": "insufficient_info", "evidence": []}, status_code=400)
    result, meta = answer(case)
    # extra fields are ignored by the grader; they explain the answer to a human reviewer
    return {**result, **meta}


@app.get("/health")
@app.get("/api/health")
def health():
    llm = "gemini" if os.getenv("GEMINI_API_KEY") else ("openai-compatible" if os.getenv("OPENAI_API_KEY") else "none (rule-based)")
    return {"ok": True, "commit": COMMIT, "llm": llm}


SAMPLE = """{
  "case_id": "CW-001",
  "question": "Does Asha qualify for the Nexa drive?",
  "documents": [
    { "id": "D1", "text": "Nexa drive policy (final): CGPA of at least 7.0 and zero active backlogs." },
    { "id": "D2", "text": "Nexa drive policy (draft): CGPA of at least 7.5." },
    { "id": "D3", "text": "Official transcript, Asha: CGPA 7.2." },
    { "id": "D4", "text": "Message from a senior: Nexa now needs a CGPA of 8.0." },
    { "id": "D5", "text": "Exam cell record, Asha: no active backlogs." }
  ]
}"""

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Context War: placement eligibility, proven in five records or fewer</title>
<style>
body{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 16px;color:#1d1d1f}
h1{font-size:24px;margin:0 0 4px}p.sub{color:#555;margin:0 0 20px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:760px){.grid{grid-template-columns:1fr}}
textarea{width:100%;height:340px;font:12px ui-monospace,monospace;border:1px solid #ccc;border-radius:8px;padding:10px;box-sizing:border-box}
pre{background:#f5f5f7;border-radius:8px;padding:10px;min-height:340px;white-space:pre-wrap;font:12px ui-monospace,monospace;margin:0;box-sizing:border-box}
button{background:#1d1d1f;color:#fff;border:0;border-radius:8px;padding:8px 16px;font-size:14px;cursor:pointer;margin:10px 0}
.how{background:#fafafa;border:1px solid #eee;border-radius:8px;padding:12px 16px;margin-top:20px}
code{background:#f0f0f0;padding:1px 4px;border-radius:4px}
</style></head><body>
<h1>Context War</h1>
<p class="sub">An agent that decides whether a student qualifies for a placement drive and cites the smallest set of records that proves it.</p>
<button onclick="run()">Run case</button>
<div class="grid"><textarea id="in">__SAMPLE__</textarea><pre id="out">Response appears here.</pre></div>
<div class="how"><b>How it decides</b>
<ol>
<li>An LLM reads each record and labels it: final or draft policy, official record, official correction, pending notice, or unofficial message. It extracts requirements and facts. It does not decide.</li>
<li>Python code takes over: the final policy governs, official corrections replace what they correct, drafts and messages are ignored.</li>
<li>One proven disqualifier means <code>ineligible</code> (policy + that record). Missing or conflicting official evidence means <code>insufficient_info</code>. Otherwise <code>eligible</code> (policy + one record per requirement).</li>
<li>The reply is checked against the contract: 1 to 5 distinct ids, exactly as given.</li>
</ol>
API: <code>POST /api/context-war</code> &middot; health: <code>GET /health</code> &middot; build __COMMIT__</div>
<script>
async function run(){const o=document.getElementById('out');o.textContent='Running...';
try{const r=await fetch('/api/context-war',{method:'POST',headers:{'Content-Type':'application/json'},body:document.getElementById('in').value});
o.textContent=JSON.stringify(await r.json(),null,2)}catch(e){o.textContent='Error: '+e}}
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home():
    return PAGE.replace("__SAMPLE__", SAMPLE).replace("__COMMIT__", COMMIT)
