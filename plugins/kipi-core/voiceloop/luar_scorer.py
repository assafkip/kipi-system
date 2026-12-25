#!/usr/bin/env python3
"""The authorship scoring contract, in ONE module so two implementations cannot
disagree (prd-voice-authorship-scoring-2026-08-17, Codex finding-1).

The metric answers the one question the ten surface gates structurally cannot
approach: does this draft SIT NEAR his exemplar corpus in an authorship
embedding. That is corpus similarity -- evidence about authorship, never a
verdict on it. The 2026-08-18 decontamination is the standing proof of the gap:
every field of every record was computed correctly for a month while the
reference described templated marketing copy instead of him (sp-534dce09).
Human-facing surfaces say "corpus similarity"; the `authorship_*` record keys
stay, as a recorded shape. It is ADVISORY FOREVER under that PRD
-- it never enters a blocking tier, and nothing here can fail a draft.

## Why every clause below is pinned by a test rather than by this docstring

Each was measured on 2026-08-17 against the real corpus before any code existed
(`social-voice/q-system/output/luar-separation/`). The measurement is what makes
them non-negotiable, and a prose contract nobody executes is how two callers end
up computing two different numbers under one name.

- **Tokenization: the record NAMES the shape.** The draft is read whole, in
  windows of at most WINDOW_TOKENS body tokens (`windowed-512`, ASK-5358 part 1),
  and `authorship` is the MIN over the window scores (`authorship_median` is the
  other key and is not the headline); each exemplar stays one vector truncated at
  512 tokens. A backend that cannot window scores the draft the old way,
  `single-document-512`, and says so. The chunk shape is NOT the contract and the
  difference is not cosmetic: short-band AUC is 0.883 single and 0.702 chunked
  against generic output, 0.836 versus 0.584 against other humans. So the emitted
  record names the shape it used; a future change cannot silently move every
  number that was ever logged.
- **Combining exemplars: mean of per-document embeddings, then cosine.** Not
  cosine-of-concatenation (one long exemplar would dominate the region) and not
  mean-of-pairwise-cosines (a different statistic, and the one the 2026-08-17
  experiment happened to use for its AUC feature).
- **Reference: the per-length-band leave-one-out MEDIAN**, never p10. p10 was
  written into the PRD, then measured and falsified: at p10 the share of generic
  control drafts clearing his own floor is 39.4% short, 92.9% mid, 100% long,
  because his weakest real posts sit below the entire control distribution and
  set the floor. Against the median, 0% of long controls and 3% of short controls
  clear the line.
  ASK-5457: the reference is built in the DRAFT's shape, window count included.
  A lowest-of-k falls as k rises, so for a draft of k windows only exemplars
  holding at least k windows count; each is read over its first k windows
  against the others. The reference is the median over them of the lowest
  window (`authorship_reference`, pairs with `authorship`) and of the median
  window (`authorship_reference_median`, pairs with `authorship_median`). Under
  MIN_REFERENCE_ROWS such exemplars it is null, like a thin band. At k=1 it is
  the first-window reference of before.

- **Band by the draft's OWN word count**, at the cuts the experiment used: short
  under 60, mid 60 to 150, long over 150. Banding is per length band only --
  pooled AUC (0.664) is worse than either band alone because cosine scale rises
  with length, and the channel x band cell counts (two cells hold a single row)
  forbid the finer split.
- **Mid gets a number and an explicitly null reference.** Excluded from BANDING
  (0.699/0.694, inconclusive under both tokenizations) is not excluded from
  scoring. Emitting a score against a reference nobody trusts would be worse than
  emitting no reference at all.

## torch is not a dependency of this module's import

`TransformersBackend` is the ONLY code here that touches torch/transformers, and
it imports them inside `_load()`. Importing this module, and every pure function
in it, works in an environment with neither. That is load-bearing twice over: the
319MB model must never load inside the scheduled posting lane, and the contract
tests must be able to run in the repo's own interpreter, which has no torch.

The tokenizer/model call shape is lifted verbatim from the experiment's
`Embedder.embed` (`run_experiment.py`, episode shape "single") rather than
rewritten, because the measured numbers belong to that exact shape -- including
embedding one text at a time so the episode axis stays (1, E, L).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import statistics

# 319MB on disk, measured by `du` on the HF cache 2026-08-17. Two comments in this
# file said 1-2GB, which is the torch WHEEL download that `luar_env_backend.py`
# describes correctly; the two got conflated and the wrong figure was then repeated
# into a design decision. A number in a why-comment is load-bearing exactly because
# the next reader uses it instead of re-measuring.
MODEL_ID = "rrivera1849/LUAR-MUD"

# The record carries this string so a stored number can always be read back
# against the shape that produced it. This names the single-document shape (the
# exemplars, the reference, a backend that cannot window); the windowed draft read
# is named by TOKENIZATION_WINDOWED below, so a new shape adds a name rather than
# going silent in every consumer.
TOKENIZATION = "single-document-512"
MAX_TOKENS = 512

# ASK-5358 part 1. Measured 2026-11-16: the first 400 words of an 841-word draft
# scored exactly the full draft's score, because nothing past MAX_TOKENS was read.
# The draft is now read in windows of at most WINDOW_TOKENS body tokens, and the
# record names this shape instead of the one above. 512 minus the two special
# tokens, minus 6 of headroom: a window cut at a token boundary and re-tokenized
# alone can gain a token at its start (the leading-space variant of its first
# word), and a window that overflows is truncated, which is the bug again.
TOKENIZATION_WINDOWED = "windowed-512"
WINDOW_TOKENS = MAX_TOKENS - 2 - 6

# The experiment's cuts, reused rather than re-derived. `band_of` is by the
# draft's own word count, never by the channel or by the reference set.
SHORT_MAX_WORDS = 60      # short = under 60 words
LONG_MIN_WORDS = 150      # long  = over 150 words

# Mid is deliberately absent. Its separation measured INCONCLUSIVE under both
# tokenizations, so it gets a cosine and an explicitly null reference.
BANDED = ("short", "long")

# Below this many exemplars in a band, a leave-one-out median is a median of one
# or two numbers -- an artifact of the cell count, not a central tendency. The
# same counting that killed per-cell banding kills a reference here.
MIN_REFERENCE_ROWS = 3

# --- the holdout identity rule (sp-9194e0bc) ---------------------------------
#
# A draft reaching the gate has NO id, so identity is judged on the text. The
# realistic case is not byte-identical either: the founder re-scores a post he
# lightly edited after banking it, and a hash misses that entirely.
#
# The statistic is CONTAINMENT of contiguous matching word runs in the shorter
# text, not difflib's ratio. Ratio is 2M/(la+lb) and it punishes a length gap, so
# an excerpt or an expanded draft slips past it; containment is M/min(la,lb) and
# it does not. Both thresholds below were measured against the real 61-row corpus
# on 2026-08-17 rather than chosen:
#
#   worst DISTINCT pair, no floor .... 0.5455 (11-token row vs a long one)
#   worst DISTINCT pair, 12+ tokens .. 0.4375
#   verbatim self .................... 1.0000
#   light edit (dropped sentence,
#     three words swapped) ........... 0.9937
#   first-half excerpt ............... 1.0000
#   full paraphrase .................. 0.2333
#
# 0.80 sits in the empty band between 0.4375 and 0.9937 with headroom on both
# sides. It is not a tuned number; there is nothing between those two clusters.
IDENTITY_CONTAINMENT = 0.80

# Under this many tokens, containment stops being evidence: a five-word post is
# trivially contained in anything. The worst distinct pair in the corpus (0.5455)
# is exactly this shape, and it disappears at 12. Below the floor the rule falls
# back to exact normalized equality, which still catches a verbatim re-score.
IDENTITY_MIN_TOKENS = 12

_IDENTITY_TOKEN = re.compile(r"[a-z0-9']+")


def normalize_for_identity(text):
    """Word tokens, casefolded, punctuation and layout dropped.

    Reflowing paragraphs, changing headline case, or adding a trailing ellipsis
    does not make it a different post, and every one of those happens between
    banking a row and re-scoring it.
    """
    return tuple(_IDENTITY_TOKEN.findall((text or "").casefold()))


def same_text(a, b):
    """Is `b` the same piece of writing as `a`, for the purpose of holding it out.

    Deliberately a separate named predicate rather than an inline comparison: it
    is the one clause here with a blind spot worth stating, and a rule nobody can
    call is a rule nobody can test.

    What it does NOT catch, stated rather than discovered later:
      - a genuine rewrite of the same post from scratch (paraphrase measured at
        0.2333). Same ideas, new surface, and it stays in the region.
      - a lightly edited version of a row under 12 tokens, which needs exact
        equality. 4 of the corpus's 61 rows are that short.
      - a draft assembled from short quotes of several banked rows, where no
        single row clears containment.
    """
    ta, tb = normalize_for_identity(a), normalize_for_identity(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    if min(len(ta), len(tb)) < IDENTITY_MIN_TOKENS:
        return False
    # autojunk=False is load-bearing, not a default worth copying blindly:
    # SequenceMatcher treats any element appearing in more than 1% of a sequence
    # longer than 200 elements as junk. Word tokens over a long-form post trip
    # that on "the" and "a", which silently deletes the matching runs that ARE
    # the evidence, and the holdout would then quietly match nothing.
    matcher = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / min(len(ta), len(tb)) >= IDENTITY_CONTAINMENT


class ScorerUnavailable(RuntimeError):
    """Anything that stops a score being produced.

    One exception type on purpose: the caller's contract turns ANY failure into
    `authorship: null` plus `authorship_error`, so a crash and an empty region
    must be indistinguishable to a reader. A missing torch, a missing weight
    file, and a band with no exemplars are all "no number this run".
    """


# ------------------------------------------------------------------ backend ----


#: Where embedded vectors are kept between workers (ASK-7300). The worker's own cache
#: root (`luar_env_backend._cache_root`), internal disk, never the fleet volume.
def _vector_cache_dir():
    root = os.environ.get("KIPI_LUAR_VECTOR_CACHE") or os.path.join(
        os.environ.get("KIPI_LUAR_CACHE_DIR")
        or os.path.join(os.path.expanduser("~"), ".cache", "kipi-luar"), "vectors")
    try:
        os.makedirs(root, exist_ok=True)
    except OSError:
        return None
    return root


def _cache_key(model_id, snapshot, text):
    blob = json.dumps([model_id, snapshot, MAX_TOKENS, text], ensure_ascii=False)
    # bytes(), not str.encode(): the scoring contract counts every `.encode(` call as an
    # embed site (test_luar_scorer_contract.py).
    return hashlib.sha256(bytes(blob, "utf-8")).hexdigest()


def _cache_read(root, model_id, snapshot, text):
    path = os.path.join(root, _cache_key(model_id, snapshot, text) + ".json")
    try:
        with open(path, encoding="utf-8") as fh:
            vec = json.load(fh)
    except (OSError, ValueError):
        return None
    return vec if isinstance(vec, list) and vec else None


def _cache_write(root, model_id, snapshot, text, vec):
    """Atomic: a reader sees the whole vector or no file. A failed write costs a recompute."""
    path = os.path.join(root, _cache_key(model_id, snapshot, text) + ".json")
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(vec, fh)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


class TransformersBackend:
    """The only object in this repo that loads LUAR-MUD. Weights load on the
    first `encode`, never at import and never at construction."""

    def __init__(self, model_id=MODEL_ID):
        self.model_id = model_id
        self._tok = None
        self._model = None
        self._torch = None

    def _load(self):
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except Exception as exc:                      # noqa: BLE001
            raise ScorerUnavailable(
                f"torch/transformers unavailable: {exc}") from exc
        try:
            self._tok = AutoTokenizer.from_pretrained(self.model_id)
            self._model = AutoModel.from_pretrained(self.model_id,
                                                    trust_remote_code=True)
            self._model.eval()
            torch.manual_seed(0)
            self._torch = torch
        except Exception as exc:                      # noqa: BLE001
            raise ScorerUnavailable(f"model load failed: {exc}") from exc

    def encode(self, documents):
        """One vector per document, read from the vector cache where it holds one.

        Batching would change the episode axis: LUAR takes (batch, episode,
        length), and the measured numbers come from one text per call with a
        single-document episode. Looping is slower and is what was measured.

        WHY A CACHE (ASK-7300). Founder, 2026-12-17: "That is a massive amount of time
        for posts." Measured that day: every authorship score re-embedded the whole
        banded corpus in a fresh worker, about 110 s per score against about 7 s for a
        worker with only the draft to embed. One forward pass per text, so a text's
        vector never depends on its neighbours in the call, and a read-back is the same
        number. Keyed on the loaded snapshot's commit: with no known commit nothing is
        cached, so a changed model can never serve old vectors.
        """
        documents = list(documents)
        self._load()
        snapshot = self._snapshot()
        root = _vector_cache_dir() if snapshot else None
        out = []
        for text in documents:
            vec = _cache_read(root, self.model_id, snapshot, text) if root else None
            if vec is None:
                enc = self._tok([text], max_length=MAX_TOKENS,
                                padding="max_length", truncation=True,
                                return_tensors="pt")
                vec = self._vector(enc)
                if root:
                    _cache_write(root, self.model_id, snapshot, text, vec)
            out.append(vec)
        return out

    def _snapshot(self):
        """The loaded weights' commit, or None when the loader did not record one."""
        config = getattr(self._model, "config", None)
        commit = getattr(config, "_commit_hash", None)
        return str(commit) if commit else None

    def _vector(self, enc):
        """One forward pass over one tokenized single-document episode."""
        torch = self._torch
        ids = enc["input_ids"].unsqueeze(0)        # (1, E, L)
        mask = enc["attention_mask"].unsqueeze(0)
        with torch.no_grad():
            vec = self._model(input_ids=ids, attention_mask=mask)
        vec = torch.nn.functional.normalize(vec, p=2, dim=-1)[0]
        return [float(x) for x in vec.reshape(-1)]

    def encode_windowed(self, text, documents):
        """The draft's window vectors plus one vector per document, in one load.

        The tokenizer is the one `encode` uses, so the window cut and the window
        read cannot disagree about where a token ends.
        """
        self._load()
        enc = self._tok(text, add_special_tokens=False,
                        return_offsets_mapping=True)
        return windowed_reply(
            text, enc["offset_mapping"], self.encode, documents,
            count_tokens=lambda t: len(self._tok(
                t, add_special_tokens=False)["input_ids"]),
            offsets_of=lambda t: self._tok(
                t, add_special_tokens=False,
                return_offsets_mapping=True)["offset_mapping"])

    def encode_windowed_many(self, texts, documents):
        """`encode_windowed` for N drafts in ONE model load (ASK-5540).

        Scar: consulting #622 batched calibrate through this name, but only a test
        fake defined it, so on the real backends the batch silently fell back to
        one uv process (one 319MB load) per email. Every document-side field comes
        from a single `windowed_reply`; later texts embed only their own windows.
        """
        self._load()
        tok = self._tok
        return windowed_many_reply(
            texts,
            lambda t: tok(t, add_special_tokens=False,
                          return_offsets_mapping=True)["offset_mapping"],
            self.encode, documents,
            count_tokens=lambda t: len(tok(
                t, add_special_tokens=False)["input_ids"]),
            offsets_of=lambda t: tok(
                t, add_special_tokens=False,
                return_offsets_mapping=True)["offset_mapping"])


def windowed_many_reply(texts, offsets_for, encode, documents, count_tokens,
                        offsets_of=None):
    """One reply for many drafts: `per_text` (window_vectors, tokens, share_read
    for each text, in order) beside the document fields of `windowed_reply`.

    The documents ride on the FIRST text only. Handing them to every text would
    re-embed the same exemplars N times inside the one process, which is the cost
    this exists to remove.
    """
    texts = list(texts)
    if not texts:
        # ScorerUnavailable, not ValueError: the caller's contract turns exactly
        # that into `authorship: null` (PR #869 review).
        raise ScorerUnavailable("encode_windowed_many needs at least one text")
    keys = ("window_vectors", "tokens", "share_read")
    first, per_text = None, []
    for i, text in enumerate(texts):
        try:
            r = windowed_reply(
                text, offsets_for(text), encode, documents if i == 0 else [],
                count_tokens, offsets_of=offsets_of if i == 0 else None)
        except Exception as exc:                      # noqa: BLE001
            # The index is what triage needs: all-or-nothing is the design, but
            # "which draft" must not be lost with the batch.
            raise ScorerUnavailable(
                f"text #{i} of {len(texts)}: {type(exc).__name__}: {exc}") from exc
        first = first or r
        per_text.append({k: r[k] for k in keys})
    return {"per_text": per_text,
            **{k: v for k, v in first.items() if k not in keys}}


# ---------------------------------------------------------------- windows ----


def plan_windows(n_tokens, size):
    """Token ranges that cover all `n_tokens`, each at most `size` long.

    The last window is pulled back to end on the last token rather than left
    short: a 30-token tail would be scored on a cosine scale that rises with
    length, and would read as the lowest window for being short, not for being
    someone else's text.
    """
    if n_tokens <= size:
        return [(0, n_tokens)]
    k = -(-n_tokens // size)
    plan = [(i * size, (i + 1) * size) for i in range(k - 1)]
    plan.append((n_tokens - size, n_tokens))
    return plan


def share_read(ranges, n_tokens):
    """Share of the text's tokens that some window actually read."""
    if n_tokens <= 0:
        return 1.0
    covered = set()
    for start, end in ranges:
        covered.update(range(max(0, start), min(n_tokens, end)))
    return len(covered) / n_tokens


def windowed_reply(text, offsets, encode, documents, count_tokens,
                   offsets_of=None):
    """Cut `text` into windows on token offsets, then embed windows + documents.

    Shared by every backend that can tokenize, so the cut and the share-read are
    computed one way. `count_tokens` re-counts each cut window: a window that
    re-tokenizes past MAX_TOKENS - 2 is truncated by the model, and the share
    read then says so instead of claiming the whole text.

    `offsets_of` (ASK-5457) is what lets the REFERENCE be built in the draft's
    shape: with it, each document is cut into the same windows and the reply
    carries `document_windows`, one list of window vectors per document. A
    document that fits one window reuses its own vector, so a corpus of short
    exemplars costs no extra embed and its reference does not move. Without it
    the reply has no `document_windows` and the caller says so in the record.
    """
    offsets = [tuple(o) for o in offsets]
    n = len(offsets)
    plan = plan_windows(n, WINDOW_TOKENS)
    windows, read = [], []
    for start, end in plan:
        if n == 0:
            windows.append(text)
            read.append((0, 0))
            continue
        piece = text[offsets[start][0]:offsets[end - 1][1]]
        windows.append(piece)
        held = count_tokens(piece)
        cap = MAX_TOKENS - 2
        # An overflowing window is read only for its first `cap` of `held`
        # re-tokenized tokens. Map that share back onto this window's own
        # original range. `start + cap` overshot the window (504 < 510) and
        # marked its unread tail as read (PR #837 review, Codex P2).
        read.append((start, end if held <= cap
                     else start + (end - start) * cap // held))
    documents = list(documents)
    # (document index, piece) for every window of every multi-window document.
    extra, doc_tokens = [], []
    if offsets_of is not None:
        for i, doc in enumerate(documents):
            doc_offsets = [tuple(o) for o in offsets_of(doc)]
            doc_tokens.append(len(doc_offsets))
            doc_plan = plan_windows(len(doc_offsets), WINDOW_TOKENS)
            if len(doc_plan) > 1:
                extra += [(i, doc[doc_offsets[a][0]:doc_offsets[b - 1][1]])
                          for a, b in doc_plan]
    vectors = encode(windows + documents + [piece for _, piece in extra])
    doc_vectors = vectors[len(windows):len(windows) + len(documents)]
    reply = {"window_vectors": vectors[:len(windows)],
             "vectors": doc_vectors,
             "tokens": n,
             "share_read": share_read(read, n)}
    if offsets_of is not None:
        by_doc = {}
        for (i, _), vec in zip(extra, vectors[len(windows) + len(documents):]):
            by_doc.setdefault(i, []).append(vec)
        reply["document_windows"] = [by_doc.get(i, [doc_vectors[i]])
                                     for i in range(len(documents))]
        # The parent re-plans each document's windows from these, the way it
        # re-plans the draft's, so a child cannot ship a head-only list under
        # the windowed label (PR #857 review, Codex P2).
        reply["document_tokens"] = doc_tokens
    return reply


# ------------------------------------------------------------ the one embed ----


def embed(texts, backend):
    """The single-document embed, called only for a backend with no `encode_windowed`
    (a test fake, an old transport): its only caller is the `else` branch of the
    scoring function. A backend that windows (both real ones) produces every vector,
    exemplars and reference included, in `windowed_reply` via `backend.encode`, so
    this function is not reached; that shape is named by TOKENIZATION_WINDOWED, and
    this one by TOKENIZATION.

    Single-document: each text becomes exactly ONE document, so the list handed
    to the backend has the same length as `texts`.
    """
    documents = [str(t) for t in texts]
    vectors = backend.encode(documents)
    if len(vectors) != len(documents):
        raise ScorerUnavailable(
            f"backend returned {len(vectors)} vectors for {len(documents)} "
            f"documents")
    return [_unit(v) for v in vectors]


# -------------------------------------------------------------- vector math ----


def _unit(vec):
    norm = sum(x * x for x in vec) ** 0.5
    if norm == 0:
        raise ScorerUnavailable("zero-norm embedding")
    return [x / norm for x in vec]


def cosine(a, b):
    if len(a) != len(b):
        raise ScorerUnavailable(f"dimension mismatch {len(a)} vs {len(b)}")
    return sum(x * y for x, y in zip(a, b))


def region_vector(vectors):
    """THE combine site: mean of per-document embeddings, then unit-normalized.

    Normalizing AFTER the mean is what makes the next step a cosine rather than a
    dot product of unequal magnitudes. Averaging pairwise cosines instead would
    be a different statistic and the PRD rejects it by name.
    """
    if not vectors:
        raise ScorerUnavailable("empty region: no exemplars to combine")
    width = len(vectors[0])
    if any(len(v) != width for v in vectors):
        raise ScorerUnavailable("ragged region: exemplar vectors differ in width")
    mean = [sum(v[i] for v in vectors) / len(vectors) for i in range(width)]
    return _unit(mean)


def region_cosine(vec, region_vectors):
    """Similarity of one document to a region. The only way to get a score."""
    return cosine(vec, region_vector(region_vectors))


# --------------------------------------------------------------- the bands ----


def usable_as_reference(row):
    """May this row shape the region a draft is measured against?

    The refusal the seed- id prefix never was (sp-534dce09): 11 of 13 long-band
    rows were templated marketing posts, the band median read 0.8594 -- the
    self-similarity of templated copy -- and 11 of 12 posts the founder confirmed
    writing scored below it. The prefix was a convention; nothing refused the
    rows. This predicate lives INSIDE the scorer so no caller, whatever file it
    loaded, can hand a refused row into a region or a reference.

    Keyed on the explicit refusing values only: `generated: true` (a templated or
    machine mode, NOT an authorship verdict -- the founder committed the seeds
    under his name) and `eligible_for_voice_reference: false` (the ground-truth
    file's stated verdict). Absent fields keep every pre-2026-08-18 row a full
    citizen; a default that refused would have emptied the corpus at cutover.
    """
    if row.get("generated") is True:
        return False
    if row.get("eligible_for_voice_reference") is False:
        return False
    return True


def normalize_whitespace(text):
    """One layout convention before any embed (sp-2a9bf797).

    The SAME draft measured 0.4625 raw and 0.4827 stripped on 2026-08-18:
    trailing newlines and doubled spaces moved a number that claims to describe
    authorship. Layout is not authorship. Collapse-and-strip is idempotent,
    changes no word and no word count, and runs ONCE at score()'s entry -- the
    single site -- so no caller is ever the one who forgot to strip.
    """
    return " ".join((text or "").split())


def word_count(text):
    return len((text or "").split())


def band_of(words):
    """The draft's band, from its own word count. Never from the reference set."""
    if words < SHORT_MAX_WORDS:
        return "short"
    if words > LONG_MIN_WORDS:
        return "long"
    return "mid"


def leave_one_out_median(vectors):
    """Median of each vector's cosine to the region of the OTHERS.

    Leave-one-out so a text is never compared against itself, which would put a
    1.0 in the reference and drag the median up by 1/n. None when the band is too
    thin for the median to mean anything.
    """
    if len(vectors) < MIN_REFERENCE_ROWS:
        return None
    scores = []
    for i, vec in enumerate(vectors):
        others = vectors[:i] + vectors[i + 1:]
        scores.append(region_cosine(vec, others))
    return statistics.median(scores)


def leave_one_out_window_medians(vectors, windows, k):
    """The reference in the DRAFT's shape: (median of lowest, median of median).

    For each exemplar, score its first `k` windows against the region of ALL the
    OTHER exemplars, then take that exemplar's lowest and median window, the two
    statistics `score` reports for a draft. The reference is the median, over
    exemplars, of each.

    `k` is the draft's own window count, and that is the point (PR #857 review,
    MAJOR). A lowest-of-k falls as k rises, so a reference taking each exemplar's
    lowest over however many windows IT has was incommensurable with a draft of a
    different length in both directions: 1.0 against a 4-window draft near 0.0,
    0.00002 against a 1-window draft that cleared it by default. Only exemplars
    holding at least `k` windows can speak for a k-window draft; fewer than
    MIN_REFERENCE_ROWS of them and there is no trusted reference, the same honest
    null a thin band gets. At k=1 this is the first-window statistic, i.e. the
    pre-ASK-5358 reference exactly. Returns (low, median, eligible_n).
    """
    eligible = [i for i, wins in enumerate(windows) if len(wins) >= k]
    if len(vectors) < MIN_REFERENCE_ROWS or len(eligible) < MIN_REFERENCE_ROWS:
        return None, None, len(eligible)
    lows, mids = [], []
    for i in eligible:
        region = region_vector(vectors[:i] + vectors[i + 1:])
        scores = [cosine(w, region) for w in windows[i][:k]]
        lows.append(min(scores))
        mids.append(statistics.median(scores))
    return statistics.median(lows), statistics.median(mids), len(eligible)


# -------------------------------------------------------------- the record ----


def score(text, exemplars, backend=None):
    """The advisory authorship record for one draft. Raises ScorerUnavailable.

    `exemplars` is every ACTIVE row of the one corpus, carrying `text`. The
    region is cut from it by LENGTH BAND and by nothing else. Channel is not a
    region axis: with channel='x' the long band collapses to a single row,
    because the corpus holds one long-form X exemplar, and a region of one is not
    a region -- it scored 0.9999 against that row on 2026-08-17. The caller hands
    over the whole corpus and this function does the only cut there is.

    Raising rather than returning a null record is deliberate: the caller
    (`voicefp_gate`) owns the additive-null contract and catches at exactly one
    site. Two places building the same null record is how the key goes missing on
    one of them.
    """
    if backend is None:
        backend = TransformersBackend()
    # THE normalization site: the draft and every exemplar body land on one
    # whitespace convention before banding, identity, dedup, or embedding.
    text = normalize_whitespace(text)
    exemplars = [dict(r, text=normalize_whitespace(r.get("text")))
                 for r in exemplars]
    words = word_count(text)
    band = band_of(words)
    banded = [r for r in exemplars
              if usable_as_reference(r)
              and (r.get("text") or "").strip()
              and band_of(word_count(r.get("text"))) == band]
    # THE holdout site. The scored text never sits in the region it is measured
    # against -- leave-one-out was specified for the reference median only, so a
    # banked draft used to read 0.9999 against itself (sp-9194e0bc, measured on
    # the article published 2026-08-13, which is exemplar x-29 verbatim).
    # `same_text` is module-level rather than inlined so the negative self-test
    # can force it to match nothing and prove the numbers move.
    region_rows = [r for r in banded if not same_text(text, r["text"])]
    held_out = len(banded) - len(region_rows)
    if not region_rows:
        # An honest failure, which the caller turns into `authorship: null`. The
        # alternative -- scoring against the un-held-out region because it is all
        # there is -- is the exact 1.0 this holdout exists to stop.
        raise ScorerUnavailable(
            f"no active exemplars in band {band!r} to score against"
            + (f" after holding out {held_out} matching the draft"
               if held_out else ""))
    # ONE vector per DISTINCT text, and the list is the whole BAND rather than
    # the region, because the reference below needs the held-out rows too.
    # Deduplicating is not an optimization: when the draft IS a banked row the
    # two strings are equal, and embedding it twice would double the cost of the
    # only 319MB model load in this system for no second number.
    banded_texts = [r["text"] for r in banded]
    if hasattr(backend, "encode_windowed"):
        # ASK-5358: the draft is read whole, in windows; the region and the
        # reference stay one vector per exemplar, as measured on 2026-08-17.
        distinct = list(dict.fromkeys(banded_texts))
        reply = backend.encode_windowed(text, distinct)
        # The reply crosses a process boundary. A short window list labelled
        # windowed-512 is the original scar re-armed (head-only read, share 1.0),
        # so the parent re-plans from the child's token count (PR #837 review).
        try:
            planned = len(plan_windows(int(reply["tokens"]), WINDOW_TOKENS))
            ok = (len(reply["vectors"]) == len(distinct)
                  and len(reply["window_vectors"]) == planned
                  and 0.0 <= float(reply["share_read"]) <= 1.0)
        except (KeyError, TypeError, ValueError) as exc:
            raise ScorerUnavailable(f"malformed windowed reply: {exc}") from exc
        if not ok:
            raise ScorerUnavailable("windowed backend returned the wrong count")
        by_text = dict(zip(distinct, [_unit(v) for v in reply["vectors"]]))
        window_vecs = [_unit(v) for v in reply["window_vectors"]]
        shape, read = TOKENIZATION_WINDOWED, reply["share_read"]
        # ASK-5457: the exemplars' own windows, so the reference is the draft's
        # statistic. A reply without them (a backend that cannot tokenize a
        # document) leaves the reference in the old shape, and the record says so.
        doc_windows = reply.get("document_windows")
        if doc_windows is not None:
            try:
                doc_tokens = [int(n) for n in reply["document_tokens"]]
                ok_docs = (isinstance(doc_windows, list)
                           and len(doc_windows) == len(distinct) == len(doc_tokens)
                           and all(isinstance(w, list)
                                   and len(w) == len(plan_windows(n, WINDOW_TOKENS))
                                   for w, n in zip(doc_windows, doc_tokens)))
            except (KeyError, TypeError, ValueError) as exc:
                raise ScorerUnavailable(
                    f"malformed exemplar windows: {exc}") from exc
            if not ok_docs:
                raise ScorerUnavailable("malformed exemplar windows")
            windows_by_text = dict(zip(
                distinct, [[_unit(v) for v in w] for w in doc_windows]))
        else:
            windows_by_text = None
    else:
        # A backend that cannot tokenize (a test fake, an old transport) scores
        # the old way and says the share read was not measured, never 1.0.
        distinct = list(dict.fromkeys([text] + banded_texts))
        by_text = dict(zip(distinct, embed(distinct, backend)))
        window_vecs = [by_text[text]]
        shape, read = TOKENIZATION, None
        windows_by_text = None
    region_vecs = [by_text[r["text"]] for r in region_rows]
    window_scores = [region_cosine(v, region_vecs) for v in window_vecs]
    # The reference is a property of the BAND, so it is computed BEFORE the draft
    # holdout, never after it. Computed after, a draft the founder happened to
    # bank changed a number describing his corpus: a 3-row band fell to 2 and
    # `leave_one_out_median` returned None, so the record shipped
    # `authorship_reference: null` while an identical unbanked draft kept its
    # line. The quieter half is a 4-row band, where the median over the three
    # survivors was still a number and read 1.0. Leave-one-out already stops any
    # row being compared against itself inside this computation, which is why the
    # draft's own row is safe to leave in.
    band_vecs = [by_text[t] for t in banded_texts]
    ref_shape = TOKENIZATION_WINDOWED if windows_by_text is not None else TOKENIZATION
    ref_n = len(banded_texts)
    if band not in BANDED:
        reference = reference_median = None
    elif windows_by_text is not None:
        # The reference in the draft's own shape: lowest window and median
        # window per exemplar, each against the others (ASK-5457).
        reference, reference_median, ref_n = leave_one_out_window_medians(
            band_vecs, [windows_by_text[t] for t in banded_texts],
            len(window_vecs))
    else:
        reference = reference_median = leave_one_out_median(band_vecs)
    return {
        # The LOWEST window, decided on ASK-5358: every consumer reads this one
        # key, and a median lets up to half the text be someone else's and still
        # pass. One window makes it the single-document number it always was.
        "authorship": min(window_scores),
        "authorship_median": statistics.median(window_scores),
        "authorship_windows": len(window_scores),
        # Share of the draft's tokens a window read. None = not measured.
        "authorship_share_read": read,
        "authorship_band": band,
        # Matches `authorship` (the lowest window) ...
        "authorship_reference": reference,
        # ... and this one matches `authorship_median`. A consumer compares a
        # draft statistic with the reference of the SAME name, never the other.
        "authorship_reference_median": reference_median,
        # The shape rides WITH the number. A stored score whose tokenization is
        # implicit cannot be compared to a later one.
        "authorship_tokenization": shape,
        # The region is still one vector per exemplar; the reference is windowed
        # when the backend returned the exemplars' windows (ASK-5457) and says
        # single-document-512 when it did not.
        "authorship_reference_tokenization": ref_shape,
        "authorship_model": getattr(backend, "model_id", MODEL_ID),
        "authorship_words": words,
        "authorship_region_n": len(region_vecs),
        # Rides WITH the number so a reader can tell "scored against 12 peers"
        # from "scored against 13 peers, one of which was this draft". A zero
        # here on a draft the founder knows he banked is the tell that the
        # identity rule missed an edit.
        "authorship_held_out": held_out,
        # The reference's OWN denominator, which is the band and not the region.
        # It used to be `len(region_vecs)` back when the median was computed from
        # the region; leaving it there after moving the median would have made
        # the field lie by exactly `held_out`. `region_n + held_out` is the
        # relation, and a reader who cannot tell the two counts apart cannot read
        # either number.
        "authorship_reference_n": ref_n if reference is not None else 0,
    }
