import streamlit as st

from redflag_sim.app.ui.common import act, require_session, service
from redflag_sim.sandbox import SandboxUnavailable, check_sandbox

session = require_session()
st.title("Settings")
view = service().settings_view()

st.subheader("AI model key")
st.write("Keys are kept in your Mac's Keychain. This page can replace a key but never shows it.")
for provider, status in view["keys"].items():
    cols = st.columns([2, 4, 1])
    cols[0].write(f"**{provider}**: {status}")
    value = cols[1].text_input(f"New {provider} key", type="password", key=f"key_{provider}",
                               label_visibility="collapsed", placeholder="Paste a new key")
    if cols[2].button("Save", key=f"save_{provider}") and value:
        act(service().set_api_key, session, provider, value, success="Saved in the Keychain.")
        st.session_state[f"key_{provider}"] = ""

st.subheader("Model")
model = st.text_input("Model (provider:model)", value=view["model"])
if model != view["model"] and st.button("Use this model"):
    act(service().set_model, session, model, success="Saved.")

st.subheader("Prices (for cost estimates)")
st.caption("US dollars per million tokens. Without a price the cost is shown as unknown.")
price = view["prices"].get(view["model"], {})
cols = st.columns(3)
p_in = cols[0].number_input("Input", min_value=0.0, value=float(price.get("input_per_mtok", 0.0)))
p_out = cols[1].number_input("Output", min_value=0.0, value=float(price.get("output_per_mtok", 0.0)))
if cols[2].button("Save prices"):
    act(service().set_price, session, view["model"], p_in, p_out, success="Saved.")

st.subheader("Safety")
try:
    st.write(f"Code written by the AI runs in the macOS sandbox ({check_sandbox()}).")
except SandboxUnavailable as exc:
    st.error(str(exc))
