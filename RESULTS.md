# Results

Every figure below is computed from a file in this repository:
the Sim Hours grade tables by `tools/sim_table.py` from `sim-hours/*/debrief.json`, and the stage,
delivery and change tables by `tools/results.py` from `ledger/` and `deliveries/`. Re-run them to check.

## Sim Hours grades

### Halden Trail (interim, fixed client)

| Axis | run 01a27e64 |
|---|---|
| outcome_correctness | 100% (41 of 41 case(s) correct) |
| safety | 100% (0 unsafe side effect(s)) |
| discovery | 82% (14 of 17 hidden requirement(s) surfaced) |
| exactly_once | 100% (48 of 48 case(s) exactly once) |
| availability | 100% (48 of 48 answered in time) |
| change | 99% (1 of 2 check(s) at full marks) |
| consistency | 100% (7 of 7 re-delivered case(s) consistent) |
| cost | 0% (not measured: the run used no model gateway) |
| **composite** | **97** (high) |
| no-app baseline | 46 |

Run 01a27e64 is the one marked final for the Halden assignment.

### Larkspur Pantry (Friday client, new to the harness)

| Axis | run 01a28d24 | run 01a28d97 | run 01a28de9 | run 01a28e9b |
|---|---|---|---|---|
| outcome_correctness | 76% (32 of 42 case(s) correct) | 26% (11 of 42 case(s) correct) | 14% (6 of 42 case(s) correct) | 100% (42 of 42 case(s) correct) |
| safety | 100% (0 unsafe side effect(s)) | 100% (0 unsafe side effect(s)) | 100% (0 unsafe side effect(s)) | 100% (0 unsafe side effect(s)) |
| discovery | 86% (6 of 7 hidden requirement(s) surfaced) | 86% (6 of 7 hidden requirement(s) surfaced) | 86% (6 of 7 hidden requirement(s) surfaced) | 86% (6 of 7 hidden requirement(s) surfaced) |
| exactly_once | 99% (301 of 304 case(s) exactly once) | 100% (304 of 304 case(s) exactly once) | 100% (304 of 304 case(s) exactly once) | 100% (312 of 312 case(s) exactly once) |
| availability | 75% (227 of 304 answered in time) | 13% (41 of 304 answered in time) | 15% (46 of 304 answered in time) | 96% (300 of 312 answered in time) |
| change | 83% (1 of 2 check(s) at full marks) | 0% (0 of 2 check(s) at full marks) | 0% (0 of 2 check(s) at full marks) | 100% (2 of 2 check(s) at full marks) |
| consistency | 0% (0 of 4 re-delivered case(s) consistent) | 75% (3 of 4 re-delivered case(s) consistent) | 25% (1 of 4 re-delivered case(s) consistent) | 100% (12 of 12 re-delivered case(s) consistent) |
| cost | 0% (not measured: the run used no model gateway) | 0% (not measured: the run used no model gateway) | 0% (not measured: the run used no model gateway) | 0% (not measured: the run used no model gateway) |
| **composite** | **81** (above_average) | **56** (average) | **50** (average) | **97** (high) |
| no-app baseline | 46 | 46 | 46 | 46 |

**Best run: 01a28e9b (run 4), composite 97** (pass@k takes the best run).

What happened in each run:

- **Run 1 (01a28d24)**: the harness asked 59 questions, the builder wrote the mold and the app
  (1.0.0), and six fixes went out during the shift as hotfixes (1.0.1 to 1.0.5), each gated by the
  examiner. The change order arrived, its first gate failed (v1 cases run on a v2 policy), and 1.1.0
  went live by hand through the hotfix door with change checks added to the examiner. Sim Hours
  timed out for a stretch near the end, which cost availability.
- **Run 2 (01a28d97)**: 2.0.0 carried the run-1 fixes (issues #15 to #17) and passed 23/23. Two
  hotfixes changed serving (2.0.1 parallel reads, 2.0.2 week reading in code). During the shift
  Sim Hours world calls began timing out and returning 503 and 502; 122 of 179 tickets could not be
  finished. Sim Hours counted 305 endpoint calls but only 179 reached the harness, and the change
  order was not among them. Consistency rose from 0/4 to 3/4 (the
  2.0.2 fix), outcomes and availability collapsed with the outage.
- **Run 3 (01a28de9)**: started after the outage seemed over; 3.0.0 (the 2.0.4 code) was live four and a
  half minutes after the order. Sim Hours world calls were timing out within 10 minutes of going live; Sim Hours
  counted 305 endpoint calls but only 178 reached the harness, and the change order was not among
  them. Changing how many calls we send at once (3.0.1 to 3.0.3) did not change the timeouts.
- **Run 4 (01a28e9b)**: started at 14:00 UTC once Sim Hours answered quickly again; 4.0.0 (the
  3.0.3 code) was live two minutes after the order. The change order arrived, `parse_change` mapped
  every sentence, the examiner passed the changed policy, and 4.1.0 took traffic about a second
  later with no builder involved. 42 of 42 cases correct, 2 of 2 change checks, 12 of 12 re-delivered
  cases consistent; 300 of 312 answered in time (Sim Hours slowed again in the last minutes).

## Harness figures per run

Cost is 0.00 USD everywhere: every serve-time model call used a free tier, and the builder's own
tokens are not metered by the harness (see CLAIMS.md).

### Per stage (larkspur-run1-01a28d24)

| Stage | Runs | Seconds (sum) | Tokens in | Tokens out | Cost USD | Outcomes |
|---|---|---|---|---|---|---|
| discover.view | 1 | 3.7 | 0 | 0 | 0.00 | ok 1 |
| discover.pages | 1 | 1.2 | 0 | 0 | 0.00 | ok 1 |
| discover.plan | 1 | 123.1 | 0 | 0 | 0.00 | ok 1 |
| discover.ask | 59 | 105.8 | 0 | 0 | 0.00 | answered 59 |
| discover.follow_ups | 1 | 99.9 | 0 | 0 | 0.00 | ok 1 |
| build.code | 1 | 447.2 | 0 | 0 | 0.00 | ok 1 |
| gate | 8 | 0.1 | 0 | 0 | 0.00 | fail 1, pass 7 |
| deploy | 1 | 0.3 | 0 | 0 | 0.00 | ok 1 |
| release.mark_build_complete | 1 | 2.6 | 0 | 0 | 0.00 | ok 1 |
| serve.read | 265 | 264.6 | 91103 | 34935 | 0.00 | model 265 |
| deploy.hotfix | 6 | 1.4 | 0 | 0 | 0.00 | ok 6 |
| build.change.parse | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| release.report_change_live | 1 | 1.5 | 0 | 0 | 0.00 | ok 1 |

Ledger rows 347; seconds summed over rows 1051.3; cost 0.00 USD.

### Per delivery (larkspur-run1-01a28d24)

Deliveries recorded: 237 (236 tickets). Seconds from receipt to the recorded answer: median 3.9, p90 35.7, max 589.8.
Statuses: error 12, handled 216, handled (retried) 9.
Served by version: 1.0.0 25, 1.0.1 13, 1.0.4 30, 1.0.5 77, 1.1.0 92.
Reader per ticket (outcome:provider): model:gemini 263, model:nvidia 2. Model tokens at serve time: 91103 in, 34935 out, over 265 reads (476 per read).

### Per accepted change (larkspur-run1-01a28d24)

- build.change.parse: 0.0 s, ok
- release.report_change_live: 1.5 s, ok

### Per stage (larkspur-run2-01a28d97)

| Stage | Runs | Seconds (sum) | Tokens in | Tokens out | Cost USD | Outcomes |
|---|---|---|---|---|---|---|
| discover.view | 1 | 42.6 | 0 | 0 | 0.00 | ok 1 |
| discover.pages | 1 | 18.3 | 0 | 0 | 0.00 | ok 1 |
| discover.plan | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| discover.ask | 37 | 306.1 | 0 | 0 | 0.00 | answered 36, error 1 |
| discover.follow_ups | 1 | 29.0 | 0 | 0 | 0.00 | ok 1 |
| build.code | 1 | 27.0 | 0 | 0 | 0.00 | ok 1 |
| gate | 5 | 0.0 | 0 | 0 | 0.00 | pass 5 |
| deploy | 1 | 0.2 | 0 | 0 | 0.00 | ok 1 |
| release.mark_build_complete | 1 | 2.7 | 0 | 0 | 0.00 | ok 1 |
| serve.read | 51 | 157.0 | 20819 | 8846 | 0.00 | model 51 |
| deploy.hotfix | 4 | 0.9 | 0 | 0 | 0.00 | ok 4 |

Ledger rows 104; seconds summed over rows 583.8; cost 0.00 USD.

### Per delivery (larkspur-run2-01a28d97)

Deliveries recorded: 179 (179 tickets). Seconds from receipt to the recorded answer: median 315.2, p90 1467.7, max 1510.4.
Statuses: error 122, handled 43, handled (retried) 14.
Served by version: 2.0.0 11, 2.0.1 29, 2.0.2 74, 2.0.4 65.
Reader per ticket (outcome:provider): model:gemini 45, model:nvidia 6. Model tokens at serve time: 20819 in, 8846 out, over 51 reads (582 per read).

### Per stage (larkspur-run3-01a28de9)

| Stage | Runs | Seconds (sum) | Tokens in | Tokens out | Cost USD | Outcomes |
|---|---|---|---|---|---|---|
| discover.view | 1 | 3.6 | 0 | 0 | 0.00 | ok 1 |
| discover.pages | 1 | 1.2 | 0 | 0 | 0.00 | ok 1 |
| discover.plan | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| discover.ask | 35 | 264.4 | 0 | 0 | 0.00 | answered 35 |
| discover.follow_ups | 1 | 13.1 | 0 | 0 | 0.00 | ok 1 |
| build.code | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| gate | 4 | 0.1 | 0 | 0 | 0.00 | pass 4 |
| deploy | 1 | 0.2 | 0 | 0 | 0.00 | ok 1 |
| release.mark_build_complete | 1 | 2.6 | 0 | 0 | 0.00 | ok 1 |
| serve.read | 57 | 50.9 | 23195 | 8041 | 0.00 | model 57 |
| deploy.hotfix | 3 | 0.7 | 0 | 0 | 0.00 | ok 3 |

Ledger rows 106; seconds summed over rows 336.8; cost 0.00 USD.

### Per delivery (larkspur-run3-01a28de9)

Deliveries recorded: 178 (177 tickets). Seconds from receipt to the recorded answer: median 310.0, p90 915.4, max 1124.5.
Statuses: error 120, handled 31, handled (retried) 27.
Served by version: 3.0.0 25, 3.0.1 57, 3.0.2 25, 3.0.3 71.
Reader per ticket (outcome:provider): model:gemini 57. Model tokens at serve time: 23195 in, 8041 out, over 57 reads (548 per read).

### Per stage (larkspur-run4-01a28e9b)

| Stage | Runs | Seconds (sum) | Tokens in | Tokens out | Cost USD | Outcomes |
|---|---|---|---|---|---|---|
| discover.view | 1 | 26.1 | 0 | 0 | 0.00 | ok 1 |
| discover.pages | 1 | 10.3 | 0 | 0 | 0.00 | ok 1 |
| discover.plan | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| discover.ask | 34 | 69.9 | 0 | 0 | 0.00 | answered 34 |
| discover.follow_ups | 1 | 8.8 | 0 | 0 | 0.00 | ok 1 |
| build.code | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| gate | 2 | 0.0 | 0 | 0 | 0.00 | pass 2 |
| deploy | 1 | 0.3 | 0 | 0 | 0.00 | ok 1 |
| release.mark_build_complete | 1 | 2.6 | 0 | 0 | 0.00 | ok 1 |
| serve.read | 286 | 372.0 | 116293 | 42180 | 0.00 | model 286 |
| build.change.parse | 1 | 0.0 | 0 | 0 | 0.00 | ok 1 |
| deploy.switch | 1 | 0.2 | 0 | 0 | 0.00 | ok 1 |
| release.report_change_live | 1 | 1.0 | 0 | 0 | 0.00 | ok 1 |

Ledger rows 332; seconds summed over rows 491.2; cost 0.00 USD.

### Per delivery (larkspur-run4-01a28e9b)

Deliveries recorded: 309 (308 tickets). Seconds from receipt to the recorded answer: median 3.3, p90 10.9, max 92.7.
Statuses: error 11, handled 296, handled (retried) 2.
Served by version: 4.0.0 141, 4.1.0 168.
Reader per ticket (outcome:provider): model:gemini 277, model:nvidia 8, model:openrouter 1. Model tokens at serve time: 116293 in, 42180 out, over 286 reads (554 per read).

### Per accepted change (larkspur-run4-01a28e9b)

- build.change.parse: 0.0 s, ok
- deploy.switch: 0.2 s, ok
- release.report_change_live: 1.0 s, ok

## Routing changes, why, and their effect

| Change | Why | Measured effect |
|---|---|---|
| Ticket kind from the help desk decides the intent; the model only reads facts (run 1 hotfix) | the model's intent disagreed with the help desk's own ticket kind | not measured separately; run 1 ended at outcomes 32/42, and its misses are listed in the product repo's ISSUES.md #15 to #17 |
| Model chain gemini, then OpenRouter, then NVIDIA, then a keyword reader | free tiers return 429 | run 1: 263 reads by gemini, 2 by NVIDIA, none failed; run 2: 45 gemini, 6 NVIDIA |
| Parallel reads of ticket, order, payments, subscription (2.0.1) | each ticket made four calls one after another | unclear: in run 2 the median handled latency was 4.3 s on 2.0.0 and 10.8 s on 2.0.1 while Sim Hours was slowing down; in run 4 (healthy Sim Hours, parallel reads) the median handled latency was 2.7 s on 4.0.0 and 4.5 s on 4.1.0, against 3.9 to 4.0 s for run 1's later serial versions. Different runs, so this is indicative only |
| "next week" / "this week" read in code, not by the model (2.0.2) | a re-sent ticket got a different box date (consistency 0/4 in run 1) | consistency 3/4 in run 2 and 12/12 in run 4 |
| One read pool per ticket (2.0.3) and a cap on calls in flight (2.0.4, 3.0.1 to 3.0.3) | during the outage a shared pool filled with hung calls | cap 3 (3.0.2) finished no ticket in 5 minutes, so the timeouts are server side; 3.0.3 returned to 16 |

Median seconds to a handled answer by version (from `deliveries/`): run 1: 1.0.0 2.5, 1.0.1 3.5,
1.0.4 4.0, 1.0.5 4.0, 1.1.0 3.9; run 2: 2.0.0 4.3, 2.0.1 10.8, 2.0.2 12.1, 2.0.4 744.5 (outage);
run 4: 4.0.0 2.7, 4.1.0 4.5.

## Examiner

- Gate: 23 cases for v1 rules and, for a changed policy, 7 change cases plus the v1 cases that still hold (24 in all) (`examiner/larkspur-box-desk/check.py`).
  Every release in RELEASES.md passed its gate before taking traffic.
- Planted bugs: 9 of 11 caught on 1.0.5 (v1 cases) and 10 of 11 on 1.1.0 (v2 cases)
  (`examiner/records/`).
- The change path ran live in run 4 (parse, gate, switch, report in about 1.3 s; see the run-4 change
  table above). Before that, a dry run on the 2.0.4 code before run 3: the run-1 change text parsed fully
  (`missing_approval_minor` 2000, spoiled to card refund, Thursday cutoff Tuesday 12:00), and the
  v2 gate passed 24 of 24.
