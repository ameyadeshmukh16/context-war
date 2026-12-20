# Context War

Klymb Vibe Code Hackathon 2026, Problem 1: **Which five records, or fewer, prove whether a student qualifies?**

- **Live:** https://context-war-one.vercel.app (try-it page at `/`)
- **API:** `POST https://context-war-one.vercel.app/api/context-war`
- **Health:** `GET /health` reports the deployed commit and which extractor is active
- **Deployed commit:** `f7011e5` (code); the live value is always shown on `/health` and the home page

## How it works

The work is split so that the model reads text and code makes every decision.

1. **Extraction (LLM, one call per case).** An LLM via OpenRouter (free models with fallback routing in the deployment: `z-ai/glm-5.3:free`, then `google/gemma-4-31b-it:free`, then `nvidia/nemotron-3.5-super-vl:free`) reads the question and all documents and labels each record: final or draft policy, official record, official correction, pending notice, or unofficial message. It extracts requirements (`cgpa >= 7.0`) and facts (`cgpa = 7.2`), and notes which documents a correction replaces. It does not decide eligibility.
2. **Fallback extraction (rules).** If no key is set or the LLM call fails or times out, a regex parser handles the common record shapes, so the endpoint never goes down.
3. **Resolution (deterministic Python, `core/resolve.py`).**
   - The non-superseded **final** policy for the asked drive governs. Drafts and other drives' policies are ignored.
   - Only **official** records about the asked student count. Official corrections replace the records they name. Messages, rumours and self-claims are ignored.
   - One proven disqualifier → `ineligible`, citing the policy and that record.
   - Two official records disagreeing → `insufficient_info`, citing the policy and both records.
   - A requirement with no official record → `insufficient_info`, citing the policy plus any pending notice.
   - Otherwise → `eligible`, citing the policy and one record per requirement.
4. **Contract guard.** Evidence is cut down to 1 to 5 distinct IDs that exist in the request, so the response can never be invalid.

The response also carries `extraction_source`, `reasoning` and, when the fallback was used, `llm_error` (the grader ignores extra fields), so a reviewer can see why each record was cited or ignored.

## Input / output

Request:
```json
{"case_id": "CW-001", "question": "Does Asha qualify for the Nexa drive?",
 "documents": [{"id": "D1", "text": "Nexa drive policy (final): CGPA of at least 7.0 and zero active backlogs."}, "..."]}
```
Response:
```json
{"case_id": "CW-001", "decision": "eligible", "evidence": ["D1", "D3", "D5"],
 "extraction_source": "llm", "reasoning": ["Governing policy: D1 (final).", "..."]}
```

## Testing

`tests/cases.json` has 10 packets covering the cases the brief asks for: the official demo, a single changed fact that flips the answer, a backlog disqualifier, an official correction, an unofficial "correction" message, a pending result, a missing requirement, conflicting official records, a revised final policy, and distractor students and drives. `tests/run_tests.py` scores each one with the official formula (40 for the decision + `120 × matches ÷ (submitted + expected)`).

```bash
pip install -r requirements.txt
python tests/run_tests.py                          # in-process
python tests/run_tests.py https://context-war-one.vercel.app   # against the live URL
```

Result on the rule-based path: 100.0 average over 10 cases. Live on Vercel with free OpenRouter models: 100.0 average (7 cases extracted by the LLM, 3 fell back to rules after the 20 s `LLM_DEADLINE`).

## Run locally

```bash
pip install -r requirements.txt uvicorn
export OPENAI_API_KEY=...          # OpenRouter key; optional, without it the rule-based extractor is used
uvicorn api.index:app --reload
```

Environment variables: `OPENAI_API_KEY` (OpenRouter key), `OPENAI_BASE_URL` (default `https://openrouter.ai/api/v1`), `OPENAI_MODEL` (default `openai/gpt-4o-mini`; a comma-separated list uses OpenRouter fallback routing, e.g. `z-ai/glm-5.3:free,google/gemma-4-31b-it:free,nvidia/nemotron-3.5-super-vl:free`), `LLM_TIMEOUT` (default 40 s). `GEMINI_API_KEY` / `GEMINI_MODEL` are also supported as an alternative provider.

## Disclosure of pre-built work

Nothing in this repository was written before the hackathon window. The general pattern (an LLM for extraction with a deterministic rule engine deciding, served by FastAPI) is one I used in an earlier personal project, ReconcileIQ; no code was copied from it. Built with Claude as the coding assistant. See `PROMPTS.md`.
