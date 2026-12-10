"""Optional agents: Claude checks one finding of the review or one open obligation of the Lean document.

Two ways, chosen by what this machine has (ZX_AGENT=api|cli|off forces one):

  api   the Anthropic SDK (`pip install anthropic`; credentials from `ant auth login` or ANTHROPIC_API_KEY).
        The prompt carries the code around the place; the answer is a JSON verdict (structured output).
  cli   Claude Code (`claude -p`), started in the extension's folder with read-only tools (Read, Grep, Glob):
        the agent reads the code itself and answers in the same JSON shape.

A verdict is an opinion of an agent, shown as one next to the finding. Nothing is changed by it: no finding
is dropped, no obligation is marked proved. Every run costs tokens; the studio starts one only on a click.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

MODEL = os.environ.get("ZX_AGENT_MODEL", "claude-opus-5-5")

VERDICT = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["confirmed", "refuted", "uncertain"]},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "summary": {"type": "string"},
        "reasoning": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "object", "properties": {
            "file": {"type": "string"}, "line": {"type": "integer"}, "quote": {"type": "string"}},
            "required": ["file", "line", "quote"], "additionalProperties": False}},
        "fix": {"type": "string"},
    },
    "required": ["verdict", "confidence", "summary", "reasoning", "evidence", "fix"],
    "additionalProperties": False,
}

SYSTEM = ("You review shop extensions (Shopware plugins and apps, WooCommerce extensions) for a merchant who wants to "
          "know whether a reported problem is real. You get one item from an automatic review or one open proof "
          "obligation, and the code. Decide from the code alone. 'confirmed': the code does what the item says, in a "
          "way a request can reach. 'refuted': the code shows it cannot happen (say which line guards it). "
          "'uncertain': it depends on something the code does not show. Quote the lines you rely on, with their "
          "file and line number. The fix is the smallest change to the extension that removes the problem, or empty "
          "when there is nothing to fix. Write plain English, no marketing words.")


def mode():
    forced = os.environ.get("ZX_AGENT", "").lower()
    if forced == "off":
        return None
    if forced in ("", "api"):
        try:
            import anthropic  # noqa: F401
            return "api"
        except ImportError:
            if forced == "api":
                return None
    if forced in ("", "cli") and shutil.which("claude"):
        return "cli"
    return None


def _excerpt(root, rel, line, around=40):
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    lo, hi = max(0, (line or 1) - around), min(len(lines), (line or 1) + around)
    return "\n".join("%5d  %s" % (i + 1, lines[i]) for i in range(lo, hi))


def _where(item):
    """-> (file, line) of a finding ({file, line}) or an obligation (none)."""
    f = item.get("file") or ""
    line = item.get("line")
    if not f and isinstance(item.get("at"), str) and ":" in item["at"]:
        f, _, l = item["at"].rpartition(":")
        line = int(l) if l.isdigit() else None
    return f, line


def prompt(kind, item, root, res):
    name = res.get("name")
    plat = (res.get("platform") or {}).get("label", "extension")
    if kind == "obligation":
        head = ("Open proof obligation of the Lean document of the %s %s.\n\nName: %s\nStatement: %s\nWhat it means: %s\n\n"
                "Question: does the extension's code satisfy it? 'confirmed' means it holds, 'refuted' means the code "
                "breaks it (show where), 'uncertain' otherwise. In the fix, name the code change or the proof step."
                % (plat, name, item.get("name"), item.get("statement"), item.get("text")))
        f, line = "", None
    else:
        f, line = _where(item)
        head = ("Finding of the automatic review of the %s %s.\n\nRule: %s (%s severity)\nTitle: %s\nWhat it says: %s\n"
                "Where: %s line %s\n" % (plat, name, item.get("rule") or item.get("code"), item.get("severity"),
                                         item.get("title"), item.get("text") or item.get("detail") or item.get("message"), f, line))
        for k in ("flow", "path", "evidence"):
            if item.get(k):
                head += "%s: %s\n" % (k.title(), json.dumps(item[k], ensure_ascii=False)[:3000])
        head += "\nQuestion: is this finding real?"
    return head, f, line


def verify(kind, item, root, res, timeout=900):
    """-> {verdict, confidence, summary, reasoning, evidence, fix, by, model} or {error}."""
    how = mode()
    if not how:
        return {"error": "No agent on this machine: install the Anthropic SDK (pip install anthropic) and sign in with "
                         "`ant auth login` or set ANTHROPIC_API_KEY, or install Claude Code (claude)."}
    if os.path.isfile(root):
        return {"error": "The agent reads a folder; this extension is a ZIP. Upload it again (the studio unpacks uploads)."}
    text, f, line = prompt(kind, item, root, res)
    if how == "api":
        return _api(text, root, f, line)
    return _cli(text, root, timeout)


def _api(text, root, f, line):
    import anthropic
    code = _excerpt(root, f, line) if f else ""
    content = text + ("\n\nThe code (%s, lines around %s):\n\n%s" % (f, line, code) if code else "")
    client = anthropic.Anthropic()
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM,
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": VERDICT}},
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.AuthenticationError:
        return {"error": "The Anthropic API refused the credentials: sign in with `ant auth login` or set ANTHROPIC_API_KEY."}
    except anthropic.RateLimitError:
        return {"error": "Rate limited by the Anthropic API; try again in a minute."}
    except anthropic.APIStatusError as e:
        return {"error": "Anthropic API error %s: %s" % (e.status_code, e.message)}
    except anthropic.APIConnectionError:
        return {"error": "The Anthropic API could not be reached."}
    if response.stop_reason == "refusal":
        return {"error": "The model declined to answer this item."}
    out = next((b.text for b in response.content if b.type == "text"), "")
    try:
        verdict = json.loads(out)
    except ValueError:
        return {"error": "The answer was not JSON", "raw": out[:2000]}
    verdict.update({"by": "Anthropic API", "model": response.model, "agentOpinion": True})
    return verdict


def _cli(text, root, timeout):
    cmd = ["claude", "-p", SYSTEM + "\n\n" + text + "\n\nThe extension's files are in the current folder: read them.",
           "--output-format", "json", "--json-schema", json.dumps(VERDICT), "--model", MODEL,
           "--allowedTools", "Read", "Grep", "Glob", "--permission-mode", "default"]
    try:
        p = subprocess.run(cmd, cwd=root, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"error": "The agent did not answer within %d s." % timeout}
    except OSError as e:
        return {"error": "Claude Code could not be started: %s" % e}
    raw = p.stdout.decode("utf-8", "replace")
    try:
        envelope = json.loads(raw)
    except ValueError:
        return {"error": "Claude Code did not answer in JSON (exit %d)" % p.returncode,
                "raw": (raw or p.stderr.decode("utf-8", "replace"))[-2000:]}
    verdict = envelope.get("structured_output")
    if not isinstance(verdict, dict):
        try:
            verdict = json.loads(envelope.get("result") or "")
        except ValueError:
            return {"error": "The agent's answer had no verdict", "raw": str(envelope.get("result"))[:2000]}
    verdict.update({"by": "Claude Code", "model": MODEL, "agentOpinion": True, "costUsd": envelope.get("total_cost_usd")})
    return verdict
