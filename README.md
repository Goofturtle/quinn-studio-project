# Quinn Studio starter project

## Files
- `quinn.py`: Quinn's voice assistant and tool integration.
- `buddy.py`: your animated desktop buddy (kept separate).
- `editor.py`: Paint-like editor with movable vector objects, text, imported images, JSON save/load, and PNG export.
- `ai_visualizer.py`: asks the OpenAI Responses API for editable diagram objects.
- `requirements.txt`: Python dependencies.

## Setup
1. Put all Python files in the same folder.
2. Use Python 3.11 or 3.12 in a virtual environment.
3. Install dependencies: `python -m pip install -r requirements.txt`
4. Set your API key as an environment variable:
   - Windows PowerShell: `$env:OPENAI_API_KEY="your-key"`
   - macOS/Linux: `export OPENAI_API_KEY="your-key"`
5. Check that your configured model names are available to your API account. The defaults in `quinn.py` and `ai_visualizer.py` are carried over from your original configuration; change `QUINN_MODEL`, `QUINN_STT`, `QUINN_IMAGE`, or `QUINN_DESIGN_MODEL` if needed.
6. Start Quinn: `python quinn.py`

## Voice commands to try
- "Open the editor."
- "Create an editable diagram of a smart home with a thermostat, temperature sensors, lights, and a controller."
- "Draw a picture of a mountain landscape."

## Important limitations in this starter version
- Diagrams and text are created as separate editable vector objects.
- Generated artwork is inserted as a movable image object. You can move it around, but you cannot directly edit its individual pixels as vector shapes.
- Undo/redo is a basic snapshot implementation. The first version tracks added/removed scene objects, but complex freehand paths and every possible drag edit are not fully represented in saved project JSON yet.
- The original voice/audio stack is preserved in broad structure, but device-specific audio behavior and API model availability need to be tested on your computer.
