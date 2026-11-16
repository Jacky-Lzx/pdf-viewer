"""Highlight literal repeated spaces using host-provided text geometry."""
import json
import sys


def reply(request):
    if request["api_version"] != 2:
        raise ValueError("Unsupported Pagewing API")
    result = {"id": request["id"], "capture_keys": []}
    context = request["context"]
    if "lines" in context:
        alpha = round(context.get("settings", {}).get("opacity", 0.45) * 255)
        rectangles = [
            {"rect": run["rect"], "color": [255, 145, 0, alpha]}
            for line in context["lines"]
            for run in line.get("space_runs", [])
            if run["count"] >= 2
        ][:256]
        result["scene"] = {"pages": [{
            "page": context["page"], "rectangles": rectangles,
        }]}
    return result


if __name__ == "__main__":
    for raw in sys.stdin:
        print(json.dumps(reply(json.loads(raw))), flush=True)
