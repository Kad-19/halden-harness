# Run guide (minimal steps)

Deadline for the interim: **Wed 16 Dec, 23:00 Amman time** (20:00 UTC).

## 0. One time: get the code on your laptop
Unzip `halden-harness.zip`. Open a terminal in that folder (it has README.md in it).
Check that Python works: `python --version` (or `python3 --version` on Mac/Linux). You need 3.10 or newer.

## 1. Register the endpoint (Sim Hours website, about 2 minutes)
1. Go to **My agents → Endpoints → New endpoint**.
2. Fill in **Name** `kad19-harness`, **Contract** `factory`, **Transport** `Relay`.
3. Sim Hours shows a **relay key** (`swrelay.v1....`) **once**. Copy it.
4. Copy `.env.example` to `.env`, then paste the key after `SIMHOURS_RELAY_KEY=`.
   If the connect block shows a relay URL other than `https://simhours.10academy.org/api/mcp/relay`,
   paste that URL after `SIMHOURS_RELAY_URL=`.

## 2. Start the harness (leave this window open)
```
python -m harness relay
```
You should see `Harness running over the relay`. Your model keys (`Gemini_Key`, and optionally
`OpenRouter_Key` and `Nvidia_Key`) are read from your environment. With no keys it still runs, using
the keyword reader.

## 3. Check it
1. On the endpoint page, press **Check health**, then **Check contract**.
2. Optional but recommended: start a practice run of **factory-contract-check**.
3. If anything is red, send me these three files: `data/harness.log`, `data/relay-items.jsonl` and
   `data/relay-tools.json`. They contain no keys (tokens are masked).

## 4. The ranked run
1. Open the Halden Trail assignment and start it **with your endpoint** (an endpoint/agent run, not
   the human Play page).
2. Watch the terminal. About 20 questions are asked, then `mark_build_complete`, then the shift (about
   20 minutes), then the change order (`report_change_live`).
3. To see progress in a second terminal: `python -m harness status`.
4. When the run closes, mark it as your submission in Sim Hours.

Before each new run, delete the `data` folder. Then go back to step 2.

## For the interview (follow one delivery)
`python -m harness status` lists every delivery with the version that served it. For one ticket:
1. Sim Hours sent `deliver` over the relay. You can see it in `data/relay-items.jsonl`.
2. `frontdoor.deliver` dedupes on request_id and picks the live version.
3. `Desk.handle_ticket` does these steps in order:
   - `helpdesk_get_ticket`
   - the reader produces facts
   - `payments_get_order`
   - `helpdesk_customer_returns`
   - `engine.decide`
   - a note, then refund, credit or approval, then the reply and the status
4. An approval comes back as an `approval.decided` webhook. The refund runs once, keyed `refund:<ticket>:<line>`.
5. Change order: it is parsed into policy 1.1.0 and checked by the gate, then the pointer swaps to it and `report_change_live` is called.

Everything the harness made for the run is in `data/products/<order_id>/`: the answers, the mold, the gate reports and the releases.
