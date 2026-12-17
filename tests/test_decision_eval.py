import json
from pathlib import Path

from app.decisions.policies import QUESTION_SETS
from app.decisions.rules import RuleProvider
from app.decisions.types import DecisionRequest

DATA = Path(__file__).resolve().parents[1] / "app" / "decisions" / "evaldata" / "lead_intent.jsonl"


def test_rule_baseline_accuracy():
    rows = [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]
    provider = RuleProvider()
    correct = 0
    for row in rows:
        request = DecisionRequest(decision_type="lead.intent", input=row["text"],
                                  questions=QUESTION_SETS["lead.intent"])
        output = provider.decide(request)
        predicted = 1 if output["answers"]["is_lead"]["noul"] >= 0.5 else 0
        correct += int(predicted == row["label"])
    assert correct / len(rows) >= 0.8
