import json
from pathlib import Path


class ReportGenerator:
    @staticmethod
    def generate_reports(results, output_dir="."):
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        json_path = directory / "results.json"
        md_path = directory / "results.md"
        json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        text = "# APIS Experimental Results\n\nLegacy heuristic simulation. These values do not establish empirical quality, independent human ratings, API cost or production safety.\n\n"
        for result in results:
            text += f"## {result['domain'].replace('_', ' ').title()}\n\n"
            text += (
                "| Simulation metric | Baseline | Adaptive | Delta |\n| --- | --- | --- | --- |\n"
            )
            for metric, value in result["baseline"].items():
                text += f"| {metric} | {value} | {result['adaptive'][metric]} | {result['deltas'][metric]} |\n"
            text += "\n"
        md_path.write_text(text, encoding="utf-8")
        return str(json_path), str(md_path)
