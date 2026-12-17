# SPLAY Local Inference Smoke Test

A small, synthetic regression check for local text models. The intended question is: **Did this model conversion, quantization, or serving change break a behavior that previously worked?** It is not a model-quality leaderboard, training data, or a replacement for workload-specific evaluations.

## What is included

32 prompts with deterministic answer keys: eight exact literal copies (including non-ASCII), eight structured JSON responses, eight basic arithmetic controls, and four synthetic record lookups in both short and long contexts. The long prompts reuse the same lookup question and answer, add distractors, and place the target at four different positions. They are only a few thousand characters each; token length depends on the tokenizer.

`data/test.jsonl` contains the `test` split. Each row has an ID, an evaluation group, an optional paired lookup ID, a prompt, its expected output, and a scoring rule.

## Run it locally

With Python 3.9+ and an OpenAI-compatible server already running:

```bash
python3 run_smoke.py --model YOUR_LOCAL_MODEL \
  --endpoint http://127.0.0.1:8000/v1/chat/completions \
  --report smoke-report.json
```

The runner sends the 32 synthetic prompts one at a time with temperature zero and non-streaming responses. It applies the scoring rules below, reports each case as pass, fail, or API error, and shows the four short/long pairs. A report contains case IDs, categories, status codes, and fingerprints of the public fixture definitions, not raw prompts, answers, model responses, credentials, or server/model identifiers. Use only synthetic or public fixtures: fingerprints are not a way to keep private prompts or answers secret. Record model and engine versions separately when comparing runs.

The endpoint must be loopback; the runner does not use proxies, follow redirects, or retry. If the local server requires authentication, supply its key through the `SPLAY_SMOKE_API_KEY` environment variable. If you omit `--report`, JSON goes to standard output. Exit codes: 0 for all passes, 1 for scoring failures only, and 2 if any request or setup errors occurred. This is a functional check, not a latency or throughput measurement. Run the local mock-server tests with `python3 test_run_smoke.py`.

The same fixtures are available on [Hugging Face](https://huggingface.co/datasets/jacklarmer/splay-inference-smoke-test).

## Compare two reports offline

```bash
python3 compare_reports.py baseline.json candidate.json --strict
```

A regression is a pass that became a fail; an improvement is the reverse. API errors are reported separately even if both requests errored. New, missing, reclassified, or known-changed cases are noncomparable. Add `--json` for a machine-readable summary.

The runner records a per-case `definition_sha256` fingerprint of the prompt, expected output, scoring rule, and case identity (ID, group, and lookup pair). Reordering row fields or changing unused metadata does not change the fingerprint. For JSON answers, object key order and formatting do not matter; values, types, and array order do. A mismatch is noncomparable, not a model regression.

Use `--strict` in CI: a missing fingerprint on either side is also noncomparable. Omit `--strict` for older reports. The comparison falls back to matching IDs and groups when a fingerprint is absent, warns that those definitions could not be verified, and assumes both reports used the **same fixture revision**.

Exit codes: **0** no scoring regressions, API errors, or noncomparable cases; **1** at least one scoring regression and no API errors or noncomparable cases; **2** an invalid report, API error, or noncomparable case. The tool makes no network calls and does not compare latency, throughput, or model quality. Run the comparator tests with `python3 test_compare_reports.py`.

## How to compare runs

1. Run the same raw prompts through two configurations of the same model revision. Keep the chat template, generation limit, sampling settings, and concurrency fixed. Use greedy decoding if both engines support it and record any unavoidable differences.
2. Score `exact_text` by trimming outer whitespace and comparing exactly. Do not strip markup or normalize Unicode silently. For `json_object`, parse the output, reject duplicate keys or surrounding prose, then compare key set, value type, and value for each field. In particular, boolean true is not interchangeable with integer 1.
3. Report accuracy per group and list changed example IDs. Report short-to-long changes on the four paired lookups separately. A score of 32/32 does not imply the conversion is generally faithful.
4. For performance runs, use a fixed concurrency, document warm-up separately, and repeat the run. Report time to first generated token, output tokens per second after the first token, actual prompt/output token counts, and peak GPU memory. With streaming, time to first token may be approximated by time to the first nonempty content chunk; say so when applicable. Report medians and repeat count, and do not blend cold starts with warm traffic. Compare like-for-like tokenizers and report whether the GPU was shared.

## Provenance and limits

The prompts and answers are synthetic. No user messages, customer data, work files, or model weights are included. Answers were validated for format, uniqueness, arithmetic construction, and short/long pairing. This release contains **no measured model results**. The public answer keys and small size make the suite unsuitable for ranking models or general claims about reasoning and long-context ability.
