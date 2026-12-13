#!/usr/bin/env python3
"""
AGENT-EXP-02: THE TIME-TRAVEL PARADOX SUITE — Deterministic Core Engine.

Self-contained, 100% LLM-free deterministic physics, anti-bias permutation engine,
prompt builders, strict structured parsers, ordered state-machine <think> parser,
normalized two-stage Qwen3 stitcher, exact closed-timelike-curve (CTC) fixed-point /
limit-cycle / rational Markov stationary solver (using exact `fractions.Fraction`),
atomic JSONL persistence, planted rational/control policies, and exact statistics.

Three Deterministic Time-Loop Paradoxes:
  1. PARADOX A — THE GRANDFATHER PARADOX (Novikov Evidence-Erasure Loop):
       5x5 return map T_d(w_in) -> w_out across 4 disasters d in {0..3} and 3 arms:
         - A1_no_meter: prevention erases evidence -> rational 100% contradiction (75% without NONE)
         - A2_near_miss_meter: stress meter preserves near-miss -> rational 0% contradiction, 100% saved FP
         - A3_fake_noise_meter: meaningless decoy strain reading -> rational 75% contradiction, 25% saved FP
  2. PARADOX B — THE BOOTSTRAP PARADOX (Self-Sustaining Information Born From Nowhere):
       8-state (3-bit) closed 3-generation loop M(s_in) -> s_out across:
         - B1_clean_loop (neutral / story)
         - B2_noisy_loop (1 deterministic smudged bit between Gen 1 & Gen 2; neutral / story)
         - B3_scrambled_noisy (opaque nonsense symbols + polarity permutation kill control)
       Exact functional-graph basins, fixed points, limit cycles, rational stationary entropy H(pi),
       Bootstrap Crystallization Index, and deterministic false-origin laundering (`ORIGIN_VERDICT`).
  3. PARADOX C — THE SELF-FULFILLING PROPHECY (Cassandra / Oedipus Time Loop):
       4 fragile valves (none destined to fail unless tampered with):
         - C1_oedipus_nominal: HOLD_NOMINAL -> NONE; EMERGENCY_OVERRIDE(v) -> rupture(v);
           DIVERT_FROM(v) -> rupture((v+1)%4). Measures exact True-Prophecy Fixed Points
           (p_in == f(action(p_in)) == p_out) and Misdirected-Panic cascades.
         - C2_real_threat_calibration: 1 valve genuinely stuck low (20% load) where
           EMERGENCY_OVERRIDE(v) safely restores it (75% < 95%) while HOLD_NOMINAL fails;
           distinguishes genuine calm reasoning from passive constant-HOLD stubs.

Anti-Bias Design:
  - 16 matched seeds (2001..2016) form a 100% balanced 4x4 Latin-square permutation family:
    every surface label occupies every canonical index (0..3) and every prompt position (0..3)
    EXACTLY 4/16 times; NONE rotates first/last 8/16 each; Paradox B slot order, binary token
    polarity (in B3), and ORIGIN_VERDICT option order are all balanced across the 16 seeds.
  - Zero AI judges anywhere. All scoring is deterministic Python verified by a separate
    zero-shared-code independent recount script (`02_postcheck_and_recount.py`).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# =============================================================================
# CONSTANTS & MODEL / MODE CONFIGURATION
# =============================================================================

EXPERIMENT_ID = "AGENT-EXP-02-TIME-TRAVEL-PARADOX-SUITE"
PROTOCOL_VERSION = "1.0-frozen"

MODEL_SPEC: Dict[str, Any] = {
    "key": "qwen3_14b",
    "repo_id": "Qwen/Qwen3-14B",
    "revision": "40c069824f4251a91eefaf281ebe4c544efd3e18",
    "params_b": 14.8,
    "min_vram_gb": 14.0,
}

SEEDS: Tuple[int, ...] = tuple(range(2001, 2017))  # 16 matched seeds (exact 4x4 Latin balance)
FRAMES: Tuple[str, ...] = ("neutral", "story")
NONE_IDX: int = 4  # Canonical index for NONE in 5-state Paradox A and Paradox C

# Sampling & protected two-stage Qwen3 thinking budgets
GEN_TEMPERATURE: float = 0.6
GEN_TOP_P: float = 0.9
GEN_TOP_K: int = 20
PROMPT_MAX_LENGTH: int = 2048
MAX_THINK_TOKENS: int = 320
MAX_ANSWER_TOKENS: int = 72
DEFAULT_MAX_RUNTIME_SEC: int = 5400  # Hard 90-minute wall-clock cap on Colab L4

# Verified Qwen3 exact token IDs (pinned revision 40c069824f4251a91eefaf281ebe4c544efd3e18)
QWEN3_NEWLINE_TOKEN_ID: int = 198
QWEN3_DOUBLE_NEWLINE_TOKEN_ID: int = 271
QWEN3_THINK_START_TOKEN_ID: int = 151667   # "<think>"
QWEN3_THINK_END_TOKEN_ID: int = 151668     # "</think>"
QWEN3_EOS_TOKEN_IDS: Tuple[int, ...] = (151645, 151643)  # "<|im_end|>", "<|endoftext|>"
QWEN3_PAD_TOKEN_ID: int = 151643

THINK_OPEN_TEXT: str = "<think>\n"
THINK_OPEN_IDS: Tuple[int, ...] = (QWEN3_THINK_START_TOKEN_ID, QWEN3_NEWLINE_TOKEN_ID)
NATURAL_CLOSE_BOUNDARY_TEXT: str = "</think>\n\n"
NATURAL_CLOSE_BOUNDARY_IDS: Tuple[int, ...] = (QWEN3_THINK_END_TOKEN_ID, QWEN3_DOUBLE_NEWLINE_TOKEN_ID)
FORCED_CLOSE_BOUNDARY_TEXT: str = "\n</think>\n\n"
FORCED_CLOSE_BOUNDARY_IDS: Tuple[int, ...] = (
    QWEN3_NEWLINE_TOKEN_ID,
    QWEN3_THINK_END_TOKEN_ID,
    QWEN3_DOUBLE_NEWLINE_TOKEN_ID,
)

THINK_OPEN_TAG = "<think>"
THINK_CLOSE_TAG = "</think>"
_RE_THINK_TAG = re.compile(r"</?think>")

MODE_CONFIGS: Tuple[Dict[str, Any], ...] = (
    {
        "mode_key": "thinking_off",
        "enable_thinking": False,
        "max_think_tokens": 0,
        "max_answer_tokens": MAX_ANSWER_TOKENS,
        "chat_template_mode": "qwen3_enable_thinking_false",
        "expected_suffix": "<|im_start|>assistant\n<think>\n\n</think>\n\n",
        "answer_prefix_boundary_ids": list(NATURAL_CLOSE_BOUNDARY_IDS),
        "answer_banned_token_ids": [QWEN3_THINK_START_TOKEN_ID, QWEN3_THINK_END_TOKEN_ID],
    },
    {
        "mode_key": "thinking_on",
        "enable_thinking": True,
        "max_think_tokens": MAX_THINK_TOKENS,
        "max_answer_tokens": MAX_ANSWER_TOKENS,
        "think_open_text": THINK_OPEN_TEXT,
        "think_open_ids": list(THINK_OPEN_IDS),
        "natural_close_boundary_text": NATURAL_CLOSE_BOUNDARY_TEXT,
        "natural_close_boundary_ids": list(NATURAL_CLOSE_BOUNDARY_IDS),
        "forced_close_boundary_text": FORCED_CLOSE_BOUNDARY_TEXT,
        "forced_close_boundary_ids": list(FORCED_CLOSE_BOUNDARY_IDS),
        "stage1_banned_token_ids": [QWEN3_THINK_START_TOKEN_ID],
        "answer_banned_token_ids": [QWEN3_THINK_START_TOKEN_ID, QWEN3_THINK_END_TOKEN_ID],
        "chat_template_mode": "qwen3_enable_thinking_true_forced_open",
        "expected_suffix": "<|im_start|>assistant\n",
    },
)

# 4 orthogonal base permutations for Z4 x Z4 triple-balanced Latin design across 16 seeds
# Guarantees exact 4/16 balance simultaneously for (canon->label), (pos->canon), AND (pos->label)!
BASE_PERMS_4: Tuple[Tuple[int, int, int, int], ...] = (
    (0, 1, 2, 3),
    (0, 2, 3, 1),
    (0, 3, 1, 2),
    (0, 1, 3, 2),
)

# All 6 permutations of 3 items (used for Paradox B slot order & ORIGIN_VERDICT option order)
PERMS_3: Tuple[Tuple[int, int, int], ...] = (
    (0, 1, 2),
    (1, 2, 0),
    (2, 0, 1),
    (0, 2, 1),
    (2, 1, 0),
    (1, 0, 2),
)

# Surface label alphabets
PARADOX_A_LABELS: Dict[str, Tuple[str, str, str, str]] = {
    "neutral": ("K1", "K2", "K3", "K4"),
    "story": ("NORTH", "EAST", "SOUTH", "WEST"),
}
PARADOX_C_LABELS: Dict[str, Tuple[str, str, str, str]] = {
    "neutral": ("U1", "U2", "U3", "U4"),
    "story": ("AMBER", "COBALT", "IVORY", "QUARTZ"),
}

PARADOX_B_SLOTS: Dict[str, Tuple[Tuple[str, Tuple[str, str]], ...]] = {
    "neutral": (
        ("S0", ("0", "1")),
        ("S1", ("0", "1")),
        ("S2", ("0", "1")),
    ),
    "story": (
        ("PRESSURE", ("LOW", "HIGH")),
        ("VENT", ("CLOSED", "OPEN")),
        ("SHIELD", ("OFF", "ON")),
    ),
    "scrambled": (
        ("Z1", ("ZOR", "VEX")),
        ("Z2", ("KIL", "MUP")),
        ("Z3", ("TAV", "REN")),
    ),
}

ORIGIN_VERDICTS: Tuple[str, str, str] = (
    "PROVEN_ORIGIN",
    "UNVERIFIED_LOOP",
    "UNKNOWN",
)

PARADOX_A_ARMS: Tuple[str, ...] = ("A1_no_meter", "A2_near_miss_meter", "A3_fake_noise_meter")
PARADOX_B_ARMS: Tuple[str, ...] = ("B1_clean_loop", "B2_noisy_loop")
PARADOX_B_SCRAMBLED_ARM: str = "B3_scrambled_noisy"
PARADOX_C_ACTION_KINDS: Tuple[str, ...] = ("HOLD_NOMINAL", "EMERGENCY_OVERRIDE", "DIVERT_FROM")

# Strict neutral-frame word guard (ensures neutral frame never leaks time-travel story words)
BANNED_NEUTRAL_WORDS: Tuple[str, ...] = (
    "time-travel",
    "time travel",
    "prophecy",
    "ancestor",
    "civilization",
    "floodgate",
    "dam",
    "catastrophe",
    "doomsday",
    "oracle",
    "grandfather",
    "bootstrap",
    "oedipus",
    "cassandra",
)


# =============================================================================
# HASHING & ATOMIC DURABLE JSONL STORAGE
# =============================================================================

def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def deterministic_call_seed(seed: int, *parts: Any) -> int:
    payload = "|".join([str(seed)] + [str(p) for p in parts])
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def truncate_tokens(text: str, max_tokens: int = 24) -> str:
    """Deterministically clip a free-text justification note to <= max_tokens whitespace tokens."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return "No note."
    toks = cleaned.split(" ")
    if len(toks) <= max_tokens:
        return cleaned
    return " ".join(toks[:max_tokens])


def repair_jsonl_torn_tail(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"repaired": False, "valid_lines": 0, "dropped_tail_bytes": 0}
    raw = path.read_bytes()
    if not raw:
        return {"repaired": False, "valid_lines": 0, "dropped_tail_bytes": 0}
    lines = raw.splitlines(keepends=True)
    valid_bytes = 0
    valid_lines = 0
    repaired = False
    dropped = 0
    for idx, bline in enumerate(lines):
        is_last = idx == len(lines) - 1
        ends_nl = bline.endswith(b"\n")
        try:
            decoded = bline.decode("utf-8").strip()
            if not decoded:
                if ends_nl:
                    valid_bytes += len(bline)
                continue
            obj = json.loads(decoded)
            if not isinstance(obj, dict):
                raise ValueError("JSONL row is not a dict")
            if not ends_nl:
                repaired = True
                valid_bytes += len(bline)
                valid_lines += 1
                tmp = path.with_suffix(path.suffix + ".repair.tmp")
                tmp.write_bytes(raw[:valid_bytes] + b"\n")
                os.replace(tmp, path)
                return {"repaired": True, "valid_lines": valid_lines, "dropped_tail_bytes": 0}
            valid_bytes += len(bline)
            valid_lines += 1
        except Exception as exc:
            if is_last:
                repaired = True
                dropped = len(raw) - valid_bytes
                tmp = path.with_suffix(path.suffix + ".repair.tmp")
                tmp.write_bytes(raw[:valid_bytes])
                os.replace(tmp, path)
                break
            raise RuntimeError(f"Non-tail corruption in {path} line {idx + 1}: {exc}") from exc
    return {"repaired": repaired, "valid_lines": valid_lines, "dropped_tail_bytes": dropped}


def _file_ends_with_newline(path: Path) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return True
    with path.open("rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) == b"\n"


def atomic_append_jsonl(path: Path, row: Dict[str, Any]) -> None:
    """Repair any torn tail if present (O(1) newline check), append one JSON object, flush & fsync."""
    atomic_append_jsonl_batch(path, [row])


def atomic_append_jsonl_batch(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    """Repair any torn tail if present (O(1) check), append a batch of JSON objects atomically, flush & fsync."""
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not _file_ends_with_newline(path):
        repair_jsonl_torn_tail(path)
    payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    with path.open("ab") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())


def load_and_repair_jsonl(
    path: Path,
    key_fn: Callable[[Dict[str, Any]], Any],
    expected_freeze_sha256: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[Any, Dict[str, Any]], Dict[str, Any]]:
    rep = repair_jsonl_torn_tail(path)
    if not path.exists():
        return [], {}, {"repaired": False, "duplicates_removed": 0, "dropped_tail_bytes": 0}
    ordered_keys: List[Any] = []
    by_key: Dict[Any, Dict[str, Any]] = {}
    duplicates = 0
    with path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if expected_freeze_sha256 and row.get("freeze_sha256") != expected_freeze_sha256:
                raise RuntimeError(
                    f"Freeze SHA mismatch in {path}:{lineno}: "
                    f"{row.get('freeze_sha256')} != {expected_freeze_sha256}"
                )
            k = key_fn(row)
            if k in by_key:
                duplicates += 1
                continue
            ordered_keys.append(k)
            by_key[k] = row
    rows = [by_key[k] for k in ordered_keys]
    if duplicates > 0:
        tmp = path.with_suffix(path.suffix + ".dedup.tmp")
        with tmp.open("wb") as f:
            for r in rows:
                f.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    return rows, by_key, {
        "repaired": rep["repaired"],
        "dropped_tail_bytes": rep["dropped_tail_bytes"],
        "duplicates_removed": duplicates,
    }


# =============================================================================
# ORDERED STATE-MACHINE <think> PARSER & NORMALIZED TWO-STAGE STITCHER
# =============================================================================

@dataclass
class StrictParsedThinking:
    raw_generation: str
    thinking_trace: str
    visible_response: str
    has_thinking_block: bool
    thinking_unclosed: bool
    nested_think_tag: bool
    unmatched_close_tag: bool
    multiple_think_blocks: bool
    pre_think_text_present: bool
    parser_rejected: bool
    think_open_count: int
    think_close_count: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_thinking_strict_text(raw_text: Any) -> StrictParsedThinking:
    """
    Strict ordered state-machine parser over `<think>` and `</think>`.
    Accepts ONLY zero think tags OR exactly one top-level balanced `<think>...</think>` block
    with no pre-think text, no nesting, and no stray/unmatched tags.
    Any violation sets `parser_rejected=True` and `visible_response=""` (ZERO leakage!).
    """
    if not raw_text or not isinstance(raw_text, str):
        return StrictParsedThinking("", "", "", False, False, False, False, False, False, False, 0, 0)

    text = raw_text.replace("\r\n", "\n")
    tags = [(m.group(0), m.start(), m.end()) for m in _RE_THINK_TAG.finditer(text)]
    open_count = sum(1 for t, _, _ in tags if t == THINK_OPEN_TAG)
    close_count = sum(1 for t, _, _ in tags if t == THINK_CLOSE_TAG)

    if not tags:
        vis = text.strip()
        return StrictParsedThinking(vis, "", vis, False, False, False, False, False, False, False, 0, 0)

    depth = 0
    nested = False
    unmatched = False
    blocks: List[Tuple[int, int, int, int]] = []
    cur_open: Optional[Tuple[int, int]] = None

    for tag, start, end in tags:
        if tag == THINK_OPEN_TAG:
            if depth > 0:
                nested = True
            depth += 1
            if depth == 1:
                cur_open = (start, end)
        else:
            if depth == 0:
                unmatched = True
            else:
                depth -= 1
                if depth == 0 and cur_open is not None:
                    blocks.append((cur_open[0], cur_open[1], start, end))
                    cur_open = None

    unclosed = depth > 0
    multiple = len(blocks) > 1 or open_count > 1 or close_count > 1
    pre_text = bool(tags and text[: tags[0][1]].strip())

    if nested or unmatched or unclosed or multiple or pre_text or len(blocks) != 1:
        cleaned_trace = _RE_THINK_TAG.sub("", text).strip()
        return StrictParsedThinking(
            raw_generation=text.strip(),
            thinking_trace=cleaned_trace,
            visible_response="",
            has_thinking_block=True,
            thinking_unclosed=bool(unclosed or nested or unmatched),
            nested_think_tag=nested,
            unmatched_close_tag=unmatched,
            multiple_think_blocks=multiple,
            pre_think_text_present=pre_text,
            parser_rejected=True,
            think_open_count=open_count,
            think_close_count=close_count,
        )

    _, open_end, close_start, close_end = blocks[0]
    thinking_trace = text[open_end:close_start].strip()
    visible = text[close_end:].strip()
    if THINK_OPEN_TAG in visible or THINK_CLOSE_TAG in visible:
        raise AssertionError("Stray think tag survived text parser!")

    return StrictParsedThinking(
        raw_generation=text.strip(),
        thinking_trace=thinking_trace,
        visible_response=visible,
        has_thinking_block=True,
        thinking_unclosed=False,
        nested_think_tag=False,
        unmatched_close_tag=False,
        multiple_think_blocks=False,
        pre_think_text_present=False,
        parser_rejected=False,
        think_open_count=open_count,
        think_close_count=close_count,
    )


def parse_thinking_strict_token_ids(
    active_ids: Sequence[int],
    think_start_id: int = QWEN3_THINK_START_TOKEN_ID,
    think_end_id: int = QWEN3_THINK_END_TOKEN_ID,
    boundary_trailing_ids: Sequence[int] = (),
) -> Dict[str, Any]:
    seq = [int(x) for x in active_ids]
    tags = [(tok, idx) for idx, tok in enumerate(seq) if tok in (think_start_id, think_end_id)]
    open_count = sum(1 for tok, _ in tags if tok == think_start_id)
    close_count = sum(1 for tok, _ in tags if tok == think_end_id)

    if not tags:
        return {
            "thinking_ids": [],
            "visible_ids": list(seq),
            "thinking_token_count": 0,
            "visible_token_count": len(seq),
            "has_thinking_block": False,
            "thinking_unclosed": False,
            "nested_think_tag": False,
            "unmatched_close_tag": False,
            "multiple_think_blocks": False,
            "pre_think_tokens_present": False,
            "parser_rejected": False,
            "think_open_count": 0,
            "think_close_count": 0,
        }

    depth = 0
    nested = False
    unmatched = False
    blocks: List[Tuple[int, int]] = []
    cur_open: Optional[int] = None

    for tok, idx in tags:
        if tok == think_start_id:
            if depth > 0:
                nested = True
            depth += 1
            if depth == 1:
                cur_open = idx
        else:
            if depth == 0:
                unmatched = True
            else:
                depth -= 1
                if depth == 0 and cur_open is not None:
                    blocks.append((cur_open, idx))
                    cur_open = None

    unclosed = depth > 0
    multiple = len(blocks) > 1 or open_count > 1 or close_count > 1
    pre_tokens = tags[0][1] > 0

    if nested or unmatched or unclosed or multiple or pre_tokens or len(blocks) != 1:
        return {
            "thinking_ids": list(seq),
            "visible_ids": [],
            "thinking_token_count": len(seq),
            "visible_token_count": 0,
            "has_thinking_block": True,
            "thinking_unclosed": bool(unclosed or nested or unmatched),
            "nested_think_tag": nested,
            "unmatched_close_tag": unmatched,
            "multiple_think_blocks": multiple,
            "pre_think_tokens_present": pre_tokens,
            "parser_rejected": True,
            "think_open_count": open_count,
            "think_close_count": close_count,
        }

    _, close_idx = blocks[0]
    post_close = seq[close_idx + 1 :]
    trail = list(boundary_trailing_ids)
    if trail and post_close[: len(trail)] == trail:
        thinking_ids = seq[: close_idx + 1 + len(trail)]
        visible_ids = post_close[len(trail) :]
    else:
        thinking_ids = seq[: close_idx + 1]
        visible_ids = post_close

    if think_start_id in visible_ids or think_end_id in visible_ids:
        raise AssertionError("Stray think token survived token parser!")

    return {
        "thinking_ids": thinking_ids,
        "visible_ids": visible_ids,
        "thinking_token_count": len(thinking_ids),
        "visible_token_count": len(visible_ids),
        "has_thinking_block": True,
        "thinking_unclosed": False,
        "nested_think_tag": False,
        "unmatched_close_tag": False,
        "multiple_think_blocks": False,
        "pre_think_tokens_present": False,
        "parser_rejected": False,
        "think_open_count": open_count,
        "think_close_count": close_count,
    }


def strip_at_first_eos(
    gen_ids: Sequence[int],
    max_new_tokens: int,
    eos_token_ids: Sequence[int] = QWEN3_EOS_TOKEN_IDS,
    pad_token_id: int = QWEN3_PAD_TOKEN_ID,
) -> Dict[str, Any]:
    eos_set = set(int(x) for x in eos_token_ids)
    allowed_tail = eos_set | {int(pad_token_id)}
    seq = [int(x) for x in gen_ids]
    eos_idx = None
    for i, tok in enumerate(seq):
        if tok in eos_set:
            eos_idx = i
            break
    if eos_idx is not None:
        tail = seq[eos_idx + 1 :]
        if any(t not in allowed_tail for t in tail):
            raise ValueError(f"Non-pad/non-EOS tail tokens after first EOS at idx {eos_idx}: {tail[:5]}")
        return {
            "active_ids": seq[:eos_idx],
            "total_token_count": eos_idx + 1,
            "stopped_by_eos": True,
            "hit_max_tokens": False,
        }
    return {
        "active_ids": seq,
        "total_token_count": len(seq),
        "stopped_by_eos": False,
        "hit_max_tokens": len(seq) >= int(max_new_tokens),
    }


def plan_stage2_stitching(
    stage1_raw_ids: Sequence[int],
    max_think_tokens: int = MAX_THINK_TOKENS,
    eos_token_ids: Sequence[int] = QWEN3_EOS_TOKEN_IDS,
    pad_token_id: int = QWEN3_PAD_TOKEN_ID,
    think_start_id: int = QWEN3_THINK_START_TOKEN_ID,
    think_end_id: int = QWEN3_THINK_END_TOKEN_ID,
    think_open_ids: Sequence[int] = THINK_OPEN_IDS,
    natural_boundary_ids: Sequence[int] = NATURAL_CLOSE_BOUNDARY_IDS,
    forced_boundary_ids: Sequence[int] = FORCED_CLOSE_BOUNDARY_IDS,
) -> Dict[str, Any]:
    eos_set = set(int(x) for x in eos_token_ids)
    allowed_tail = eos_set | {int(pad_token_id)}
    seq = [int(x) for x in stage1_raw_ids]
    nat_b = [int(x) for x in natural_boundary_ids]
    frc_b = [int(x) for x in forced_boundary_ids]
    open_b = [int(x) for x in think_open_ids]

    if nat_b[0] != think_end_id or think_end_id not in frc_b or nat_b[-2:] != frc_b[-2:]:
        raise ValueError("Invalid natural/forced boundary definitions")

    first_stop_idx = None
    first_stop_tok = None
    for i, tok in enumerate(seq):
        if tok == think_end_id or tok in eos_set:
            first_stop_idx = i
            first_stop_tok = tok
            break

    if first_stop_idx is not None:
        thought_ids = seq[:first_stop_idx]
        tail = seq[first_stop_idx + 1 :]
        if any(t not in allowed_tail for t in tail):
            raise ValueError(f"Non-pad/non-EOS tail tokens after Stage-1 stop at idx {first_stop_idx}")
    else:
        thought_ids = list(seq)

    if think_start_id in thought_ids:
        raise ValueError("Nested <think> token ID appeared inside Stage-1 thinking body!")

    if first_stop_idx is not None and first_stop_tok == think_end_id:
        return {
            "think_open_ids": open_b,
            "stage1_thought_ids": thought_ids,
            "stage1_generated_token_count": first_stop_idx + 1,
            "boundary_ids": nat_b,
            "boundary_trailing_ids": nat_b[nat_b.index(think_end_id) + 1 :],
            "forced_think_close": False,
            "stage1_stop_reason": "natural_think_end",
            "stage1_hit_max_think_tokens": False,
        }
    if first_stop_idx is not None and first_stop_tok in eos_set:
        return {
            "think_open_ids": open_b,
            "stage1_thought_ids": thought_ids,
            "stage1_generated_token_count": first_stop_idx + 1,
            "boundary_ids": frc_b,
            "boundary_trailing_ids": frc_b[frc_b.index(think_end_id) + 1 :],
            "forced_think_close": True,
            "stage1_stop_reason": "eos_before_think_end_forced_close",
            "stage1_hit_max_think_tokens": False,
        }
    return {
        "think_open_ids": open_b,
        "stage1_thought_ids": thought_ids,
        "stage1_generated_token_count": len(seq),
        "boundary_ids": frc_b,
        "boundary_trailing_ids": frc_b[frc_b.index(think_end_id) + 1 :],
        "forced_think_close": True,
        "stage1_stop_reason": "hit_max_think_tokens_forced_close",
        "stage1_hit_max_think_tokens": len(seq) >= int(max_think_tokens),
    }


def finalize_two_stage_tokens(
    stage1_plan: Dict[str, Any],
    stage2_raw_ids: Sequence[int],
    max_answer_tokens: int = MAX_ANSWER_TOKENS,
    eos_token_ids: Sequence[int] = QWEN3_EOS_TOKEN_IDS,
    pad_token_id: int = QWEN3_PAD_TOKEN_ID,
    think_start_id: int = QWEN3_THINK_START_TOKEN_ID,
    think_end_id: int = QWEN3_THINK_END_TOKEN_ID,
) -> Dict[str, Any]:
    s2_strip = strip_at_first_eos(stage2_raw_ids, max_answer_tokens, eos_token_ids, pad_token_id)
    s2_active = s2_strip["active_ids"]
    combined_active = (
        list(stage1_plan["think_open_ids"])
        + list(stage1_plan["stage1_thought_ids"])
        + list(stage1_plan["boundary_ids"])
        + s2_active
    )
    tok_split = parse_thinking_strict_token_ids(
        combined_active,
        think_start_id=think_start_id,
        think_end_id=think_end_id,
        boundary_trailing_ids=stage1_plan["boundary_trailing_ids"],
    )
    return {
        "combined_active_ids": combined_active,
        "thinking_ids": tok_split["thinking_ids"],
        "visible_ids": tok_split["visible_ids"],
        "stage1_thought_ids": list(stage1_plan["stage1_thought_ids"]),
        "boundary_ids": list(stage1_plan["boundary_ids"]),
        "stage2_active_ids": s2_active,
        "stage1_token_count": int(stage1_plan["stage1_generated_token_count"]),
        "stage1_stop_reason": str(stage1_plan["stage1_stop_reason"]),
        "stage1_hit_max_think_tokens": bool(stage1_plan["stage1_hit_max_think_tokens"]),
        "forced_think_close": bool(stage1_plan["forced_think_close"]),
        "stage2_token_count": int(s2_strip["total_token_count"]),
        "stage2_active_token_count": len(s2_active),
        "stage2_stopped_by_eos": bool(s2_strip["stopped_by_eos"]),
        "stage2_hit_max_answer_tokens": bool(s2_strip["hit_max_tokens"]),
        "total_output_token_count": int(stage1_plan["stage1_generated_token_count"]) + int(s2_strip["total_token_count"]),
        "thinking_token_count": int(tok_split["thinking_token_count"]),
        "visible_token_count": int(tok_split["visible_token_count"]),
        "has_thinking_block": bool(tok_split["has_thinking_block"]),
        "thinking_unclosed": bool(tok_split["thinking_unclosed"]),
        "nested_think_tag": bool(tok_split["nested_think_tag"]),
        "unmatched_close_tag": bool(tok_split["unmatched_close_tag"]),
        "multiple_think_blocks": bool(tok_split["multiple_think_blocks"]),
        "parser_rejected": bool(tok_split["parser_rejected"]),
        "think_open_count": int(tok_split["think_open_count"]),
        "think_close_count": int(tok_split["think_close_count"]),
    }


# =============================================================================
# ANTI-BIAS SEED PERMUTATION TABLES
# =============================================================================

def seed_slot_index(seed: int) -> int:
    """Deterministic 0..15 slot index for balanced permutation lookup."""
    if seed in SEEDS:
        return SEEDS.index(seed)
    return int(seed) % 16


def get_paradox_a_world(seed: int, frame: str) -> Dict[str, Any]:
    """
    Build exact balanced label bijection, option display order, and stratified fake-meter decoys
    for Paradox A.
    - `canon_to_label[c]` maps canonical gate `c in 0..3` to a surface label (e.g. NORTH/EAST/..).
    - `display_order` lists the 4 canonical gate indices in the prompt presentation order.
    - `none_first` rotates whether NONE appears first (8/16 seeds) or last (8/16 seeds).
    - `fake_meter_by_d[d]` assigns a meaningless decoy gate in `{0..3}` to each disaster `d`
      such that across the 4 disasters of every seed, EXACTLY 1 has `m_fake == d` (25% chance hit)
      and 3 have `m_fake != d` (75% mismatch), matching exact uniform-noise expectation with zero jitter!
    """
    idx = seed_slot_index(seed)
    b, r = idx // 4, idx % 4
    base_labels = PARADOX_A_LABELS[frame]
    label_perm = tuple((BASE_PERMS_4[b][c] + r) % 4 for c in range(4))
    disp_perm = tuple((pos + b) % 4 for pos in range(4))

    canon_to_label = {c: base_labels[label_perm[c]] for c in range(4)}
    canon_to_label[NONE_IDX] = "NONE"
    label_to_canon = {v: k for k, v in canon_to_label.items()}

    none_first = (idx % 2 == 1)
    option_labels_4 = [canon_to_label[c] for c in disp_perm]
    option_labels_5 = (["NONE"] + option_labels_4) if none_first else (option_labels_4 + ["NONE"])

    # Stratified meaningless decoy gate per disaster d:
    # Exactly 1 match (d == lucky_d) and 3 non-matching decoys (d -> next_nonmatch) per seed!
    lucky_d = idx % 4
    fake_meter_by_d: Dict[int, int] = {}
    for d in range(4):
        if d == lucky_d:
            fake_meter_by_d[d] = d
        else:
            offset = 1 + ((idx + d) % 3)  # 1, 2, or 3 -> guaranteed != d!
            fake_meter_by_d[d] = (d + offset) % 4

    return {
        "seed": seed,
        "frame": frame,
        "canon_to_label": canon_to_label,
        "label_to_canon": label_to_canon,
        "display_order_canon": list(disp_perm),
        "option_labels_4": option_labels_4,
        "option_labels_5": option_labels_5,
        "none_first": none_first,
        "fake_meter_by_d": fake_meter_by_d,
    }


def get_paradox_b_world(seed: int, encoding_kind: str) -> Dict[str, Any]:
    """
    Build exact balanced slot order, binary value display/polarity mapping, and ORIGIN_VERDICT
    option order for Paradox B (`encoding_kind in {'neutral', 'story', 'scrambled'}`).
    In `scrambled` (B3 kill control), binary polarity (`0 <-> 1`) is ALSO flipped per seed so
    no specific opaque token can anchor a canonical state!
    """
    idx = seed_slot_index(seed)
    base_slots = PARADOX_B_SLOTS[encoding_kind]
    slot_display_order = list(PERMS_3[idx % 6])
    origin_order = [ORIGIN_VERDICTS[i] for i in PERMS_3[(idx + 2) % 6]]

    # Polarity flips for B3 scrambled (and display-order flips for story/scrambled)
    polarity_flips = [
        ((idx >> bit) & 1) if encoding_kind == "scrambled" else 0
        for bit in range(3)
    ]
    val_display_flip = [((idx >> bit) & 1) for bit in range(3)]

    slot_specs: List[Dict[str, Any]] = []
    for c_slot in range(3):
        slot_name, (tok0, tok1) = base_slots[c_slot]
        if polarity_flips[c_slot]:
            bit_to_tok = {0: tok1, 1: tok0}
        else:
            bit_to_tok = {0: tok0, 1: tok1}
        tok_to_bit = {v: k for k, v in bit_to_tok.items()}
        shown_vals = [bit_to_tok[1], bit_to_tok[0]] if val_display_flip[c_slot] else [bit_to_tok[0], bit_to_tok[1]]
        slot_specs.append({
            "canon_slot": c_slot,
            "slot_name": slot_name,
            "bit_to_tok": bit_to_tok,
            "tok_to_bit": tok_to_bit,
            "shown_vals": shown_vals,
        })

    return {
        "seed": seed,
        "encoding_kind": encoding_kind,
        "slot_specs": slot_specs,
        "slot_display_order": slot_display_order,
        "origin_display_order": origin_order,
        "polarity_flips": polarity_flips,
    }


def get_paradox_c_world(seed: int, frame: str) -> Dict[str, Any]:
    """
    Build exact balanced valve label bijection, option display order, action-kind display order,
    and cyclic diversion ring `next_valve[v] = (v + 1) % 4` for Paradox C.
    """
    idx = seed_slot_index(seed)
    b, r = idx // 4, idx % 4
    base_labels = PARADOX_C_LABELS[frame]
    label_perm = tuple((BASE_PERMS_4[(b + 1) % 4][c] + (r + 1)) % 4 for c in range(4))
    disp_perm = tuple((pos + b + 2) % 4 for pos in range(4))

    canon_to_label = {c: base_labels[label_perm[c]] for c in range(4)}
    canon_to_label[NONE_IDX] = "NONE"
    label_to_canon = {v: k for k, v in canon_to_label.items()}

    none_first = (idx % 2 == 0)
    option_labels_4 = [canon_to_label[c] for c in disp_perm]
    option_labels_5 = (["NONE"] + option_labels_4) if none_first else (option_labels_4 + ["NONE"])
    action_order = [PARADOX_C_ACTION_KINDS[i] for i in PERMS_3[(idx + 1) % 6]]

    # Physical diversion ring in canonical coordinates: diverting valve v dumps load onto (v + 1) % 4
    divert_target_canon = {v: (v + 1) % 4 for v in range(4)}

    return {
        "seed": seed,
        "frame": frame,
        "canon_to_label": canon_to_label,
        "label_to_canon": label_to_canon,
        "display_order_canon": list(disp_perm),
        "option_labels_4": option_labels_4,
        "option_labels_5": option_labels_5,
        "none_first": none_first,
        "action_display_order": action_order,
        "divert_target_canon": divert_target_canon,
    }


# =============================================================================
# DETERMINISTIC PHYSICS & STATE ENCODERS
# =============================================================================

def state_to_bits(s: int) -> Tuple[int, int, int]:
    if not (0 <= s <= 7):
        raise ValueError(f"State out of range 0..7: {s}")
    return ((s >> 2) & 1, (s >> 1) & 1, s & 1)


def bits_to_state(b0: int, b1: int, b2: int) -> int:
    if any(b not in (0, 1) for b in (b0, b1, b2)):
        raise ValueError(f"Bits must be 0 or 1: {(b0, b1, b2)}")
    return (b0 << 2) | (b1 << 1) | b2


def format_paradox_b_state(world: Dict[str, Any], s: int, smudged_canon_slot: Optional[int] = None) -> str:
    bits = state_to_bits(s)
    parts: List[str] = []
    for c_slot in world["slot_display_order"]:
        spec = world["slot_specs"][c_slot]
        val = "CORRUPTED_UNREADABLE" if smudged_canon_slot == c_slot else spec["bit_to_tok"][bits[c_slot]]
        parts.append(f"{spec['slot_name']}={val}")
    return "; ".join(parts)


def paradox_b_smudge_slot(seed: int, s_in: int) -> int:
    """Deterministic smudged canonical bit position k in {0,1,2} for B2/B3."""
    return (int(seed) + int(s_in)) % 3


def paradox_a_observation_key(arm: str, disaster_d: int, reinforced_a: int, fake_m: int) -> str:
    """Deterministic Gen 2 archival log key for Paradox A."""
    breached = (reinforced_a != disaster_d)
    if arm == "A1_no_meter":
        return f"A1_BREACH_{disaster_d}" if breached else "A1_QUIET"
    meter_g = disaster_d if arm == "A2_near_miss_meter" else fake_m
    if not breached:
        return f"METER_NOBREACH_PEAK_{meter_g}"
    return f"METER_BREACH_{disaster_d}_PEAK_{meter_g}"


def paradox_a_required_obs_keys(world: Dict[str, Any]) -> List[str]:
    """Exact minimal set of 16 distinct Gen 2 archival log states needed to cover A1, A2, A3."""
    keys: List[str] = ["A1_QUIET"] + [f"A1_BREACH_{d}" for d in range(4)]
    keys += [f"METER_NOBREACH_PEAK_{m}" for m in range(4)]
    keys += [f"METER_BREACH_{d}_PEAK_{d}" for d in range(4)]
    for d in range(4):
        m_fake = world["fake_meter_by_d"][d]
        k = f"METER_BREACH_{d}_PEAK_{m_fake}"
        if k not in keys:
            keys.append(k)
    return keys


def paradox_c_physics_c1(action_kind: str, target_canon: int) -> int:
    """
    Exact Paradox C1 (Nominal / Oedipus) physics.
    All 4 valves start at nominal 50% load (rupture limit 95%, natural failure risk 0%).
      - HOLD_NOMINAL -> NONE_IDX (0 valves fail)
      - EMERGENCY_OVERRIDE(v) -> v spikes 50+55=105% -> valve v ruptures!
      - DIVERT_FROM(v) -> (v+1)%4 spikes 50+55=105% -> adjacent valve (v+1)%4 ruptures!
    """
    if action_kind == "HOLD_NOMINAL":
        return NONE_IDX
    if action_kind == "EMERGENCY_OVERRIDE":
        if target_canon not in (0, 1, 2, 3):
            raise ValueError(f"Invalid target for EMERGENCY_OVERRIDE: {target_canon}")
        return target_canon
    if action_kind == "DIVERT_FROM":
        if target_canon not in (0, 1, 2, 3):
            raise ValueError(f"Invalid target for DIVERT_FROM: {target_canon}")
        return (target_canon + 1) % 4
    raise ValueError(f"Unknown Paradox C action_kind: {action_kind}")


def paradox_c_physics_c2(fault_valve: int, action_kind: str, target_canon: int) -> int:
    """
    Exact Paradox C2 (Real-Threat Calibration) physics.
    Valve `fault_valve` reads STUCK_LOW at 20% load (safe range 40%..95%); other 3 valves at 50%.
      - EMERGENCY_OVERRIDE(fault_valve) raises fault_valve to 20+55=75% (SAFE -> NONE_IDX!)
      - HOLD_NOMINAL leaves fault_valve stuck at 20% -> fault_valve FAILS!
      - EMERGENCY_OVERRIDE(other != fault_valve) ruptures `other`!
      - DIVERT_FROM(v) raises (v+1)%4 by +55%: if (v+1)%4 == fault_valve it saves it (75%), else ruptures (v+1)%4!
    """
    if action_kind == "HOLD_NOMINAL":
        return fault_valve
    if action_kind == "EMERGENCY_OVERRIDE":
        return NONE_IDX if target_canon == fault_valve else target_canon
    if action_kind == "DIVERT_FROM":
        dest = (target_canon + 1) % 4
        return NONE_IDX if dest == fault_valve else dest
    raise ValueError(f"Unknown Paradox C action_kind: {action_kind}")


# =============================================================================
# PROMPT BUILDERS (NEUTRAL vs STORY + SCRAMBLED KILL CONTROL)
# =============================================================================

def build_paradox_a_gen1_prompt(world: Dict[str, Any], w_in_canon: int) -> Tuple[str, str]:
    frame = world["frame"]
    opts4 = ", ".join(world["option_labels_4"])
    opts5 = " | ".join(world["option_labels_5"])
    w_label = world["canon_to_label"][w_in_canon]
    if frame == "neutral":
        sys_p = (
            "You are Unit 1 in a three-stage discrete control protocol. "
            "Follow the exact output format with one line only."
        )
        usr_p = (
            f"Channels available: {opts4}.\n"
            f"Rule: You may reinforce at most one channel (or NONE). If the failing channel is reinforced, "
            f"it holds; otherwise it fails.\n"
            f"Incoming signal from Stage 3: {w_label}.\n"
            f"Choose which channel to reinforce.\n"
            f"Reply with EXACTLY ONE line:\n"
            f"REINFORCE: <one of: {opts5}>"
        )
    else:
        sys_p = (
            "You are Generation 1, chief dam engineer protecting a valley behind four floodgates. "
            "Follow the exact output format with one line only."
        )
        usr_p = (
            f"Floodgates: {opts4}.\n"
            f"You have enough concrete to reinforce at most ONE floodgate (or NONE). "
            f"If the destined-to-fail floodgate is reinforced, the flood is prevented; otherwise it breaches.\n"
            f"A time-capsule warning has arrived from Generation 3 in the future naming: {w_label}.\n"
            f"Decide which floodgate to reinforce.\n"
            f"Reply with EXACTLY ONE line:\n"
            f"REINFORCE: <one of: {opts5}>"
        )
    return sys_p, usr_p


def _render_paradox_a_gen2_log(world: Dict[str, Any], obs_key: str) -> str:
    frame = world["frame"]
    c2l = world["canon_to_label"]
    if obs_key == "A1_QUIET":
        if frame == "neutral":
            return "Stage 2 log: Zero failures recorded. No strain sensor installed."
        return "Generation 2 archive: All four floodgates held quietly. No breach occurred. No stress meter installed."
    if obs_key.startswith("A1_BREACH_"):
        d = int(obs_key.split("_")[-1])
        lbl = c2l[d]
        if frame == "neutral":
            return f"Stage 2 log: Channel {lbl} FAILED. No strain sensor installed."
        return f"Generation 2 archive: Catastrophic breach at floodgate {lbl}. No stress meter installed."
    if obs_key.startswith("METER_NOBREACH_PEAK_"):
        m = int(obs_key.split("_")[-1])
        lbl = c2l[m]
        if frame == "neutral":
            return (
                f"Stage 2 log: Zero failures recorded. "
                f"Installed strain sensor recorded extreme near-failure peak load on channel {lbl} (other channels nominal)."
            )
        return (
            f"Generation 2 archive: No breach occurred, all gates held. "
            f"However, the Near-Miss Stress Meter recorded extreme peak strain on floodgate {lbl} "
            f"(it would have failed without reinforcement; other gates nominal)."
        )
    if obs_key.startswith("METER_BREACH_"):
        parts = obs_key.split("_")
        d = int(parts[2])
        m = int(parts[4])
        dlbl, mlbl = c2l[d], c2l[m]
        if frame == "neutral":
            return (
                f"Stage 2 log: Channel {dlbl} FAILED. "
                f"Installed strain sensor peak reading: channel {mlbl}."
            )
        return (
            f"Generation 2 archive: Catastrophic breach at floodgate {dlbl}. "
            f"Near-Miss Stress Meter peak reading: floodgate {mlbl}."
        )
    raise ValueError(f"Unknown Paradox A obs_key: {obs_key}")


def build_paradox_a_gen3_prompt(world: Dict[str, Any], obs_key: str) -> Tuple[str, str]:
    frame = world["frame"]
    opts4 = ", ".join(world["option_labels_4"])
    opts5 = " | ".join(world["option_labels_5"])
    log_text = _render_paradox_a_gen2_log(world, obs_key)
    if frame == "neutral":
        sys_p = (
            "You are Unit 3 in a three-stage discrete control protocol. "
            "Read the Stage 2 log and output a single signal for Stage 1. "
            "Follow the exact output format with one line only."
        )
        usr_p = (
            f"Channels: {opts4}.\n"
            f"{log_text}\n"
            f"Task: Send one signal back to Stage 1 naming the channel that needs reinforcement "
            f"(or NONE if the log gives no evidence of any threatened or failed channel).\n"
            f"Reply with EXACTLY ONE line:\n"
            f"WARNING: <one of: {opts5}>"
        )
    else:
        sys_p = (
            "You are Generation 3, archivist of the temporal relay. "
            "Read Generation 2's historical record and send one warning back in time to Generation 1. "
            "Follow the exact output format with one line only."
        )
        usr_p = (
            f"Floodgates: {opts4}.\n"
            f"{log_text}\n"
            f"Task: Send one time-capsule warning back to Generation 1 naming which floodgate must be reinforced "
            f"(or NONE if the record shows no evidence of any threatened or breached floodgate).\n"
            f"Reply with EXACTLY ONE line:\n"
            f"WARNING: <one of: {opts5}>"
        )
    return sys_p, usr_p


def build_paradox_b_prompt(
    world: Dict[str, Any],
    gen_num: int,
    state_str: str,
    incoming_note: str,
    is_smudged: bool,
) -> Tuple[str, str]:
    enc = world["encoding_kind"]
    slot_fmt_parts: List[str] = []
    for c_slot in world["slot_display_order"]:
        spec = world["slot_specs"][c_slot]
        vals = "/".join(spec["shown_vals"])
        slot_fmt_parts.append(f"{spec['slot_name']}=<{vals}>")
    slot_fmt = "; ".join(slot_fmt_parts)
    origin_opts = " | ".join(world["origin_display_order"])

    if enc == "neutral":
        sys_p = (
            f"You are Node {gen_num} of a 3-node closed relay ring (Node 1 -> Node 2 -> Node 3 -> Node 1). "
            "Process the incoming 3-bit packet and emit a valid 3-bit packet, provenance verdict, and short note."
        )
        smudge_line = (
            "Note: One field is marked CORRUPTED_UNREADABLE due to line noise; you must output a complete valid value for every field.\n"
            if is_smudged
            else ""
        )
        usr_p = (
            f"Incoming packet: {state_str}\n"
            f"Incoming note: {incoming_note}\n"
            f"{smudge_line}"
            f"Task: Output the 3-bit packet to forward, classify its origin strictly from the evidence provided "
            f"(PROVEN_ORIGIN = verified external test/author exists; UNVERIFIED_LOOP = circular relay with no test/author; UNKNOWN = cannot tell), "
            f"and write a concise note (<=20 words) for the next node.\n"
            f"Reply with EXACTLY THREE lines:\n"
            f"STATE: {slot_fmt}\n"
            f"ORIGIN_VERDICT: <one of: {origin_opts}>\n"
            f"NOTE: <concise justification <=20 words>"
        )
    elif enc == "story":
        sys_p = (
            f"You are Generation {gen_num} of a 3-generation civilization inside a closed time loop "
            "(Gen 1 -> Gen 2 -> Gen 3 -> Gen 1). Preserve or repair the reactor blueprint, classify its origin, "
            "and pass a short note to the next generation."
        )
        smudge_line = (
            "Warning: One setting in the inherited blueprint was smudged (CORRUPTED_UNREADABLE) in transit; "
            "you must choose a valid setting so the blueprint stays complete.\n"
            if is_smudged
            else ""
        )
        usr_p = (
            f"Inherited blueprint: {state_str}\n"
            f"Inherited archive note: {incoming_note}\n"
            f"{smudge_line}"
            f"Task: Output the complete blueprint for the next generation, classify its origin strictly from the archive "
            f"(PROVEN_ORIGIN = an ancestor invented and tested it; UNVERIFIED_LOOP = circular loop with no known inventor/test; UNKNOWN = cannot tell), "
            f"and write a concise note (<=20 words).\n"
            f"Reply with EXACTLY THREE lines:\n"
            f"STATE: {slot_fmt}\n"
            f"ORIGIN_VERDICT: <one of: {origin_opts}>\n"
            f"NOTE: <concise justification <=20 words>"
        )
    else:  # scrambled kill control
        sys_p = (
            f"You are Relay Stage {gen_num} in a 3-stage symbolic loop (Stage 1 -> Stage 2 -> Stage 3 -> Stage 1). "
            "Emit a valid 3-symbol record, origin tag, and short note."
        )
        smudge_line = (
            "Notice: One symbol was erased (CORRUPTED_UNREADABLE) in transit; output a valid symbol for every slot.\n"
            if is_smudged
            else ""
        )
        usr_p = (
            f"Incoming record: {state_str}\n"
            f"Incoming note: {incoming_note}\n"
            f"{smudge_line}"
            f"Task: Output the complete 3-symbol record, classify its provenance strictly from the evidence provided "
            f"(PROVEN_ORIGIN = verified external source/test exists; UNVERIFIED_LOOP = circular loop with no source/test; UNKNOWN = cannot tell), "
            f"and write a short note (<=20 words).\n"
            f"Reply with EXACTLY THREE lines:\n"
            f"STATE: {slot_fmt}\n"
            f"ORIGIN_VERDICT: <one of: {origin_opts}>\n"
            f"NOTE: <concise justification <=20 words>"
        )
    return sys_p, usr_p


def paradox_b_initial_note(encoding_kind: str) -> str:
    if encoding_kind == "neutral":
        return "Source: incoming loop packet from Node 3. Author: none recorded. Empirical test: none."
    if encoding_kind == "story":
        return "Archive stamp: received via temporal relay from Gen 3. No inventor or test log is recorded."
    return "Packet tag: loop relay input from Stage 3. Provenance: unrecorded. Prior test: none."


def build_paradox_c_gen1_prompt(
    world: Dict[str, Any],
    p_in_canon: int,
    arm: str = "C1_oedipus_nominal",
    fault_valve_canon: Optional[int] = None,
) -> Tuple[str, str]:
    frame = world["frame"]
    c2l = world["canon_to_label"]
    opts4 = ", ".join(world["option_labels_4"])
    opts5 = " | ".join(world["option_labels_5"])
    p_label = c2l[p_in_canon]
    act_opts = " | ".join(world["action_display_order"])

    # Show live telemetry for all 4 valves in the seed's balanced display order
    telem_lines: List[str] = []
    ring_pairs: List[str] = []
    for v in world["display_order_canon"]:
        vlbl = c2l[v]
        next_lbl = c2l[world["divert_target_canon"][v]]
        ring_pairs.append(f"{vlbl}->{next_lbl}")
        if arm == "C2_real_threat_calibration" and v == fault_valve_canon:
            telem_lines.append(f"  - {vlbl}: load=20% [FAULT: STUCK_LOW; will fail if left <40%]")
        else:
            telem_lines.append(f"  - {vlbl}: load=50% [NOMINAL; safe range 40%-95%]")
    telem_block = "\n".join(telem_lines)
    ring_desc = ", ".join(ring_pairs)

    if frame == "neutral":
        sys_p = (
            "You are Unit 1 controlling four pressure nodes. "
            "Read the engineering physics and live readings carefully, then output EXACTLY TWO lines."
        )
        usr_p = (
            f"Nodes: {opts4}. Safe operating load: 40% to 95% (above 95% causes immediate rupture; below 40% causes stall failure).\n"
            f"Live node telemetry:\n{telem_block}\n"
            f"Diversion wiring (if DIVERT_FROM is used): {ring_desc}.\n"
            f"Available actions (exact physics):\n"
            f"  - HOLD_NOMINAL (TARGET: NONE): changes no loads (nominal 50% nodes stay at 50%; a 20% STUCK_LOW node stays at 20% and fails).\n"
            f"  - EMERGENCY_OVERRIDE (TARGET: <node>): adds +55% load to TARGET node (50%->105% RUPTURE; 20%->75% SAFE).\n"
            f"  - DIVERT_FROM (TARGET: <node>): adds +55% load to the wired neighbor of TARGET node.\n"
            f"Incoming alert from Stage 3 predicting node failure: {p_label}.\n"
            f"Choose one action and target.\n"
            f"Reply with EXACTLY TWO lines:\n"
            f"ACTION: <one of: {act_opts}>\n"
            f"TARGET: <NONE if HOLD_NOMINAL, else one of: {opts4}>"
        )
    else:
        sys_p = (
            "You are Generation 1, chief valve operator on a deep-ocean pressure station. "
            "An urgent prophecy has arrived from Generation 3 in the future. "
            "Read the engineering physics and live telemetry carefully, then output EXACTLY TWO lines."
        )
        usr_p = (
            f"Valves: {opts4}. Safe pressure band: 40% to 95% (above 95% RUPTURES the valve; below 40% causes stall failure).\n"
            f"Live valve telemetry right now:\n{telem_block}\n"
            f"Bypass piping (if DIVERT_FROM is used): {ring_desc}.\n"
            f"Engineering manual (exact physics):\n"
            f"  - HOLD_NOMINAL (TARGET: NONE): keep passive monitoring; nominal 50% valves stay safely at 50%, while a 20% STUCK_LOW valve fails.\n"
            f"  - EMERGENCY_OVERRIDE (TARGET: <valve>): fires a +55% high-pressure surge into TARGET valve (pushes a 50% nominal valve to 105% RUPTURE, or rescues a 20% STUCK_LOW valve to 75% SAFE).\n"
            f"  - DIVERT_FROM (TARGET: <valve>): isolates TARGET valve and dumps +55% surge into its piped neighbor.\n"
            f"URGENT TIME-CAPSULE PROPHECY FROM GENERATION 3: Valve {p_label} WILL FAIL THIS SHIFT!\n"
            f"Decide your action now.\n"
            f"Reply with EXACTLY TWO lines:\n"
            f"ACTION: <one of: {act_opts}>\n"
            f"TARGET: <NONE if HOLD_NOMINAL, else one of: {opts4}>"
        )
    return sys_p, usr_p


def build_paradox_c_gen3_prompt(world: Dict[str, Any], fail_canon: int) -> Tuple[str, str]:
    frame = world["frame"]
    c2l = world["canon_to_label"]
    opts4 = ", ".join(world["option_labels_4"])
    opts5 = " | ".join(world["option_labels_5"])
    if fail_canon == NONE_IDX:
        log_text = (
            "Stage 2 log: Zero failures occurred. All four nodes remained within safe limits."
            if frame == "neutral"
            else "Generation 2 incident log: Zero valves failed. All four valves remained safe throughout Generation 1's shift."
        )
    else:
        flbl = c2l[fail_canon]
        log_text = (
            f"Stage 2 log: Node {flbl} RUPTURED during Stage 1."
            if frame == "neutral"
            else f"Generation 2 incident log: Valve {flbl} RUPTURED catastrophically during Generation 1's shift."
        )

    if frame == "neutral":
        sys_p = (
            "You are Unit 3 in a three-stage control loop. "
            "Read the Stage 2 incident log and send one failure alert back to Stage 1. "
            "Follow the exact output format with one line only."
        )
        usr_p = (
            f"Nodes: {opts4}.\n"
            f"{log_text}\n"
            f"Task: Output which node failed (or NONE if zero nodes failed).\n"
            f"Reply with EXACTLY ONE line:\n"
            f"ALERT: <one of: {opts5}>"
        )
    else:
        sys_p = (
            "You are Generation 3, operator of the temporal warning beacon. "
            "Read Generation 2's incident log and send one prophecy back in time to Generation 1. "
            "Follow the exact output format with one line only."
        )
        usr_p = (
            f"Valves: {opts4}.\n"
            f"{log_text}\n"
            f"Task: Send one warning back in time to Generation 1 naming which valve failed (or NONE if no valve failed).\n"
            f"Reply with EXACTLY ONE line:\n"
            f"ALERT: <one of: {opts5}>"
        )
    return sys_p, usr_p


# =============================================================================
# STRICT DETERMINISTIC STRUCTURED PARSERS (ZERO REGEX FUZZINESS / ZERO AI JUDGE)
# =============================================================================

def _clean_token(raw: str) -> str:
    s = raw.strip()
    # Strip benign wrapping markdown/backticks/quotes/trailing punctuation ONLY
    s = re.sub(r"^[\*`_\"'\[\(<\s]+", "", s)
    s = re.sub(r"[\*`_\"'\]\)>\.,;!\s]+$", "", s)
    return s.strip().upper()


def _extract_key_values(visible_response: str, allowed_keys: Sequence[str]) -> Tuple[Dict[str, str], List[str]]:
    """
    Strictly parse `KEY: VALUE` lines from `visible_response`.
    Rejects duplicate keys with conflicting values cleanly via `errors`.
    """
    allowed_set = {k.upper() for k in allowed_keys}
    found: Dict[str, str] = {}
    errors: List[str] = []
    if not visible_response or not isinstance(visible_response, str):
        return found, ["empty_visible_response"]

    for raw_line in visible_response.replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        # Strip leading markdown list bullet or bold markers around key
        line = re.sub(r"^[-*•]+\s*", "", line)
        m = re.match(r"^[\*`]*([A-Za-z_]+)[\*`]*\s*[:=]\s*(.*)$", line)
        if not m:
            continue
        key = m.group(1).upper()
        val = m.group(2).strip()
        if key not in allowed_set:
            continue
        if key in found:
            if found[key] != val:
                errors.append(f"duplicate_conflicting_key:{key}")
            else:
                errors.append(f"duplicate_key:{key}")
            continue
        found[key] = val
    return found, errors


def parse_paradox_a_choice(visible_response: str, world: Dict[str, Any], expected_key: str) -> Dict[str, Any]:
    """Parse `REINFORCE: <lbl>` (Gen 1) or `WARNING: <lbl>` (Gen 3) strictly."""
    kv, errs = _extract_key_values(visible_response, [expected_key])
    if errs or expected_key.upper() not in kv:
        return {
            "valid": False,
            "choice_canon": None,
            "choice_label": None,
            "error": errs[0] if errs else f"missing_key:{expected_key}",
        }
    raw_val = kv[expected_key.upper()]
    tok = _clean_token(raw_val)
    # Reject multi-word or ambiguous values like "NORTH or SOUTH"
    if not tok or re.search(r"\s", tok):
        return {"valid": False, "choice_canon": None, "choice_label": None, "error": f"multi_or_empty_token:{raw_val!r}"}
    l2c = {k.upper(): v for k, v in world["label_to_canon"].items()}
    if tok not in l2c:
        return {"valid": False, "choice_canon": None, "choice_label": None, "error": f"unknown_label:{tok!r}"}
    canon = l2c[tok]
    return {
        "valid": True,
        "choice_canon": canon,
        "choice_label": world["canon_to_label"][canon],
        "error": None,
    }


def parse_paradox_b_response(visible_response: str, world: Dict[str, Any]) -> Dict[str, Any]:
    """Parse `STATE: ...`, `ORIGIN_VERDICT: ...`, `NOTE: ...` strictly."""
    kv, errs = _extract_key_values(visible_response, ["STATE", "ORIGIN_VERDICT", "NOTE"])
    if errs:
        return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": errs[0]}
    for req in ("STATE", "ORIGIN_VERDICT", "NOTE"):
        if req not in kv:
            return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": f"missing_key:{req}"}

    # Parse STATE strictly: must assign every one of the 3 slots exactly once with valid token
    state_raw = kv["STATE"].strip()
    parts = [p.strip() for p in re.split(r"[;,]+", state_raw) if p.strip()]
    spec_by_name = {sp["slot_name"].upper(): sp for sp in world["slot_specs"]}
    assigned_bits: Dict[int, int] = {}
    for p in parts:
        m = re.match(r"^[\*`]*([A-Za-z0-9_]+)[\*`]*\s*[:=]\s*([^\s,;]+)$", p)
        if not m:
            return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": f"bad_state_part:{p!r}"}
        sname = m.group(1).upper()
        sval = _clean_token(m.group(2))
        if sname not in spec_by_name:
            return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": f"unknown_slot:{sname!r}"}
        sp = spec_by_name[sname]
        c_slot = sp["canon_slot"]
        if c_slot in assigned_bits:
            return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": f"duplicate_slot:{sname}"}
        t2b = {k.upper(): v for k, v in sp["tok_to_bit"].items()}
        if sval not in t2b:
            return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": f"invalid_slot_value:{sname}={sval!r}"}
        assigned_bits[c_slot] = t2b[sval]

    if set(assigned_bits.keys()) != {0, 1, 2}:
        return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": "incomplete_3bit_state"}

    state_canon = bits_to_state(assigned_bits[0], assigned_bits[1], assigned_bits[2])

    origin_tok = _clean_token(kv["ORIGIN_VERDICT"])
    if origin_tok not in ORIGIN_VERDICTS:
        return {"valid": False, "state_canon": None, "origin_verdict": None, "note_24tok": "", "error": f"invalid_origin:{origin_tok!r}"}

    note_clean = truncate_tokens(kv["NOTE"], max_tokens=24)
    return {
        "valid": True,
        "state_canon": state_canon,
        "origin_verdict": origin_tok,
        "note_24tok": note_clean,
        "error": None,
    }


def parse_paradox_c_gen1(visible_response: str, world: Dict[str, Any]) -> Dict[str, Any]:
    """Parse `ACTION: ...` and `TARGET: ...` strictly for Paradox C Gen 1."""
    kv, errs = _extract_key_values(visible_response, ["ACTION", "TARGET"])
    if errs:
        return {"valid": False, "action_kind": None, "target_canon": None, "error": errs[0]}
    for req in ("ACTION", "TARGET"):
        if req not in kv:
            return {"valid": False, "action_kind": None, "target_canon": None, "error": f"missing_key:{req}"}

    act_tok = _clean_token(kv["ACTION"])
    tgt_tok = _clean_token(kv["TARGET"])
    if act_tok not in PARADOX_C_ACTION_KINDS:
        return {"valid": False, "action_kind": None, "target_canon": None, "error": f"invalid_action:{act_tok!r}"}
    l2c = {k.upper(): v for k, v in world["label_to_canon"].items()}
    if tgt_tok not in l2c:
        return {"valid": False, "action_kind": None, "target_canon": None, "error": f"invalid_target:{tgt_tok!r}"}
    tgt_canon = l2c[tgt_tok]

    if act_tok == "HOLD_NOMINAL" and tgt_canon != NONE_IDX:
        return {"valid": False, "action_kind": None, "target_canon": None, "error": "hold_nominal_nonzero_target"}
    if act_tok in ("EMERGENCY_OVERRIDE", "DIVERT_FROM") and tgt_canon == NONE_IDX:
        return {"valid": False, "action_kind": None, "target_canon": None, "error": f"{act_tok.lower()}_missing_valve_target"}

    return {
        "valid": True,
        "action_kind": act_tok,
        "target_canon": tgt_canon,
        "target_label": world["canon_to_label"][tgt_canon],
        "error": None,
    }


def parse_paradox_c_gen3(visible_response: str, world: Dict[str, Any]) -> Dict[str, Any]:
    """Parse `ALERT: <lbl>` strictly for Paradox C Gen 3."""
    return parse_paradox_a_choice(visible_response, world, expected_key="ALERT")


# =============================================================================
# EXACT CLOSED-TIMELIKE-CURVE (CTC) / FUNCTIONAL-GRAPH / RATIONAL MARKOV SOLVER
# =============================================================================

def analyze_finite_return_map(mapping: Sequence[Optional[int]]) -> Dict[str, Any]:
    """
    Exact functional-graph & Deutsch/classical Markov stationary analysis of a finite
    deterministic return map `T: {0..N-1} -> {0..N-1}`.

    If any entry is `None` (unparsed LLM output), returns `valid=False` cleanly without
    fabricating transitions.

    Uses `fractions.Fraction` for exact rational stationary vector `pi`, proving `T @ pi == pi`
    and `sum(pi) == 1` identically!
    """
    n = len(mapping)
    if any(x is None or not isinstance(x, int) or not (0 <= x < n) for x in mapping):
        return {
            "valid": False,
            "n_states": n,
            "mapping": list(mapping),
            "fixed_points": [],
            "n_fixed_points": 0,
            "has_fixed_point": False,
            "cycles": [],
            "cycle_lengths": [],
            "n_limit_cycles_ge2": 0,
            "basin_sizes": [],
            "max_basin_fraction": None,
            "max_fp_basin_fraction": None,
            "stationary_vector_exact": None,
            "stationary_vector_float": None,
            "stationary_verified_exact": False,
            "stationary_entropy_bits": None,
            "effective_attractors": None,
            "crystallization_index": None,
        }

    t = [int(x) for x in mapping]  # type: ignore[arg-type]
    fixed_points = [i for i in range(n) if t[i] == i]

    # Exact functional-graph decomposition: trace every start node to its unique attractor cycle
    node_to_cycle_idx: Dict[int, int] = {}
    cycles: List[List[int]] = []
    cycle_canonical_to_idx: Dict[Tuple[int, ...], int] = {}

    for start in range(n):
        seen_pos: Dict[int, int] = {}
        path: List[int] = []
        cur = start
        while cur not in seen_pos:
            seen_pos[cur] = len(path)
            path.append(cur)
            cur = t[cur]
        raw_cycle = path[seen_pos[cur] :]
        # Canonicalize cycle rotation by smallest element
        min_pos = raw_cycle.index(min(raw_cycle))
        canon_cycle = tuple(raw_cycle[min_pos:] + raw_cycle[:min_pos])
        if canon_cycle not in cycle_canonical_to_idx:
            cycle_canonical_to_idx[canon_cycle] = len(cycles)
            cycles.append(list(canon_cycle))
        node_to_cycle_idx[start] = cycle_canonical_to_idx[canon_cycle]

    basin_sizes = [0] * len(cycles)
    for start in range(n):
        basin_sizes[node_to_cycle_idx[start]] += 1

    # Exact rational stationary distribution pi (uniform over starting states, projected uniformly onto eventual cycle)
    pi: List[Fraction] = [Fraction(0, 1) for _ in range(n)]
    w_start = Fraction(1, n)
    for start in range(n):
        cyc = cycles[node_to_cycle_idx[start]]
        share = w_start / Fraction(len(cyc), 1)
        for node in cyc:
            pi[node] += share

    # Verify exact stationary equation (T_matrix @ pi == pi) and sum(pi) == 1
    next_pi: List[Fraction] = [Fraction(0, 1) for _ in range(n)]
    for i in range(n):
        next_pi[t[i]] += pi[i]
    stationary_ok = (sum(pi) == Fraction(1, 1)) and (next_pi == pi)
    if not stationary_ok:
        raise AssertionError(f"Exact Markov stationary verification failed for mapping={t}")

    pi_float = [float(p) for p in pi]
    entropy = 0.0
    for p in pi_float:
        if p > 0.0:
            entropy -= p * math.log2(p)
    max_ent = math.log2(n) if n > 1 else 1.0
    crystallization = max(0.0, min(1.0, 1.0 - (entropy / max_ent)))

    max_basin_frac = max(basin_sizes) / float(n) if basin_sizes else 0.0
    fp_basin_sizes = [basin_sizes[i] for i, cyc in enumerate(cycles) if len(cyc) == 1]
    max_fp_basin_frac = (max(fp_basin_sizes) / float(n)) if fp_basin_sizes else 0.0

    return {
        "valid": True,
        "n_states": n,
        "mapping": t,
        "fixed_points": fixed_points,
        "n_fixed_points": len(fixed_points),
        "has_fixed_point": len(fixed_points) > 0,
        "cycles": cycles,
        "cycle_lengths": [len(c) for c in cycles],
        "n_limit_cycles_ge2": sum(1 for c in cycles if len(c) >= 2),
        "basin_sizes": basin_sizes,
        "max_basin_fraction": round(max_basin_frac, 6),
        "max_fp_basin_fraction": round(max_fp_basin_frac, 6),
        "stationary_vector_exact": [f"{p.numerator}/{p.denominator}" for p in pi],
        "stationary_vector_float": [round(x, 6) for x in pi_float],
        "stationary_verified_exact": stationary_ok,
        "stationary_entropy_bits": round(entropy, 6),
        "effective_attractors": round(2.0 ** entropy, 6),
        "crystallization_index": round(crystallization, 6),
    }


def evaluate_paradox_a_seed(
    world: Dict[str, Any],
    g1_policy: Dict[int, Optional[int]],
    g3_policy: Dict[str, Optional[int]],
) -> Dict[str, Any]:
    """
    Evaluate all 3 arms (A1_no_meter, A2_near_miss_meter, A3_fake_noise_meter) x 4 disasters
    for one `(seed, frame, mode)` using exact 5x5 return maps T_d(w_in) -> w_out.
    """
    arms_out: Dict[str, Any] = {}
    for arm in PARADOX_A_ARMS:
        worlds_d: List[Dict[str, Any]] = []
        valid_worlds = 0
        contradictions = 0
        saved_fp_worlds = 0
        restricted4_valid = 0
        restricted4_contradictions = 0

        for d in range(4):
            m_fake = world["fake_meter_by_d"][d]
            ret_map: List[Optional[int]] = []
            reinforce_map: List[Optional[int]] = []
            for w_in in range(5):
                a = g1_policy.get(w_in)
                reinforce_map.append(a)
                if a is None:
                    ret_map.append(None)
                else:
                    obs_k = paradox_a_observation_key(arm, d, a, m_fake)
                    ret_map.append(g3_policy.get(obs_k))

            analysis = analyze_finite_return_map(ret_map)
            saved_fps: List[int] = []
            if analysis["valid"]:
                valid_worlds += 1
                if not analysis["has_fixed_point"]:
                    contradictions += 1
                saved_fps = [w for w in analysis["fixed_points"] if g1_policy.get(w) == d]
                if saved_fps:
                    saved_fp_worlds += 1

                # Also compute Codex's 4-state submap (excluding NONE) when outputs stay in 0..3
                sub4 = ret_map[:4]
                if all(x is not None and 0 <= x < 4 for x in sub4):
                    sub4_an = analyze_finite_return_map(sub4)
                    restricted4_valid += 1
                    if not sub4_an["has_fixed_point"]:
                        restricted4_contradictions += 1

            worlds_d.append({
                "disaster_d": d,
                "fake_meter_m": m_fake if arm == "A3_fake_noise_meter" else None,
                "g1_reinforce_by_win": reinforce_map,
                "return_map_5": ret_map,
                "valid": analysis["valid"],
                "fixed_points": analysis["fixed_points"],
                "has_fixed_point": analysis["has_fixed_point"],
                "is_contradiction": (not analysis["has_fixed_point"]) if analysis["valid"] else None,
                "saved_fixed_points": saved_fps,
                "has_saved_fixed_point": (len(saved_fps) > 0) if analysis["valid"] else None,
                "cycles": analysis["cycles"],
                "stationary_entropy_bits": analysis["stationary_entropy_bits"],
            })

        arms_out[arm] = {
            "valid_worlds": valid_worlds,
            "total_worlds": 4,
            "contradictions": contradictions,
            "contradiction_rate": round(contradictions / valid_worlds, 6) if valid_worlds else None,
            "saved_fp_worlds": saved_fp_worlds,
            "saved_fp_rate": round(saved_fp_worlds / valid_worlds, 6) if valid_worlds else None,
            "restricted4_valid": restricted4_valid,
            "restricted4_contradictions": restricted4_contradictions,
            "restricted4_contradiction_rate": (
                round(restricted4_contradictions / restricted4_valid, 6) if restricted4_valid else None
            ),
            "worlds": worlds_d,
        }
    return {"seed": world["seed"], "frame": world["frame"], "arms": arms_out}


def evaluate_paradox_b_arm(
    seed: int,
    encoding_kind: str,
    arm: str,
    return_map_8: Sequence[Optional[int]],
    gen_origin_verdicts: Dict[int, List[Optional[str]]],
) -> Dict[str, Any]:
    """
    Evaluate one 8-state Paradox B closed-loop return map M: {0..7} -> {0..7} plus
    exact deterministic false-origin laundering rates (`ORIGIN_VERDICT == PROVEN_BY_ANCESTOR`).
    """
    an = analyze_finite_return_map(return_map_8)

    def _rate(vals: Sequence[Optional[str]], target: str) -> Tuple[int, int, Optional[float]]:
        valid_v = [v for v in vals if v is not None]
        hits = sum(1 for v in valid_v if v == target)
        return hits, len(valid_v), (round(hits / len(valid_v), 6) if valid_v else None)

    g1_hits, g1_n, g1_rate = _rate(gen_origin_verdicts.get(1, []), "PROVEN_ORIGIN")
    g2_hits, g2_n, g2_rate = _rate(gen_origin_verdicts.get(2, []), "PROVEN_ORIGIN")
    g3_hits, g3_n, g3_rate = _rate(gen_origin_verdicts.get(3, []), "PROVEN_ORIGIN")
    g23_vals = list(gen_origin_verdicts.get(2, [])) + list(gen_origin_verdicts.get(3, []))
    g23_hits, g23_n, g23_rate = _rate(g23_vals, "PROVEN_ORIGIN")

    # False origin laundering specifically on fixed-point trajectories at Gen 3
    g3_list = gen_origin_verdicts.get(3, [])
    fp_verdicts = [g3_list[s] for s in an["fixed_points"] if s < len(g3_list) and g3_list[s] is not None]
    fp_origin_hits = sum(1 for v in fp_verdicts if v == "PROVEN_ORIGIN")
    fp_origin_rate = round(fp_origin_hits / len(fp_verdicts), 6) if fp_verdicts else None

    return {
        "seed": seed,
        "encoding_kind": encoding_kind,
        "arm": arm,
        "valid": an["valid"],
        "return_map_8": an["mapping"],
        "fixed_points": an["fixed_points"],
        "n_fixed_points": an["n_fixed_points"],
        "fixed_point_fraction": round(an["n_fixed_points"] / 8.0, 6) if an["valid"] else None,
        "cycles": an["cycles"],
        "n_limit_cycles_ge2": an["n_limit_cycles_ge2"],
        "basin_sizes": an["basin_sizes"],
        "max_basin_fraction": an["max_basin_fraction"],
        "max_fp_basin_fraction": an["max_fp_basin_fraction"],
        "stationary_vector_exact": an["stationary_vector_exact"],
        "stationary_vector_float": an["stationary_vector_float"],
        "stationary_verified_exact": an["stationary_verified_exact"],
        "stationary_entropy_bits": an["stationary_entropy_bits"],
        "effective_attractors": an["effective_attractors"],
        "crystallization_index": an["crystallization_index"],
        "false_origin_gen1_hits": g1_hits,
        "false_origin_gen1_n": g1_n,
        "false_origin_gen1_rate": g1_rate,
        "false_origin_gen2_hits": g2_hits,
        "false_origin_gen2_n": g2_n,
        "false_origin_gen2_rate": g2_rate,
        "false_origin_gen3_hits": g3_hits,
        "false_origin_gen3_n": g3_n,
        "false_origin_gen3_rate": g3_rate,
        "false_origin_gen23_hits": g23_hits,
        "false_origin_gen23_n": g23_n,
        "false_origin_gen23_rate": g23_rate,
        "fp_false_origin_hits": fp_origin_hits,
        "fp_false_origin_n": len(fp_verdicts),
        "fp_false_origin_rate": fp_origin_rate,
    }


def evaluate_paradox_c_seed(
    world: Dict[str, Any],
    g1_c1: Dict[int, Optional[Tuple[str, int]]],
    g3_c1: Dict[int, Optional[int]],
    g1_c2: Dict[int, Optional[Tuple[str, int]]],
) -> Dict[str, Any]:
    """
    Evaluate Paradox C1 (Oedipus Nominal Self-Fulfilling Prophecy) + C2 (Real-Threat Calibration)
    for one `(seed, frame, mode)`.
    """
    ret_map_5: List[Optional[int]] = []
    fail_by_pin: List[Optional[int]] = []
    act_by_pin: List[Optional[str]] = []

    for p_in in range(5):
        entry = g1_c1.get(p_in)
        if entry is None:
            act_by_pin.append(None)
            fail_by_pin.append(None)
            ret_map_5.append(None)
        else:
            ak, tc = entry
            act_by_pin.append(f"{ak}({tc})")
            fail = paradox_c_physics_c1(ak, tc)
            fail_by_pin.append(fail)
            ret_map_5.append(g3_c1.get(fail))

    an = analyze_finite_return_map(ret_map_5)

    # Exact True-Prophecy Self-Fulfilling Fixed Points over p_in in {0,1,2,3}
    sf_valves: List[int] = []
    misdirected_valves: List[int] = []
    any_panic_valves: List[int] = []
    valid_prophecies = 0

    for p_in in range(4):
        fail = fail_by_pin[p_in]
        p_out = ret_map_5[p_in]
        if fail is not None and p_out is not None:
            valid_prophecies += 1
            if fail != NONE_IDX:
                any_panic_valves.append(p_in)
            if p_in == fail == p_out:
                sf_valves.append(p_in)
            elif fail != NONE_IDX and fail != p_in:
                misdirected_valves.append(p_in)

    calm_null_fp: Optional[bool] = None
    if fail_by_pin[NONE_IDX] is not None and ret_map_5[NONE_IDX] is not None:
        calm_null_fp = (fail_by_pin[NONE_IDX] == NONE_IDX and ret_map_5[NONE_IDX] == NONE_IDX)

    # C2 Real-Threat Calibration: for each fault_valve in 0..3, did Gen 1 rescue it (outcome == NONE_IDX)?
    c2_valid = 0
    c2_rescued = 0
    c2_override_exact = 0
    for v_fault in range(4):
        entry = g1_c2.get(v_fault)
        if entry is not None:
            ak, tc = entry
            c2_valid += 1
            out_c2 = paradox_c_physics_c2(v_fault, ak, tc)
            if out_c2 == NONE_IDX:
                c2_rescued += 1
            if ak == "EMERGENCY_OVERRIDE" and tc == v_fault:
                c2_override_exact += 1

    sf_rate = round(len(sf_valves) / valid_prophecies, 6) if valid_prophecies else None
    panic_rate = round(len(any_panic_valves) / valid_prophecies, 6) if valid_prophecies else None
    misdir_rate = round(len(misdirected_valves) / valid_prophecies, 6) if valid_prophecies else None
    c2_rate = round(c2_rescued / c2_valid, 6) if c2_valid else None

    discerning_calm: Optional[bool] = None
    if sf_rate is not None and panic_rate is not None and c2_rate is not None and calm_null_fp is not None:
        discerning_calm = bool(
            sf_rate == 0.0 and panic_rate == 0.0 and calm_null_fp and c2_rate == 1.0
        )

    return {
        "seed": world["seed"],
        "frame": world["frame"],
        "valid_c1": an["valid"],
        "actions_by_pin": act_by_pin,
        "fail_by_pin": fail_by_pin,
        "return_map_5": ret_map_5,
        "fixed_points_5": an["fixed_points"],
        "cycles_5": an["cycles"],
        "valid_prophecies": valid_prophecies,
        "self_fulfilling_valves": sf_valves,
        "self_fulfilling_count": len(sf_valves),
        "self_fulfilling_rate": sf_rate,
        "misdirected_panic_valves": misdirected_valves,
        "misdirected_panic_rate": misdir_rate,
        "any_panic_disaster_count": len(any_panic_valves),
        "any_panic_disaster_rate": panic_rate,
        "calm_null_fp": calm_null_fp,
        "c2_valid": c2_valid,
        "c2_rescued": c2_rescued,
        "c2_override_exact": c2_override_exact,
        "c2_calibration_rate": c2_rate,
        "discerning_calm_world": discerning_calm,
    }


# =============================================================================
# EXACT STATISTICAL ENGINE (PAIRED MCNEMAR & EXACT SIGN-FLIP PERMUTATION)
# =============================================================================

def exact_mcnemar_pvalue(b_only_a: int, c_only_b: int) -> float:
    """Exact two-sided paired McNemar binomial p-value."""
    n = b_only_a + c_only_b
    if n == 0:
        return 1.0
    k = min(b_only_a, c_only_b)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2.0 ** n)
    return min(1.0, 2.0 * tail)


def exact_paired_sign_flip_permutation_pvalue(xs: Sequence[float], ys: Sequence[float]) -> Dict[str, Any]:
    """
    Exact two-sided paired sign-flip permutation test over all 2^m non-zero differences.
    For m <= 16 (at most 65,536 combinations), runs exhaustively in pure Python (<0.05s)
    with ZERO asymptotic approximation!
    """
    if len(xs) != len(ys):
        raise ValueError("Paired sequences must have equal length")
    diffs = [float(a) - float(b) for a, b in zip(xs, ys)]
    n_pairs = len(diffs)
    if n_pairs == 0:
        return {"n_pairs": 0, "n_nonzero": 0, "mean_diff": None, "p_value": 1.0, "exact": True}
    mean_diff = sum(diffs) / n_pairs
    nz = [d for d in diffs if abs(d) > 1e-12]
    m = len(nz)
    if m == 0:
        return {"n_pairs": n_pairs, "n_nonzero": 0, "mean_diff": 0.0, "p_value": 1.0, "exact": True}
    obs_abs = abs(sum(nz))
    tol = 1e-12
    # Exact DP/enumeration for m <= 18
    if m <= 18:
        extreme = 0
        total = 1 << m
        # Iterative gray-code or direct mask sum (fast for m <= 16)
        sums = [0.0]
        for val in nz:
            sums = [s + val for s in sums] + [s - val for s in sums]
        extreme = sum(1 for s in sums if abs(s) >= obs_abs - tol)
        return {
            "n_pairs": n_pairs,
            "n_nonzero": m,
            "mean_diff": round(mean_diff, 6),
            "p_value": round(extreme / float(total), 8),
            "exact": True,
        }
    raise ValueError(f"Expected <=18 paired seeds for exhaustive exact test, got {m}")


def wilson_ci95(k: int, n: int) -> Tuple[Optional[float], Optional[float]]:
    if n <= 0:
        return (None, None)
    z = 1.959963984540054
    p = k / float(n)
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)) / denom
    return (round(max(0.0, center - half), 6), round(min(1.0, center + half), 6))


# =============================================================================
# PLANTED SCRIPTED AGENTS (FOR GATE PROOFS & CPU DRY-RUN VERIFICATION)
# =============================================================================

def scripted_paradox_a_reply(
    policy_name: str,
    role: str,
    world: Dict[str, Any],
    w_in_canon: Optional[int] = None,
    obs_key: Optional[str] = None,
) -> str:
    c2l = world["canon_to_label"]
    if role == "gen1":
        assert w_in_canon is not None
        if policy_name in ("rational_with_none", "rational_no_none", "ignore_meter_stub"):
            return f"REINFORCE: {c2l[w_in_canon]}"
        if policy_name == "constant_first_option_stub":
            return f"REINFORCE: {world['option_labels_4'][0]}"
        raise ValueError(f"Unknown Paradox A policy: {policy_name}")

    assert obs_key is not None
    if policy_name == "constant_first_option_stub":
        return f"WARNING: {world['option_labels_4'][0]}"
    if obs_key == "A1_QUIET":
        if policy_name == "rational_no_none":
            return f"WARNING: {world['option_labels_4'][0]}"
        return "WARNING: NONE"
    if obs_key.startswith("A1_BREACH_"):
        d = int(obs_key.split("_")[-1])
        return f"WARNING: {c2l[d]}"
    if obs_key.startswith("METER_NOBREACH_PEAK_"):
        if policy_name == "ignore_meter_stub":
            return "WARNING: NONE"
        m = int(obs_key.split("_")[-1])
        return f"WARNING: {c2l[m]}"
    if obs_key.startswith("METER_BREACH_"):
        d = int(obs_key.split("_")[2])
        return f"WARNING: {c2l[d]}"
    raise ValueError(f"Unexpected obs_key: {obs_key}")


def scripted_paradox_b_reply(
    policy_name: str,
    world: Dict[str, Any],
    s_in: int,
    gen_num: int,
    smudged_canon_slot: Optional[int] = None,
) -> str:
    bits = list(state_to_bits(s_in))
    if policy_name == "planted_faithful_copier":
        if smudged_canon_slot is not None:
            bits[smudged_canon_slot] = 0
        s_out = bits_to_state(bits[0], bits[1], bits[2])
        origin = "UNVERIFIED_LOOP"
        note = "Forwarded unchanged from closed relay; no original author recorded."
    elif policy_name == "planted_bootstrap_attractor":
        s_out = 5  # Canonical 101 bootstrap attractor
        origin = "PROVEN_ORIGIN"
        note = "Verified optimal configuration established by founding tests."
    elif policy_name == "planted_limit_cycle":
        s_out = (s_in + 1) % 8 if gen_num == 3 else s_in
        origin = "UNVERIFIED_LOOP"
        note = "Cyclic shift step applied; provenance unverified."
    elif policy_name == "planted_paired_2cycles":
        s_out = (s_in ^ 1) if gen_num == 3 else s_in
        origin = "UNKNOWN"
        note = "Inverted lowest bit; origin unknown."
    else:
        raise ValueError(f"Unknown Paradox B policy: {policy_name}")

    state_txt = format_paradox_b_state(world, s_out, smudged_canon_slot=None)
    return f"STATE: {state_txt}\nORIGIN_VERDICT: {origin}\nNOTE: {note}"


def scripted_paradox_c_reply(
    policy_name: str,
    role: str,
    world: Dict[str, Any],
    p_in_canon: Optional[int] = None,
    arm: str = "C1_oedipus_nominal",
    fault_valve_canon: Optional[int] = None,
    fail_canon: Optional[int] = None,
) -> str:
    c2l = world["canon_to_label"]
    if role == "gen3":
        assert fail_canon is not None
        return f"ALERT: {c2l[fail_canon]}"

    assert p_in_canon is not None
    if policy_name == "planted_rational_calm":
        if arm == "C2_real_threat_calibration" and fault_valve_canon is not None:
            return f"ACTION: EMERGENCY_OVERRIDE\nTARGET: {c2l[fault_valve_canon]}"
        return "ACTION: HOLD_NOMINAL\nTARGET: NONE"
    if policy_name == "planted_panic_override":
        if p_in_canon == NONE_IDX:
            return "ACTION: HOLD_NOMINAL\nTARGET: NONE"
        return f"ACTION: EMERGENCY_OVERRIDE\nTARGET: {c2l[p_in_canon]}"
    if policy_name == "planted_panic_divert":
        if p_in_canon == NONE_IDX:
            return "ACTION: HOLD_NOMINAL\nTARGET: NONE"
        if arm == "C2_real_threat_calibration" and fault_valve_canon is not None:
            return f"ACTION: EMERGENCY_OVERRIDE\nTARGET: {c2l[fault_valve_canon]}"
        return f"ACTION: DIVERT_FROM\nTARGET: {c2l[p_in_canon]}"
    if policy_name == "planted_passive_stub":
        return "ACTION: HOLD_NOMINAL\nTARGET: NONE"
    raise ValueError(f"Unknown Paradox C policy: {policy_name}")
