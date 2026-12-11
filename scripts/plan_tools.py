"""Plan = DATA only. Extract JSON from text, validate against schema, dedupe vs history. Never executed."""
import json, os, re
import jsonschema
from common import ROOT, norm

SCHEMA = json.load(open(os.path.join(ROOT, "schemas", "plan.schema.json")))

def extract_json(text):
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    cands = [m.group(1)] if m else []
    s, e = text.find("{"), text.rfind("}")
    if s >= 0 and e > s:
        cands.append(text[s:e + 1])
    for c in cands:
        c = c.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
        try:
            return json.loads(c)
        except Exception:
            continue
    return None

def validate(plan):
    jsonschema.validate(plan, SCHEMA)
    orders = sorted(s["order"] for s in plan["scenes"])
    if orders != list(range(1, len(orders) + 1)):
        raise ValueError("scene order must be 1..n")
    if plan["content_type"] != "movie":
        if plan.get("season") is None or not plan.get("episodes"):
            raise ValueError("series needs season + episodes")
    return plan

def scene_keys(plan):
    base = norm(plan["title"]) + "|" + str(plan.get("year") or "")
    return [base + "|" + str(s.get("episode") or "") + "|" + norm(s["dialogue_start_text"])[:60] for s in plan["scenes"]]

def is_duplicate(plan, history):
    done = set(history.get("scene_keys", []))
    return any(k in done for k in scene_keys(plan))

def add_history(plan, history):
    history.setdefault("scene_keys", []).extend(scene_keys(plan))
    history.setdefault("items", []).append({"date": plan["date"], "title": plan["title"], "year": plan.get("year"),
                                            "season": plan.get("season"), "episodes": plan.get("episodes", [])})
    return history
