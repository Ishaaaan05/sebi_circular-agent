# SEBI Circular Assistant
![SEBI Circular Assistant UI](docs/ui1.png)
A question-answering tool over ~200 recent SEBI circulars. Ask a question in plain English
and get a short answer with citations (circular title, date, page, link). If the circulars do
not contain the answer, it says so instead of guessing.

## Features

- Cited answers over ~200 SEBI circulars: hybrid BM25 + dense retrieval with a cross-encoder reranker.
  It says "I could not find this in the indexed circulars" when the answer is not there.
- Chat UI with live question suggestions (matched against circular titles), dark mode and a copy button.
- Calendar tab: publish dates of all indexed circulars. Click a date, or choose a From/To range, to see the
  circulars, open them on SEBI, or ask a question about just one of them.

  ![Calendar tab with circulars on 3 December 2026](docs/calendar.png)

- Daily monitoring agent (LangGraph): summary, validated dates, related circulars and an HTML email digest.
- Automated tests: a pytest suite (see Testing).

## API

| Endpoint | What it does |
|---|---|
| `GET /` | chat page |
| `GET /suggest?q=...&limit=5` | question suggestions from circular titles (newest circulars when `q` is empty) |
| `GET /circulars?from=2026-12-01&to=2026-12-31` | id, title, publish date and link of indexed circulars, newest first (both dates are optional; default: all) |
| `POST /ask` with `{"question": "..."}` | answer plus cited sources (1 to 500 characters) |
| `POST /ask` with `{"question": "...", "circular_id": "84390"}` | same, but only from that circular (404 if it has no searchable text) |

## Keeping the index up to date

- The scheduled GitHub Actions job checks SEBI every day at 08:00 IST, indexes new circulars on its own
  runner (cached between runs) and emails a digest. It does not update your local index.
- To update the local index used by the chat UI, run (weekly is enough):
  `python -m app.agent.run --new --limit 25`
- If stored publish dates do not match the month in the circular's URL, list them with
  `python -m app.ingest.fix_dates --dry-run` and repair them (metadata and Chroma) by running it without the flag.

## How it works

1. **Ingest:** a scraper downloads circular PDFs from sebi.gov.in (with delays between requests)
   and stores title, date and URLs in `data/metadata.jsonl`.
2. **Index:** PDFs are split into overlapping chunks, embedded locally
   (`BAAI/bge-small-en-v1.5` via fastembed) and stored in Chroma.
3. **Retrieve:** hybrid search (BM25 + dense embeddings, fused with Reciprocal Rank Fusion),
   followed by a cross-encoder reranker (`ms-marco-MiniLM-L-6-v2`).
4. **Answer:** top chunks are passed to a Gemini model, which must answer only from the sources
   and cite them as [1], [2]. Only cited sources are shown.
5. **UI:** FastAPI backend with a simple chat page.

## Monitoring agent

A LangGraph agent checks SEBI's latest circulars, downloads and indexes new ones, and emails a digest.
For each new circular it:

1. extracts topic, summary, who it applies to, effective date and deadline (Gemini, JSON output);
2. validates the output: dates are kept only if they appear in the circular text near cue words
   such as "force", "effect" or "within" (otherwise shown as "not found"), with one retry on failure;
3. finds possibly related earlier circulars (retrieval, then an LLM check on titles);
4. renders an HTML digest and sends it by email (Gmail SMTP).

It runs daily at 08:00 IST via GitHub Actions (`.github/workflows/daily.yml`), with the index cached
between runs. Related circulars are suggestions, not a verified supersession relationship.

```bash
python -m app.agent.run --demo 3             # try on 3 already-indexed circulars
python -m app.agent.run --new --limit 10 --email   # check for new circulars and email a digest
```

Needs `SMTP_USER`, `SMTP_APP_PASSWORD` and `ALERT_TO` in `.env` (or GitHub Secrets for the scheduled run).

## Testing

```bash
pip install pytest httpx
python -m pytest -v
```

68 automated tests (no internet or LLM needed) check chunking, circular-page parsing (including regression
tests for uppercase `.PDF` links and wrong publish dates), the date repair script, the Monday heartbeat, date validation in the agent, the API endpoints (including the calendar and
single-circular questions), question suggestions
and the HTML email.

## Retrieval evaluation

Questions were drafted with an LLM from document excerpts (36), then manually reviewed;
15 were removed as ambiguous or too generic, leaving 21. The set is small, so treat
differences as indicative, not as precise accuracy.

| Method              | hit@1 | hit@3 | hit@5 | evidence@5 |
|---------------------|-------|-------|-------|------------|
| Dense               | 81%   | 90%   | 90%   | 81%        |
| Hybrid (BM25+dense) | 86%   | 86%   | 95%   | 81%        |
| Hybrid + rerank     | 90%   | 100%  | 100%  | 100%       |

- `hit@k`: the correct circular appears in the top k results.
- `evidence@5`: a retrieved chunk of the correct circular contains the keyword the answer depends on.
- On an earlier 36-question set (before removing ambiguous questions), evidence@5 improved
  from 75% (dense) to 92% (hybrid + rerank).

## Answer and date checks

Small checks against the real index and Gemini, run once on 25 December 2026. Treat them as indicative.

| Check | Result |
|---|---|
| Answerable questions: answered, citing the right circular | 8/8 |
| Questions outside SEBI circulars: refused | 7/7 |
| Questions about one circular: answered / refused correctly | 4/4, 3/3 |
| Effective date found by the agent, when the circular states one | 15/18 |
| Deadline found by the agent, when the circular states one | 4/5 |

The date check uses 20 circulars picked at random. The agent gave no wrong date on them, but it missed some.
Its labels (`eval/dates_labels.csv`) were made with an LLM from the circular text, not by a compliance expert.
One label pattern that was too strict was corrected after the run (circular 99703, deadline).

```bash
python -m eval.behavior_check    # 22 Gemini calls
python -m eval.check_dates       # about 20 Gemini calls
python -m eval.check_listing     # newest SEBI circulars that are not in the local index yet
```

## Run it locally

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt

# create .env with your own key (never commit it)
# GEMINI_API_KEY=your-key
# GEMINI_MODEL=gemini-3.5-flash-lite
# SMTP_USER=you@gmail.com
# SMTP_APP_PASSWORD=your-gmail-app-password
# ALERT_TO=you@gmail.com

python app/ingest/sebi.py --pages 8 --limit 200   # download circulars
python -m app.index.build_index                   # chunk + embed + index
python -m app.index.answer "Can mutual funds borrow money?"   # CLI

python -m uvicorn app.api.main:app --reload       # web UI at http://127.0.0.1:8000
```

Evaluation:

```bash
python -m eval.run_eval eval/questions_final.csv                 # dense
python -m eval.run_eval eval/questions_final.csv --mode hybrid
python -m eval.run_eval eval/questions_final.csv --mode rerank
```

## Limitations

- Small evaluation set (21 questions), drafted with an LLM and manually filtered.
- Scanned (image-only) PDFs have no extractable text and are skipped; OCR is not added yet.
- No logic yet for circulars that supersede or amend earlier ones, so older circulars can appear
  alongside newer ones.
- Only SEBI circulars are indexed (about 200 recent ones), not RBI or older documents.
- The calendar shows publish dates only, not effective dates or deadlines.
- Answers are generated by an LLM and can be incomplete. Not legal or financial advice;
  always check the original circular.
- The scheduled agent only checks the 25 latest circulars on the SEBI listing page.
- Extracted effective dates and deadlines can be missing (see Answer and date checks), so do not rely on them
  for compliance.
- The app runs locally; there is no public deployment.
