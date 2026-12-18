# Same score, different failures: Bienenelfe-Mini BF16 smoke test

Two public BF16 snapshots from the [same Bienenelfe-Mini RL run](https://huggingface.co/Aleph-Alpha/Bienenelfe-Mini) each passed **22 of 32** synthetic inference checks. The later snapshot passed one long lookup the earlier snapshot missed, but it also failed one literal copy the earlier snapshot passed. Both changes repeated. An aggregate-only check would have missed both.

| Case group | RL step 1000 | RL step 2000 |
|---|---:|---:|
| Literal copy | 7/8 | 6/8 |
| Structured JSON | 8/8 | 8/8 |
| Exact-answer arithmetic | 0/8 | 0/8 |
| Short lookup | 4/4 | 4/4 |
| Long lookup | 3/4 | 4/4 |

- `copy-02`: pass → fail.
- `lookup-03-long`: fail → pass.
- 30 case statuses unchanged. No API errors, missing cases, or unmatched fixture fingerprints across either paired comparison. Within each configuration, the two repeats had identical per-case statuses.

## Reproduction settings

- Model revision for `rl-step1000-bf16`: [356e6ea1b9d708828bbf636a0546b23fa86ab0b3](https://huggingface.co/Aleph-Alpha/Bienenelfe-Mini/tree/356e6ea1b9d708828bbf636a0546b23fa86ab0b3).
- Model revision for `rl-step2000-bf16`: [50bf0e920e5d51d3b10271a9c9a91c3381ac1e09](https://huggingface.co/Aleph-Alpha/Bienenelfe-Mini/tree/50bf0e920e5d51d3b10271a9c9a91c3381ac1e09).
- Official image: `ghcr.io/aleph-alpha/aleph-alpha-inference@sha256:98f885749ca8c444a8ba60539e2d1d3fd0c50c24e949431d1708b0f2cc336b0d` (packaged vLLM 0.35.0).
- Serve each snapshot separately with `--dtype bfloat16 --reasoning-parser bienenelfe1 --generation-config vllm --max-model-len 4096 --max-num-seqs 1 --gpu-memory-utilization 0.42 --enforce-eager`. Use one Blackwell GPU, one request at a time, two runs per snapshot.
- Pin the [runner and fixture](https://github.com/jacklarmer/splay-inference-smoke-test/tree/397e8ebdb8b8b84009582c371bfa2c371f6eab79) at `397e8ebdb8b8b84009582c371bfa2c371f6eab79`. Fixture file SHA-256: `3f25d4e5bba5d63873cb93ceb10b00c66398684d4d82ede71dd650e0b49ddae6`.
- For this run, the runner’s chat request included `"chat_template_kwargs": {"enable_thinking": false}`. The runner treated a finish reason other than `stop`, or nonempty `reasoning` or `reasoning_content` in the response message, as an API error before scoring. All other scoring was unchanged. Use temperature 0, non-streaming, 128 max output tokens, and a 20-second socket timeout. Compare corresponding runs with `compare_reports.py --strict --json BASELINE CANDIDATE`. A scoring failure is a valid report, not a reason to skip the second repeat.

This is an exact-output smoke test on a small public fixture, not a general model or arithmetic capability ranking. All eight arithmetic cases returned a text mismatch under this configuration; this test does not distinguish wrong arithmetic from extra formatting or explanation. This comparison changes checkpoint, not quantization. No speed or memory-performance claim is made.
