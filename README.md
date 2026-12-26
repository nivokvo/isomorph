# isomorph

Research by analogy for improving a system you already have.

You point it at a system (a codebase, an app, a website, a process) and it asks how other fields solve the same problems: computer science, team management, hospitals, kitchens, aviation, armies, beehives, immune systems. A cheap yes/no model throws out most candidate sources before anything expensive reads them. Claude then reads only the chapters that survived and writes each finding as a change you can test.

Status: early prototype. It works on my machine and the first real target is my own agent terminal. Expect rough edges.

## Why

I build NVKV, a terminal where one Claude chat runs a dozen sub-chats in parallel. Most of its hard problems were solved long ago by people: how a kitchen tells every cook that a dish ran out ("86 the salmon"), how a junior pilot is trained to challenge the captain, how a hospital hands a patient over between shifts. When I researched these by hand, the agent read whole books to find one useful chapter, and that burned a lot of tokens.

isomorph splits the work. A fast classifier (Gemini decision-2, about a second per question) decides which source is worth opening and which section of it answers the question. Claude Sonnet reads only those sections.

## How it works

1. **Frame.** Turn the target into plain functions: "deliver a message to a busy worker", "notice that a report is fake". No project jargon, so a beekeeper's book can match.
2. **Sources.** Pull candidates for each function from a catalog of classic books, papers, standards, practices and natural systems, plus a wide list generated per run.
3. **Triage.** The classifier scores every function × source pair: does the mechanism transfer, is the source trustworthy, does the system already have it. The threshold is written down before the run.
4. **Locate.** For the sources that pass, find an open text, split it into sections, and let the classifier pick the sections that answer the function.
5. **Extract.** Claude reads only those sections and writes a finding.
6. **Report.** Findings plus a cost file: classifier calls, Claude tokens, minutes.

Every finding has the same shape:

- source, chapter and link, marked as opened or quoted from memory
- the principle in one sentence
- the analogy: how it works there, what it maps to here
- where in the target it lands (file and line)
- where the analogy breaks
- a test that could prove it wrong
- a verdict: take, test first, park, or reject

The last two matter most. An analogy that cannot fail a test is a nice story, not a change.

## How I use it in NVKV

In my terminal I type "use isomorph on the sub-chat mail system". The main chat runs isomorph, then starts sub-chats for the findings marked "take": each one patches a copy, runs the tests before and after, and an independent checker reviews it before anything goes live. One run on team management found that sub-chats only read the shared notice board at startup (2 of 44 re-read it after a new note). Borrowing the kitchen's "86" call, new notes now reach every running sub-chat with its next reply.

## Run it

```
python3 src/isomorph run path/to/target --focus "what to improve" -n 1
```

It needs the `claude` CLI. `data/catalog.jsonl` holds 300 starting sources (books, papers, standards, practices, natural systems); the per-chapter details were written from memory and only some are checked, so treat it as a seed list. A cold run on one function of my sub-chat mail system took 2.4 minutes and $0.15 of Claude: the classifier sorted 39 source cards, Claude read 12k characters out of the 103k that were downloaded, and four findings came out (Maildir, Helland's idempotence, I-PASS handoffs, the USPS dead-letter office). Repeat runs come from the cache. Tests: `python3 -m unittest discover -s tests`.

## Where sources come from

Each function starts with several hundred candidates: OpenAlex (papers, including distant fields such as biology, medicine and organizational behavior), Europe PMC, arXiv, Crossref, Open Library and Project Gutenberg for books, a seed catalog of 300 classics, and a list Claude generates per run. On one NVKV run that came to 742 and 646 candidates for its two functions. The classifier sorted 1,404 cards in 19 calls, and Claude read four per function. Of the four slots, one goes to a paper, one to a creative source (fiction, art, sport, crafts) and the rest to distant analogies, so a run is not all computer science.

Optional knowledge bases (`--bases`, off by default): Wikipedia, NASA Lessons Learned, AskNature, patents, ASRS and NTSB incident reports. On my test target they added 143–195 candidates and zero findings, because general-purpose sources scored higher every time, so they stay off until a run shows they help.

Full texts come only from legal open copies: open-access links, arXiv, Unpaywall, public-domain books, and authors' own sites. A book PDF found by title is used only when it sits on the author's site.

## Results on NVKV so far

Six runs on parts of my agent terminal (20 Dec 2026). Each run used several hundred classifier questions and $0.15–0.36 of Claude, and Claude read 9–34 times less text than was downloaded. Of the findings I tested on real logs, four went live and five were refuted:

- the daily sabotage probe now rotates through hard cases; that exposed a judge that caught a hook bypass 0 times out of 3, and after a prompt fix it catches it 3/3 with no new false alarms on 27 honest runs;
- context restore no longer labels an earlier user message as "later" (15 of 56 phrases before, 0 after);
- the Telegram inbox stopped dropping messages after downtime;
- three "lesson decay" ideas from memory research, a race in context editing and an outside watchdog were refuted on the logs and not shipped.

Each function gets its own batch of unrelated controls. If their median transfer score exceeds 0.2, the report flags that function and skips its findings. Other functions continue. If all functions fail, the run stops. This also applies when resuming from a saved set of sources.

Paper searches run up to eight query variants concurrently. Requests to a given host still run one at a time. Use `--set api_parallel=1` for a serial run.

## Use it as a Claude Code skill

You do not need NVKV. Copy `skill/SKILL.md` to `~/.claude/skills/isomorph/SKILL.md` and ask Claude Code: "use isomorph to improve <thing>". The skill describes the same six steps. With a `GEMINI_API_KEY` in your environment the triage runs on Gemini decision-2; without one it falls back to a small Claude model, which is slower and costs more.

## Prior art

The method is not new, and it borrows from:

- Biomimicry Design Spiral (define, biologize, discover, abstract, emulate, evaluate): https://toolbox.biomimicry.org/methods/process
- Design by Analogy and the WordTree method (Linsey et al., ASME 2012)
- TRIZ and AutoTRIZ: https://arxiv.org/abs/2403.13002
- LLM frameworks for design by analogy (Proceedings of the Design Society, 2025)

isomorph adds three things: a cheap classifier in front of every expensive read, mapping each analogy to a concrete place in the target, and a refutation test for each finding.

## License

MIT
