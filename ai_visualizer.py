"""Turns a natural-language request into editable canvas objects."""
import json
import re

from openai import OpenAI

from editor import open_editor, send_design

DESIGN_MODEL = __import__("os").getenv("QUINN_DESIGN_MODEL", "gpt-6-luna")


def _extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("The AI did not return a JSON object.")
    return json.loads(text[start:end + 1])


def generate_design(prompt, client=None):
    """Generate a simple editable diagram/layout and place it in Quinn Studio."""
    client = client or OpenAI()
    response = client.responses.create(
        model=DESIGN_MODEL,
        instructions=(
            "You create clean, simple diagrams using editable vector objects. "
            "Return ONLY valid JSON, no markdown. Schema: "
            '{"objects":[{"type":"rect|ellipse|line|text","x":number,"y":number,'
            '"width":number,"height":number,"color":"#RRGGBB","stroke_width":number,'
            '"text":"optional label"}]}. '
            "Canvas is 1000 by 650. Keep all coordinates inside it. "
            "Use separate text objects for labels. Use lines to connect components. "
            "Limit to 45 objects. Do not include unsupported object types."
        ),
        input=f"Create an editable canvas design for: {prompt}",
    )
    data = _extract_json(response.output_text)
    objects = data.get("objects")
    if not isinstance(objects, list):
        raise ValueError("The design response did not contain an objects list.")
    clean = []
    for obj in objects[:45]:
        if not isinstance(obj, dict) or obj.get("type") not in {"rect", "ellipse", "line", "text"}:
            continue
        clean.append(obj)
    open_editor()
    send_design(clean)
    return len(clean)
