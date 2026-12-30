"""Comparing texts by what they mean: a small embedding model on the CPU.

bge-small-en-v1.5 at 8 bits, 34 MB, downloaded once from Hugging Face. It takes no VRAM. Until it is
there, or when it can't be had, ``closeness`` returns None and relevance.py goes by shared words alone.
"""

from __future__ import annotations

from pathlib import Path

FOLDER = Path.home() / ".local" / "share" / "maia" / "embed"
# Pinned to a commit: the files can't change under us.
REPO, REVISION = "Xenova/bge-small-en-v1.5", "ea104dacec62c0de699686887e3f920caeb4f3e3"
MODEL, WORDS = "onnx/model_quantized.onnx", "tokenizer.json"
# The model was trained with this before a question, and nothing before what is searched.
QUESTION = "Represent this sentence for searching relevant passages: "
MOST_TOKENS = 256
BATCH = 16


class Embedder:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or FOLDER
        self._session = self._tokenizer = None
        self._known: dict = {}  # text -> its vector

    @property
    def ready(self) -> bool:
        return self._session is not None

    def load(self) -> None:
        """Get the model, from the internet the first time. Slow: call it in a thread."""
        if self.ready:
            return
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for name in (MODEL, WORDS):
            if not (self.folder / name).exists():
                from huggingface_hub import hf_hub_download

                hf_hub_download(REPO, name, revision=REVISION, local_dir=self.folder)
        tokenizer = Tokenizer.from_file(str(self.folder / WORDS))
        tokenizer.enable_truncation(MOST_TOKENS)
        tokenizer.enable_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2  # the language model needs the rest
        self._tokenizer = tokenizer
        self._session = ort.InferenceSession(str(self.folder / MODEL), options, providers=["CPUExecutionProvider"])

    def _embed(self, texts: list[str]):
        import numpy as np

        read = self._tokenizer.encode_batch(texts)
        ids = np.array([r.ids for r in read], dtype=np.int64)
        out = self._session.run(None, {
            "input_ids": ids, "attention_mask": np.array([r.attention_mask for r in read], dtype=np.int64),
            "token_type_ids": np.zeros_like(ids)})[0][:, 0]  # the first token stands for the whole text
        return out / np.linalg.norm(out, axis=1, keepdims=True)

    def learn(self, texts: list[str]) -> None:
        """Embed what isn't known yet, so that comparing with it later takes a few milliseconds."""
        new = [t for t in dict.fromkeys(texts) if t not in self._known]
        for i in range(0, len(new), BATCH):
            part = new[i:i + BATCH]
            self._known.update(zip(part, self._embed(part)))

    def closeness(self, texts: list[str], query: str) -> list[float] | None:
        """How close in meaning each text is to ``query``: 1 is the same. None without the model."""
        if not self.ready or not texts or not query.strip():
            return None
        self.learn(texts)
        asked = self._embed([QUESTION + query[-1000:]])[0]  # the end is the newest
        return [float(self._known[t] @ asked) for t in texts]
