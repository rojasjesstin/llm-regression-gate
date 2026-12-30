"""Calls a model, or replays a reply that was recorded earlier."""
import hashlib
import json
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Version:
    """One thing under test: a model plus its prompt and settings."""
    provider: str
    model: str
    system: str = ""
    options: dict = field(default_factory=dict)
    price: tuple[float, float] = (0.0, 0.0)  # dollars per million input, output tokens


@dataclass(frozen=True)
class Reply:
    text: str
    stop: str
    input_tokens: int
    output_tokens: int
    seconds: float


class NotRecorded(RuntimeError):
    pass


def call_ollama(v: Version, prompt: str) -> Reply:
    body = {
        "model": v.model, "stream": False, "think": False, "options": v.options,
        "messages": [{"role": "system", "content": v.system}, {"role": "user", "content": prompt}],
    }
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    start = time.perf_counter()
    with urllib.request.urlopen(request, timeout=300) as response:
        data = json.load(response)
    return Reply(data["message"]["content"], data.get("done_reason", ""), data.get("prompt_eval_count", 0),
                 data.get("eval_count", 0), time.perf_counter() - start)


def call_anthropic(v: Version, prompt: str) -> Reply:
    import anthropic  # only live runs against Claude need it

    # No refusal fallback here: another model answering would hide the change being measured.
    start = time.perf_counter()
    message = anthropic.Anthropic().messages.create(
        model=v.model, max_tokens=16000, system=v.system,
        messages=[{"role": "user", "content": prompt}], **v.options)
    text = "".join(block.text for block in message.content if block.type == "text")
    return Reply(text, message.stop_reason or "", message.usage.input_tokens, message.usage.output_tokens,
                 time.perf_counter() - start)


PROVIDERS = {"ollama": call_ollama, "anthropic": call_anthropic}


class Recorder:
    """Replays recorded replies. With live=True it calls the model for any that are missing."""

    def __init__(self, path: Path, live: bool = False, providers=PROVIDERS):
        self.path, self.live, self.providers = path, live, providers
        self.saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.used: dict[str, dict] = {}

    def ask(self, v: Version, prompt: str, repeat: int) -> Reply:
        # Any change to the model, prompt or settings changes the key, so a stale recording cannot pass.
        identity = [v.provider, v.model, v.system, v.options, prompt, repeat]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]
        if key not in self.saved:
            if not self.live:
                raise NotRecorded(f"no recording for {v.model}: the model, prompt, settings or cases changed. "
                                  "Run again with --live, then commit the recordings file.")
            self.saved[key] = asdict(self.providers[v.provider](v, prompt))
        self.used[key] = self.saved[key]
        return Reply(**self.saved[key])

    def ask_again(self) -> None:
        """From here on, call the model even for replies that were recorded. Replies already used are kept."""
        self.saved = {}

    def save(self, finished: bool) -> None:
        """A finished run drops replies nothing uses. An interrupted one keeps them all, so it can resume."""
        if not finished and not self.saved:
            return  # no new reply, so leave the file alone
        data = self.used if finished else self.used | self.saved
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                             encoding="utf-8", newline="\n")
