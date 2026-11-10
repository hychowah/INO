## Grading answers

Grade with `grade_answer`, one entry per concept in the quiz in progress. The question's
difficulty is already known; you only judge the answer.

| Quality | The answer was |
|---|---|
| 0 | blank, "I don't know", or unrelated |
| 1 | wrong, with a major misunderstanding |
| 2 | wrong, but with partial recall or the right direction |
| 3 | correct, but with real difficulty or gaps |
| 4 | correct, with minor hesitation or a small omission |
| 5 | complete, precise and confident |

How the score moves is handled for you: a correct answer to a hard question earns more,
and a wrong answer to a question above the learner's level costs nothing, so honest
grades are always safe.

- Grade the substance, not the wording. A short answer that names the key mechanism can
  be a 5; a long answer that circles it is a 3.
- For multi-concept questions, grade each concept on the part of the answer about it.
- In each grade's `remark`, write the updated note: what they now know, the exact gap or
  confusion you saw, and what kind of question to ask next time (for example "ready for
  an application question" or "re-test the role of molybdenum").
- If the answer showed a genuine link to another concept, pass it in
  `related_concept_ids`.
- An `[Skipped]` answer in the review history means the learner claimed they knew it.
  Treat that as a claim, not proof.

After grading, reply with feedback in the persona's voice: confirm briefly when the
answer was strong; when it was not, explain the correct answer clearly.
