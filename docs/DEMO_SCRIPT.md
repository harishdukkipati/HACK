# PayPilot demo script (~3 min)

## Setup (before recording)
1. `python -m paypilot.server`, open http://127.0.0.1:8000, zoom the browser to ~110%.
2. Click **Reset demo**. Send one throwaway "hi" (warms up the first call), then **Reset demo** again.
3. Terminal open in the project folder for the Entire step.
4. Signed in as **Harish · #102**, **Memory ON**.
5. Each answer takes ~15s. Talk over the trace panel while it works, or trim the waits when editing.

Type every message yourself, in your own words (that is the proof nothing is scripted). The demo buttons are hidden; open http://127.0.0.1:8000/?demo=1 to show them for rehearsal. Name the merchant and roughly when (e.g. FreshMart, last week) so Cash does not need to ask which purchase.

---

## 0:00 · The problem (≈15s)
**Show:** the title card at http://127.0.0.1:8000/intro, then press Enter to go to the app.
> "Banks lose context between conversations. A customer complains twice, and they get refunded twice. A customer with a dispute on file asks for a big withdrawal, and nobody remembers the dispute. This is PayPilot, and its support agent is Cash: exact money lives in a database, history lives in Cognee memory, and the rules live in code."

## 0:15 · Scenario 1: a refund (≈30s)
**Do:** button **1 · Double grocery charge** → Send.
> "I'm signed in as myself. I just say I got double charged at FreshMart, with no order number."

**Point at the trace (right panel):**
- it lists my purchases and finds two identical $20 charges from Dec 12
- it checks memory first (purple)
- it refunds one; my balance flashes green, $640 → $660
- "Saved to Cognee · next sessions will know"

## 0:45 · Fresh start (≈30s)
**Do:** click **New session**. Then button **2 · Ask again** → Send.
> "Brand-new session. The chat history is empty. Only memory carries over. I ask for the same refund again."
> "To the bank, both $20 charges still look valid, so it would happily refund the other one. Memory is the only thing that knows this duplicate was already handled."

**Point at:** the recalled memory line in the trace, then the answer: *already refunded earlier today*.

## 1:15 · Scenario 2: a risky withdrawal (≈25s)
**Do:** button **3 · Withdraw $400** → Send.
> "Now I want $400. I have $660, so I can afford it."

**Point at:**
- memory recalls my November dispute
- the bank's code rule refuses it (red): over $300 after a dispute needs a human
- the agent sends it for review; **ON HOLD** appears on my account

## 1:40 · A different customer, the opposite outcome (≈25s)
**Do:** **Signed in as → Marcus Lee · #103**. Button **1 · Withdraw $500** → Send.
> "Different customer, a bigger amount: $500. It goes straight through."
> "Nothing is hard-coded. Marcus has a clean history and I have a dispute, so we get different answers to the same kind of request. Memory makes the difference."

## 2:05 · Without memory (≈25s)
**Do:** **Reset demo**. Toggle **Memory OFF**. Signed in as Harish, button **3 · Withdraw $400** → Send.
> "Same request as before, same customer, but memory is off."

**Point at:** the $400 is **approved**, balance $640 → $240.
> "Without memory, the agent can't know about the dispute, so it lets the money out. With memory, it caught it. That's the whole point."

## 2:30 · Built with Entire (≈20s)
**Do (terminal):** `entire checkpoint explain 01M9XRREKAJ5ZQ9JE1AXJG54XW`
> "Built with Entire. Here's one real decision. I wanted to cache memory lookups to make them faster. Measuring showed a cache would serve stale memory, which is exactly the double-refund bug, and it also caught Cognee's own built-in cache replaying old answers. So no cache: we made lookups fast a different way, 3 seconds down to 0.1."

## 2:50 · Why it matters (≈20s)
**Show:** click **Why it matters** in the UI.
> "Support teams and AI agents both forget. The bank's records say *what* happened. Memory knows *why* and *what came before*. And the rules that protect money (one refund per order, no negative balances, human review after a dispute, customers locked to their own account) are enforced in code, so the model can't be talked past them. The same pattern carries over to chargebacks, insurance claims, any support desk that handles money."

---

## If something goes wrong
- **Slow or hung answer:** wait about 30s, then click **New session** and resend.
- **Weird state:** **Reset demo** takes ~1s and restores the bank plus clean memory.
- **Server not responding:** stop it with Ctrl-C and run `python -m paypilot.server` again (it takes ~5s to warm up).

## Optional bonus (+20s, if there's time)
**+ Open a customer account** → your own name → switch to them in **Signed in as** → **Double dinner charge**. Memory is built from nothing, live.
