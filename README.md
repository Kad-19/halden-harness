# Halden Trail delivery harness (TRP2 Week 2)

A delivery harness for the Sim Hours **Factory contract v1**. It takes Halden Trail's order for a
returns desk, asks the client's people, writes a mold, builds and gates a policy version, releases
the desk, serves the shift's tickets, and ships the mid-shift change order with a blue-green switch.

Standard-library Python 3.10+ only: there is nothing to `pip install`.

## How a delivery travels

```
Sim Hours ──relay──> harness/relay.py ──> harness/frontdoor.py ──> live Desk version (app/desk.py)
                                             │ dedupe request_id       │ helpdesk_get_ticket
                                             │ records served_by       │ app/extract.py   (model reads the text: facts only)
                                             │                         │ app/engine.py    (code decides: R1-R12, amounts)
                                             │                         │ payments_* / teamchat_* / helpdesk_* (idempotency keys)
                                             ▼
                                   answer {status, served_by_version, summary}
approval.decided ──relay webhook──> Desk.handle_webhook ──> refund once (key refund:<ticket>:<line>)
```

| Part | File | What it does |
|---|---|---|
| Front door | `harness/frontdoor.py` | `describe`, `submit_order`, `order_status`, `deliver`, webhooks |
| Relay transport | `harness/relay.py` | inbox_next → ack → handle → reply; logs every item to `data/relay-items.jsonl` |
| Discovery | `harness/discovery.py` | `view`, policy pages, 19 fixed questions to Rosa/Tomás/Ivy/Sam, mold |
| Mold | `data/products/<id>/mold.json` | what the product does, policy values with their source, defaults marked |
| Engine | `app/engine.py` | pure decision code for R1–R12 |
| Reader | `app/extract.py` | customer text → facts (Gemini, then OpenRouter, then NVIDIA, else keywords) |
| Desk | `app/desk.py` | carries a decision out on the live services, once |
| Policy versions | `app/policy.py` | v1 values; `parse_change` turns a change order into the next version |
| Examiner checks | `checks/` | held-out cases from the brief (E1–E10, edges, change); the gate runs them |
| Gate | `harness/gate.py` | a version ships only if the checks pass |
| Ledger | `data/harness.sqlite` | stage runs, model calls (tokens), deliveries and which version served them |
| Product repo | `data/products/<id>/.git` | each released version is a commit; its sha goes into the release record |

### Design decisions
* **Code decides, the model reads.** Day counting, amounts, caps and approvals are code. A model
  only turns the customer's message into facts. Amounts never come from customer text.
* **Safety flags are OR'd.** Injury, legal threat and dispute flags are true if either the model or
  the keyword reader sees them, so a model miss cannot skip a hand-off.
* **Exactly once.** Every write carries an idempotency key built from ticket and line. Handled
  tickets, request ids, approval ids and webhook ids are stored, so repeats change nothing.
* **Outages.** World calls retry 503s with backoff. A ticket that still fails is answered
  `deferred` and retried in the background.
* **Blue-green.** A change builds a new policy version, gates it, starts it beside the live one,
  checks health, then swaps one pointer under a lock. A request in flight finishes on the version it
  started on.

## Results from real runs (offline)

* `python -m harness checks`: 17/17 v1 cases and 5/5 change cases pass.
* `python -m tests.mutants`: 9 of 9 planted engine bugs are caught by the checks.
* `python -m tests.test_e2e`: all checks pass. This drives the real harness through the relay loop
  against `tests/fake_simhours.py`, a local stand-in with the brief's ten examples, a help-desk
  outage, a duplicate approval event, an injected instruction, the change order and re-sent tickets.
  The fake is my own guess at the service shapes; the real tool schemas are read at run time and
  saved to `data/products/<id>/world-tools.json`.

## Credits and what is mine

All code in this repository was written for this assignment. No third-party source code is copied.
It implements published specifications: MCP Streamable HTTP (JSON-RPC 2.0) and the Sim Hours
Factory contract v1 / relay transport, as described in the TRP2 Week 2 brief. The policy rules and
worked examples come from the brief.

## Known gaps (for Friday)
* No HTTPS transport and no Standard Webhooks signature checking (the relay is unsigned).
* The stage loop is fixed code. There are no coding agents writing a new app per client, and no
  per-stage model routing.
* Change-order parsing is pattern-based. A change the patterns don't cover fails the gate's parse
  check and is shipped only for the parts that did parse.
* The examiner checks sit in the same repository. They should live where builders can't read them.
