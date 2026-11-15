import streamlit as st

from redflag_sim.app.ui.common import act, require_session, service
from redflag_sim.world.codes import CODES
from redflag_sim.world.institution import (
    ALWAYS_OFFERED,
    CUSTOMER_TYPES,
    DAY_NAMES,
    DAY_WORDS,
    PLAIN_NAMES,
    Profile,
    ProfileError,
    dollars,
)

session = require_session()
st.title("Your institution")
st.write(
    "**What you are deciding:** what your institution allows, so the test data never contains a transaction "
    "your systems would refuse: which transaction types you offer, the hard limits per account for individual "
    "and business customers, and when tellers take cash. These settings never change what a red flag means. "
    "**What happens next:** every example and episode the system builds stays within them."
)

try:
    current = service().institution()
except ProfileError as exc:
    st.error(f"The saved institution settings can't be read: {exc}. Fix the file or start again from the defaults.")
    if st.button("Start again from the defaults"):
        service().paths.institution.unlink(missing_ok=True)
        st.rerun()
    st.stop()

saved = service().paths.institution.is_file()
st.caption(f"Saved settings: version {current.version}" if saved else "Not saved yet: these are the defaults.")

st.subheader("Transaction types you offer")
offered = []
cols = st.columns(3)
for i, code in enumerate(CODES):
    locked = code in ALWAYS_OFFERED
    on = cols[i % 3].toggle(
        PLAIN_NAMES[code], value=code in current.offered or locked, disabled=locked, key=f"offered_{code}",
        help="Always offered: everyday activity depends on it." if locked else None,
    )
    if on:
        offered.append(code)
st.caption("Always offered: " + ", ".join(PLAIN_NAMES[c] for c in CODES if c in ALWAYS_OFFERED) + ".")
# Internal transfers go together.
if ("INTERNAL_TRANSFER_IN" in offered) != ("INTERNAL_TRANSFER_OUT" in offered):
    st.warning("Transfers in and out between a customer's own accounts are offered together; both are kept as saved.")
    offered = [c for c in offered if not c.startswith("INTERNAL_TRANSFER")]
    offered += [c for c in ("INTERNAL_TRANSFER_IN", "INTERNAL_TRANSFER_OUT") if c in current.offered]

st.subheader("Hard limits per account")
st.write("Leave a box empty for no limit. Amounts are in dollars.")
header = st.columns([3, 2, 2, 2, 2])
header[0].markdown("**Type**")
for j, (ctype, kind) in enumerate((t, k) for t in CUSTOMER_TYPES for k in ("daily", "per_transaction")):
    header[j + 1].markdown(f"**{ctype.capitalize()}, {'per day' if kind == 'daily' else 'per transaction'}**")
limits: dict[str, dict[str, dict[str, float]]] = {}
for code in CODES:
    if code not in offered:
        continue
    row = st.columns([3, 2, 2, 2, 2])
    row[0].write(PLAIN_NAMES[code])
    j = 1
    for ctype in CUSTOMER_TYPES:
        limit = current.limit(code, ctype)
        for kind in ("daily", "per_transaction"):
            value = getattr(limit, kind)
            entered = row[j].number_input(
                f"{PLAIN_NAMES[code]}, {ctype}, {kind}", min_value=0.0, step=100.0, label_visibility="collapsed",
                value=None if value is None else float(value), key=f"limit_{code}_{ctype}_{kind}",
            )
            j += 1
            if entered:
                limits.setdefault(code, {}).setdefault(ctype, {})[kind] = entered

st.subheader("Teller hours for cash")
days = st.multiselect("Days", list(DAY_WORDS), default=[DAY_WORDS[d] for d in sorted(current.teller_days)])
hours = st.columns(2)
open_hour = hours[0].number_input("Opens at (hour)", 0, 23, current.teller_open, key="teller_open")
close_hour = hours[1].number_input("Closes at (hour)", 1, 24, current.teller_close, key="teller_close")

try:
    candidate = Profile.from_dict({
        "version": current.version,
        "offered": offered,
        "limits": limits,
        "teller_hours": {"days": [DAY_NAMES[DAY_WORDS.index(d)] for d in days], "open": int(open_hour),
                         "close": int(close_hour)},
    })
except ProfileError as exc:
    st.error(str(exc))
    st.stop()

summary = []
for code in CODES:
    for ctype in CUSTOMER_TYPES:
        limit = candidate.limit(code, ctype)
        if limit.daily is not None:
            summary.append(f"{PLAIN_NAMES[code]}, {ctype}: {dollars(limit.daily)} a day per account")
        if limit.per_transaction is not None:
            summary.append(f"{PLAIN_NAMES[code]}, {ctype}: {dollars(limit.per_transaction)} per transaction")
with st.expander("In plain words", expanded=True):
    st.markdown("\n".join(f"- {line}" for line in summary) or "- No limits.")
    st.markdown(f"- Tellers take cash {candidate.teller_hours_text()}.")

changed = candidate.sha256() != current.sha256()
if changed:
    for card_id, reasons in service().institution_change_effects(candidate).items():
        st.warning(f"{card_id} could no longer run here: " + " ".join(reasons).replace(
            "this institution doesn't offer", "this change switches off"))

if st.button("Save changes", type="primary", disabled=not changed):
    version = act(service().save_institution, session, candidate)
    if version:
        st.success(f"Saved as version {version}.")
        st.caption(f"Saved settings: version {version}")
if not service().institution_confirmed():
    st.info("Step 1: check these settings, then use them. Checks and runs start once you do.")
    if st.button("Use these settings"):
        if changed:
            act(service().save_institution, session, candidate)
        act(service().confirm_institution, session)
        st.rerun()
