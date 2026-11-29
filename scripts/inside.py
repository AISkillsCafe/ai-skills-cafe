"""Plain facts about what a skill contains, plus whether its description says when to use it.

Run by build.py each night. Nothing here is a security review: it reads each skill's script files and
reports what the code visibly does (runs other programs, uses the internet, reads access keys, deletes
files). The menu shows these as facts and leaves the judgement to the reader.
"""
import re
from concurrent.futures import ThreadPoolExecutor

import updater

SCRIPT_EXT = {".py": "Python", ".sh": "Shell", ".bash": "Shell", ".js": "JavaScript", ".mjs": "JavaScript",
              ".cjs": "JavaScript", ".ts": "TypeScript", ".rb": "Ruby", ".ps1": "PowerShell"}
MAX_SCRIPTS = 20            # read at most this many script files per skill
MAX_BYTES = 300_000         # and skip any single file bigger than this

RUNS = re.compile(r"\b(subprocess|os\.system|os\.popen|Popen|shell=True|child_process|execSync|execFileSync|spawnSync|"
                  r"Start-Process|Invoke-Expression|Bun\.spawn|Deno\.Command)\b")
NET = re.compile(r"\b(requests\.(get|post|put|patch|delete|request|Session)|urllib\.request|urlopen|http\.client|httpx|"
                 r"aiohttp|axios|XMLHttpRequest|WebSocket|socket\.socket\((?!\s*socket\.AF_UNIX)|socket\.create_connection|Invoke-WebRequest|Invoke-RestMethod|"
                 r"node-fetch|undici)\b|\bfetch\(\s*[`'\"a-zA-Z]|(^|[\s;|&(])(curl|wget)\s", re.M)
KEY_NAME = r"([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS?)[A-Z0-9_]*)"
KEYS = re.compile(r"(?:os\.environ(?:\.get)?\s*[\[(]\s*|os\.getenv\(\s*|process\.env\.|process\.env\[\s*|ENV\[\s*|\$env:|\$\{?)"
                  r"['\"]?" + KEY_NAME)
DELETES = re.compile(r"(shutil\.rmtree|os\.remove|os\.unlink|\.unlink\(|fs\.(rmSync|rm|unlink|unlinkSync|rmdir|rmdirSync)\b|"
                     r"(^|[\s;|&])rm\s+-[a-zA-Z]*[rf]|Remove-Item)", re.M)
DOC_KEYS = re.compile(r"\b(api[ -]?key|access token|secret key|personal access token)\b", re.I)

# "Clear about when to use it": the description tells the agent when to reach for the skill.
WHEN = re.compile(r"\b(use (this|it|when|whenever|for|to)\b|when (the )?user|when (you|asked|working|building|creating|"
                  r"writing|editing|reviewing|debugging|planning|designing)\b|triggers?\b|invoke (it )?when|"
                  r"should be used|applies when|for tasks (like|such as|involving))", re.I)


def clear_when(description):
    d = (description or "").strip()
    return len(d) >= 60 and bool(WHEN.search(d))


def scripts_of(s):
    out = []
    for f in s.get("files") or []:
        ext = "." + f.rsplit(".", 1)[-1].lower() if "." in f else ""
        if ext in SCRIPT_EXT:
            out.append((f, SCRIPT_EXT[ext]))
    return out


def scan(s, body=""):
    """-> dict of facts for one skill."""
    scripts = scripts_of(s)
    facts = {"scripts": len(scripts), "langs": sorted({lang for _, lang in scripts}),
             "runs": False, "net": False, "keys": [], "deletes": False, "doc_keys": bool(DOC_KEYS.search(body or ""))}
    if not scripts:
        return facts
    folder = s.get("folder") or ""
    keys = set()
    for f, lang in scripts[:MAX_SCRIPTS]:
        path = (folder + "/" + f) if folder else f
        text = updater.fetch_raw(s["repo"], s.get("branch", "main"), path, limit=MAX_BYTES) or ""
        if lang == "Shell" or lang == "PowerShell":
            facts["runs"] = True              # a shell script is a list of commands
        facts["runs"] = facts["runs"] or bool(RUNS.search(text))
        facts["net"] = facts["net"] or bool(NET.search(text))
        facts["deletes"] = facts["deletes"] or bool(DELETES.search(text))
        keys.update(m.group(1) for m in KEYS.finditer(text))
    facts["keys"] = sorted(keys)[:6]
    facts["checked"] = min(len(scripts), MAX_SCRIPTS)
    return facts


def add_facts(skills, old_skills, bodies, log=print):
    """Fill s["inside"] and s["clear_when"]. Reuses last night's facts when a skill hasn't changed."""
    old = {s["id"]: s for s in old_skills or []}
    todo = []
    for s in skills:
        s["clear_when"] = clear_when(s.get("description"))
        prev = old.get(s["id"])
        if prev and prev.get("inside") and prev.get("updated") == s.get("updated") and prev.get("files") == s.get("files"):
            s["inside"] = prev["inside"]
        else:
            todo.append(s)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for s, facts in zip(todo, pool.map(lambda x: scan(x, bodies.get(x["id"], "")), todo)):
            s["inside"] = facts
    log("Checked what's inside %d skills (%d reused from last night)." % (len(todo), len(skills) - len(todo)))
