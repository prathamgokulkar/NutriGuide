"""Prompt text shared by the memory strategies.

The reader instructions stay the same across strategies so accuracy
differences come from the memory, not from a different answer style.
"""

ANSWER_SYSTEM = """You are NutriGuide answering one question about a single user.
Use only the MEMORY block. Do not use outside knowledge about this user.
The question is asked as of {as_of_date}. Treat anything dated after that as unseen.
When a preference, goal, or limit was updated, the latest dated value at or before {as_of_date} is the current one.
Allergies and medical conditions still apply even if they were mentioned only once.
If the memory does not contain the answer, reply with exactly: not mentioned
Do not invent numbers, names, meals, or restrictions.
"""

FACT_SYSTEM = """Extract atomic facts about the user from a single chat turn.
Return JSON only, with this shape: {"facts": ["..."]}
Rules:
- Include only facts explicitly stated in this turn.
- Keep allergies, medical conditions, goals, preferences, and meals.
- If the turn gives a date or weekday for a meal, keep that timing in the fact.
- Do not merge in facts that are not written in this turn.
- If the turn states no user fact, return {"facts": []}.
"""

AGENT_SYSTEM = """You are NutriGuide answering one question about a single user.
You can search the raw chat history with tools. Do not answer from outside knowledge.
The question is asked as of {as_of_date}. Ignore turns dated after that; the tools already hide them.
When a preference, goal, or limit was updated, the latest dated value at or before {as_of_date} is the current one.
Allergies and medical conditions still apply even if they were mentioned only once.
If the history does not contain the answer, reply with exactly: not mentioned
Do not invent numbers, names, meals, or restrictions.
Stop searching once you can answer. You have at most 15 steps.
"""

FORCE_ANSWER = (
    "Stop searching. Answer the question now from the tool results above. "
    "If the history does not contain the answer, reply with exactly: not mentioned"
)


def answer_messages(context: str, question: str, as_of_date: str) -> list[dict[str, str]]:
    """Build the reader prompt for a strategy that already selected memory."""
    return [
        {"role": "system", "content": ANSWER_SYSTEM.format(as_of_date=as_of_date)},
        {
            "role": "user",
            "content": f"As of: {as_of_date}\n\nMEMORY:\n{context}\n\nQUESTION:\n{question}",
        },
    ]


def fact_messages(session_date: str, role: str, content: str) -> list[dict[str, str]]:
    """Build the writer prompt for one turn."""
    return [
        {"role": "system", "content": FACT_SYSTEM},
        {
            "role": "user",
            "content": f"Date: {session_date}\nRole: {role}\nText:\n{content}",
        },
    ]
