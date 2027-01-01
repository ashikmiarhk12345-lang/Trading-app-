import base64
import json
import os
import statistics
from concurrent.futures import ThreadPoolExecutor

from google import genai
from google.genai import types

MODEL = "gemini-3.5-flash-lite"
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

AGENTS = {
    "ট্রেন্ড": "তুমি ট্রেন্ড বিশ্লেষক। প্রধান প্রবণতা ও মুভিং এভারেজ দেখো।",
    "সাপোর্ট-রেজিস্টেন্স": "তুমি সাপোর্ট ও রেজিস্টেন্স লেভেল বিশ্লেষক।",
    "ক্যান্ডেল": "তুমি ক্যান্ডেলস্টিক প্যাটার্ন বিশ্লেষক।",
    "মোমেন্টাম": "তুমি RSI, MACD ও মোমেন্টাম বিশ্লেষক।",
    "ভলিউম": "তুমি ভলিউম ও বাজারের শক্তি বিশ্লেষক।",
    "চার্ট প্যাটার্ন": "তুমি ট্রায়াঙ্গল, ওয়েজ, হেড-শোল্ডার ধরনের প্যাটার্ন বিশ্লেষক।",
    "ফিবোনাচ্চি": "তুমি ফিবোনাচ্চি রিট্রেসমেন্ট বিশ্লেষক।",
    "ঝুঁকি": "তুমি সাবধানী ঝুঁকি বিশ্লেষক। অনিশ্চিত হলে WAIT বলো।",
    "বিপরীত মত": "তুমি বিপরীত মতের বিশ্লেষক। ভিড়ের উল্টো দিকের যুক্তি খোঁজো।",
}

FORMAT = (
    'শুধু JSON দাও, অন্য কিছু নয়: {"side":"BUY|SELL|WAIT","confidence":0-100,'
    '"entry":সংখ্যা,"stop_loss":সংখ্যা,"target":সংখ্যা,"reason":"এক বাক্যে"}'
)


def ask(system, question, data, media):
    image = types.Part.from_bytes(data=base64.b64decode(data), mime_type=media)
    resp = client.models.generate_content(
        model=MODEL,
        contents=[image, question],
        config=types.GenerateContentConfig(system_instruction=system),
    )
    return resp.text.strip()


def _parse(text):
    text = text.replace("```json", "").replace("```", "").strip()
    return json.loads(text[text.find("{"): text.rfind("}") + 1])


def _one(item, data, media, market):
    name, role = item
    try:
        out = ask(role + " বাজার: " + market + ". " + FORMAT, "এই চার্ট বিশ্লেষণ করো।", data, media)
        d = _parse(out)
        d["side"] = str(d.get("side", "WAIT")).upper()
        return name, d
    except Exception as e:
        return name, {"side": "WAIT", "confidence": 0, "reason": f"ত্রুটি: {e}"}


def run_agents(data, media, market):
    with ThreadPoolExecutor(max_workers=3) as ex:
        return dict(ex.map(lambda it: _one(it, data, media, market), AGENTS.items()))


def vote(results):
    scores = {"BUY": 0.0, "SELL": 0.0}
    for d in results.values():
        if d["side"] in scores:
            scores[d["side"]] += float(d.get("confidence") or 0)
    side = "BUY" if scores["BUY"] >= scores["SELL"] else "SELL"
    other = "SELL" if side == "BUY" else "BUY"
    mine = [d for d in results.values() if d["side"] == side]

    def med(key):
        vals = [float(d[key]) for d in mine if d.get(key) is not None]
        return statistics.median(vals) if vals else 0.0

    close = scores[side] == 0 or scores[other] >= 0.7 * scores[side]
    return {"side": side, "scores": scores, "close_call": close,
            "entry": med("entry"), "stop_loss": med("stop_loss"), "target": med("target")}


def valid(plan):
    e, s, t = plan["entry"], plan["stop_loss"], plan["target"]
    if not (e and s and t):
        return False
    if plan["side"] == "BUY":
        return s < e < t
    return t < e < s
