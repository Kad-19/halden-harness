"""The pipeline for a client the harness has no product kind for yet.

Stages, each written to the ledger:

  discover.tools / discover.view / discover.pages   read the run, the people and every docs page
  discover.plan      the builder (a coding harness) writes questions.json from what was read
  discover.ask       the harness asks each question with ask_person and logs the conversation
  build.mold         the builder writes mold.json (every value with its source, defaults marked)
  build.code         the builder writes the app (app.py) in the product repository, with issues
  gate               the examiner runs its held-out checks on the app; a fail blocks the release
  deploy             the version is loaded from its own commit snapshot and health-checked
  release            mark_build_complete with the version and commit

The harness waits for the builder at the two hand-off points (questions.json, then BUILD_READY),
and never edits the builder's files. The examiner checks live outside the product repository,
in examiner/<kind>/, which the builder's workspace does not include.

A product app is a module `app.py` in the product repository with:
    make_app(version, policy, world, store, ledger) -> object with
        health() -> {"ok": bool}
        handle(kind, payload, virtual_now) -> {"status", "summary"}
        handle_webhook(event) -> dict
    decide(policy, case) -> dict            pure decision function the examiner checks
    parse_change(text, policy) -> {"policy": new_policy, "unparsed": [...], "changes": {...}}
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time

from app.mcp_http import MCPError

log = logging.getLogger("newclient")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DOC_HINT = re.compile(r"(policy|polic|page|doc|handbook|kb|wiki|guide|faq|rule|menu|catalog|plan)", re.I)
WRITE_HINT = re.compile(r"(create|update|set|send|post|reply|refund|credit|charge|cancel|delete|pause|skip|"
                        r"request|issue|add|remove|note|approve|ship|mark|apply)", re.I)


def wait_for(path: str, prod_set, label: str, poll_s: float = 3.0, max_s: float = 6 * 3600):
    t0 = time.time()
    while not os.path.exists(path):
        prod_set(label)
        if time.time() - t0 > max_s:
            raise RuntimeError(f"timed out waiting for {os.path.basename(path)}")
        time.sleep(poll_s)


def read_docs(world, tools: dict) -> str:
    """Call every read-only tool that looks like documentation and needs no argument, then the
    ones that need one id, with ids the first pass returned."""
    texts = []
    names = [t for t in tools if DOC_HINT.search(t) and not WRITE_HINT.search(t.split("_", 1)[-1])]
    for name in names:
        req = (tools[name].get("inputSchema") or {}).get("required") or []
        if req:
            continue
        try:
            out = world.client.call(name, {}, timeout=20)
            texts.append(f"## {name}\n{json.dumps(out, indent=1, default=str)[:30000]}")
        except MCPError as e:
            log.info("%s failed: %s", name, e)
    ids = set(re.findall(r'"(?:id|page_id|slug|key|name)":\s*"([^"]{1,80})"', "\n".join(texts)))
    for name in names:
        req = (tools[name].get("inputSchema") or {}).get("required") or []
        if len(req) != 1:
            continue
        for i in sorted(ids)[:12]:
            try:
                out = world.client.call(name, {req[0]: i}, timeout=20)
                texts.append(f"## {name}({i})\n{json.dumps(out, indent=1, default=str)[:30000]}")
            except MCPError:
                pass
    return "\n\n".join(texts)


def ask(factory, store, order_id: str, questions: list[dict], ledger, convo_path: str) -> list[dict]:
    """Ask each question once (answers are kept, so a resumed build does not ask again)."""
    answers = store.get("answers", order_id) or []
    asked = {a["key"] for a in answers}
    for q in questions[:60]:
        key = q.get("key") or f"{q['persona']}.{len(answers)}"
        if key in asked:
            continue
        t0 = time.time()
        try:
            out = factory.call("ask_person", {"persona_id": q["persona"], "question": q["question"][:500]})
            if isinstance(out, dict):
                out = out.get("data", out)
            reply = out.get("reply") if isinstance(out, dict) else out
            reply = reply if isinstance(reply, str) else json.dumps(out, default=str)
            ok = "answered"
        except MCPError as e:
            reply, ok = f"(no answer: {e})", "error"
        rec = {"key": key, "persona": q["persona"], "question": q["question"], "answer": reply,
               "why": q.get("why"), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        answers.append(rec)
        asked.add(key)
        store.put("answers", order_id, answers)
        with open(convo_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        ledger.stage("discover.ask", "harness", None, t0, ok, detail={"key": key})
    return answers


def snapshot(pdir: str, version: str) -> str:
    """Copy the product code at its current commit to versions/<version>/, so each live version
    runs its own code and a later edit cannot change a version that is serving."""
    dst = os.path.join(pdir, ".versions", version)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)
    for name in os.listdir(pdir):
        if name.endswith(".py"):
            shutil.copy2(os.path.join(pdir, name), dst)
    return dst


def load_app(code_dir: str, tag: str):
    mod_name = f"product_{re.sub(r'[^A-Za-z0-9_]', '_', tag)}"
    spec = importlib.util.spec_from_file_location(mod_name, os.path.join(code_dir, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_examiner(kind: str, app_module, policy: dict, which: str, repeats: int = 2) -> dict:
    """The examiner lives in examiner/<kind>/ of the harness, not in the product repository."""
    path = os.path.join(ROOT, "examiner", kind, "check.py")
    spec = importlib.util.spec_from_file_location(f"examiner_{kind}", path)
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    return ex.run(app_module, policy, which, repeats=repeats)


def git_commit(pdir: str, message: str) -> str | None:
    env = dict(os.environ, GIT_AUTHOR_NAME="kad19-harness", GIT_AUTHOR_EMAIL="harness@localhost",
               GIT_COMMITTER_NAME="kad19-harness", GIT_COMMITTER_EMAIL="harness@localhost")
    try:
        if not os.path.isdir(os.path.join(pdir, ".git")):
            subprocess.run(["git", "init", "-q", "-b", "main", pdir], check=True, timeout=20)
            with open(os.path.join(pdir, ".gitignore"), "a", encoding="utf-8") as fh:
                fh.write(".versions/\n__pycache__/\n*.sqlite\n")
        subprocess.run(["git", "-C", pdir, "add", "-A"], check=True, timeout=20, env=env)
        subprocess.run(["git", "-C", pdir, "commit", "-q", "--allow-empty", "-m", message],
                       check=True, timeout=20, env=env)
        return subprocess.run(["git", "-C", pdir, "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=10).stdout.strip() or None
    except Exception as e:
        log.warning("product commit failed: %s", e)
        return None
