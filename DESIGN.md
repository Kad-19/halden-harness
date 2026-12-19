# Design

The harness takes an order from a client over the Sim Hours Factory contract v1, finds out what the
client's people know, has a product built, checks it, releases it, carries its live traffic, and
ships change orders without stopping traffic. It runs on one machine and reaches Sim Hours over the
relay transport, so it needs no public address.

## Front door

`harness/relay.py` connects out to the relay (`endpoint_inbox_next`, `endpoint_inbox_ack`,
`endpoint_reply`) with three workers and logs every item, tokens masked, to `data/relay-items.jsonl`.
`harness/frontdoor.py` serves the four contract tools:

* `describe`: name, version, registered coding harnesses and models (the health check).
* `submit_order`: answers at once and runs the order in a background thread. The same `order_id`
  twice is one order. A `new_product` order for Halden Trail goes to the fixed returns-desk pipeline;
  any other client goes to the new-client pipeline (`harness/newclient.py`). A `change` order goes to
  the product's own change path.
* `order_status`: state, stage and note, read from the stored order.
* `deliver`: de-duplicates on `request_id` (stored answers, plus an in-flight map so a repeat that
  arrives while the first is running waits for the same result), then hands the request to the live
  version under a lock and records which version served it. A request that fails on a service outage
  is answered `deferred` and retried in the background.

Webhooks (`approval.decided`, `refund.settled`) come over the same relay, are de-duplicated on the
webhook id, and go to the live version.

## Discovery and the mold

For a new client the harness reads `view` (brief, people, phase, limits), the world's tool schemas
(practice and live token), and every policy page, and saves them in the product's `discovery/`. It
then stops at a hand-off point and waits for the builder to write `questions.json` from what was
read. The harness asks every question with `ask_person`, logs question, answer and reason to
`discovery/conversation.jsonl`, and stops again so the builder can add follow-ups
(`questions-2.json`, or `tools/ask.py` for single questions, logged the same way) within the 60
allowed. The builder then writes `mold.json`: what the product does, each rule with the
conversation key it came from, every default marked with why it was chosen, and the design decisions
with their reasons. `policy-<version>.json` holds the values a version runs with and the source of
each.

## Stages and routing

| Stage | Who runs it | Why |
|---|---|---|
| discover.view / pages / ask | harness code | fixed and cheap; every call is logged |
| discover.plan, follow-ups | Claude Code (claude-opus-5-5) | writing good questions needs reading the brief and the tools |
| build.mold, build.code | Claude Code (claude-opus-5-5) | the product is new code for a client the harness has not met |
| gate | examiner (harness code) | deterministic, outside the product repository |
| deploy, release, switch | harness code | must be exact and repeatable |
| serve: read customer text | gemini-3.5-flash-lite, then OpenRouter, then NVIDIA, then keywords | free tier; facts only, never amounts or actions |
| serve: decide and act | product code (`decide`) | rules, dates and money must be exact and the same on a repeat |

A model only turns a customer's message into facts. The help desk's own ticket category wins over
the model's reading. Safety flags are OR'd with a keyword reader, so a model miss cannot skip a
hand-off, and when every model is rate-limited the keyword reader decides alone. Routing changes and
their measured effect are in `RESULTS.md`.

## Where the checks live

The examiner is `examiner/<kind>/check.py` in the harness repository. The product repository the
builder writes (`data/products/<order>/`, pushed as its own repository) does not contain it, and the
product's code is loaded by the gate, never the other way round. Each case names the rule it covers
(L1 to L9 and the change rules C1 to C3) and runs twice; a case whose two answers differ fails.
`tests/mutants.py` (Halden) and `tools/box_mutants.py` (Larkspur) plant bugs and record which checks
catch them. **Known gap:** in this submission the builder and the examiner were the same agent
(Claude Code in one session), so the separation is by repository and load direction, not by who
wrote them. `CLAIMS.md` says so.

## Deployment and the traffic channel

A release is a commit in the product repository. Before a version serves, the harness copies the
product's code at that commit to `.versions/<version>/` and imports it from there, so each live
version runs its own code, and an edit to the working tree cannot change a version that is serving.
Every version shares the run's durable store (`data/harness.sqlite`), which holds handled tickets,
request ids, approvals, money sent per ticket and webhook ids, so a switch never forgets what an
earlier version already did.

Every side effect carries an idempotency key built from the ticket (and order, amount and version
where a decision can be corrected). A retry after a service brownout uses a suffixed key, because the
services replay a cached error for a reused key.

## How a change goes live

1. `submit_order` with `kind: change`: the live version's `parse_change` maps each sentence of the
   change text to policy fields and returns the sentences it could not map.
2. The examiner runs the change cases (`which = v2`) on the new policy. If every sentence parsed and
   the gate passes, the harness commits, starts the new version beside the old one, checks its
   health, swaps one pointer under a lock and calls `report_change_live`. A request already running
   finishes on the version it started on.
3. If a sentence did not parse, or the gate fails, the old version keeps serving and the change goes
   to the builder: it writes the new code and policy, the harness gates them again and switches the
   same way (`HOTFIX_READY` with `change_order`), then calls `report_change_live`.

The same hand-off carries fixes found during a shift: a fix is gated, committed and switched in
blue-green, and the tickets it should correct are decided again by the new version, with top-ups
instead of second payments (`bt-money` and the order's refunded and credited amounts).
