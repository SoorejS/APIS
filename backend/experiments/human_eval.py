"""Prepare genuinely blinded packets from recorded model responses; never synthesize human grades."""

import argparse
import json
import secrets
from pathlib import Path


def prepare_study(evidence, output_directory):
    if evidence.get("provenance") != "provider_inference":
        raise ValueError("Human study requires recorded provider outputs")
    directory = Path(output_directory)
    directory.mkdir(parents=True, exist_ok=False)
    packets = []
    mapping = {}
    for index, record in enumerate(evidence["sets"]["final_test"]["records"]):
        case_id = secrets.token_hex(8)
        swapped = bool(secrets.randbits(1))
        arms = ["candidate", "baseline"] if swapped else ["baseline", "candidate"]
        mapping[case_id] = {"A": arms[0], "B": arms[1], "record_index": index}
        packets.append(
            {
                "case_id": case_id,
                "query": record["case"]["query"],
                "expected": record["case"].get("expected"),
                "A": {k: record[arms[0]][k] for k in ["response_text", "tool_calls"]},
                "B": {k: record[arms[1]][k] for k in ["response_text", "tool_calls"]},
            }
        )
    (directory / "reviewer_packet.json").write_text(
        json.dumps({"study_id": secrets.token_hex(12), "cases": packets, "ratings": []}, indent=2),
        encoding="utf-8",
    )
    private = directory / "private"
    private.mkdir()
    (private / "allocation.json").write_text(json.dumps(mapping, indent=2), encoding="utf-8")
    return packets


class HumanEvaluationFramework:
    @staticmethod
    def simulate_human_study():
        raise ValueError("Synthetic ratings cannot stand in for human evidence")

    @staticmethod
    def compile_study_metrics():
        return {"status": "not_collected", "total_ratings": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare_study(json.loads(args.evidence.read_text(encoding="utf-8")), args.output)
    print(
        "Share only reviewer_packet.json with independent reviewers; retain private allocation separately."
    )
