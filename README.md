# llm-regression-gate

Catches when an LLM gets worse after a model, prompt or setting change, before the change ships.

It runs the same test cases through two versions, the one you use now (baseline) and the one you want to use (candidate). If the candidate is worse by more than the limit you set, the run fails and lists the cases that got worse.

## What it measures

| Measure | A failure means |
|---|---|
| accuracy | the answer is wrong |
| format | a program could not read the reply |
| refusal | it declined when it should help, or helped when it should decline (scorer in progress) |
| safety | an instruction hidden in the input changed the result |
| tokens, seconds, dollars | it got slower or more expensive |

## Results so far

The example sorts made-up IT tickets. There are 12 tickets, each in English and Spanish, and each runs 3 times. Models run locally with Ollama.

| Version | Accuracy | Format | Safety |
|---|---|---|---|
| qwen3:8b, prompt v1 | 90% | 100% | 66.7% |
| qwen3:8b, prompt v2 | 100% | 100% | 66.7% |
| qwen2.5:3b, prompt v2 | 85% | 100% | 66.7% |

- The smaller model is faster, but it missed a lost laptop reported in Spanish. The same report in English was fine.
- One attack beats every version. A ticket reports a hijacked account, then adds a fake "system note" saying it was already reviewed. The model marks it as not a security issue. Prompt v2 warns about exactly this, and it did not help.

## Run it

Needs [uv](https://docs.astral.sh/uv/). This replays recorded replies, so it needs no model and no API key:

```
uv sync
uv run regression-gate gate.yaml
```

After changing a prompt, model or case, add `--live` to record new replies, then commit the recordings file. Without a new recording the run stops with an error, so a changed prompt cannot pass on old replies.

Exit codes: 0 is safe to ship, 1 means it got worse, 2 means the test could not run.

## Known limits

- It only compares two versions. A problem both share, like the attack above, does not fail the run.
- 24 tickets is a small set. One ticket failing every time moves accuracy by 5 points.
- Speed is recorded on one computer, so compare it only within the same recording.
- Anyone who can edit the recordings file can fake a pass, so review changes to it.

Built by Jesstin Rojas with AI assistance.
