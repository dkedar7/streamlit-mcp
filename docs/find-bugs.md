---
title: "Find the bugs in a Streamlit app, and keep them out"
description: Test a Streamlit app from the terminal and GitHub Actions without a browser or a test file. A worked example with three bugs.
---

# Find the bugs in an app

This page takes one small app from broken to tested in CI, using two commands and no test file. The
app quotes a shipping price, and has three bugs we planted in it:

```python
--8<-- "examples/shipping_quote/before.py"
```

To follow along, save it as `before.py` and install streamlit-mcp 0.33 or later
(`pip install streamlit-mcp`).

## 1. Try every value the app offers

It opens fine in a browser. `check --probe` picks every option and both ends of every range, and
`--click` presses the button:

```text
$ streamlit-mcp check before.py --probe --click
...
Advertised values (--probe):
  selectbox     Speed          FAIL  'Overnight' made the app raise: 'Overnight'
  number_input  Weight         PASS  accepted 2 advertised values
  slider        Boxes          FAIL  0 made the app raise: division by zero
2 of 3 probed widgets fail on a value they advertise.
```

That is two bugs, with no test written. `Overnight` is offered but has no rate, and the slider allows
zero boxes. The traceback for each goes to stderr, with the line that failed.

## 2. Check an answer

The third bug doesn't crash, so `check` can't know about it: only you know what the price should be.
Ten kilos at $4 is $40, less 10% for ten boxes, so $36:

```text
$ streamlit-mcp call before.py --set "Boxes=10" --click "Get quote" --expect-output 'Total: $36.00'
FAIL  --expect-output 'Total: $36.00': the app shows: Shipping quote | 1.0 kg per box | Total: $4.00
```

The app charges 10% instead of taking 10% off.

## 3. Fix them

```python
--8<-- "examples/shipping_quote/app.py"
```

Save it as `app.py`. Both commands now exit 0:

```text
$ streamlit-mcp check app.py --probe --click
...
All 3 probed widgets take the values they advertise.

$ streamlit-mcp call app.py --set "Boxes=10" --click "Get quote" --expect-output 'Total: $36.00'
  [title] Shipping quote
  [caption] 1.0 kg per box
  [success] Total: $36.00
Expectation met.
```

## 4. Keep them out

Run the same two commands on every push:

```yaml
--8<-- "examples/shipping_quote/github-actions.yml"
```

`--probe` and `--click` run your app's real code, so if a button sends an email or writes to a
database, point the job at a test account or leave `--click` out.

## When to write a test file instead

`check` and `call` suit crashes and a handful of answers that must be right. They open only an app's
first page, and `check` tries one widget at a time, so a crash that needs two particular values
together gets past it. `check` lists what it didn't cover under "Not checked". For logic with many
cases, write pytest tests on Streamlit's own
[`AppTest`](https://docs.streamlit.io/develop/api-reference/app-testing), which streamlit-mcp uses
underneath.

The files are in
[`examples/shipping_quote`](https://github.com/dkedar7/streamlit-mcp/tree/main/examples/shipping_quote).
