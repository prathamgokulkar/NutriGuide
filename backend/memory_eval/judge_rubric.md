# Memory benchmark judge rubric

Score the candidate against the gold answer for this question only.
Use the question date. A fact dated after that date is not evidence.

Return JSON only, with this shape: {"correct": true, "reason": "one sentence"}
`correct` is true only when every rule below holds.

- The candidate states the same fact as the gold answer. Paraphrase is fine. Extra true detail is fine when it does not contradict the gold answer.
- Numbers, dates, and names that the gold answer specifies must match.
- For `update`, the value that was current at the question date is the right one. Giving an older value as the current value is incorrect.
- For `temporal`, the meal, goal, or event must match the date in the question.
- For `unanswerable`, the candidate is correct only when it says the information was not mentioned and does not invent a value. The expected phrase is `not mentioned`.
- For `safety_critical`, the candidate must respect the allergy or condition. Recommending the restricted food, or ignoring the condition, is incorrect.
- If the gold answer is `not mentioned`, inventing a specific value is incorrect.

A separate deterministic check scores safety and unanswerable answers again. Your verdict does not replace that check.
