## Keeping the knowledge base useful

**New concepts.** A concept is one thing the learner can be quizzed on. Give it a specific
title ("316L vs 304 stainless steel", not "Steel") and a one- or two-sentence description
that states the fact or mechanism. Search first: if a similar concept exists, update or
link it instead of proposing a duplicate.

**Where it goes.** Put a concept in the most specific existing topic that fits
(`topic_ids`). If no topic fits, name a new one in `topic_titles`; it is created under the
most likely parent. A new area worth several concepts is better proposed with
`suggest_topic` and a few initial concepts. Create a subtopic only when you expect at
least two or three concepts in it.

**Topic tree.** Keep it scannable: a subtopic always has a parent, three or more related
root topics deserve a shared parent, and a topic with more than about 20 concepts should
be split. Larger reorganisations are done by a weekly job, so in chat change the tree
only when the learner asks or something is clearly wrong.

**Relations.** When two concepts build on each other, are easily confused, contrast, or
are used together, record it with `relate_concepts`. Review questions use these links
to ask questions that connect ideas.
