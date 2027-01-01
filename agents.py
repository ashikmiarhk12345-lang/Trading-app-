import base64
import json
import os
import statistics
from concurrent.futures import ThreadPoolExecutor

import requests
from google import genai
from google.genai import types

MODEL = "gemini-3.5-flash-lite"
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

BASE = (
    "তুমি একজন স্ক্যাল্পিং ট্রেডার। চার্ট ৫ মিনিটের। স্টপ লস কাছে রাখো, "
    "টার্গেট স্টপের দেড় থেকে দুই গুণ দূরে রাখো, ট্রেড যেন কয়েক ঘণ্টায় শেষ হয়। "
)

AGENTS = {
    "মার্কেট স্ট্রাকচার": BASE + "তুমি মার্কেট স্ট্রাকচার বিশ্লেষক। হাই-লো, ট্রেন্ড, স্ট্রাকচার ব্রেক ও চেঞ্জ অফ ক্যারেক্টার দেখো।",
    "লিকুইডিটি": BASE + "তুমি লিকুইডিটি বিশ্লেষক। সমান হাই-লো, স্টপ হান্ট জোন ও লিকুইডিটি সুইপ দেখো। স্টপ কোথায় জমে আছে বলো।",
    "অর্ডার বুক": BASE + "তুমি অর্ডার বুক বিশ্লেষক। নিচে দেওয়া লাইভ অর্ডার বুকের বড় দেয়াল দেখে দাম কোন দিকে যেতে পারে বলো। ডেটা না থাকলে WAIT ও confidence 0 দাও।",
    "সাপোর্ট-রেজিস্টেন্স": BASE + "তুমি সাপোর্ট ও রেজিস্টেন্স বিশ্লেষক। কাছের গুরুত্বপূর্ণ লেভেলগুলো দেখো।",
    "ফুটপ্রিন্ট": BASE + "তুমি ফুটপ্রিন্ট ও ভলিউম বিশ্লেষক। চার্টে ভলিউম, ডেল্টা বা ফুটপ্রিন্ট থাকলে ক্রেতা-বিক্রেতার চাপ দেখো। এমন তথ্য না থাকলে WAIT ও confidence 0 দাও।",
}

FORMAT = (
    'শুধু JSON দাও, অন্য কিছু নয়: {"side":"BUY|SELL|WAIT","confidence":0-100,'
    '"entry":সংখ্যা,"stop_loss":সংখ্যা,"target":সংখ্যা,"reason":"এক বাক্যে"}'
)


def is_btc(market):
    m = market.lower()
    
    return any(w in m for w in ["bitcoin", "btc", "বিটকয়েন", "binance", "usdt"])
def book_summary():
    try:
        r = requests.get(
            "https://data-api.binance.vision/api/v3/depth",
            params={"symbol": "BTCUSDT", "limit": 1000},
            timeout=8,
        )
        r.raise_for_status()
        b = r.json()
        bids = [(float(p), float(q)) for p, q in b["bids"]]
        asks = [(float(p), float(q)) for p, q in b["asks"]]
        mid = (bids[0][0] + asks[0][0]) / 2

        def top(rows):
            acc = {}
            for p, q in rows:
                k = round(p / 25) * 25
                acc[k] = acc.get(k, 0) + q
            best = sorted(acc.items(), key=lambda x: -x[1])[:3]
            return ", ".join(f"{k:.0f} ({v:.1f} BTC)" for k, v in sorted(best))

        tb = sum(q for _, q in bids)
        ta = sum(q for _, q in asks)
        return (
            f"লাইভ BTC দাম প্রায় {mid:.0f}। বড় কেনার দেয়াল: {top(bids)}। "
            f"বড় বেচার দেয়াল: {top(asks)}। মোট কেনা {tb:.0f} BTC, মোট বেচা {ta:.0f} BTC।"
        )
    except Exception:
        return "অর্ডার বুকের ডেটা পাওয়া যায়নি।"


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


def _one(item, data, media, market, ctx):
    name, role = item
    try:
        out = ask(role + " বাজার: " + market + ". " + ctx + " " + FORMAT, "এই চার্ট বিশ্লেষণ করো।", data, media)
        d = _parse(out)
        d["side"] = str(d.get("side", "WAIT")).upper()
        return name, d
    except Exception as e:
        return name, {"side": "WAIT", "confidence": 0, "reason": f"ত্রুটি: {e}"}


def run_agents(data, media, market):
    ctx = book_summary() if is_btc(market) else "এই বাজারের অর্ডার বুকের ডেটা নেই।"
    with ThreadPoolExecutor(max_workers=3) as ex:
        return dict(ex.map(lambda it: _one(it, data, media, market, ctx), AGENTS.items()))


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
