# SEBI Circular Assistant
![Start page of the SEBI Circular Assistant](docs/home.png)
A question-answering tool over ~200 recent SEBI circulars. Ask a question in plain English
and get a short answer with citations (circular title, date, page, link). If the circulars do
not contain the answer, it says so instead of guessing.

## Features

- Cited answers over ~200 SEBI circulars: hybrid BM25 + dense retrieval with a cross-encoder reranker.
  It says "I could not find this in the indexed circulars" when the answer is not there.
- Rule history: a timeline of how a rule changed. It shows the circular that started it, each time its deadline
  moved (old date and new date), and which circular is the latest. Built without an LLM from circulars that name
  each other, and linked from every answer that cites one of them.

  ![Rule history of the merchant banker rules](docs/history.png)

- Start page with the coming dates to comply with (a date counted from a period such as "within 90 days" is shown as "about"), deadlines that moved recently, and the newest circulars.
- Knows which circulars are out of date: if a cited circular is now part of a master circular, or a newer
  circular refers to it, a yellow note under the answer says so and links to it.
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
| `GET /timelines` | how each rule changed: circulars in order, with their dates and moved deadlines |
| `GET /home` | newest circulars, next dates, recently moved deadlines |
| `POST /ask` with `{"question": "..."}` | answer plus cited sources (1 to 500 characters) |
| `POST /ask` with `{"question": "...", "circular_id": "84390"}` | same, but only from that circular (404 if it has no searchable text) |

## Keeping the index up to date

- The GitHub Actions job is scheduled daily for 08:00 IST (GitHub may start it a few hours later). It checks
  the 25 latest circulars on SEBI's listing page, indexes new ones on its own runner (cached between runs)
  and emails a digest. It does not update your local index.
- To update the local index used by the chat UI, run (weekly is enough):
  `python -m app.agent.run --new --limit 25`
- To add SEBI's master circulars (the newest one of each topic) to the local index, run
  `python -m app.ingest.add_master`. The daily job does not check for these yet.
- After adding circulars, run `python -m app.index.status` to update the out-of-date notes and rule histories.
- Restart the web server after adding circulars. A server that is already running does not search them, and its
  questions can fail until it is restarted.
- If stored publish dates do not match the month in the circular's URL, list them with
  `python -m app.ingest.fix_dates --dry-run` and repair them (metadata and Chroma) by running it without the flag.

## How it works

1. **Ingest:** a scraper downloads circular PDFs from sebi.gov.in (with delays between requests)
   and stores title, date and URLs in `data/metadata.jsonl`.
2. **Index:** PDFs are split into overlapping chunks, embedded locally
   (`BAAI/bge-small-en-v1.5` via fastembed) and stored in Chroma.
3. **Retrieve:** hybrid search (BM25 + dense embeddings, fused with Reciprocal Rank Fusion),
   followed by a cross-encoder reranker (`ms-marco-MiniLM-L-6-v2`).
   Master circulars are long and repeat many circulars, so they are searched separately and fill at most half
   of the results.
4. **Out-of-date notes:** each master circular ends with a list of the circulars it replaces. Their numbers are
   matched with the indexed circulars, without an LLM (`app/index/status.py`, saved in `data/status.json`).
5. **Rule histories:** a circular is linked to an earlier one if it names it, by number or by date and subject
   (`app/index/timeline.py`, saved in `data/timelines.json`). Dates come from the sentence or table row that sets
   them. A date that a later circular moved is not shown as coming up; if it moved only some duties, the others keep
   the old date. The 24 histories were checked against the text of the circulars.
6. **Answer:** top chunks, plus the sentences that set dates in those circulars and in later circulars on the same rule
   (so that an extended deadline is not missed), are passed to a Gemini model, which must answer only from the sources
   and cite them as [1], [2]. Only cited sources are shown, numbered to match the answer (one number per circular).
7. **UI:** FastAPI backend with a simple chat page.

## Monitoring agent

A LangGraph agent checks SEBI's latest circulars, downloads and indexes new ones, and emails a digest.
For each new circular it:

1. reads the full text (above 400,000 characters the middle is left out and the digest says so) and extracts topic, summary, who it applies to, effective date, deadline and repeating duties
   such as "report every advertisement within three working days" (Gemini, JSON output);
2. validates the output: dates are kept only if they appear in the circular text near cue words
   such as "force", "effect" or "within" (otherwise shown as "not found"), with one retry on failure. A repeating duty is kept only if its time limit is in the text word for word;
3. finds possibly related earlier circulars (retrieval, then an LLM check on titles);
4. renders an HTML digest and sends it by email (Gmail SMTP).

If a summary fails (for example, the LLM quota is used up), the circular is kept in `data/raw/pending.json` and tried
again on the next `--new` run, up to 5 runs in total.

It runs daily via GitHub Actions (`.github/workflows/daily.yml`), scheduled for 08:00 IST (GitHub may start
it a few hours later), with the index cached between runs. Related circulars are suggestions, not a verified supersession relationship.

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

135 automated tests (no internet or LLM needed) check chunking, circular-page parsing (including regression
tests for uppercase `.PDF` links and wrong publish dates), the date repair script, the Monday heartbeat, retry of failed summaries, out-of-date notes, rule histories, date validation in the agent, the API endpoints (including the calendar and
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

These were measured on circulars only. Adding 25 long master circulars (9,251 extra chunks) crowded out the
shorter circulars, and searching the two groups separately fixed most of it (hybrid + rerank, same 21 questions):

| Index and search                                   | hit@1 | hit@3 | hit@5 | evidence@5 |
|----------------------------------------------------|-------|-------|-------|------------|
| With master circulars, searched together           | 76%   | 95%   | 100%  | 81%        |
| With master circulars, searched separately         | 76%   | 95%   | 100%  | 95%        |
| Same, a master circular that replaced the expected circular also counts | 90% | 100% | 100% | 95% |

Adding the circular's title to every chunk was also tried (keyword search, reranker, or both; 64 questions).
It did not find more evidence in the top 8 (39 of 44 without titles, 36 to 39 with the variants tried), so it was left out.

- `hit@k`: the correct circular appears in the top k results.
- `evidence@5`: a retrieved chunk of the correct circular contains the keyword the answer depends on.
- On an earlier 36-question set (before removing ambiguous questions), evidence@5 improved
  from 75% (dense) to 92% (hybrid + rerank).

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

# fresh clone only: the repo has the metadata but not the PDFs, and the downloader
# skips every circular already listed there, so remove the file first
rm data/metadata.jsonl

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

- Scanned (image-only) PDFs have no extractable text and are skipped; OCR is not added yet.
- The master circular for stock exchanges and clearing corporations is only a cover letter on SEBI's page; its chapters
  are separate PDFs and are not indexed.
- A rule history covers only the circulars in the index and only links written in their text, so it can miss a
  change. A replaced circular may still apply to entities the master circular does not cover.
- Only SEBI circulars are indexed (about 200 recent ones), not RBI or older documents.
- Coming dates are found by rules in the text, without an LLM, so some can be missing.
- LLM answers and extracted effective dates or deadlines can be incomplete, and the calendar shows publish
  dates only. Always check the original circular; this is not legal or financial advice.
- The app runs locally; there is no public deployment.
