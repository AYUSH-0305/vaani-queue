"""Measure the real Sarvam API on google/fleurs clips. Needs SARVAM_API_KEY, set or in .env.

    uv run --project backend python backend/benchmark.py           writes results/benchmark/
    uv run --project backend python backend/benchmark.py --mock    checks this script only

It stops at the first 402 and never sends more audio than the budget allows, counted across runs.
"""

import argparse
import csv
import io
import json
import math
import random
import re
import statistics
import sys
import tarfile
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jiwer
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from vaani.audio import probe
from vaani.sarvam import Failure, SarvamClient, SarvamError, SarvamHttp, Transcript

ROOT = Path(__file__).parents[1]
CACHE = ROOT / ".benchmark-cache"
LEDGER = CACHE / "audio-seconds-sent.json"

FLEURS = "https://huggingface.co/datasets/google/fleurs/resolve"
REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
LANGUAGES = {"hi_in": "hi-IN", "ta_in": "ta-IN", "te_in": "te-IN", "bn_in": "bn-IN"}
MODEL = "saaras:v4"

PRICING_PAGE = "https://docs.sarvam.ai/api/getting-started/pricing.md"
BUDGET_RUPEES = 80
GST = 0.18  # The pricing page says GST is extra. 18% is our assumption and is not on that page.
BATCH_GAP_SECONDS = 3.2  # Batch allows 20 calls a minute on Pay as you go.
POLL_SECONDS = 6
REST_MAX_SECONDS = 29.5  # REST refuses longer clips, which would look like an API error here.


class Key(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    sarvam_api_key: SecretStr = SecretStr("")


@dataclass(frozen=True)
class Clip:
    language: str
    name: str
    path: Path
    seconds: float
    reference: str


@dataclass
class Outcome:
    api: str
    language: str
    clip: str
    audio_seconds: float
    ok: bool
    latency_seconds: float
    reference: str
    transcript: str | None = None
    error: str | None = None


class OverBudgetError(Exception):
    pass


# --- budget ---


def work_out_budget() -> dict[str, Any]:
    page = httpx.get(PRICING_PAGE, timeout=30).raise_for_status().text
    row = re.search(r"\| Speech to Text \(REST[^|]*\|\s*₹([\d.]+)", page)
    credits_line = re.search(r"₹([\d,]+) worth of free credits", page)
    if row is None or credits_line is None:
        sys.exit(f"Could not read the price from {PRICING_PAGE}. Check the page by hand first.")
    price = float(row[1])
    free_credits = float(credits_line[1].replace(",", ""))
    spend = min(BUDGET_RUPEES, free_credits)
    return {
        "read_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": PRICING_PAGE,
        "price_rupees_per_minute": price,
        "gst_assumed": GST,
        "budget_rupees": BUDGET_RUPEES,
        "free_credits_rupees": free_credits,
        "calculation": f"floor(min({BUDGET_RUPEES}, {free_credits:g}) / ({price} * {1 + GST}))",
        "max_real_audio_minutes": math.floor(spend / (price * (1 + GST))),
    }


class Budget:
    """Counts audio before it is sent, and remembers it between runs."""

    def __init__(self, max_minutes: float, ledger: Path) -> None:
        self._max = max_minutes * 60
        self._ledger = ledger
        self._lock = threading.Lock()
        self.used = json.loads(ledger.read_text()) if ledger.exists() else 0

    def take(self, seconds: float) -> None:
        with self._lock:
            needed = self.used + math.ceil(seconds)
            if needed > self._max:
                raise OverBudgetError
            self.used = needed
            self._ledger.write_text(json.dumps(self.used))


# --- clips ---


def fetch_clips(config: str, count: int) -> list[Clip]:
    """Take the first clips of the test archive, so only the start of it is downloaded."""
    folder = CACHE / REVISION[:8] / config
    folder.mkdir(parents=True, exist_ok=True)
    table = folder / "test.tsv"
    if not table.exists():
        url = f"{FLEURS}/{REVISION}/data/{config}/test.tsv"
        table.write_bytes(
            httpx.get(url, follow_redirects=True, timeout=60).raise_for_status().content
        )
    with table.open(encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        references = {row[1]: row[2] for row in rows}

    if len(list(folder.glob("*.wav"))) < count:
        url = f"{FLEURS}/{REVISION}/data/{config}/audio/test.tar.gz"
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            source = io.BufferedReader(_Stream(response))
            with tarfile.open(fileobj=source, mode="r|gz") as archive:
                saved = 0
                for member in archive:
                    name = Path(member.name).name
                    content = archive.extractfile(member) if name in references else None
                    if content is None:
                        continue
                    (folder / name).write_bytes(content.read())
                    saved += 1
                    if saved == count:
                        break
    clips = []
    for path in sorted(folder.glob("*.wav"))[:count]:
        seconds = probe(path, max_seconds=7200).duration_seconds
        clips.append(Clip(LANGUAGES[config], path.name, path, seconds, references[path.name]))
    return clips


class _Stream(io.RawIOBase):
    def __init__(self, response: httpx.Response) -> None:
        self._chunks = response.iter_bytes(65536)
        self._rest = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        if not self._rest:
            self._rest = next(self._chunks, b"")
        size = min(len(buffer), len(self._rest))
        buffer[:size] = self._rest[:size]
        self._rest = self._rest[size:]
        return size


# --- measurement ---


class Pacer:
    """Keeps batch calls under the per-minute limit.

    The waiting counts towards batch latency, since a caller on this plan would wait too.
    """

    def __init__(self, gap: float) -> None:
        self._gap = gap
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self._gap
        time.sleep(start - now)


def run_rest(client: SarvamClient, clip: Clip, _: Pacer) -> Transcript:
    return client.transcribe(clip.path, clip.name, "audio/wav", clip.language)


def run_batch(client: SarvamClient, clip: Clip, pacer: Pacer) -> Transcript:
    pacer.wait()
    job = client.create_job(clip.language, None).job_id
    pacer.wait()
    client.put_audio(client.upload_link(job, clip.name), clip.path, "audio/wav")
    pacer.wait()
    client.start_job(job)
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        pacer.wait()
        status = client.job_status(job)
        if status.finished:
            output = status.output_file()
            if output is None:
                raise SarvamError(Failure.INVALID, "job_failed", status.failure_reason())
            pacer.wait()
            return client.fetch_result(client.download_link(job, output))
    raise SarvamError(Failure.RETRY, "too_slow", "No result after 15 minutes")


def measure(
    api: str, clips: list[Clip], client: SarvamClient, budget: Budget, pacer: Pacer, workers: int
) -> list[Outcome]:
    """One try per clip. A retry would hide the error rate and blur the latency."""
    action = {"rest": run_rest, "batch": run_batch}[api]
    stop = threading.Event()

    def one(clip: Clip) -> Outcome | None:
        if stop.is_set():
            return None
        try:
            budget.take(clip.seconds)
        except OverBudgetError:
            stop.set()
            return None
        started = time.perf_counter()
        text, error = None, None
        try:
            text = action(client, clip, pacer).transcript
        except SarvamError as failure:
            error = f"{failure.status or ''} {failure.code}: {failure.message}".strip()
            if failure.status in {402, 403}:
                stop.set()
        took = time.perf_counter() - started
        print(f"{api:5} {clip.language} {clip.name} {took:6.2f}s {error or 'ok'}", flush=True)
        return Outcome(
            api,
            clip.language,
            clip.name,
            round(clip.seconds, 2),
            error is None,
            round(took, 3),
            clip.reference,
            text,
            error,
        )

    with ThreadPoolExecutor(workers) as pool:
        outcomes = [outcome for outcome in pool.map(one, clips) if outcome is not None]
    if stop.is_set():
        print("Stopped early: out of credits, bad key, or budget reached.", flush=True)
    return outcomes


# --- scoring ---


def normalise(text: str) -> str:
    """Drop punctuation and case, which FLEURS and Sarvam write differently. Keep every letter."""
    text = unicodedata.normalize("NFC", text).casefold()
    kept = [" " if unicodedata.category(c)[0] in "PS" else c for c in text]
    return " ".join("".join(kept).split())


def error_rates(outcomes: list[Outcome]) -> dict[str, Any]:
    pairs = [(normalise(o.reference), normalise(o.transcript or "")) for o in outcomes if o.ok]
    if not pairs:
        return {"clips": 0}

    def rate(sample: list[tuple[str, str]], function: Any) -> float:
        references, guesses = zip(*sample, strict=True)
        return float(function(list(references), list(guesses)))

    dice = random.Random(0)
    resampled = sorted(rate(dice.choices(pairs, k=len(pairs)), jiwer.wer) for _ in range(1000))
    no_digits = [pair for pair in pairs if not any(c.isdigit() for c in "".join(pair))]
    return {
        "clips": len(pairs),
        "wer": round(rate(pairs, jiwer.wer), 4),
        "wer_95_interval": [round(resampled[24], 4), round(resampled[974], 4)],
        "cer": round(rate(pairs, jiwer.cer), 4),
        "clips_without_digits": len(no_digits),
        "wer_without_digits": round(rate(no_digits, jiwer.wer), 4) if no_digits else None,
    }


def summarise(outcomes: list[Outcome]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for api in ("rest", "batch"):
        mine = [o for o in outcomes if o.api == api]
        if not mine:
            continue
        times = [o.latency_seconds for o in mine if o.ok]
        cuts = statistics.quantiles(times, n=20, method="inclusive") if len(times) > 1 else None
        summary[api] = {
            "calls": len(mine),
            "errors": sum(not o.ok for o in mine),
            "error_rate": round(sum(not o.ok for o in mine) / len(mine), 4),
            "latency_p50_seconds": round(cuts[9], 3) if cuts else None,
            "latency_p95_seconds": round(cuts[18], 3) if cuts else None,
            "audio_seconds": round(sum(o.audio_seconds for o in mine), 1),
            "accuracy": {
                language: error_rates([o for o in mine if o.language == language])
                for language in sorted({o.language for o in mine})
            },
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", metavar="URL", nargs="?", const="http://127.0.0.1:19000")
    parser.add_argument("--rest", type=int, default=25, help="REST clips per language")
    parser.add_argument("--batch", type=int, default=10, help="batch clips per language")
    args = parser.parse_args()

    key = Key().sarvam_api_key.get_secret_value()
    if not args.mock and not key:
        sys.exit("SARVAM_API_KEY is not set. Put it in .env and run this again.")

    CACHE.mkdir(exist_ok=True)
    out = CACHE / "mock-run" if args.mock else ROOT / "results" / "benchmark"
    out.mkdir(parents=True, exist_ok=True)
    plan = work_out_budget()
    (out / "budget.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(plan, indent=2))

    ledger = out / "ledger.json" if args.mock else LEDGER
    budget = Budget(plan["max_real_audio_minutes"], ledger)
    most = max(args.rest, args.batch)
    with ThreadPoolExecutor(len(LANGUAGES)) as pool:
        sets = list(pool.map(lambda config: fetch_clips(config, most), LANGUAGES))

    http = SarvamHttp(args.mock or "https://api.sarvam.ai", "mock" if args.mock else key, 60)
    client = SarvamClient(http, MODEL, lambda _: None)
    pacer = Pacer(0.05 if args.mock else BATCH_GAP_SECONDS)
    # REST goes one at a time, so its latency holds no waiting of our own making.
    short = [[clip for clip in clips if clip.seconds <= REST_MAX_SECONDS] for clips in sets]
    rest = [clip for clips in short for clip in clips[: args.rest]]
    batch = [clip for clips in sets for clip in clips[: args.batch]]
    outcomes = measure("rest", rest, client, budget, pacer, workers=1)
    outcomes += measure("batch", batch, client, budget, pacer, workers=4)

    with (out / "raw.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for outcome in outcomes:
            handle.write(json.dumps(asdict(outcome), ensure_ascii=False) + "\n")
    summary = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": "mock server, so these numbers mean nothing" if args.mock else "api.sarvam.ai",
        "model": MODEL,
        "dataset": f"google/fleurs test split at {REVISION}, first clips in archive order",
        "audio_minutes_sent_all_runs": round(budget.used / 60, 2),
        "results": summarise(outcomes),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary["results"], indent=2))
    print(f"Saved in {out}")


if __name__ == "__main__":
    main()
