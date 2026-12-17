# SPLAY Local Inference Smoke Test

A small, synthetic regression check for local text models. The intended question is: **Did this model conversion, quantization, or serving change break a behavior that previously worked?** It is not a model-quality leaderboard, training data, or a replacement for workload-specific evaluations.

## What is included

32 prompts with deterministic answer keys: eight exact literal copies (including non-ASCII), eight structured JSON responses, eight basic arithmetic controls, and four synthetic record lookups in both short and long contexts. The long prompts reuse the same lookup question and answer, add distractors, and place the target at four different positions. They are only a few thousand characters each; token length depends on the tokenizer.

`data/test.jsonl` contains the `test` split. Each row has an ID, an evaluation group, an optional paired lookup ID, a prompt, its expected output, and a scoring rule.

## How to compare runs

1. Run the same raw prompts through two configurations of the same model revision. Keep the chat template, generation limit, sampling settings, and concurrency fixed. Use greedy decoding if both engines support it and record any unavoidable differences.
2. Score `exact_text` by trimming outer whitespace and comparing exactly. Do not strip markup or normalize Unicode silently. For `json_object`, parse the output, reject duplicate keys or surrounding prose, then compare key set, value type, and value for each field. In particular, boolean true is not interchangeable with integer 1.
3. Report accuracy per group and list changed example IDs. Report short-to-long changes on the four paired lookups separately. A score of 32/32 does not imply the conversion is generally faithful.
4. For performance runs, use a fixed concurrency, document warm-up separately, and repeat the run. Report time to first generated token, output tokens per second after the first token, actual prompt/output token counts, and peak GPU memory. With streaming, time to first token may be approximated by time to the first nonempty content chunk; say so when applicable. Report medians and repeat count, and do not blend cold starts with warm traffic. Compare like-for-like tokenizers and report whether the GPU was shared.

## Provenance and limits

The prompts and answers are synthetic. No user messages, customer data, work files, or model weights are included. Answers were validated for format, uniqueness, arithmetic construction, and short/long pairing. This release contains **no measured model results**. The public answer keys and small size make the suite unsuitable for ranking models or general claims about reasoning and long-context ability.
