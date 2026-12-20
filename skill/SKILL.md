---
name: isomorph
description: Improve an existing system (code, app, site, process) by borrowing mechanisms from other fields — CS, management, medicine, aviation, kitchens, nature. Use when asked to "use isomorph", to research by analogy, or to find how others solved the same problem.
---

# isomorph

Research by analogy, with a cheap filter before every expensive read.

## Steps

1. **Frame.** Read the target. List 3–8 functions it must perform, in plain words without project jargon ("hand work over between shifts", "spot a fake report"). Note the 2–3 biggest pains, with evidence from logs or code.
2. **Sources.** For each function, list 10–20 candidates across distant fields: classic books with chapters, papers, standards, professions, natural systems. Prefer sources with an open text.
3. **Triage.** Score each function × source pair before reading anything: does the mechanism transfer, is the source trustworthy, does the target already have it. If `GEMINI_API_KEY` is set, ask Gemini decision-2 (one call, probability per question); otherwise ask the smallest Claude model. Write the threshold down before scoring. Keep the top few per function.
4. **Locate.** For survivors, fetch the open text, split it into sections, and score sections the same way. Read only the winners.
5. **Extract.** For each useful section write a finding:
   - source, chapter, URL; say whether you opened it or quote from memory
   - principle in one sentence
   - analogy: there → here
   - where it lands in the target (file:line)
   - where the analogy breaks
   - a test that could refute it
   - verdict: take / test first / park / reject
6. **Act.** For each "take": change a copy, run the refutation test before and after, report the numbers. Do not ship a finding whose test you did not run.

## Rules

- At least one finding must argue against the current design.
- Measure on the target's own data before claiming a gain.
- Report cost: classifier calls, model tokens, minutes.
