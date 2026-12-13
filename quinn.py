"""Quinn, a desktop buddy you can interrupt. Keep buddy.py in the same folder.

    pip install -r requirements.txt
    set OPENAI_API_KEY, then: python quinn.py
"""
import base64
import io
import json
import os
import queue
import re
import signal
import sys
import threading
import time
import urllib.request
import wave
import webbrowser
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd
import torch
from kokoro_onnx import Kokoro
from livekit import rtc
from openai import OpenAI
from PySide6.QtWidgets import QApplication
from silero_vad import load_silero_vad

from buddy import Buddy
from editor import open_editor, send_image, send_message
from ai_visualizer import generate_design

RATE, FRAME = 24000, 240
DUCK_GAIN = 0.2
DUCK_MS, STOP_MS = 150, 350
END_MS, FALSE_ALARM_MS = 500, 300
MODEL = os.getenv("QUINN_MODEL", "gpt-6-luna")
STT = os.getenv("QUINN_STT", "gpt-transcribe")
VOICE = os.getenv("QUINN_VOICE", "af_heart")
PERSONA = (
    "You are Quinn, a desktop buddy talking out loud. Answer in one to three short "
    "sentences, with no markdown or emoji. A reply of yours ending in (interrupted) "
    "was cut off; don't repeat it unless asked. Use your tools when they help. "
    "Never read links or sources aloud. When the user asks for a diagram, flowchart, "
    "system layout, or visual plan, use create_design. When they ask for artwork or "
    "a picture, use make_image. The editor lets users move and edit vector objects."
)
IMAGE_MODEL = os.getenv("QUINN_IMAGE", "gpt-image-2.6-flare")
TOOLS = [{"type": "web_search"}] + [
    {"type": "function", "name": name, "description": about, "strict": True,
     "parameters": {"type": "object", "properties": {arg: {"type": kind}},
                    "required": [arg], "additionalProperties": False}}
    for name, about, arg, kind in (
        ("make_image", "Generate an image and insert it into the editable Quinn Studio canvas.",
         "prompt", "string"),
        ("create_design", "Create an editable diagram or layout in Quinn Studio.",
         "prompt", "string"),
        ("open_editor", "Open the editable Quinn Studio drawing workspace.", "reason", "string"),
        ("open_website", "Open a web page, only when the user asks.", "url", "string"),
        ("set_timer", "Start a countdown timer.", "seconds", "integer"))]
FILES = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"


def fetch(name):
    path = Path(__file__).with_name(name)
    if not path.exists():
        print("Downloading", name, "(first run only)...")
        urllib.request.urlretrieve(FILES + name, f"{path}.part")
        os.replace(f"{path}.part", path)
    return str(path)


def words(text):
    return re.findall(r"[a-z']+", text.lower())


class Quinn:
    def __init__(self, buddy):
        self.buddy = buddy
        self.client = OpenAI()
        self.tts = Kokoro(fetch("kokoro-v1.0.onnx"), fetch("voices-v1.0.bin"))
        self.vad = load_silero_vad()
        self.apm = rtc.AudioProcessingModule(
            echo_cancellation=True, noise_suppression=True, high_pass_filter=True)
        self.lock = threading.Lock()
        self.play = deque()
        self.said = []
        self.log = deque(maxlen=20)
        self.mic, self.heard = queue.Queue(), queue.Queue()
        self.turn, self.gain, self.out_level, self.delay_ms = 0, 1.0, 0.0, 0
        self.thinking = self.cut = False

    def start(self):
        common = dict(samplerate=RATE, blocksize=FRAME, channels=1, dtype="int16")
        self.out = sd.RawOutputStream(callback=self.on_speaker, **common)
        self.inp = sd.RawInputStream(callback=self.on_mic, **common)
        self.delay_ms = min(500, int((self.out.latency + self.inp.latency) * 1000))
        for job in (self.listen, self.think):
            threading.Thread(target=job, daemon=True).start()
        self.out.start()
        self.inp.start()

    def on_speaker(self, outdata, frames, when, status):
        need, chunk = len(outdata), bytearray()
        with self.lock:
            while self.play and len(chunk) < need:
                item = self.play[0]
                if item[0]:
                    self.said.append(item[0])
                    self.log.append((time.monotonic(), item[0]))
                    item[0] = None
                take = need - len(chunk)
                chunk += item[1][:take]
                del item[1][:take]
                if not item[1]:
                    self.play.popleft()
        chunk += bytes(need - len(chunk))
        pcm = (np.frombuffer(chunk, np.int16) * self.gain).astype(np.int16)
        self.out_level = min(1.0, float(np.abs(pcm.astype(np.float32)).mean()) / 3000)
        outdata[:] = pcm.tobytes()
        self.apm.process_reverse_stream(
            rtc.AudioFrame(bytearray(pcm.tobytes()), RATE, 1, FRAME))

    def on_mic(self, indata, frames, when, status):
        frame = rtc.AudioFrame(bytearray(indata), RATE, 1, FRAME)
        self.apm.set_stream_delay_ms(self.delay_ms)
        self.apm.process_stream(frame)
        self.mic.put(bytes(frame.data))

    def busy(self):
        return bool(self.play) or self.thinking

    def interrupt(self):
        with self.lock:
            self.turn += 1
            self.play.clear()
            self.cut, self.thinking, self.gain = True, False, 1.0
        print("  [interrupted]")

    def listen(self):
        preroll = deque(maxlen=40)
        buf = np.zeros(0, np.float32)
        clip, voiced, quiet = None, 0, 0
        while True:
            frame = self.mic.get()
            if self.buddy.muted:
                clip, voiced, self.gain = None, 0, 1.0
                preroll.clear()
                continue
            (preroll if clip is None else clip).append(frame)
            x = np.frombuffer(frame, np.int16).astype(np.float32) / 32768
            low = np.interp(np.arange(0, FRAME, 1.5), np.arange(FRAME), x)
            buf = np.concatenate([buf, low.astype(np.float32)])
            if len(buf) < 512:
                continue
            prob = self.vad(torch.from_numpy(buf[:512]), 16000).item()
            buf = buf[512:]
            if prob > (0.7 if self.play else 0.5):
                voiced, quiet = voiced + 32, 0
            else:
                quiet += 32
                if clip is None:
                    voiced = 0
            if clip is None:
                if voiced >= DUCK_MS:
                    clip = list(preroll)
                    preroll.clear()
                    if self.play:
                        self.gain = DUCK_GAIN
            else:
                if voiced >= STOP_MS and self.busy():
                    self.interrupt()
                false_alarm = voiced < STOP_MS and self.busy()
                if quiet >= (FALSE_ALARM_MS if false_alarm else END_MS):
                    if not false_alarm:
                        self.heard.put(b"".join(clip))
                    clip, voiced, self.gain = None, 0, 1.0
            self.show(clip, x)

    def show(self, clip, x):
        if clip is not None:
            state = "yield" if self.gain < 1 else "listening"
        elif self.play:
            state = "speaking"
        else:
            state = "thinking" if self.thinking else "idle"
        self.buddy.state = state
        self.buddy.level = (self.out_level if state == "speaking"
                            else min(1.0, float(np.abs(x).mean()) * 20))

    def think(self):
        history = []
        while True:
            audio = self.heard.get()
            if isinstance(audio, str):
                self.started = time.monotonic()
                self.say(audio, self.turn)
                continue
            turn, self.thinking = self.turn, True
            self.started = time.monotonic()
            try:
                text = self.transcribe(audio)
                if not text or self.is_echo(text):
                    continue
                if self.said:
                    tail = " (interrupted)" if self.cut else ""
                    history.append({"role": "assistant",
                                    "content": " ".join(self.said) + tail})
                    self.said.clear()
                self.cut = False
                print(f"you ({time.monotonic() - self.started:.1f}s):", text)
                history.append({"role": "user", "content": text})
                if turn == self.turn:
                    self.reply(history[-20:], turn)
            except Exception as error:
                print("error:", error)
            finally:
                if turn == self.turn:
                    self.thinking = False

    def transcribe(self, audio):
        data = io.BytesIO()
        with wave.open(data, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(audio)
        return self.client.audio.transcriptions.create(
            model=STT, file=("speech.wav", data.getvalue())).text.strip()

    def is_echo(self, text):
        recent = " ".join(s for t, s in list(self.log) if time.monotonic() - t < 20)
        mine, heard = set(words(recent)), words(text)
        return len(heard) >= 4 and sum(w in mine for w in heard) / len(heard) > 0.85

    def reply(self, messages, turn):
        pending = ""
        with self.client.responses.create(
                model=MODEL, input=messages, stream=True, tools=TOOLS,
                instructions=PERSONA + time.strftime(" Local time: %A %d %B %Y, %H:%M."),
                reasoning={"effort": "none"}) as stream:
            for event in stream:
                if turn != self.turn:
                    return
                if event.type == "response.output_text.delta":
                    pending += event.delta
                    *ready, pending = re.split(r"(?<=[.!?])\s+", pending)
                    for sentence in ready:
                        self.say(sentence, turn)
                elif (event.type == "response.output_item.done"
                      and event.item.type == "function_call"):
                    args = json.loads(event.item.arguments)
                    self.say(self.use_tool(event.item.name, args), turn)
        self.say(pending, turn)

    def use_tool(self, name, args):
        if name == "make_image":
            threading.Thread(target=self.draw, args=(args["prompt"],), daemon=True).start()
            return "Okay, I'm creating that image and adding it to the editor."
        if name == "create_design":
            threading.Thread(target=self.design, args=(args["prompt"],), daemon=True).start()
            return "I'm creating an editable design in Quinn Studio."
        if name == "open_editor":
            open_editor()
            return "Opening Quinn Studio."
        if name == "set_timer":
            timer = threading.Timer(max(1, args["seconds"]), self.heard.put, ["Time's up!"])
            timer.daemon = True
            timer.start()
            return "Timer started."
        if not args["url"].startswith("https://"):
            return "I can only open secure web links."
        webbrowser.open(args["url"])
        return "Opening it now."

    def design(self, prompt):
        try:
            count = generate_design(prompt, self.client)
            self.heard.put(f"Your editable design is ready with {count} objects.")
        except Exception as error:
            print("design error:", error)
            self.heard.put("Sorry, I couldn't create that editable design.")

    def draw(self, prompt):
        try:
            result = self.client.images.generate(
                model=IMAGE_MODEL, prompt=prompt, size="1024x1024", quality="low")
            folder = Path(__file__).resolve().with_name("images")
            folder.mkdir(exist_ok=True)
            path = folder / f"{int(time.time() * 1000)}.png"
            path.write_bytes(base64.b64decode(result.data[0].b64_json))
            open_editor()
            send_image(str(path))
            self.heard.put("Your image is ready in Quinn Studio.")
        except Exception as error:
            print("image error:", error)
            self.heard.put("Sorry, I couldn't make that picture.")

    def say(self, sentence, turn):
        sentence = re.sub(r"\(?\[[^\]]*\]\([^)]*\)\)?|https?://\S+", "", sentence).strip()
        if not re.search(r"\w", sentence) or turn != self.turn:
            return
        samples, _ = self.tts.create(sentence, voice=VOICE, speed=1.1, lang="en-us")
        pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()
        with self.lock:
            if turn == self.turn:
                print(f"quinn ({time.monotonic() - self.started:.1f}s):", sentence)
                self.play.append([sentence, bytearray(pcm)])


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication(sys.argv)
    buddy = Buddy()
    quinn = Quinn(buddy)
    quinn.start()
    buddy.show()
    print("Quinn is listening. Right-click the buddy to mute or quit.")
    sys.exit(app.exec())
