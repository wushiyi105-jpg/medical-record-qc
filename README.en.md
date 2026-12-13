# 病案质控 (Coding Review)

A coding-difference review tool for de-identified medical records (record-coding-evidence analogue). Deterministic code computes auditable hard facts and candidate diffs; the runtime model only selects among candidates and proposes reviewable corrections; a coding professional confirms the final artifact.

## Stage

Stage B core loop is implemented:

- `intake` validates de-identification/privacy, dates, sections, catalog, evidence, and home-page fields, then emits `facts_ready` with hard facts and candidate diffs.
- `review` calls an OpenAI-compatible runtime model. Output must pass candidate-subset, critical-coverage, source/evidence, code-catalog, numeric-trace, and focus-coverage gates before a `review_ready` bundle is created.
- `confirm` recomputes input/hard-fact/model hashes and persists a `confirmed` coding-review artifact in SQLite.
- `show` / `export` read back or export JSON/Markdown. The web workbench exposes the same flow.

Samples are synthetic only. They are not real records, official ICD catalogs, coding advice, reimbursement decisions, or legal conclusions.

## Core model task

> Identify inconsistencies between the principal diagnosis, coding evidence, and the coded record, then propose reviewable correction candidates.

Formal artifact: 编码差异修订单 (Coding Difference Review Order).

The model cannot add candidates, rewrite hard facts, invent codes/sources, or alter computed amounts, ratios, thresholds, or eligibility. Missing configuration, timeouts, invalid output, unknown references, or tampered confirmations fail explicitly and never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env        # use a synthetic or self-owned endpoint; never commit real keys
python -m medical_record_qc intake --input examples/medical-record-qc-case.json --out draft.json
python -m medical_record_qc review --input examples/medical-record-qc-case.json --out review.json
python -m medical_record_qc confirm --bundle review.json
python -m medical_record_qc show --review-id <id>
uvicorn medical_record_qc.iface.web:app --reload
```

CLI exit codes: invalid input `2`; model not configured `3`; model call/output failure `5`; confirmation failure `4`.

Web: `GET /` workbench; `POST /api/intake`, `/api/review`, `/api/confirm`; `GET /api/reviews/{id}`; `GET /download/{id}.json|md`; `GET /healthz`. Web failures: no model `503`, transport failure `502`, invalid output/confirmation `422`.

## Boundary

- Python 3.10+.
- Synthetic OpenAI-compatible HTTP fixtures verify transport and gates only; they do not prove real-model quality.
- `examples/synthetic-model-output.json` is a contract fixture, not a real model result.

## Author

Alistair Monroe · GitHub @wuAlistair Monroe105-jpg · ValterRandy@outlook.com
