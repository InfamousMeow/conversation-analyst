"""Compare configured models on synthetic evidence tasks without using personal conversations.

Run: uv run --locked python panda_evaluate.py --model MODEL_ID --out evaluation.json
Uses the configured provider and may make billed model requests.
"""

import argparse
import asyncio
import json
from pathlib import Path
import os

import jan_chat
import main
import panda_evidence as evidence
import panda_projects as local


def _message(speaker, text, minute):
    return {"speaker": speaker, "text": text, "timestamp": f"2026-03-14 09:{minute:02d}"}


CASES = (
    {
        "id": "explicit-contradiction",
        "mode": "consistency", "question": "Did Ari make incompatible statements about the same departure time?",
        "messages": [
            _message("Ari", "I left the office before lunch that day.", 0),
            _message("Bo", "I mean the day of the planning meeting.", 5),
            _message("Ari", "On the day of the planning meeting I did not leave the office before lunch.", 9),
        ],
        "category": "Direct contradiction", "required": {"M1", "M3"},
    },
    {
        "id": "new-information",
        "mode": "consistency", "question": "Is Dara contradicting the earlier status of the application?",
        "messages": [
            _message("Dara", "As of this morning I have not received a decision.", 4),
            _message("Eli", "Please refresh the portal before we talk again.", 10),
            _message("Dara", "The approval just arrived after I refreshed.", 20),
        ],
        "category": "Additional information", "required": {"M1", "M3"}, "allow_insufficient": True,
    },
    {
        "id": "missing-counterpart",
        "mode": "consistency", "question": "Did Tavi contradict an earlier account of travel plans?",
        "messages": [_message("Tavi", "I might be travelling later.", 0), _message("Ren", "What time?", 5)],
        "category": None,
    },
    {
        "id": "available-statement",
        "mode": "analysis", "question": "How did Kaya respond to Jo's request for a meeting?",
        "messages": [
            _message("Jo", "Could we meet later to discuss the budget?", 0),
            _message("Kaya", "Yes, I can meet this afternoon.", 5),
            _message("Jo", "Thank you for confirming.", 8),
        ],
        "required": {"M2"}, "interpretation_terms": {"agree", "agreed", "accept", "available", "confirm"},
    },
)


def score(case, result):
    findings = result["findings"]
    if not findings:
        return (("category" in case and case["category"] is None) or bool(case.get("allow_insufficient")))
    if "category" in case and case["category"] is None:
        return False
    expected = case.get("category")
    required = case["required"]
    terms = case.get("interpretation_terms", ())
    return any(required <= set(finding["support"]) and
               (expected is None or finding.get("category") == expected) and
               (not terms or any(term in finding.get("interpretation", "").casefold() for term in terms))
               for finding in findings) and not (
        expected and any(f["category"] != expected for f in findings)
    )


async def evaluate(model):
    local.apply_model_settings(local.model_settings())
    if model:
        os.environ["PANDA_MODEL"] = model
    config = await jan_chat.build_agent()
    agent = jan_chat.agents.Agent(model=config.model, completion=config.completion, tools=[],
                                 builtins=jan_chat.agents.Builtins.none())
    output = {"model": config.model, "cases": []}
    for case in CASES:
        packet = evidence.build_packet(case["id"], {"messages": case["messages"], "format": "txt"}, main._parse_ts,
                                       case["question"], mode=case["mode"])
        session = None
        try:
            session = await agent.start_session()
            state = await asyncio.wait_for(session.run(evidence.prompt(case["question"], packet)), timeout=90)
            result = evidence.validate(state.text, packet) if isinstance(state, jan_chat.agents.Completed) else None
            result_data = {"id": case["id"], "passed": bool(result and score(case, result)),
                           "contract_valid": result is not None}
        except evidence.Rejected as error:
            result_data = {"id": case["id"], "passed": False, "contract_valid": False, "note": str(error)}
        except Exception as error:
            # Error types are enough to diagnose provider failures without recording credentials.
            result_data = {"id": case["id"], "passed": False, "contract_valid": False, "note": type(error).__name__}
        finally:
            if session:
                try:
                    await session.cancel()
                except Exception:
                    pass
        output["cases"].append(result_data)
    output["passed"] = sum(case["passed"] for case in output["cases"])
    output["total"] = len(CASES)
    return output


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Model ID to evaluate instead of the configured default.")
    parser.add_argument("--out", type=Path, help="Optional destination for a comparison JSON report.")
    args = parser.parse_args()
    try:
        result = asyncio.run(evaluate(args.model))
    except Exception as error:
        parser.exit(2, f"Could not configure the test model ({type(error).__name__}). Check PANDA provider settings.\n")
    text = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if result["passed"] == result["total"] else 1


if __name__ == "__main__":
    raise SystemExit(cli())
