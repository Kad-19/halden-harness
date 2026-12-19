# kad19 delivery harness (TRP2 Week 2)

A delivery harness for the Sim Hours **Factory contract v1**. It takes a client's order, asks the
client's people, writes a mold, has the product built, gates it with checks the product repository
does not hold, releases it, serves its live traffic with every delivery attributed to the version
that served it, and ships change orders with a blue-green switch.

It has built two products:

| Product | Client | Kind | Product repository |
|---|---|---|---|
| Returns desk | Halden Trail (interim) | fixed pipeline, `app/` in this repository | policy versions committed to `data/products/<order>/` during the run (not kept, see CLAIMS.md) |
| Box desk | Larkspur Pantry (Friday) | new-client pipeline, code written by the builder | `larkspur-box-desk` repository (pushed from `data/products/larkspur-order-1/`) |

Standard-library Python 3.10+ only; nothing to `pip install`.

## Start it

1. Register a relay endpoint in Sim Hours (My agents → Endpoints → New endpoint, contract `factory`,
   transport `Relay`) and copy the relay key it shows once.
2. `cp .env.example .env` and paste the key after `SIMHOURS_RELAY_KEY=`.
   Model keys are read from the environment: `Gemini_Key`, and optionally `OpenRouter_Key`, `Nvidia_Key`.
3. `python -m harness relay` and leave it running. `python -m harness status` prints orders,
   deliveries (with the serving version) and the ledger.
4. Start the scenario run with the endpoint. For a client the harness has no product kind for, it
   stops at two hand-off points for the builder: `data/products/<order>/discovery/questions.json`
   (then `ROUND1_DONE`, optional `questions-2.json`) and `BUILD_READY` (`{"kind", "version"}`) once
   `mold.json`, `policy-<version>.json` and `app.py` are written. During a shift a fix or a change the
   parser could not ship goes in as `HOTFIX_READY` (`{"version", "reprocess", "change_order"}`).
5. After a run: `python tools/export_records.py <label>` writes `ledger/`, `deliveries/`,
   `conversations/` and `releases/` from `data/harness.sqlite`.

Checks: `python -m harness checks` (Halden examiner), `python -m tests.test_e2e` (Halden end to end
against a local fake), `python -m tests.mutants` (Halden planted bugs),
`python tools/box_mutants.py data/products/larkspur-order-1 2.0.0 v1` (box desk planted bugs).

## Registered coding harnesses and models

`describe` reports them; they are:

* **claude-code** with **claude-opus-5-5** (Anthropic): the new-client builder. It wrote the
  question plans, the Larkspur mold, `app.py`, the policy versions, the fixes and the 1.1.0 change.
  It ran in a Claude Code session driven by the harness's hand-off files. Its token use is not
  metered by the harness (see CLAIMS.md).
* **returns-desk-builder**: fixed harness code for the Halden Trail returns desk (`app/`).
* **gemini-3.5-flash-lite** (Google, free tier), then **google/gemma-4-31b-it:free** (OpenRouter),
  then **qwen/qwen4-35b-a3b** (NVIDIA): read customer text into facts at run time. A keyword reader
  runs on every ticket and decides alone when every model is rate-limited.

## Layout

| Path | What |
|---|---|
| `harness/frontdoor.py` | contract tools, order pipelines, deliver with request-id de-duplication, webhooks, hotfix and change hand-offs, blue-green switch |
| `harness/newclient.py` | new-client stages: discovery reads, asking, code snapshots per version, examiner loading, product commits |
| `harness/relay.py` | relay transport |
| `harness/discovery.py`, `harness/gate.py`, `app/` | Halden Trail returns desk (interim) |
| `examiner/larkspur-box-desk/check.py` | held-out checks for the box desk (not in the product repository) |
| `examiner/records/` | planted-bug results for the box desk |
| `checks/`, `tests/` | Halden examiner, fake Sim Hours, end-to-end test, planted bugs |
| `tools/` | record export, debrief-to-records, practice-copy and ask helpers, box desk planted bugs |
| `ledger/`, `deliveries/`, `conversations/`, `releases/` | run records (see RESULTS.md) |
| `sim-hours/` | Sim Hours debriefs of the submitted runs, as downloaded |
| `DESIGN.md`, `RELEASES.md`, `RESULTS.md`, `CLAIMS.md` | the write-ups |

## Credits and what is mine

All code in this repository and in the box desk repository was written for this assignment, with
Claude Code (claude-opus-5-5) as the coding agent working under my direction. No third-party source
code is copied. The harness implements published specifications: MCP Streamable HTTP (JSON-RPC 2.0)
and the Sim Hours Factory contract v1 and relay transport as described in the TRP2 Week 2 brief.
Halden Trail's rules and worked examples come from the brief; Larkspur Pantry's rules come from the
logged conversations.

What is mine (Kidus): the choice of transport and model providers (free tiers only), the endpoint
registration and key handling, the decision to keep a deterministic rule engine with the model
reading text only, approval of every outside-facing step, and which runs are submitted. What the
coding agent did: wrote the harness, the examiner and the box desk code, ran the shifts, and wrote
the records and these documents, which I reviewed.
