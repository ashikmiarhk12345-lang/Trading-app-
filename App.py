import base64
import json
import datetime
import streamlit as st
from agents import ask, run_agents, vote, valid

LOG_FILE = "trades.jsonl"
MODE = "DEMO"


def today_loss():
    total = 0.0
    today = datetime.date.today().isoformat()
    try:
        with open(LOG_FILE, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if row["date"] == today:
                    total += row.get("pnl", 0.0)
    except FileNotFoundError:
        pass
    return -total if total < 0 else 0.0


def log_trade(order):
    order["date"] = datetime.date.today().isoformat()
    order["mode"] = MODE
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(order, ensure_ascii=False) + "\n")


def send_order(order):
    # এখানে ব্রোকারের এপিআই বসবে। এখন শুধু ডেমো লগ।
    log_trade(order)
    return "ডেমো অর্ডার লগ হয়েছে"


st.title("ট্রেডিং অ্যাপ")
st.caption(f"মোড: {MODE}")
capital = st.number_input("মূলধন", min_value=0.0, value=1000.0)
risk_pct = st.number_input("প্রতি ট্রেডে ঝুঁকি (%)", min_value=0.1, max_value=5.0, value=1.0)
day_limit_pct = st.number_input("দৈনিক সর্বোচ্চ লোকসান (%)", min_value=0.5, max_value=10.0, value=2.0)
contract = st.number_input("১ লটে কত আউন্স বা ইউনিট", min_value=0.01, value=100.0)
shot = st.file_uploader("চার্টের স্ক্রিনশট", type=["png", "jpg", "jpeg"])

if today_loss() >= capital * day_limit_pct / 100:
    st.error("আজকের লোকসানের সীমা ছুঁয়েছে। অ্যাপ আজ বন্ধ।")
    st.stop()

if shot and st.button("বিশ্লেষণ করুন"):
    media = "image/png" if shot.name.lower().endswith("png") else "image/jpeg"
    data = base64.b64encode(shot.read()).decode()
    market = ask("চার্ট দেখে শুধু বাজারের নাম বলো।", "এটি কোন বাজারের চার্ট?", data, media)
    with st.spinner("নয় এজেন্ট বিশ্লেষণ করছে..."):
        results = run_agents(data, media, market)
    st.session_state["results"] = results
    st.session_state["plan"] = vote(results)
    st.session_state["market"] = market

plan = st.session_state.get("plan")
if plan:
    st.subheader(f"বাজার: {st.session_state['market']}")
    st.write(f"ভোট: BUY {plan['scores']['BUY']:.0f}, SELL {plan['scores']['SELL']:.0f}")
    if not valid(plan):
        st.warning("সংখ্যা মেলেনি (স্টপ লস বা টার্গেট ভুল দিকে)। ট্রেড নয়।")
    else:
        risk_amount = capital * risk_pct / 100
        per_unit = abs(plan["entry"] - plan["stop_loss"])
        lots = risk_amount / (per_unit * contract) if per_unit else 0
        reward = abs(plan["target"] - plan["entry"])
        ratio = reward / per_unit if per_unit else 0
        st.success(f"{plan['side']} | এন্ট্রি {plan['entry']:.2f} | স্টপ লস {plan['stop_loss']:.2f} | টার্গেট {plan['target']:.2f}")
        st.write(f"ঝুঁকি: {risk_amount:.2f} | লট: {lots:.3f} | রিওয়ার্ড:রিস্ক {ratio:.2f}")
        if plan["close_call"]:
            st.warning("দুই দিক কাছাকাছি। এটা শুধু সংকেত, অর্ডার পাঠানো বন্ধ।")
        elif ratio < 1.5:
            st.warning("রিওয়ার্ড:রিস্ক ১.৫ এর কম। অর্ডার পাঠানো বন্ধ।")
        else:
            st.info("দাম ছুটির দিনের বা পুরোনো কিনা দেখে নিন, তারপর কনফার্ম করুন।")
            if st.button("কনফার্ম ও অর্ডার পাঠান"):
                order = {"side": plan["side"], "entry": plan["entry"], "stop_loss": plan["stop_loss"],
                         "target": plan["target"], "lots": round(lots, 3)}
                st.success(send_order(order))

    with st.expander("নয় এজেন্টের রিপোর্ট"):
        for name, d in st.session_state["results"].items():
            st.markdown(f"**{name}**: {d['side']} ({d.get('confidence')}) {d.get('reason', '')}")

st.caption("এটি অনুমান, লাভের নিশ্চয়তা নয়। আগে ডেমো মোডে পরীক্ষা করুন।")
