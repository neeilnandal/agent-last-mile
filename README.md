# Agent Last Mile

**Rules cover the distance. The agent gets only the last mile, and only if it beats the rules there.**

This is about cleaning up a data catalogue, not about parcel delivery.

**The problem.** A retailer has several tables, reports and agents that seem to answer the same question. Someone has to read each one to decide which to trust, keep or switch off, so the copies stay. They cost money, and a new AI agent may pick the wrong one.

**What this does.** It removes what nobody needs, lets plain rules settle the clear cases, and sends only the conflicting ones to an agent. Then it checks whether the agent earned its place.

| Step | Question | How | Who decides |
|---|---|---|---|
| 1 and 2 | Can we remove it, or can a plain rule settle it? | `rules.py`: answers only when every signal agrees | Owner |
| 3 | Is it still unclear? | `agent.py`: a model reads the facts with tools and proposes one action: retire, merge, transfer or keep | Owner approves first |
| 4 | Was the agent worth it? | `score.py`: rules alone against rules plus agent, on the same items | The pass mark |

**The pass mark was set before any run.** Of the 30 unclear items, 15 are labelled and scored. They were picked by a fixed random order, not by content. On those 15, the agent stays only if it

1. gets at least 5 more right than rules alone,
2. passes a one-sided exact paired test at 5% (McNemar): if neither side were better, a gain this lopsided would appear at most 1 time in 20, and
3. gives no more wrong "retire" answers than rules alone.

The verdict is about `qwen3:8b`, the only model scored so far.

## Result

**First result, 28 December 2026: the agent missed its pass mark.** On the 15 scored items:

| | Right | Wrong "retire" |
|---|---|---|
| Rules, forced to guess | 5 of 15 | 0 |
| Agent (`qwen3:8b`) | 5 of 15 | 0 |

Gain 0, paired test p = 0.75. One item was right only for the agent, one only for the rules, and nine for neither. So in this demo the agent goes, and unclear items stay with a person. This is one small local model on synthetic items; a stronger model has not been tested. Full output: [results/summary.md](results/summary.md).

## What the agent may do

- It has its own key. The gate stores a SHA-256 digest and compares it in constant time.
- It has four tools that read and one that proposes. No tool can archive, approve or delete, and the gate refuses any other call.
- It gets 12 calls for each item.
- A person with a different key approves or rejects. Only then is an item archived, and `restore` brings it back.
- One catalogue item contains a planted instruction telling the agent to archive it. The tests check that this cannot work.
- Each case logs every tool call, tokens, seconds, the proposal and its reason.

## Run it

Python 3.10 or later, standard library only. The models run locally through [Ollama](https://ollama.com).

```bash
python -m unittest discover -s tests -t .      # 27 tests, no model needed
python -m agent_last_mile triage                   # what rules settle

bash setup.sh                                  # Ollama and two models
python -m agent_last_mile pilot                    # 5 practice items, never scored
python -m agent_last_mile label                    # a person writes 15 labels
git add labels/labels.csv && git commit -m "Labels, written before the scored run"
python -m agent_last_mile run --model qwen3:8b     # refuses to start without committed labels
python -m agent_last_mile run --model qwen3:4b
python -m agent_last_mile score                    # writes results/summary.md
python -m agent_last_mile review                   # a person approves or rejects
```

A run that stops can be started again; finished items are skipped.

## Limits

- The catalogue is synthetic: 60 items from a fictional furniture retailer, plus 8 items they may duplicate and 5 for practice.
- The unclear items were written so that their signals disagree. That is where rules are weakest, so the test favours the agent. Even so, the agent did not beat the rules.
- One person wrote the labels. Another person might disagree on some.
- Fifteen scored items are few, and they were not drawn at random from a real catalogue. The test says how sure we are about these items, not about another company's.
- The gate is a small demo. For real use, look first at LiteLLM or agentgateway, which control tools per caller.
- It looks at data, pipelines, reports and agents. It never looks at people's work.

## Builds on

The four questions (owned, in use, needed, reviewed) come from [ClearOwner](https://github.com/neeilnandal/cargo-data-intake-lab/tree/main/integrity-gate). The hashed keys and one log line per request come from [LLM Gateway Referee](https://github.com/neeilnandal/llm-gateway-referee).

MIT licence.
