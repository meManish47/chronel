# Eval results (raw outputs)

One folder per run of `eval/run.py`: `config.json` (settings, git sha, golden
set hash and review status), `per_question.jsonl` (retrieved chunk ids and
metrics per question) and `summary.json` (means, 95% bootstrap CIs, and
breakdowns by question type and document).

**Runs from 2026-12-21 used the DRAFT golden set** (52 questions, not yet
human-reviewed; see `golden_review` in each config). Treat them as
provisional. They will be rerun once the set is approved.
