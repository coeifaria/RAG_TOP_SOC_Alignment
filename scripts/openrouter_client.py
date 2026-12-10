"""Minimal OpenRouter client for this experiment.

Design rules (from AGENTS.md / llm-batch-scoring skill):
  * two independent credentials from .Renviron (embedding key / chat key);
    values are NEVER printed, logged or written to any output file
  * every paid call is recorded in cache/api_usage.jsonl with reported usage
  * a hard budget cap is checked BEFORE issuing a call
  * responses and embedding vectors are cached and never re-billed
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests

# Which run the NEXT recorded call belongs to (set by the calling script).
# Rows written before run labelling existed are attributed to run_001.
RUN_LABEL = "run_001"

EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"
CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"

# reference prices (USD per million tokens) -- recorded in the run manifest,
# never treated as guaranteed billing rates
REFERENCE_PRICES = {
    "voyageai/voyage-4-large": {"input": 0.12},
    "openai/gpt-6-luna": {"input": 0.10, "output": 0.50},
}


# --------------------------------------------------------------------------
# credentials
# --------------------------------------------------------------------------
def load_dotrenviron(root: str) -> dict:
    """Parse .Renviron (KEY=VALUE, optional quotes, # comments)."""
    path = os.path.join(root, ".Renviron")
    out = {}
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


# --------------------------------------------------------------------------
# budget / usage ledger
# --------------------------------------------------------------------------
class Budget:
    """Cumulative spend tracker backed by an append-only JSONL ledger."""

    def __init__(self, ledger_path: str, cap_usd: float):
        self.ledger_path = ledger_path
        self.cap = float(cap_usd)
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(ledger_path), exist_ok=True)
        self.records = []
        if os.path.exists(ledger_path):
            with open(ledger_path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        self.records.append(json.loads(line))

    @property
    def spent(self) -> float:
        return sum(r.get("cost_usd") or 0.0 for r in self.records)

    @property
    def remaining(self) -> float:
        return self.cap - self.spent

    def assert_affordable(self, estimated_usd: float) -> None:
        if self.spent + estimated_usd > self.cap:
            raise RuntimeError(
                f"BUDGET CAP: spent ${self.spent:.4f} + estimate "
                f"${estimated_usd:.4f} > cap ${self.cap:.2f}; refusing to call"
            )

    def record(self, **kw) -> None:
        with self._lock:
            self.records.append(kw)
            with open(self.ledger_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(kw, sort_keys=True) + "\n")


def _estimate_tokens(text: str) -> int:
    """Deliberately conservative pre-call estimate (chars/3).  Actual billing
    always comes from the provider's own usage block."""
    return max(1, math.ceil(len(text) / 3))


def price_for(model: str, role: str) -> float:
    p = REFERENCE_PRICES.get(model, {}).get(role)
    if p is None:
        p = REFERENCE_PRICES.get(model, {}).get("input", 0.10)
    return p


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def _post(url: str, api_key: str, payload: dict, timeout: int = 300) -> dict:
    r = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    try:
        body = r.json()
    except Exception:
        body = {"error": {"message": r.text[:500]}}
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} from {url}: {body.get('error')}")
    return body


# --------------------------------------------------------------------------
# embeddings
# --------------------------------------------------------------------------
def text_key(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\x00{text}".encode("utf-8")).hexdigest()


class EmbeddingCache:
    """Persistent vector store keyed by sha256(model + text)."""

    def __init__(self, cache_dir: str, model: str):
        safe = model.replace("/", "_").replace(":", "_")
        self.dir = os.path.join(cache_dir, "embeddings", safe)
        os.makedirs(self.dir, exist_ok=True)
        self.keys_path = os.path.join(self.dir, "keys.json")
        self.vec_path = os.path.join(self.dir, "vectors.npy")
        self.model = model
        self.keys = []
        self.vectors = None  # np.ndarray or None
        if os.path.exists(self.keys_path) and os.path.exists(self.vec_path):
            with open(self.keys_path, encoding="utf-8") as fh:
                self.keys = json.load(fh)
            self.vectors = np.load(self.vec_path)
            if len(self.keys) != self.vectors.shape[0]:
                raise RuntimeError("embedding cache key/vector length mismatch")

    def _save(self) -> None:
        # np.save appends ".npy" when the path does not end with it
        tmp_k, tmp_v = self.keys_path + ".tmp", self.vec_path + ".tmp.npy"
        with open(tmp_k, "w", encoding="utf-8") as fh:
            json.dump(self.keys, fh)
        np.save(tmp_v, self.vectors)
        os.replace(tmp_k, self.keys_path)
        os.replace(tmp_v, self.vec_path)

    def missing(self, keys: list) -> list:
        have = set(self.keys)
        seen = set()
        out = []
        for k in keys:
            if k not in have and k not in seen:
                seen.add(k)
                out.append(k)
        return out

    def embed_missing(self, texts: dict, budget: "Budget", batch_size=96,
                      concurrency=4, dry_run=False) -> dict:
        """texts: {key: text}.  Returns {key: np.ndarray} for every key.

        Reports cost before calling; skips when budget would be exceeded.
        """
        api_key = _API_KEYS["embedding"]
        keys = list(texts.keys())
        todo = self.missing(keys)
        est_tokens = sum(_estimate_tokens(texts[k]) for k in todo)
        est_cost = est_tokens / 1e6 * price_for(self.model, "input")
        if dry_run:
            print(f"  [dry-run] {len(todo)} unique texts to embed, "
                  f"~{est_tokens:,} tokens, est ${est_cost:.4f}")
            return {}
        if not todo:
            print("  embedding cache: nothing to do")
            return {}
        budget.assert_affordable(est_cost)
        batches = [todo[i:i + batch_size] for i in range(0, len(todo), batch_size)]
        print(f"  embedding {len(todo)} unique texts in {len(batches)} batches "
              f"(est ${est_cost:.4f}, budget left ${budget.remaining:.4f})")

        results: dict[str, np.ndarray] = {}
        lock = threading.Lock()

        def work(batch):
            payload = {"model": self.model, "input": [texts[k] for k in batch]}
            t0 = time.time()
            body = _post(EMBEDDINGS_URL, api_key, payload, timeout=300)
            usage = body.get("usage") or {}
            cost = usage.get("cost")
            if cost is None:
                cost = usage.get("prompt_tokens", 0) / 1e6 * price_for(self.model, "input")
            budget.record(
                ts=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                run=RUN_LABEL,
                endpoint="embeddings",
                model=body.get("model", self.model),
                provider=body.get("provider"),
                response_id=body.get("id"),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=0,
                cost_usd=float(cost),
                latency_s=round(time.time() - t0, 3),
                n_inputs=len(batch),
                cache_hit=False,
            )
            data = body["data"]
            if len(data) != len(batch):
                raise RuntimeError(
                    f"embedding response returned {len(data)} vectors for "
                    f"batch of {len(batch)}"
                )
            # rows carry an `index` field; place them positionally and verify
            vecs = [None] * len(batch)
            for row in data:
                idx = row.get("index")
                if idx is None or not (0 <= idx < len(batch)):
                    vecs = [np.asarray(r["embedding"], dtype=np.float32)
                            for r in data]
                    break
                vecs[idx] = np.asarray(row["embedding"], dtype=np.float32)
            if any(v is None for v in vecs):
                raise RuntimeError("embedding rows missing after positional map")
            with lock:
                for k, v in zip(batch, vecs):
                    results[k] = v
            return len(batch)

        # ex.map yields in batch order; checkpoint every 20 batches so an
        # interrupted or failed run never loses already-billed vectors
        pending = {}
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            for i, _ in enumerate(ex.map(work, batches)):
                pending.update({k: results[k] for k in batches[i]})
                if (i + 1) % 20 == 0:
                    self.add(pending)
                    pending = {}
        self.add(pending)
        return results

    def add(self, results: dict) -> None:
        if not results:
            return
        new_keys = [k for k in results if k not in set(self.keys)]
        if not new_keys:
            return
        mat = np.stack([results[k] for k in new_keys]).astype(np.float32)
        self.vectors = mat if self.vectors is None else np.vstack([self.vectors, mat])
        self.keys.extend(new_keys)
        self._save()

    def lookup(self, keys: list) -> dict:
        idx = {k: i for i, k in enumerate(self.keys)}
        return {k: self.vectors[idx[k]] for k in keys if k in idx}


_API_KEYS: dict = {}


def init_credentials(root: str) -> dict:
    env = load_dotrenviron(root)
    _API_KEYS["embedding"] = env.get("OPENROUTER_EMBEDDING_API_KEY", "")
    _API_KEYS["chat"] = env.get("OPENROUTER_CHAT_API_KEY", "")
    return {
        "embedding_key_present": bool(_API_KEYS["embedding"]),
        "chat_key_present": bool(_API_KEYS["chat"]),
    }


# --------------------------------------------------------------------------
# chat completions
# --------------------------------------------------------------------------
def chat(model: str, messages: list, budget: "Budget", *, temperature=0.0,
         max_tokens=8000, response_format=None, cache_dir: str,
         dry_run=False, timeout=900, extra: dict | None = None,
         cache_salt: str = "", record_extra: dict | None = None) -> dict:
    """Cached, budget-checked chat completion.

    Returns {"content", "usage", "response_id", "model", "provider",
             "latency_s", "cost_usd", "cache_hit", "cache_key"}.
    """
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format:
        payload["response_format"] = {"type": response_format}
    if extra:
        payload.update(extra)

    # cache_salt changes only the CACHE KEY, never the payload the model sees:
    # it lets a reliability re-draw reuse byte-identical inputs and still get
    # an independent response.
    blob = json.dumps(payload, sort_keys=True) + "\x00" + cache_salt
    ck = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    os.makedirs(cache_dir, exist_ok=True)
    cpath = os.path.join(cache_dir, f"{ck}.json")
    if os.path.exists(cpath):
        with open(cpath, encoding="utf-8") as fh:
            cached = json.load(fh)
        cached["cache_hit"] = True
        cached["cache_key"] = ck
        return cached

    prompt_text = "\n".join(m["content"] for m in messages)
    est_in = _estimate_tokens(prompt_text)
    est_out = max_tokens
    est_cost = (est_in / 1e6 * price_for(model, "input")
                + est_out / 1e6 * price_for(model, "output"))
    if dry_run:
        return {"content": None, "cache_hit": False, "cache_key": ck,
                "dry_run": True, "est_prompt_tokens": est_in,
                "est_output_tokens": est_out, "est_cost_usd": est_cost,
                "model": model}
    budget.assert_affordable(est_cost)

    t0 = time.time()
    body = _post(CHAT_URL, _API_KEYS["chat"], payload, timeout=timeout)
    usage = body.get("usage") or {}
    cost = usage.get("cost")
    if cost is None:
        cost = (usage.get("prompt_tokens", 0) / 1e6 * price_for(model, "input")
                + usage.get("completion_tokens", 0) / 1e6 * price_for(model, "output"))
    choice = (body.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content")
    latency = round(time.time() - t0, 3)

    budget.record(
        ts=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        run=RUN_LABEL,
        endpoint="chat/completions",
        model=body.get("model", model),
        provider=body.get("provider"),
        response_id=body.get("id"),
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        reasoning_tokens=((usage.get("completion_tokens_details") or {})
                          .get("reasoning_tokens")),
        cost_usd=float(cost),
        latency_s=latency,
        cache_hit=False,
        cache_key=ck,
        finish_reason=choice.get("finish_reason"),
        **(record_extra or {}),
    )

    out = {
        "content": content,
        "usage": usage,
        "response_id": body.get("id"),
        "model": body.get("model", model),
        "provider": body.get("provider"),
        "latency_s": latency,
        "cost_usd": float(cost),
        "cache_hit": False,
        "cache_key": ck,
        "finish_reason": choice.get("finish_reason"),
    }
    tmp = cpath + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, cpath)
    return out