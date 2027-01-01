"""The shipping quote app with the three bugs from before.py fixed. See docs/find-bugs.md."""
import streamlit as st

RATES = {"Standard": 4, "Express": 9, "Overnight": 20}  # dollars per kg

st.title("Shipping quote")
speed = st.selectbox("Speed", list(RATES))
weight = st.number_input("Weight", min_value=1, max_value=100, value=10)
boxes = st.slider("Boxes", 1, 20, 1)
st.caption(f"{weight / boxes:.1f} kg per box")

total = RATES[speed] * weight
if boxes >= 10:
    total = total * 0.9  # 10% off for ten boxes or more

if st.button("Get quote"):
    st.success(f"Total: ${total:.2f}")
