# Tempo — governed revenue operations (simulation), public edition

Part of The Intelligent Enterprise Lab, an independent portfolio built around a fictional company, Common Chord Global. All company data is synthetic.

Tempo takes a decision record exported by **Chord**, the governed commercial-decision app, and turns it into **simulated** internal tasks with accountable owners. It keeps a task ledger and a timeline, and exports the result as JSON.

- Chord stays authoritative for eligibility, economics and review routing.
- Tempo never approves a quote, never changes a Chord record and contacts no external system: no CRM, email or messages.
- Every task, transition and timestamp is simulated.

## Try it with the live Chord app
1. In Chord, open a scenario and choose **Download decision record (JSON)**.
2. In Tempo, open **Paste or upload a record** and submit the file. You can also use the three built-in fixtures.

Records are accepted only when they come from the same Chord context. That means the same policy as-of date, and policy and data files with identical bytes. This package therefore contains Chord's engine, data and policy exactly as they are deployed in the live Chord app, with CRLF line endings. Do not convert line endings: `.gitattributes` sets `* -text`.

## Privacy and isolation
- Each visitor's ledger lives only in that visitor's own browser session, in server memory. It is never written to disk or shared with other visitors.
- **Reset simulation** clears your own session only.
- Uploads are limited to 1 MB.

## Run locally
```
pip install -r requirements.txt pytest
streamlit run apps/tempo/tempo_app.py
python -m pytest apps/tempo/tests tests_public -q
```
Python 3.13. There are no API keys, no paid services and no network calls.
