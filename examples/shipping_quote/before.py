"""A shipping quote app with three bugs planted in it, for docs/find-bugs.md to find."""
import streamlit as st

RATES = {"Standard": 4, "Express": 9}  # dollars per kg

st.title("Shipping quote")
speed = st.selectbox("Speed", ["Standard", "Express", "Overnight"])
weight = st.number_input("Weight", min_value=1, max_value=100, value=10)
boxes = st.slider("Boxes", 0, 20, 1)
st.caption(f"{weight / boxes:.1f} kg per box")

total = RATES[speed] * weight
if boxes >= 10:
    total = total * 0.1  # 10% off for ten boxes or more

if st.button("Get quote"):
    st.success(f"Total: ${total:.2f}")
