# AI-usage log

Built on 20 Dec 2026 with Claude (Anthropic) as the coding assistant, in one session of about two hours. The full redacted chat export is in [docs/chat-export.md](docs/chat-export.md). These are the main decisions and revisions, with who made each one.

## 1. Choosing the problem
**Me:** Shared all three problem statements and asked which could be built and deployed properly in about two hours.
**Decision:** Problem 1. It has a fixed endpoint, three decision values and an exact scoring formula, so I could test against the real rubric myself. Problem 2's output (reason codes) is loosely specified, and Problem 3 is a constraint scheduler, too big for the time.

## 2. Architecture steer
**Claude proposed, I approved:** don't let the LLM pick the answer. Split it so the LLM only reads text and code decides.
**Why:** The score depends on minimal citations. A model asked to "decide and cite" tends to over-cite (85 instead of 100 in the demo) and drifts on paired cases where one fact changes. A deterministic resolver gives the same answer for the same facts.
**Result:** `core/extract.py` (LLM → structured JSON per document) and `core/resolve.py` (precedence rules + citation selection).
**Provider:** OpenRouter (`openai/gpt-4o-mini`, temperature 0, JSON mode), through the OpenAI-compatible client path.

## 3. Precedence rules, written from the brief
The resolver implements the brief's rules in priority order: final policy over draft; official correction over the record it names; unofficial messages never count; one proven disqualifier is enough; conflicts between equal-authority records → insufficient_info with both cited; missing evidence → policy plus any pending notice.

## 4. Never return an invalid response
**Requirement from the brief:** an invalid response scores zero, so the endpoint must always return valid JSON.
**Result:** `finalize()` keeps only distinct IDs that exist in the request, caps at five and never returns an empty list; the endpoint catches every exception; a rule-based extractor takes over if the LLM key is missing or the call fails.

## 5. Deployment change
**Me:** My Vultr VM's free period ended. **Revised:** Vercel serverless (Python runtime), with the API at `/api/context-war`.

## 6. Test packets and scoring
Claude wrote test packets that cover what the brief says to test (outdated policy, misleading messages, a single changed fact that reverses the answer) plus corrections, pending results, conflicts, a revised final policy and distractor students and drives, all scored with the official formula.

## 7. Bugs found by the tests and fixed
- **First run: 50/100.** Every case came back `insufficient_info`. The trace showed the target student was `null`: the question parser looked for lowercase "does" but questions start with "Does". Fixed with a case-insensitive verb match. → 93/100.
- **Correction case still failing.** "the CGPA in D3 is corrected to 7.3" wasn't parsed as a fact. Added a pattern for "CGPA ... to <number>". → 100/100 on all 10 packets.

## 8. Live deploy check
The first live run scored 100/100, but every case reported `extraction_source: heuristic`. The LLM error was being swallowed, so I added an `llm_error` field to the response. It showed the OpenRouter key had a $0 spending limit (HTTP 403). The fallback had kept the endpoint valid the whole time.
**Me:** Asked to use OpenRouter's free models with the existing key instead of adding credit. **Result:** `OPENAI_MODEL` now takes a comma-separated list sent as OpenRouter's `models` fallback array (GLM 5.3 → Gemma 4 31B → Nemotron 3.5, all `:free`). JSON parsing now also accepts output wrapped in code fences.
**Bug found live:** free-model calls hung for more than 90 s, because OpenRouter's keep-alive bytes reset httpx's per-read timeout. Fixed with a hard 20 s wall-clock deadline (a thread plus `future.result(timeout)`), after which the rule-based extractor answers. Live result: 100/100, with 7 of 10 cases extracted by the LLM.

## 9. Explainability
Added a `reasoning` trace in every response (ignored by the grader) and a home page with a "Run case" box, so a judge can paste a case and see why each record was cited or ignored.
