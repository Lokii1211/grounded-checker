"""Four demo cases: grounded, changed number, added unsupported detail,
and one known failure (negation) the checker honestly misses.

Run: python3 examples.py
"""

import json

from grounded_checker import check_grounded

SOURCE = (
    "PostPilot costs ₹1,999 per month. It writes LinkedIn posts in the "
    "customer's voice and emails them for approval. Meera Nair founded "
    "PostPilot in Bengaluru in 2026."
)

CASES = [
    ("1. Fully grounded",
     "PostPilot costs ₹1,999 per month and writes LinkedIn posts in the customer's voice."),
    ("2. Changed number",
     "PostPilot costs ₹3,500 per month."),
    ("3. Added unsupported detail",
     "PostPilot costs ₹1,999 per month. PostPilot also offers a free mobile app for iPhone users."),
    ("4. KNOWN FAILURE — negation (checker misses this, see README)",
     "PostPilot does not email posts for approval."),
]

if __name__ == "__main__":
    for title, answer in CASES:
        print(f"\n{title}\nAnswer: {answer}")
        print(json.dumps(check_grounded(SOURCE, answer).to_dict(), indent=2))
