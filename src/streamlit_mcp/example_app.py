"""A small signup app to try streamlit-mcp on. `streamlit-mcp example` writes this file."""
import streamlit as st

PRICES = {"Free": 0, "Pro": 12, "Team": 30}

st.title("Sign up")
name = st.text_input("Name")
plan = st.selectbox("Plan", list(PRICES))
seats = st.number_input("Seats", min_value=1, max_value=50, value=1)
st.metric("Monthly cost", f"${PRICES[plan] * seats}")

if st.button("Save"):
    if name:
        st.success(f"Saved {name} on the {plan} plan")
    else:
        st.error("Enter a name first")
