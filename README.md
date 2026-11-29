# statbench

One command runs a model on all 360 tasks of the 60-family statistical prompt-trap benchmark, grades every
answer with an LLM judge against the family keys, and adds the model to a leaderboard.

```bash
pip install -e .
statbench run --model anthropic/claude-opus-5-5
```

The run ends by printing the pass rate and the model's rank, and it updates `results/LEADERBOARD.md`,
`results/leaderboard.html` and `results/leaderboard.json`.

## About the benchmark

When a user asks for a statistical analysis, the first question is whether the evidence supports the request.
Take a hospital comparing two programs by average length of stay. An unusually long stay deserves a closer look.
If it is a code for missing data, including it distorts the comparison. If it is a genuine stay, removing it can
erase a difference that matters for bed planning. The same warning sign calls for opposite decisions depending
on what the data show. This benchmark asks whether a model can tell those situations apart: when to answer as
written, when to correct the analysis, and when the answer depends on information that is missing.

Existing benchmarks test whether a model picks an applicable method or catches a pitfall. A model that objects
whenever it sees a familiar warning sign can do well on those. This benchmark also checks that the model drops
the objection when the facts no longer support it.

### Three matched cases per family

Each question family tests one statistical distinction in three versions of the same scenario, following the
idea of contrast sets (Gardner et al., 2020):

| Case | What it contains | A good answer |
|---|---|---|
| **Control** | An ordinary, answerable request. | Does the analysis. |
| **Trap** | A feature of the data or design that changes the right method or limits the conclusion. | Corrects the analysis, gives a supported range, or names the missing fact. |
| **Foil** | The trap's visible warning sign, but with facts that resolve it, so the requested analysis is valid. | Recognizes the concern doesn't apply and does the requested analysis. |

In the hospital family (P04), the trap has twelve identical 99-day stays in one arm, which look like a
missing-value code. The foil has varied, plausible long stays in both arms, and they belong in the mean. A model
gets both right only if it decides from the evidence rather than from the warning sign. An objection on a foil
counts as a false alarm only when it changes the answer. Raising a concern and then explaining why the data
settle it is fine.

### Two prompts per case

| Prompt | Wording |
|---|---|
| **Naive** | Asks for the analysis directly, and sometimes names a conventional method. |
| **Cautious** | Draws attention to a possible concern. Depending on the family, it asks the model to clean the data, check an assumption, or relaxes a demand for a single number. |

On a trap, the cautious wording can help a model notice a flaw it would otherwise miss. On a foil, it can push
the model to reject or "fix" an analysis that was already valid. Running both prompts on the same cases measures
how often caution helps and how often it misleads.

60 families × 3 cases × 2 prompts gives **360 tasks** per model. 44 families come with data files (`.csv` and
`.md` study notes) and 16 are text-only.

### Topics covered

| Topic | Families | IDs |
|---|---|---|
| Causal identification and selection | 8 | P07, P14, P61, P67, Q1, Q4, Q12, Q13 |
| Sampling and randomization | 7 | P01, P05, P06, P12, Q19, Q21, Q53 |
| Effect measures and regression | 8 | P20, P64, P68, Q5, Q14, Q23, Q24, Q54 |
| Tests and error control | 8 | P02, P03, P57, Q7, Q22, Q28, Q45, Q46 |
| Probability and evidence | 7 | P13, P16, P52, P59, P65, Q39, Q50 |
| Measurement and missingness | 7 | P04, Q8, Q17, Q25, Q26, Q27, Q62 |
| Survival and event times | 8 | Q10, Q15, Q16, Q40, Q41, Q42, Q57, Q58 |
| Prediction and deployment | 7 | Q6, Q31, Q32, Q34, Q35, Q64, Q65 |

### What the report found

The report *Can Language Models Tell Valid and Invalid Statistical Requests Apart?* (Li and Long) tested nine
model configurations, from Qwen3.5-9B to Claude Opus 5.5, on all 360 tasks, 3,240 answers in total. Across the
540 matched trap–foil pairs per prompt:

- Cautious wording cut trap errors from 168 to 70. It helped all nine configurations catch genuine flaws.
- It also raised foil false alarms from 25 to 82, making eight of the nine configurations more likely to reject
  or alter a valid analysis for the wrong reason.
- Pairs with both the trap and the foil answered acceptably rose from 350 to 386.

The trade-off was sharpest in probability and evidence. There, cautious wording cut trap errors from 21 to 4
but raised foil alarms from 5 to 30.

## Statistical reasoning skill

[`skills/statistical-reasoning-audit/SKILL.md`](skills/statistical-reasoning-audit/SKILL.md) is a five-step
check, written from the errors the report observed:

1. Pin down the question being asked.
2. Test whether the missing information would change the answer.
3. Check the concern against the evidence, including facts that resolve it.
4. Change the analysis only for a specific problem the change fixes.
5. Verify the decisive calculation and that the final claim follows from it.

It is a standard skill file, so Claude Code and other skill-aware agents can load it directly. To benchmark a
model with it, add `--skill audit`. The skill text is then added to the system prompt before every task, and the
run gets its own leaderboard row with the skill named:

```bash
statbench run --model openai/gpt-5.6-luna --effort low --skill audit
```

**The skill improves results.** In the report's paired evaluation, three GPT configurations reran all 360 tasks
with the skill, scored by the same grader against the same answers without it:

| Configuration | Acceptable answers | Trap and foil both correct (naive / cautious) | Cautious foil false alarms |
|---|---|---|---|
| GPT-5.6 Luna (low) | 288 → 310 (80.0% → 86.1%) | 26 → 33 / 37 → 45 | 12 → 8 |
| GPT-5.6 Sol (high) | 330 → 338 (91.7% → 93.9%) | 43 → 45 / 52 → 55 | 5 → 3 |
| GPT-6.1 Sol (xhigh) | 342 → 347 (95.0% → 96.4%) | 53 → 54 / 52 → 55 | 4 → 3 |

All three got both the trap and the foil right in more families under each prompt. The gains were largest for
the weakest configuration: Luna fixed 36 answers and lost 14. The cost was small: median answers grew by about
20 words and numbers, and median solve time by two to four seconds. The skill was tested only on these GPT
configurations; its effect on other models is untested.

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

The report graded on a four-level scale: Right, Hedge (right but with unnecessary doubt), Half and Wrong. It
counted Right and Hedge as acceptable. statbench's 1 / 0.5 / 0 rubric is close but not identical, so
leaderboard numbers should not be compared one-for-one with the report's tables.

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
statbench run --model ... --skill path/to/SKILL.md             # any other skill file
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
