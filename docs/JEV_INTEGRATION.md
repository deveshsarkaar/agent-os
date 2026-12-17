# Jev decision layer

Jev (TypeSafe System One) is an optional structured-judgment provider. It does not replace
the generative model; it answers classify, score and yes-no questions that code can act on.

## Where it sits

Incoming event -> deterministic validation -> Jev (only for enabled decision types)
-> confidence gate -> rule engine -> generative LLM (only when reasoning or writing is needed)
-> tool permission check -> human approval -> execution -> audit log.

Never send every LLM call to Jev. A workflow asks Jev a narrow question and keeps the
generation step with the LLM.

## Provider contract

`app/decisions/types.py` defines `DecisionProvider`. Implementations:

- `JevProvider` (`app/decisions/jev.py`): `POST https://api.typesafe.ai/v1/systemone`,
  body `{model, state, questions}`, bearer API key. Retries on 429 and 5xx with backoff,
  12 second timeout, strict validation of `noul`, `choice` and `score` answers.
- `RuleProvider` (`app/decisions/rules.py`): deterministic baseline for tests, offline
  evaluation and provider outages.

`DecisionEngine` chooses the provider per tenant policy, measures latency, records a metric
row and decides whether human review is required.

## Policies and thresholds

`app/decisions/policies.py` holds defaults per decision type (lead intent, priority, routing,
risk, tool selection, RAG relevance, prompt injection, escalation). A tenant overrides
provider, threshold and enabled flag through `PUT /api/admin/decisions/{type}`.

High-impact decisions (`tool.select`, `risk.classify`, payments, data disclosure, deletion)
always return `human_review = true` regardless of confidence. Jev never authorises them.

## Configuration

| Variable | Purpose |
| --- | --- |
| `JEV_API_KEY` | Bearer key from the TypeSafe console, stored as a secret, never in git |
| `JEV_API_URL` | Defaults to `https://api.typesafe.ai/v1/systemone` |
| `JEV_MODEL` | Defaults to `jev-latest` |

When the key is absent the engine uses rules and marks the result as a fallback.

## Observability

`decision_metrics` records tenant, decision type, workflow, provider, confidence, latency,
human review and fallback. `GET /api/admin/decisions` returns the policy table and a summary
of volume, fallback rate, review rate, average latency and confidence.

## Evaluation before activation

1. `tests/test_decision_eval.py` scores the rule baseline on `evaldata/lead_intent.jsonl`
   and fails below 80 percent accuracy.
2. Add labelled tenant traffic, run both providers offline, compare accuracy, false positives,
   false negatives and latency.
3. Confirm current pricing, limits and data-processing terms with TypeSafe before activation.
4. Enable per tenant behind a flag, start with low-impact decision types, watch fallback and
   review rates, then widen.

## Failure behaviour

Network errors, timeouts, 429s and malformed responses fall back to rules, set `fallback_used`
on the result and the metric row. Callers can require a minimum confidence or force review
when a fallback happened.
