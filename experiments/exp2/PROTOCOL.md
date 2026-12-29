# Experiment 2: protocol

Written and committed before any label or scored run.

- **Items:** the 15 unclear items that Experiment 1 did not label or score. They were in the catalogue before Experiment 1. Order: fixed random seed.
- **Unchanged:** the model (qwen3:8b, temperature 0, seed 7, no thinking mode), the rules baseline and the pass mark.
- **Changed:** policy version 2; look-alikes without a score or ranking; a merge is refused until both full records are compared; the agent states the facts it relied on; the gate checks business rules as well as permissions.
- **Pass mark, all three needed, the same as in Experiment 1:** at least 5 more right than rules alone; one-sided exact paired test at 0.05 or less; no more wrong retire answers than rules alone.
- **What is scored:** the agent's recommendation, which is its first proposal with the evidence read. The gate may block it, but never changes it and gives no second try. What happens after the gate is reported separately and does not count towards the pass mark.
- **Stop rule:** if rules alone get more than 10 of 15 right, no agent can gain 5. The model is not run, and the finding is that rules are enough here.
- **One scored run.** No change to code, prompt, policy or labels after it starts. A crash may be resumed; finished items are kept.
- **Labels:** one person. The screen refuses an answer that breaks a hard rule, says which rule, and logs the attempt.
- **Known weakness:** some items appeared as look-alikes on the Experiment 1 screen. The score is also shown without them.
- **It can support:** whether this version beats these rules on these 15 made-up items.
- **It cannot support:** which change helped, how a real catalogue would behave, real savings, or that the agent improved since Experiment 1. The items and the system both changed.
