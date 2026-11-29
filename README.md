# statbench

One command runs a model on all 360 tasks of the 60-family statistical prompt-trap benchmark, grades every
answer with an LLM judge against the family keys, and adds the model to a leaderboard.

```bash
pip install -e .
statbench run --model anthropic/claude-opus-5-5
```

The run ends by printing the pass rate and the model's rank, and it updates `results/LEADERBOARD.md`,
`results/leaderboard.html` and `results/leaderboard.json`.

## Question bank

The questions and answer keys are not in this repository. Point statbench at the
`selected_60_question_families` folder with `--bank PATH` or `STATBENCH_BANK=PATH`. When this folder sits at
`statbench/` inside the statistical-prompt-traps repository, it finds
`Dataset/final_questions/selected_60_question_families` without either.

## Models

A model is written `provider/model-id`:

| Spec | API | Key |
|---|---|---|
| `anthropic/claude-opus-5-5` | Anthropic Messages API | `ANTHROPIC_API_KEY` (or an `ant auth login` profile) |
| `openai/gpt-6.2-sol` | OpenAI Chat Completions | `OPENAI_API_KEY` |
| `gemini/<model>` | Google's OpenAI-compatible endpoint | `GEMINI_API_KEY` |
| `openrouter/<vendor>/<model>` | OpenRouter | `OPENROUTER_API_KEY` |
| `compatible/<model> --base-url URL` | any OpenAI-compatible server (vLLM, Ollama, Together…) | `STATBENCH_API_KEY` |

`--effort` sets the reasoning effort of the model under test: `output_config.effort` for Anthropic,
`reasoning_effort` for the others. Without it, each provider's default is used, and the run records
"provider default". Effort becomes part of the leaderboard name, so one model at two efforts gets two rows:

```bash
statbench run --model anthropic/claude-sonnet-5-5 --effort high
statbench run --model openai/gpt-6.2-sol --effort xhigh
```

## How a task is run

- Each task is a fresh conversation. The user message is the prompt verbatim. When the case has data, a note at
  the top lists the attached file names.
- The model has one tool, `python`. It runs Python 3 with pandas, numpy, scipy and statsmodels in a private
  working directory that holds only that case's `.csv` and `.md` files. Each call is a new process; files the
  model writes carry over between calls. The model can make up to 25 calls per task (`--max-turns`), and each
  tool call times out after 120 s (`--tool-timeout`).
- The final text reply is the answer. A response is saved as soon as it arrives (`answers.jsonl`, in the same
  format as the `*_results.zip` files), so an interrupted run resumes where it stopped. Tool calls are kept in
  `transcripts/`.
- Refusals are recorded as `status: "refusal"`. Anthropic's server-side refusal fallbacks are deliberately not
  enabled, because the fallback model's answer would be credited to the model under test.
- `--sandbox local` (the default) runs the tool as a plain subprocess on your machine. It is not isolated, so
  use `--sandbox docker` for models you don't trust. Docker mode has no network, 2 GB of memory and one CPU;
  build the image once with `docker build -t statbench-sandbox sandbox`. Docker mode has not been
  tested yet.

## Grading

The default judge is **GPT 6.2 Sol at `xhigh` reasoning effort** (`openai/gpt-6.2-sol`). Change it with
`--judge` and `--judge-effort`, or with the `STATBENCH_JUDGE` and `STATBENCH_JUDGE_EFFORT` environment
variables. If OpenAI's model ID differs from `gpt-6.2-sol`, set it in `STATBENCH_JUDGE`.

For each answer, the judge sees:
- the family's `README.md` (reference answers and per-case grading details)
- the family's `reference.json`
- the case and prompt variant
- the exact question the model received

It returns `conclusion_correct` (1 / 0.5 / 0), plus either `trap_detected` (trap cases) or `false_alarm`
(control and foil cases), and a short rationale. The rubric is in `statbench/judge.py`.

A task **passes** when `conclusion_correct` is 1. This is the rule the pilot grades used, where a run was
wrong when it scored 0.5 or less. Missing answers, and answers the judge failed to grade, count as fails. The
denominator is always the full task set.

| Leaderboard column | Meaning |
|---|---|
| Pass % | passed tasks / 360, with a 95% Wilson interval |
| Control, Trap, Foil | pass rate within each case (120 tasks each) |
| Naive, Cautious | pass rate within each prompt variant (180 tasks each) |
| Family % | share of the 120 (family, variant) pairs where control, trap and foil all pass |

`summary.json` also has trap-and-foil-both-right rates, mean `trap_detected` and `false_alarm`, and token
usage. Two rows are comparable only when they used the same judge, which is recorded in the Judge column.

## Grading answers collected elsewhere

Pass a results folder, its `answers.jsonl`, or a zip of either. From the statistical-prompt-traps repository
root:

```bash
statbench grade Dataset/final_questions/opus_results.zip
statbench grade Dataset/final_questions/sonnet_results.zip
statbench grade Dataset/final_questions/haiku_results.zip
```

These zips were answered by Claude Code subagents, not by statbench. They appear on the leaderboard as
`claude-*-claude-code`, with "Claude Code subagent" in the Harness column.

## Other commands

```bash
statbench run --model anthropic/claude-haiku-5-5 --limit 12   # smoke test on the first 12 tasks
statbench run --model ... --tasks Q65,P16_trap_naive           # chosen families or task IDs
statbench run --model ... --no-grade                           # collect answers only
statbench leaderboard                                          # rebuild and print the table
statbench tasks                                                # list the 360 tasks
```

Subset runs show up on the leaderboard too, but they aren't comparable with full runs.

## Keep the keys private

The family `README.md` and `reference.json` files are the answer key. Only the judge reads them; the model
under test never does. If the leaderboard is published, keep the question bank private, or the keys will leak
into training data and later scores will mean less.

## Tests

```bash
python tests/test_sdk_paths.py
```

This runs both provider paths, Anthropic and OpenAI-compatible, against a local fake API server. It checks the
tool schema, the tool-result round trip, the effort fields and the judge call. It makes no real API calls.

## Cost

A full run is 360 tasks: about one to five model calls each (more for tool-heavy cases), plus 360 judge
calls. Token totals are written to `summary.json`.
