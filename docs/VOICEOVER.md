# PayPilot voiceover (timed to Screen Recording 2026-12-15 at 3.31.53 PM, 2:50)

Paste each block into ElevenLabs as its own clip, then line each clip up with its start time in iMovie.
About 150 words per minute; every block fits its slot with a little room to spare.

---

**[0:00 – 0:09] Intro screen**
Support desks and AI agents forget between conversations. So customers get refunded twice, and risky requests slip through. This is PayPilot.

**[0:09 – 0:21] App opens, typing the first message**
Exact money lives in a database. History lives in Cognee memory. And the rules live in code. I'm signed in as Harish, and I'm just typing like a normal customer. No order numbers.

**[0:21 – 0:30] Cash refunds the duplicate**
Cash, our support agent, lists my purchases, checks my history in memory, and finds two identical twenty-dollar FreshMart charges. It refunds one. My balance goes up, and the refund is saved to memory.

**[0:30 – 0:42] New session**
Now I start a brand-new session. The chat history is completely empty. The only thing that carries over is memory.

**[0:42 – 0:59] Asking for the refund again**
Same complaint again. To the bank, the other twenty-dollar charge still looks valid. Only memory knows this duplicate was already handled. And Cash says exactly that: it's already been refunded earlier today.

**[0:59 – 1:18] Pushing back**
I push back, and it holds the line. It explains what happened, step by step, and logs a note so the next session knows I asked again.

**[1:18 – 1:30] Asking to withdraw $500**
Now I try to withdraw five hundred dollars. Memory recalls a dispute on my account from November. And the bank's rule, written in code, refuses it: over three hundred after a dispute needs a human.

**[1:30 – 1:44] Sent for review, account on hold**
So Cash sends it to the team for review, and my account goes on hold. The model can't talk its way past that rule, even if it wanted to.

**[1:44 – 2:06] Marcus withdraws $600**
Now a different customer, Marcus, with a clean history. He asks for six hundred, even more than I did, and it goes straight through. Same kind of request, opposite outcome. Nothing here is hard-coded. The difference is what memory knows about each customer.

**[2:06 – 2:24] New session for Marcus (quiet stretch)**
Another fresh session for Marcus. Empty chat again. Let's see if it remembers what just happened, even though this conversation has never seen it.

**[2:24 – 2:42] "What happened to my $600?"**
He asks where his six hundred went. Cash pulls it straight from memory: a six-hundred-dollar withdrawal earlier today. And it offers to send it for review if it wasn't him.

**[2:42 – 2:50] Close**
PayPilot. A support agent that remembers, with money rules it can't break. Built with Claude, Cognee, and Entire.

---

## Optional add-ons (record separately, append after 2:50)
- **Memory OFF contrast (~20s):** Reset demo → Memory OFF → as Harish: "let me withdraw $400" → approved.
  > "Same request with memory turned off. Cash can't see the dispute, so it lets the money out. Memory is what caught it."
- **Entire (~20s):** terminal: `entire checkpoint explain 01M9XRREKAJ5ZQ9JE1AXJG54XW`
  > "Built with Entire. One real decision: I almost cached memory lookups for speed, but a cache would serve stale memory, which is exactly the double-refund bug. So we made lookups fast another way."
