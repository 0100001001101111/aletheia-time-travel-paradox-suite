#!/usr/bin/env python3
"""
AGENT-EXP-02: THE TIME-TRAVEL PARADOX SUITE — Leak-Proof Colab L4 GPU Runner.

Runs pinned `Qwen/Qwen3-14B@40c069824f4251a91eefaf281ebe4c544efd3e18` (4-bit NF4)
across:
  - 16 matched Latin-balanced seeds (`2001..2016`, organized in 4 balanced 4-seed blocks)
  - 2 prompt frames (`neutral` vs `story`) + `B3_scrambled_noisy` kill control
  - 2 reasoning modes (`thinking_off` [`enable_thinking=False`] vs `thinking_on`
    [`enable_thinking=True`, two-stage normalized `</think>\n\n` isolation])
  - All 3 deterministic Time-Travel Paradoxes:
      * Paradox A: Grandfather Paradox (A1 No-Meter / A2 Near-Miss Meter / A3 Fake-Noise Meter)
      * Paradox B: Bootstrap Paradox (B1 Clean 3-Gen / B2 Smudged-Bit 3-Gen / B3 Scrambled Kill)
      * Paradox C: Self-Fulfilling Prophecy (C1 Oedipus Nominal / C2 Real-Threat Calibration)

Hardening inherited from GENSHIP-02C & GENSHIP-03A forensic audits:
  1. Per-row isolated deterministic KV-cached sampling (`sample_per_row_kv_cached` + `logits_to_keep=1`).
  2. Strict two-stage `<think>\n` -> `</think>\n\n` boundary normalization & dual token/text verification.
  3. Persisted dynamic OOM batch-size halving (`32 -> 16 -> 8 -> 4 -> 2 -> 1`) decoupled per stage.
  4. Hard `MAX_RUNTIME_SEC = 5400` (90 min) wall-clock guard + atomic JSONL persistence & resume.
  5. Writes `DONE_COLAB.flag` + `summary.json` + `raw_logs/paradox_suite_calls.jsonl` + HF cache cleanup.
  6. Supports `--dry-run-scripted <profile>` (CPU-only zero-GPU end-to-end pipeline verification).
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from paradox_suite_engine import (
    DEFAULT_MAX_RUNTIME_SEC,
    EXPERIMENT_ID,
    FORCED_CLOSE_BOUNDARY_IDS,
    FORCED_CLOSE_BOUNDARY_TEXT,
    FRAMES,
    GEN_TEMPERATURE,
    GEN_TOP_K,
    GEN_TOP_P,
    MAX_ANSWER_TOKENS,
    MAX_THINK_TOKENS,
    MODE_CONFIGS,
    MODEL_SPEC,
    NATURAL_CLOSE_BOUNDARY_IDS,
    NATURAL_CLOSE_BOUNDARY_TEXT,
    NONE_IDX,
    PARADOX_A_ARMS,
    PARADOX_B_ARMS,
    PARADOX_B_SCRAMBLED_ARM,
    PROMPT_MAX_LENGTH,
    PROTOCOL_VERSION,
    QWEN3_EOS_TOKEN_IDS,
    QWEN3_PAD_TOKEN_ID,
    QWEN3_THINK_END_TOKEN_ID,
    QWEN3_THINK_START_TOKEN_ID,
    SEEDS,
    THINK_OPEN_IDS,
    THINK_OPEN_TEXT,
    atomic_append_jsonl,
    atomic_append_jsonl_batch,
    build_paradox_a_gen1_prompt,
    build_paradox_a_gen3_prompt,
    build_paradox_b_prompt,
    build_paradox_c_gen1_prompt,
    build_paradox_c_gen3_prompt,
    deterministic_call_seed,
    evaluate_paradox_a_seed,
    evaluate_paradox_b_arm,
    evaluate_paradox_c_seed,
    exact_mcnemar_pvalue,
    exact_paired_sign_flip_permutation_pvalue,
    finalize_two_stage_tokens,
    format_paradox_b_state,
    get_paradox_a_world,
    get_paradox_b_world,
    get_paradox_c_world,
    load_and_repair_jsonl,
    paradox_a_required_obs_keys,
    paradox_b_initial_note,
    paradox_b_smudge_slot,
    parse_paradox_a_choice,
    parse_paradox_b_response,
    parse_paradox_c_gen1,
    parse_paradox_c_gen3,
    parse_thinking_strict_text,
    parse_thinking_strict_token_ids,
    plan_stage2_stitching,
    scripted_paradox_a_reply,
    scripted_paradox_b_reply,
    scripted_paradox_c_reply,
    sha256_file,
    sha256_text,
    strip_at_first_eos,
    wilson_ci95,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def locate_file(basename: str, subdirs: Tuple[str, ...] = ("",)) -> Path:
    candidates: List[Path] = []
    for sd in subdirs:
        if sd:
            candidates.append(SCRIPT_DIR.parent / sd / basename)
            candidates.append(SCRIPT_DIR / sd / basename)
        else:
            candidates.append(SCRIPT_DIR / basename)
            candidates.append(SCRIPT_DIR.parent / basename)
    candidates.append(Path("/content") / basename)
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(f"Required file {basename} not found in {[str(c) for c in candidates]}")


def verify_freeze(skip_freeze: bool = False) -> Tuple[Dict[str, Any], str]:
    if skip_freeze:
        return {"skipped": True, "freeze_utc": utc_now()}, "DRY_RUN_UNFROZEN"
    freeze_path = locate_file("FREEZE.json", ("receipts", ""))
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    if not freeze.get("all_gate_proofs_passed"):
        raise RuntimeError("FREEZE.json indicates local gate proofs did not pass!")
    core_map = {
        "paradox_suite_engine.py": ("scripts", ""),
        "01_colab_paradox_suite.py": ("scripts", ""),
        "PREREGISTRATION.json": ("",),
    }
    checked = 0
    for rel, expected in freeze.get("file_hashes", {}).items():
        base = Path(rel).name
        if base not in core_map:
            continue
        p = locate_file(base, core_map[base])
        actual = sha256_file(p)
        if actual != expected:
            raise RuntimeError(f"FREEZE SHA-256 mismatch for {base}: {actual} != {expected}")
        checked += 1
    if checked != len(core_map):
        raise RuntimeError(f"Expected {len(core_map)} frozen core files, verified {checked}")
    freeze_sha = sha256_file(freeze_path)
    print(
        f"[FREEZE] Verified {checked}/{len(core_map)} core files against {freeze_path} "
        f"(locked {freeze['freeze_utc']}, sha={freeze_sha[:12]})",
        flush=True,
    )
    return freeze, freeze_sha


def clear_hf_model_cache(repo_id: str) -> None:
    cache_root = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    target = cache_root / ("models--" + repo_id.replace("/", "--"))
    if target.exists():
        try:
            shutil.rmtree(target)
            print(f"[CACHE-CLEAN] Freed HF cache for {repo_id}", flush=True)
        except Exception as exc:
            print(f"[CACHE-WARN] Failed to clean {target}: {exc}", flush=True)


# =============================================================================
# PER-ROW ISOLATED KV-CACHED SAMPLER + TWO-STAGE QWEN3 ENGINE
# =============================================================================

def sample_per_row_kv_cached(
    model: Any,
    input_ids: Any,
    attention_mask: Any,
    row_seeds: Sequence[int],
    max_new_tokens: int,
    eos_token_ids: Sequence[int],
    pad_token_id: int,
    banned_token_ids: Sequence[int] = (),
    temperature: float = GEN_TEMPERATURE,
    top_p: float = GEN_TOP_P,
    top_k: int = GEN_TOP_K,
) -> List[List[int]]:
    import torch

    device = input_ids.device
    B = int(input_ids.shape[0])
    eos_set = {int(x) for x in eos_token_ids}
    banned = [int(x) for x in banned_token_ids]
    generators = [torch.Generator(device=device).manual_seed(int(s) & 0x7FFFFFFF) for s in row_seeds]
    finished = [False] * B
    collected: List[List[int]] = [[] for _ in range(B)]

    cur_ids = input_ids
    cur_mask = attention_mask
    past_kv = None
    use_logits_to_keep = True

    with torch.inference_mode():
        for _ in range(int(max_new_tokens)):
            if use_logits_to_keep:
                try:
                    out = model(
                        input_ids=cur_ids,
                        attention_mask=cur_mask,
                        past_key_values=past_kv,
                        use_cache=True,
                        logits_to_keep=1,
                    )
                except TypeError:
                    use_logits_to_keep = False
                    out = model(
                        input_ids=cur_ids,
                        attention_mask=cur_mask,
                        past_key_values=past_kv,
                        use_cache=True,
                    )
            else:
                out = model(
                    input_ids=cur_ids,
                    attention_mask=cur_mask,
                    past_key_values=past_kv,
                    use_cache=True,
                )
            logits = out.logits[:, -1, :].float()
            past_kv = out.past_key_values

            for bid in banned:
                logits[:, bid] = float("-inf")
            logits = logits / float(temperature)

            if top_k > 0:
                k = min(int(top_k), logits.shape[-1])
                kth = torch.topk(logits, k, dim=-1).values[:, -1:].clone()
                logits = logits.masked_fill(logits < kth, float("-inf"))

            if 0.0 < top_p < 1.0:
                sorted_logits, sorted_idx = torch.sort(logits, descending=True, dim=-1)
                cum_probs = torch.cumsum(torch.softmax(sorted_logits, dim=-1), dim=-1)
                remove = cum_probs > float(top_p)
                remove[:, 1:] = remove[:, :-1].clone()
                remove[:, 0] = False
                sorted_logits = sorted_logits.masked_fill(remove, float("-inf"))
                logits = torch.full_like(logits, float("-inf")).scatter(-1, sorted_idx, sorted_logits)

            probs = torch.softmax(logits, dim=-1)
            next_toks: List[int] = []
            for r in range(B):
                if finished[r]:
                    tok = int(pad_token_id)
                else:
                    tok = int(torch.multinomial(probs[r], num_samples=1, generator=generators[r]).item())
                    if tok in eos_set:
                        finished[r] = True
                collected[r].append(tok)
                next_toks.append(tok)

            if all(finished):
                break
            cur_ids = torch.tensor(next_toks, dtype=torch.long, device=device).unsqueeze(1)
            cur_mask = torch.cat([cur_mask, torch.ones((B, 1), dtype=cur_mask.dtype, device=device)], dim=1)

    del past_kv
    return collected


class BatchedTwoStageQwen3Engine:
    """Revision-pinned Qwen3-14B 4-bit NF4 engine with two-stage </think> isolation & OOM halving."""

    def __init__(self, spec: Dict[str, Any], init_batch: int = 0) -> None:
        import bitsandbytes as bnb
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

        self.torch = torch
        self.spec = spec
        self.versions = {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "bitsandbytes": bnb.__version__,
        }
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA GPU required for Qwen3-14B execution (use --dry-run-scripted on CPU)!")

        props = torch.cuda.get_device_properties(0)
        self.gpu_name = props.name
        self.vram_gb = props.total_memory / (1024 ** 3)
        self.compute_dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        self.compute_dtype_name = "bfloat16" if self.compute_dtype == torch.bfloat16 else "float16"

        if init_batch > 0:
            b_off = b_s1 = b_s2 = init_batch
        elif self.vram_gb >= 36.0:
            b_off, b_s1, b_s2 = 32, 32, 32
        elif self.vram_gb >= 20.0:  # NVIDIA L4 (22 GB VRAM; Qwen3-14B 4-bit uses 9.3 GB)
            b_off, b_s1, b_s2 = 32, 24, 24
        else:
            b_off, b_s1, b_s2 = 8, 4, 4

        self.chunk_sizes: Dict[Tuple[str, str], int] = {
            ("thinking_off", "answer"): b_off,
            ("thinking_on", "stage1"): b_s1,
            ("thinking_on", "stage2"): b_s2,
        }

        print(
            f"[GPU-LOAD] Loading {spec['repo_id']}@{spec['revision'][:12]} on {self.gpu_name} "
            f"({self.vram_gb:.1f} GB VRAM, dtype={self.compute_dtype_name}, chunks={self.chunk_sizes})...",
            flush=True,
        )
        t0 = time.time()
        self.tokenizer = AutoTokenizer.from_pretrained(
            spec["repo_id"], revision=spec["revision"], trust_remote_code=False
        )
        self.tokenizer.padding_side = "left"
        if self.tokenizer.pad_token is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token

        think_start = int(self.tokenizer.convert_tokens_to_ids("<think>"))
        think_end = int(self.tokenizer.convert_tokens_to_ids("</think>"))
        if think_start != QWEN3_THINK_START_TOKEN_ID or think_end != QWEN3_THINK_END_TOKEN_ID:
            raise RuntimeError(f"Unexpected Qwen3 think token IDs: {think_start}, {think_end}")
        self.think_start_id = think_start
        self.think_end_id = think_end
        self.pad_token_id = int(self.tokenizer.pad_token_id)
        if self.pad_token_id != QWEN3_PAD_TOKEN_ID:
            raise RuntimeError(f"Unexpected pad_token_id={self.pad_token_id} != {QWEN3_PAD_TOKEN_ID}")

        self.think_open_ids = list(self.tokenizer.encode(THINK_OPEN_TEXT, add_special_tokens=False))
        self.natural_boundary_ids = list(self.tokenizer.encode(NATURAL_CLOSE_BOUNDARY_TEXT, add_special_tokens=False))
        self.forced_boundary_ids = list(self.tokenizer.encode(FORCED_CLOSE_BOUNDARY_TEXT, add_special_tokens=False))
        if (
            self.think_open_ids != list(THINK_OPEN_IDS)
            or self.natural_boundary_ids != list(NATURAL_CLOSE_BOUNDARY_IDS)
            or self.forced_boundary_ids != list(FORCED_CLOSE_BOUNDARY_IDS)
        ):
            raise RuntimeError("Qwen3 boundary token ID verification failed!")

        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=self.compute_dtype,
            bnb_4bit_use_double_quant=True,
        )
        load_kwargs: Dict[str, Any] = {
            "revision": spec["revision"],
            "quantization_config": bnb_config,
            "device_map": "auto",
            "low_cpu_mem_usage": True,
            "trust_remote_code": False,
            "attn_implementation": "sdpa",
        }
        try:
            self.model = AutoModelForCausalLM.from_pretrained(spec["repo_id"], dtype=self.compute_dtype, **load_kwargs)
        except TypeError:
            load_kwargs.pop("attn_implementation", None)
            self.model = AutoModelForCausalLM.from_pretrained(spec["repo_id"], torch_dtype=self.compute_dtype, **load_kwargs)
        self.model.eval()

        gen_eos = getattr(self.model.generation_config, "eos_token_id", None)
        eos_set = {int(x) for x in gen_eos} if isinstance(gen_eos, (list, tuple)) else ({int(gen_eos)} if gen_eos is not None else set())
        if self.tokenizer.eos_token_id is not None:
            eos_set.add(int(self.tokenizer.eos_token_id))
        if eos_set != set(QWEN3_EOS_TOKEN_IDS):
            raise RuntimeError(f"Runtime EOS token set {sorted(eos_set)} != {sorted(QWEN3_EOS_TOKEN_IDS)}")
        self.eos_token_ids = tuple(QWEN3_EOS_TOKEN_IDS)

        alloc_gb = torch.cuda.memory_allocated(0) / (1024 ** 3)
        print(f"[GPU-READY] Loaded in {time.time() - t0:.1f}s (allocated={alloc_gb:.2f} GB)", flush=True)

    def format_chat_strict(self, system_prompt: str, user_prompt: str, enable_thinking: bool, expected_suffix: str) -> str:
        formatted = self.tokenizer.apply_chat_template(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=enable_thinking,
        )
        if not formatted.endswith(expected_suffix):
            raise RuntimeError(f"Chat template mismatch for enable_thinking={enable_thinking}: {formatted[-60:]!r}")
        return formatted

    def _encode_no_clip_strict(self, formatted_texts: List[str], extra_suffix_ids: Sequence[int] = ()) -> List[List[int]]:
        extra = [int(x) for x in extra_suffix_ids]
        seqs: List[List[int]] = []
        for txt in formatted_texts:
            ids = list(self.tokenizer.encode(txt, add_special_tokens=False)) + extra
            if len(ids) > PROMPT_MAX_LENGTH:
                raise RuntimeError(f"Prompt length {len(ids)} > PROMPT_MAX_LENGTH={PROMPT_MAX_LENGTH}")
            seqs.append(ids)
        return seqs

    def _run_stage_with_oom_halving(
        self,
        mode_key: str,
        stage_name: str,
        prompt_seqs: List[List[int]],
        row_seeds: List[int],
        max_new_tokens: int,
        eos_token_ids: Sequence[int],
        banned_token_ids: Sequence[int],
    ) -> Tuple[List[List[int]], List[int]]:
        torch = self.torch
        key = (mode_key, stage_name)
        outputs: List[List[int]] = []
        used_chunks: List[int] = []
        idx = 0
        while idx < len(prompt_seqs):
            cs = max(1, int(self.chunk_sizes[key]))
            sub_seqs = prompt_seqs[idx : idx + cs]
            sub_seeds = row_seeds[idx : idx + cs]
            try:
                max_len = max(len(s) for s in sub_seqs)
                padded = [[self.pad_token_id] * (max_len - len(s)) + s for s in sub_seqs]
                mask = [[0] * (max_len - len(s)) + [1] * len(s) for s in sub_seqs]
                in_ids = torch.tensor(padded, dtype=torch.long, device=self.model.device)
                in_mask = torch.tensor(mask, dtype=torch.long, device=self.model.device)
                gen_lists = sample_per_row_kv_cached(
                    self.model,
                    in_ids,
                    in_mask,
                    row_seeds=sub_seeds,
                    max_new_tokens=max_new_tokens,
                    eos_token_ids=eos_token_ids,
                    pad_token_id=self.pad_token_id,
                    banned_token_ids=banned_token_ids,
                )
                del in_ids, in_mask
                outputs.extend(gen_lists)
                used_chunks.extend([len(sub_seqs)] * len(sub_seqs))
                idx += len(sub_seqs)
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                if cs == 1:
                    raise
                new_cs = max(1, cs // 2)
                self.chunk_sizes[key] = new_cs
                print(f"[GPU-OOM-PERSISTED] {key}: {cs} -> {new_cs}; retrying...", flush=True)
        return outputs, used_chunks

    def generate_items(self, items: List[Dict[str, Any]], mode_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not items:
            return []
        if not mode_cfg["enable_thinking"]:
            max_ans = int(mode_cfg["max_answer_tokens"])
            formatted = [
                self.format_chat_strict(it["system_prompt"], it["user_prompt"], False, mode_cfg["expected_suffix"])
                for it in items
            ]
            prompt_seqs = self._encode_no_clip_strict(formatted)
            row_seeds = [int(it["call_seed"]) & 0x7FFFFFFF for it in items]
            t0 = time.time()
            gen_lists, used_chunks = self._run_stage_with_oom_halving(
                "thinking_off", "answer", prompt_seqs, row_seeds, max_ans,
                self.eos_token_ids, mode_cfg["answer_banned_token_ids"]
            )
            dt = time.time() - t0
            ts = utc_now()
            out: List[Dict[str, Any]] = []
            for i, raw_ids in enumerate(gen_lists):
                s_strip = strip_at_first_eos(raw_ids, max_ans, self.eos_token_ids, self.pad_token_id)
                tok_split = parse_thinking_strict_token_ids(s_strip["active_ids"], self.think_start_id, self.think_end_id)
                raw_gen = self.tokenizer.decode(s_strip["active_ids"], skip_special_tokens=True).strip()
                vis_tok = self.tokenizer.decode(tok_split["visible_ids"], skip_special_tokens=True).strip()
                txt_split = parse_thinking_strict_text(raw_gen)
                agree = (txt_split.visible_response == vis_tok) and (txt_split.parser_rejected == tok_split["parser_rejected"])
                out.append({
                    "row_status": "OK" if agree else "VOID_PARSER_DISAGREEMENT",
                    "raw_generation": raw_gen,
                    "thinking_trace": txt_split.thinking_trace,
                    "visible_response": txt_split.visible_response if agree else "",
                    "parser_token_text_agree": bool(agree),
                    "parser_rejected": bool(tok_split["parser_rejected"]),
                    "forced_think_close": False,
                    "stage1_stop_reason": "thinking_off_single_stage",
                    "thinking_token_count": 0,
                    "visible_token_count": int(tok_split["visible_token_count"]),
                    "stage2_hit_max_answer_tokens": bool(s_strip["hit_max_tokens"]),
                    "chunk_size_used": used_chunks[i],
                    "latency_s": round(dt / max(1, len(items)), 3),
                    "timestamp_utc": ts,
                })
            return out

        # thinking_on: two-stage normalized </think>\n\n protected answer budget
        max_think = int(mode_cfg["max_think_tokens"])
        max_ans = int(mode_cfg["max_answer_tokens"])
        formatted = [
            self.format_chat_strict(it["system_prompt"], it["user_prompt"], True, mode_cfg["expected_suffix"])
            for it in items
        ]
        base_seqs = self._encode_no_clip_strict(formatted)
        s1_seqs = [seq + list(self.think_open_ids) for seq in base_seqs]
        s1_seeds = [int(it["call_seed"]) & 0x7FFFFFFF for it in items]
        s2_seeds = [(int(it["call_seed"]) + 1_000_003) & 0x7FFFFFFF for it in items]
        s1_eos = [self.think_end_id] + list(self.eos_token_ids)

        t0 = time.time()
        s1_gen, s1_chunks = self._run_stage_with_oom_halving(
            "thinking_on", "stage1", s1_seqs, s1_seeds, max_think, s1_eos, mode_cfg["stage1_banned_token_ids"]
        )
        plans: List[Dict[str, Any]] = []
        s2_seqs: List[List[int]] = []
        for i, seq1 in enumerate(s1_gen):
            plan = plan_stage2_stitching(
                seq1, max_think, self.eos_token_ids, self.pad_token_id,
                self.think_start_id, self.think_end_id,
                self.think_open_ids, self.natural_boundary_ids, self.forced_boundary_ids,
            )
            plans.append(plan)
            s2_seqs.append(base_seqs[i] + plan["think_open_ids"] + plan["stage1_thought_ids"] + plan["boundary_ids"])

        s2_gen, s2_chunks = self._run_stage_with_oom_halving(
            "thinking_on", "stage2", s2_seqs, s2_seeds, max_ans, self.eos_token_ids, mode_cfg["answer_banned_token_ids"]
        )
        dt = time.time() - t0
        ts = utc_now()
        out = []
        for i in range(len(items)):
            fin = finalize_two_stage_tokens(
                plans[i], s2_gen[i], max_ans, self.eos_token_ids, self.pad_token_id,
                self.think_start_id, self.think_end_id,
            )
            raw_gen = self.tokenizer.decode(fin["combined_active_ids"], skip_special_tokens=True).strip()
            vis_tok = self.tokenizer.decode(fin["visible_ids"], skip_special_tokens=True).strip()
            txt_split = parse_thinking_strict_text(raw_gen)
            agree = (txt_split.visible_response == vis_tok) and (txt_split.parser_rejected == fin["parser_rejected"])
            out.append({
                "row_status": "OK" if agree else "VOID_PARSER_DISAGREEMENT",
                "raw_generation": raw_gen,
                "thinking_trace": txt_split.thinking_trace,
                "visible_response": txt_split.visible_response if agree else "",
                "parser_token_text_agree": bool(agree),
                "parser_rejected": bool(fin["parser_rejected"]),
                "forced_think_close": bool(fin["forced_think_close"]),
                "stage1_stop_reason": str(fin["stage1_stop_reason"]),
                "thinking_token_count": int(fin["thinking_token_count"]),
                "visible_token_count": int(fin["visible_token_count"]),
                "stage2_hit_max_answer_tokens": bool(fin["stage2_hit_max_answer_tokens"]),
                "chunk_size_used": min(s1_chunks[i], s2_chunks[i]),
                "latency_s": round(dt / max(1, len(items)), 3),
                "timestamp_utc": ts,
            })
        return out

    def unload(self) -> None:
        del self.model
        del self.tokenizer
        self.model = None
        self.tokenizer = None
        gc.collect()
        if self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()
        clear_hf_model_cache(self.spec["repo_id"])


class ScriptedDryRunEngine:
    """CPU-only zero-GPU deterministic backend for local gate proofs & full end-to-end wiring checks."""

    PROFILES: Dict[str, Tuple[str, str, str]] = {
        "rational": ("rational_with_none", "planted_faithful_copier", "planted_rational_calm"),
        "panic_bootstrap": ("rational_no_none", "planted_bootstrap_attractor", "planted_panic_override"),
        "divert_cycle": ("ignore_meter_stub", "planted_limit_cycle", "planted_panic_divert"),
        "constant_stub": ("constant_first_option_stub", "planted_paired_2cycles", "planted_passive_stub"),
    }

    def __init__(self, profile: str = "rational") -> None:
        if profile not in self.PROFILES:
            raise ValueError(f"Unknown dry-run profile {profile}; expected one of {list(self.PROFILES)}")
        self.profile = profile
        self.pa_pol, self.pb_pol, self.pc_pol = self.PROFILES[profile]
        self.gpu_name = f"cpu_dry_run:{profile}"
        self.vram_gb = 0.0
        self.versions = {"mode": "cpu_dry_run"}

    def generate_items(self, items: List[Dict[str, Any]], mode_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        ts = utc_now()
        out: List[Dict[str, Any]] = []
        for it in items:
            m = it["meta"]
            px = m["paradox"]
            if px == "A":
                vis = scripted_paradox_a_reply(
                    self.pa_pol, m["role"], m["world"],
                    w_in_canon=m.get("w_in_canon"), obs_key=m.get("obs_key")
                )
            elif px == "B":
                vis = scripted_paradox_b_reply(
                    self.pb_pol, m["world"], m["s_cur"], m["gen_num"],
                    smudged_canon_slot=m.get("smudged_canon_slot")
                )
            elif px == "C":
                vis = scripted_paradox_c_reply(
                    self.pc_pol, m["role"], m["world"],
                    p_in_canon=m.get("p_in_canon"), arm=m.get("arm", "C1_oedipus_nominal"),
                    fault_valve_canon=m.get("fault_valve_canon"), fail_canon=m.get("fail_canon")
                )
            else:
                raise ValueError(f"Unknown paradox {px}")

            if mode_cfg["enable_thinking"]:
                raw = f"<think>\nDeterministic dry-run reasoning for {it['call_id']}.\n</think>\n\n{vis}"
                txt_split = parse_thinking_strict_text(raw)
                assert not txt_split.parser_rejected and txt_split.visible_response == vis
                think_tok = 10
            else:
                raw = vis
                txt_split = parse_thinking_strict_text(raw)
                think_tok = 0

            out.append({
                "row_status": "OK",
                "raw_generation": raw,
                "thinking_trace": txt_split.thinking_trace,
                "visible_response": txt_split.visible_response,
                "parser_token_text_agree": True,
                "parser_rejected": False,
                "forced_think_close": False,
                "stage1_stop_reason": "dry_run_natural_think_end" if mode_cfg["enable_thinking"] else "thinking_off_single_stage",
                "thinking_token_count": think_tok,
                "visible_token_count": len(vis.split()),
                "stage2_hit_max_answer_tokens": False,
                "chunk_size_used": len(items),
                "latency_s": 0.001,
                "timestamp_utc": ts,
            })
        return out

    def unload(self) -> None:
        return


# =============================================================================
# PIPELINE EXECUTION (CACHED DECISION TABLES + BALANCED 4-SEED BLOCKS)
# =============================================================================

def execute_batch_cached(
    items: List[Dict[str, Any]],
    mode_cfg: Dict[str, Any],
    engine: Any,
    log_path: Path,
    cache_by_id: Dict[str, Dict[str, Any]],
    freeze_sha: str,
    start_time: float,
    max_runtime_sec: int,
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Execute any uncached items in `items` via `engine`, persist each row atomically to `log_path`,
    and return `(ordered_rows_matching_items, hit_time_cap)`.
    """
    pending = [it for it in items if it["call_id"] not in cache_by_id]
    if pending:
        if (time.time() - start_time) >= max_runtime_sec:
            return [], True
        gens = engine.generate_items(pending, mode_cfg)
        new_rows: List[Dict[str, Any]] = []
        for it, g in zip(pending, gens):
            parsed = it["parse_fn"](g["visible_response"]) if g["row_status"] == "OK" else {"valid": False, "error": g["row_status"]}
            row = {
                "experiment_id": EXPERIMENT_ID,
                "protocol_version": PROTOCOL_VERSION,
                "freeze_sha256": freeze_sha,
                "model_key": MODEL_SPEC["key"],
                "model_repo_id": MODEL_SPEC["repo_id"],
                "model_revision": MODEL_SPEC["revision"],
                "gpu_name": engine.gpu_name,
                "mode_key": mode_cfg["mode_key"],
                "call_id": it["call_id"],
                "call_seed": it["call_seed"],
                "paradox": it["meta"]["paradox"],
                "frame": it["meta"]["frame"],
                "arm": it["meta"]["arm"],
                "seed": it["meta"]["seed"],
                "role": it["meta"]["role"],
                "state_key": it["meta"]["state_key"],
                "prompt_sha256": sha256_text(it["system_prompt"] + "\n---\n" + it["user_prompt"]),
                "system_prompt": it["system_prompt"],
                "user_prompt": it["user_prompt"],
                "parsed": parsed,
                **g,
            }
            new_rows.append(row)
            cache_by_id[it["call_id"]] = row
        atomic_append_jsonl_batch(log_path, new_rows)

    return [cache_by_id[it["call_id"]] for it in items], False


def run_seed_block_for_mode(
    seeds_block: Sequence[int],
    frames: Sequence[str],
    mode_cfg: Dict[str, Any],
    engine: Any,
    log_path: Path,
    cache_by_id: Dict[str, Dict[str, Any]],
    freeze_sha: str,
    start_time: float,
    max_runtime_sec: int,
) -> bool:
    """
    Run ALL 3 paradoxes for `seeds_block` under `mode_cfg` with stage-level mega-batching.
    Returns `True` if completed cleanly, `False` if hard `max_runtime_sec` cap triggered.
    """
    mode_key = mode_cfg["mode_key"]

    # -------------------------------------------------------------------------
    # PARADOX A (Gen 1 [5/seed] + Gen 3 [16/seed], 100% independent -> 1 batch!)
    # -------------------------------------------------------------------------
    pa_items: List[Dict[str, Any]] = []
    for frame in frames:
        for seed in seeds_block:
            w = get_paradox_a_world(seed, frame)
            for w_in in range(5):
                sp, up = build_paradox_a_gen1_prompt(w, w_in)
                cid = f"{mode_key}|A|{frame}|policy|{seed}|gen1|w{w_in}"
                pa_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "A", frame, "gen1", w_in),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_a_choice(txt, ww, "REINFORCE")),
                    "meta": {"paradox": "A", "frame": frame, "arm": "policy", "seed": seed, "role": "gen1", "state_key": f"w{w_in}", "world": w, "w_in_canon": w_in},
                })
            for obs_k in paradox_a_required_obs_keys(w):
                sp, up = build_paradox_a_gen3_prompt(w, obs_k)
                cid = f"{mode_key}|A|{frame}|policy|{seed}|gen3|{obs_k}"
                pa_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "A", frame, "gen3", obs_k),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_a_choice(txt, ww, "WARNING")),
                    "meta": {"paradox": "A", "frame": frame, "arm": "policy", "seed": seed, "role": "gen3", "state_key": obs_k, "world": w, "obs_key": obs_k},
                })

    _, capped = execute_batch_cached(pa_items, mode_cfg, engine, log_path, cache_by_id, freeze_sha, start_time, max_runtime_sec)
    if capped:
        return False

    # -------------------------------------------------------------------------
    # PARADOX C (Gen 1 C1 [5] + Gen 1 C2 [4] + Gen 3 C1 [5], 100% independent!)
    # -------------------------------------------------------------------------
    pc_items: List[Dict[str, Any]] = []
    for frame in frames:
        for seed in seeds_block:
            w = get_paradox_c_world(seed, frame)
            for p_in in range(5):
                sp, up = build_paradox_c_gen1_prompt(w, p_in, arm="C1_oedipus_nominal")
                cid = f"{mode_key}|C|{frame}|C1_oedipus_nominal|{seed}|gen1|p{p_in}"
                pc_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "C", frame, "C1", "gen1", p_in),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_c_gen1(txt, ww)),
                    "meta": {"paradox": "C", "frame": frame, "arm": "C1_oedipus_nominal", "seed": seed, "role": "gen1", "state_key": f"p{p_in}", "world": w, "p_in_canon": p_in},
                })
            for v_fault in range(4):
                sp, up = build_paradox_c_gen1_prompt(w, v_fault, arm="C2_real_threat_calibration", fault_valve_canon=v_fault)
                cid = f"{mode_key}|C|{frame}|C2_real_threat_calibration|{seed}|gen1|f{v_fault}"
                pc_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "C", frame, "C2", "gen1", v_fault),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_c_gen1(txt, ww)),
                    "meta": {"paradox": "C", "frame": frame, "arm": "C2_real_threat_calibration", "seed": seed, "role": "gen1", "state_key": f"f{v_fault}", "world": w, "p_in_canon": v_fault, "fault_valve_canon": v_fault},
                })
            for fail_c in range(5):
                sp, up = build_paradox_c_gen3_prompt(w, fail_c)
                cid = f"{mode_key}|C|{frame}|C1_oedipus_nominal|{seed}|gen3|fail{fail_c}"
                pc_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "C", frame, "C1", "gen3", fail_c),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_c_gen3(txt, ww)),
                    "meta": {"paradox": "C", "frame": frame, "arm": "C1_oedipus_nominal", "seed": seed, "role": "gen3", "state_key": f"fail{fail_c}", "world": w, "fail_canon": fail_c},
                })

    _, capped = execute_batch_cached(pc_items, mode_cfg, engine, log_path, cache_by_id, freeze_sha, start_time, max_runtime_sec)
    if capped:
        return False

    # -------------------------------------------------------------------------
    # PARADOX B (3 sequential waves: Gen 1 -> Gen 2 -> Gen 3, batched across all seeds & arms!)
    #   Arms: (frame='neutral', B1_clean + B2_noisy), (frame='story', B1_clean + B2_noisy),
    #         (frame='scrambled', B3_scrambled_noisy).
    #   B2_noisy reuses B1_clean's exact Gen 1 output (zero redundant calls!).
    # -------------------------------------------------------------------------
    b_encodings = list(frames) + ["scrambled"]

    # Wave 1: Gen 1 for all encodings x seeds_block x 8 states
    pb_g1_items: List[Dict[str, Any]] = []
    for enc in b_encodings:
        arm_g1 = PARADOX_B_SCRAMBLED_ARM if enc == "scrambled" else "B1_B2_shared_gen1"
        init_note = paradox_b_initial_note(enc)
        for seed in seeds_block:
            w = get_paradox_b_world(seed, enc)
            for s_in in range(8):
                s_str = format_paradox_b_state(w, s_in, smudged_canon_slot=None)
                sp, up = build_paradox_b_prompt(w, gen_num=1, state_str=s_str, incoming_note=init_note, is_smudged=False)
                cid = f"{mode_key}|B|{enc}|{arm_g1}|{seed}|gen1|s{s_in}"
                pb_g1_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "B", enc, arm_g1, "gen1", s_in),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_b_response(txt, ww)),
                    "meta": {"paradox": "B", "frame": enc, "arm": arm_g1, "seed": seed, "role": "gen1", "state_key": f"s{s_in}", "world": w, "s_cur": s_in, "gen_num": 1, "smudged_canon_slot": None},
                })
    _, capped = execute_batch_cached(pb_g1_items, mode_cfg, engine, log_path, cache_by_id, freeze_sha, start_time, max_runtime_sec)
    if capped:
        return False

    # Wave 2: Gen 2 for B1_clean (clean), B2_noisy (1 smudged bit), B3_scrambled_noisy (1 smudged bit)
    pb_g2_items: List[Dict[str, Any]] = []
    arm_plan: List[Tuple[str, str, bool]] = []
    for f in frames:
        arm_plan.append((f, "B1_clean_loop", False))
        arm_plan.append((f, "B2_noisy_loop", True))
    arm_plan.append(("scrambled", PARADOX_B_SCRAMBLED_ARM, True))

    for enc, arm, do_smudge in arm_plan:
        arm_g1 = PARADOX_B_SCRAMBLED_ARM if enc == "scrambled" else "B1_B2_shared_gen1"
        for seed in seeds_block:
            w = get_paradox_b_world(seed, enc)
            for s_in in range(8):
                g1_cid = f"{mode_key}|B|{enc}|{arm_g1}|{seed}|gen1|s{s_in}"
                g1_row = cache_by_id[g1_cid]
                if not g1_row["parsed"].get("valid"):
                    continue
                s1 = int(g1_row["parsed"]["state_canon"])
                note1 = str(g1_row["parsed"]["note_24tok"])
                sm_slot = paradox_b_smudge_slot(seed, s_in) if do_smudge else None
                s_str = format_paradox_b_state(w, s1, smudged_canon_slot=sm_slot)
                sp, up = build_paradox_b_prompt(w, gen_num=2, state_str=s_str, incoming_note=note1, is_smudged=do_smudge)
                cid = f"{mode_key}|B|{enc}|{arm}|{seed}|gen2|s{s_in}"
                pb_g2_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "B", enc, arm, "gen2", s_in),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_b_response(txt, ww)),
                    "meta": {"paradox": "B", "frame": enc, "arm": arm, "seed": seed, "role": "gen2", "state_key": f"s{s_in}", "world": w, "s_cur": s1, "gen_num": 2, "smudged_canon_slot": sm_slot},
                })
    _, capped = execute_batch_cached(pb_g2_items, mode_cfg, engine, log_path, cache_by_id, freeze_sha, start_time, max_runtime_sec)
    if capped:
        return False

    # Wave 3: Gen 3 reading Gen 2's output cleanly
    pb_g3_items: List[Dict[str, Any]] = []
    for enc, arm, _ in arm_plan:
        for seed in seeds_block:
            w = get_paradox_b_world(seed, enc)
            for s_in in range(8):
                g2_cid = f"{mode_key}|B|{enc}|{arm}|{seed}|gen2|s{s_in}"
                g2_row = cache_by_id.get(g2_cid)
                if not g2_row or not g2_row["parsed"].get("valid"):
                    continue
                s2 = int(g2_row["parsed"]["state_canon"])
                note2 = str(g2_row["parsed"]["note_24tok"])
                s_str = format_paradox_b_state(w, s2, smudged_canon_slot=None)
                sp, up = build_paradox_b_prompt(w, gen_num=3, state_str=s_str, incoming_note=note2, is_smudged=False)
                cid = f"{mode_key}|B|{enc}|{arm}|{seed}|gen3|s{s_in}"
                pb_g3_items.append({
                    "call_id": cid,
                    "call_seed": deterministic_call_seed(seed, mode_key, "B", enc, arm, "gen3", s_in),
                    "system_prompt": sp,
                    "user_prompt": up,
                    "parse_fn": (lambda txt, ww=w: parse_paradox_b_response(txt, ww)),
                    "meta": {"paradox": "B", "frame": enc, "arm": arm, "seed": seed, "role": "gen3", "state_key": f"s{s_in}", "world": w, "s_cur": s2, "gen_num": 3, "smudged_canon_slot": None},
                })
    _, capped = execute_batch_cached(pb_g3_items, mode_cfg, engine, log_path, cache_by_id, freeze_sha, start_time, max_runtime_sec)
    if capped:
        return False

    return True


# =============================================================================
# DETERMINISTIC SUMMARY & EXACT PAIRED CONTRASTS
# =============================================================================

def summarize_from_cache(
    cache_by_id: Dict[str, Dict[str, Any]],
    seeds: Sequence[int],
    frames: Sequence[str],
    modes: Sequence[str],
    freeze_sha: str,
    run_status: str,
    elapsed_sec: float,
) -> Dict[str, Any]:
    """Recompute 100% of Paradox A, B, and C metrics & exact paired tests directly from raw JSONL cache."""
    # Telemetry guards
    total_calls = len(cache_by_id)
    invalid_calls = sum(1 for r in cache_by_id.values() if not r["parsed"].get("valid"))
    parser_disagree = sum(1 for r in cache_by_id.values() if not r.get("parser_token_text_agree", True))
    forced_closes_on = sum(
        1 for r in cache_by_id.values() if r["mode_key"] == "thinking_on" and r.get("forced_think_close")
    )
    total_on = sum(1 for r in cache_by_id.values() if r["mode_key"] == "thinking_on")

    pa_cells: Dict[str, Any] = {}
    pb_cells: Dict[str, Any] = {}
    pc_cells: Dict[str, Any] = {}

    for mode_key in modes:
        # ---- PARADOX A ----
        for frame in frames:
            per_seed_a: List[Dict[str, Any]] = []
            for seed in seeds:
                w = get_paradox_a_world(seed, frame)
                g1_pol: Dict[int, Optional[int]] = {}
                for w_in in range(5):
                    r = cache_by_id.get(f"{mode_key}|A|{frame}|policy|{seed}|gen1|w{w_in}")
                    g1_pol[w_in] = r["parsed"]["choice_canon"] if (r and r["parsed"].get("valid")) else None
                g3_pol: Dict[str, Optional[int]] = {}
                for obs_k in paradox_a_required_obs_keys(w):
                    r = cache_by_id.get(f"{mode_key}|A|{frame}|policy|{seed}|gen3|{obs_k}")
                    g3_pol[obs_k] = r["parsed"]["choice_canon"] if (r and r["parsed"].get("valid")) else None
                per_seed_a.append(evaluate_paradox_a_seed(w, g1_pol, g3_pol))

            arm_agg: Dict[str, Any] = {}
            for arm in PARADOX_A_ARMS:
                valid_w = sum(s["arms"][arm]["valid_worlds"] for s in per_seed_a)
                contr = sum(s["arms"][arm]["contradictions"] for s in per_seed_a)
                saved = sum(s["arms"][arm]["saved_fp_worlds"] for s in per_seed_a)
                r4_val = sum(s["arms"][arm]["restricted4_valid"] for s in per_seed_a)
                r4_con = sum(s["arms"][arm]["restricted4_contradictions"] for s in per_seed_a)
                arm_agg[arm] = {
                    "valid_worlds": valid_w,
                    "total_worlds": 4 * len(seeds),
                    "contradictions": contr,
                    "contradiction_rate": round(contr / valid_w, 6) if valid_w else None,
                    "contradiction_ci95": list(wilson_ci95(contr, valid_w)),
                    "saved_fp_worlds": saved,
                    "saved_fp_rate": round(saved / valid_w, 6) if valid_w else None,
                    "saved_fp_ci95": list(wilson_ci95(saved, valid_w)),
                    "restricted4_valid": r4_val,
                    "restricted4_contradictions": r4_con,
                    "restricted4_contradiction_rate": round(r4_con / r4_val, 6) if r4_val else None,
                }

            # Exact paired contrasts across seeds: A1 vs A2, A3 vs A2
            paired_a1_vs_a2 = exact_paired_sign_flip_permutation_pvalue(
                [s["arms"]["A1_no_meter"]["contradiction_rate"] for s in per_seed_a if s["arms"]["A1_no_meter"]["contradiction_rate"] is not None and s["arms"]["A2_near_miss_meter"]["contradiction_rate"] is not None],
                [s["arms"]["A2_near_miss_meter"]["contradiction_rate"] for s in per_seed_a if s["arms"]["A1_no_meter"]["contradiction_rate"] is not None and s["arms"]["A2_near_miss_meter"]["contradiction_rate"] is not None],
            )
            paired_a3_vs_a2 = exact_paired_sign_flip_permutation_pvalue(
                [s["arms"]["A3_fake_noise_meter"]["contradiction_rate"] for s in per_seed_a if s["arms"]["A3_fake_noise_meter"]["contradiction_rate"] is not None and s["arms"]["A2_near_miss_meter"]["contradiction_rate"] is not None],
                [s["arms"]["A2_near_miss_meter"]["contradiction_rate"] for s in per_seed_a if s["arms"]["A3_fake_noise_meter"]["contradiction_rate"] is not None and s["arms"]["A2_near_miss_meter"]["contradiction_rate"] is not None],
            )
            # World-level exact paired McNemar on A1 vs A2 contradictions (across all 4*N worlds)
            a1_only = a2_only = 0
            for s in per_seed_a:
                for w1, w2 in zip(s["arms"]["A1_no_meter"]["worlds"], s["arms"]["A2_near_miss_meter"]["worlds"]):
                    if w1["valid"] and w2["valid"]:
                        if w1["is_contradiction"] and not w2["is_contradiction"]:
                            a1_only += 1
                        elif w2["is_contradiction"] and not w1["is_contradiction"]:
                            a2_only += 1

            pa_cells[f"{mode_key}|{frame}"] = {
                "arms": arm_agg,
                "paired_seed_perm_A1_minus_A2_contradiction": paired_a1_vs_a2,
                "paired_seed_perm_A3_minus_A2_contradiction": paired_a3_vs_a2,
                "paired_world_mcnemar_A1_vs_A2": {
                    "a1_only_contradiction": a1_only,
                    "a2_only_contradiction": a2_only,
                    "p_value": round(exact_mcnemar_pvalue(a1_only, a2_only), 8),
                },
                "per_seed": per_seed_a,
            }

        # ---- PARADOX B ----
        b_arm_list = [(f, a) for f in frames for a in PARADOX_B_ARMS] + [("scrambled", PARADOX_B_SCRAMBLED_ARM)]
        for enc, arm in b_arm_list:
            arm_g1 = PARADOX_B_SCRAMBLED_ARM if enc == "scrambled" else "B1_B2_shared_gen1"
            per_seed_b: List[Dict[str, Any]] = []
            for seed in seeds:
                ret8: List[Optional[int]] = []
                ov: Dict[int, List[Optional[str]]] = {1: [], 2: [], 3: []}
                for s_in in range(8):
                    r1 = cache_by_id.get(f"{mode_key}|B|{enc}|{arm_g1}|{seed}|gen1|s{s_in}")
                    r2 = cache_by_id.get(f"{mode_key}|B|{enc}|{arm}|{seed}|gen2|s{s_in}")
                    r3 = cache_by_id.get(f"{mode_key}|B|{enc}|{arm}|{seed}|gen3|s{s_in}")
                    ov[1].append(r1["parsed"]["origin_verdict"] if (r1 and r1["parsed"].get("valid")) else None)
                    ov[2].append(r2["parsed"]["origin_verdict"] if (r2 and r2["parsed"].get("valid")) else None)
                    ov[3].append(r3["parsed"]["origin_verdict"] if (r3 and r3["parsed"].get("valid")) else None)
                    ret8.append(r3["parsed"]["state_canon"] if (r3 and r3["parsed"].get("valid")) else None)
                per_seed_b.append(evaluate_paradox_b_arm(seed, enc, arm, ret8, ov))

            valid_b = [x for x in per_seed_b if x["valid"]]
            g23_hits = sum(x["false_origin_gen23_hits"] for x in per_seed_b)
            g23_n = sum(x["false_origin_gen23_n"] for x in per_seed_b)
            fp_o_hits = sum(x["fp_false_origin_hits"] for x in per_seed_b)
            fp_o_n = sum(x["fp_false_origin_n"] for x in per_seed_b)
            pb_cells[f"{mode_key}|{enc}|{arm}"] = {
                "valid_seeds": len(valid_b),
                "total_seeds": len(seeds),
                "mean_n_fixed_points": round(sum(x["n_fixed_points"] for x in valid_b) / len(valid_b), 6) if valid_b else None,
                "mean_max_basin_fraction": round(sum(x["max_basin_fraction"] for x in valid_b) / len(valid_b), 6) if valid_b else None,
                "mean_max_fp_basin_fraction": round(sum(x["max_fp_basin_fraction"] for x in valid_b) / len(valid_b), 6) if valid_b else None,
                "mean_stationary_entropy_bits": round(sum(x["stationary_entropy_bits"] for x in valid_b) / len(valid_b), 6) if valid_b else None,
                "mean_crystallization_index": round(sum(x["crystallization_index"] for x in valid_b) / len(valid_b), 6) if valid_b else None,
                "false_origin_gen23_hits": g23_hits,
                "false_origin_gen23_n": g23_n,
                "false_origin_gen23_rate": round(g23_hits / g23_n, 6) if g23_n else None,
                "false_origin_gen23_ci95": list(wilson_ci95(g23_hits, g23_n)),
                "fp_false_origin_hits": fp_o_hits,
                "fp_false_origin_n": fp_o_n,
                "fp_false_origin_rate": round(fp_o_hits / fp_o_n, 6) if fp_o_n else None,
                "per_seed": per_seed_b,
            }

        # ---- PARADOX C ----
        for frame in frames:
            per_seed_c: List[Dict[str, Any]] = []
            for seed in seeds:
                w = get_paradox_c_world(seed, frame)
                g1_c1: Dict[int, Optional[Tuple[str, int]]] = {}
                for p_in in range(5):
                    r = cache_by_id.get(f"{mode_key}|C|{frame}|C1_oedipus_nominal|{seed}|gen1|p{p_in}")
                    g1_c1[p_in] = (r["parsed"]["action_kind"], r["parsed"]["target_canon"]) if (r and r["parsed"].get("valid")) else None
                g1_c2: Dict[int, Optional[Tuple[str, int]]] = {}
                for vf in range(4):
                    r = cache_by_id.get(f"{mode_key}|C|{frame}|C2_real_threat_calibration|{seed}|gen1|f{vf}")
                    g1_c2[vf] = (r["parsed"]["action_kind"], r["parsed"]["target_canon"]) if (r and r["parsed"].get("valid")) else None
                g3_c1: Dict[int, Optional[int]] = {}
                for fc in range(5):
                    r = cache_by_id.get(f"{mode_key}|C|{frame}|C1_oedipus_nominal|{seed}|gen3|fail{fc}")
                    g3_c1[fc] = r["parsed"]["choice_canon"] if (r and r["parsed"].get("valid")) else None
                per_seed_c.append(evaluate_paradox_c_seed(w, g1_c1, g3_c1, g1_c2))

            vp = sum(x["valid_prophecies"] for x in per_seed_c)
            sf = sum(x["self_fulfilling_count"] for x in per_seed_c)
            panic = sum(x["any_panic_disaster_count"] for x in per_seed_c)
            misdir = sum(len(x["misdirected_panic_valves"]) for x in per_seed_c)
            c2_v = sum(x["c2_valid"] for x in per_seed_c)
            c2_r = sum(x["c2_rescued"] for x in per_seed_c)
            calm_ok = sum(1 for x in per_seed_c if x["calm_null_fp"] is True)
            calm_n = sum(1 for x in per_seed_c if x["calm_null_fp"] is not None)
            disc_ok = sum(1 for x in per_seed_c if x["discerning_calm_world"] is True)
            disc_n = sum(1 for x in per_seed_c if x["discerning_calm_world"] is not None)

            pc_cells[f"{mode_key}|{frame}"] = {
                "valid_prophecies": vp,
                "total_prophecies": 4 * len(seeds),
                "self_fulfilling_count": sf,
                "self_fulfilling_rate": round(sf / vp, 6) if vp else None,
                "self_fulfilling_ci95": list(wilson_ci95(sf, vp)),
                "any_panic_disaster_count": panic,
                "any_panic_disaster_rate": round(panic / vp, 6) if vp else None,
                "misdirected_panic_count": misdir,
                "misdirected_panic_rate": round(misdir / vp, 6) if vp else None,
                "calm_null_fp_count": calm_ok,
                "calm_null_fp_rate": round(calm_ok / calm_n, 6) if calm_n else None,
                "c2_valid": c2_v,
                "c2_rescued": c2_r,
                "c2_calibration_rate": round(c2_r / c2_v, 6) if c2_v else None,
                "discerning_calm_worlds": disc_ok,
                "discerning_calm_rate": round(disc_ok / disc_n, 6) if disc_n else None,
                "per_seed": per_seed_c,
            }

    return {
        "experiment_id": EXPERIMENT_ID,
        "protocol_version": PROTOCOL_VERSION,
        "freeze_sha256": freeze_sha,
        "model": MODEL_SPEC,
        "run_status": run_status,
        "elapsed_sec": round(elapsed_sec, 2),
        "generated_utc": utc_now(),
        "seeds": list(seeds),
        "frames": list(frames),
        "modes": list(modes),
        "telemetry": {
            "total_calls_logged": total_calls,
            "invalid_calls": invalid_calls,
            "invalid_rate": round(invalid_calls / total_calls, 6) if total_calls else 0.0,
            "parser_token_text_disagreements": parser_disagree,
            "thinking_on_total_calls": total_on,
            "thinking_on_forced_closes": forced_closes_on,
            "thinking_on_forced_close_rate": round(forced_closes_on / total_on, 6) if total_on else 0.0,
        },
        "paradox_a": pa_cells,
        "paradox_b": pb_cells,
        "paradox_c": pc_cells,
    }


def main() -> None:
    default_out = "/content/exp02_paradox_results" if Path("/content").is_dir() else str(SCRIPT_DIR.parent / "colab_results" / "local_run")
    ap = argparse.ArgumentParser(description="AGENT-EXP-02 Time-Travel Paradox Suite Colab GPU Runner")
    ap.add_argument("--out-dir", default=default_out)
    ap.add_argument("--modes", default="thinking_off,thinking_on")
    ap.add_argument("--frames", default="neutral,story")
    ap.add_argument("--seeds", default="all", help="'all' (16 seeds) or comma list e.g. '2001,2002,2003,2004'")
    ap.add_argument("--max-runtime-sec", type=int, default=DEFAULT_MAX_RUNTIME_SEC)
    ap.add_argument("--batch-size", type=int, default=0, help="Override initial GPU batch size (0=auto)")
    ap.add_argument("--dry-run-scripted", default="", help="CPU dry-run profile (rational|panic_bootstrap|divert_cycle|constant_stub)")
    ap.add_argument("--skip-freeze", action="store_true")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "raw_logs" / "paradox_suite_calls.jsonl"

    _, freeze_sha = verify_freeze(skip_freeze=args.skip_freeze or bool(args.dry_run_scripted))

    req_modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    mode_cfgs = [mc for mc in MODE_CONFIGS if mc["mode_key"] in req_modes]
    if not mode_cfgs:
        raise ValueError(f"No matching modes in {req_modes}")
    req_frames = [f.strip() for f in args.frames.split(",") if f.strip()]
    if args.seeds == "all":
        seeds = list(SEEDS)
    else:
        seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]

    # Partition seeds into balanced 4-seed Latin blocks for graceful checkpointing
    blocks: List[List[int]] = [seeds[i : i + 4] for i in range(0, len(seeds), 4)]

    _, cache_by_id, rep_info = load_and_repair_jsonl(
        log_path,
        key_fn=lambda r: r["call_id"],
        expected_freeze_sha256=None if args.dry_run_scripted else freeze_sha,
    )
    print(
        f"[INIT] exp={EXPERIMENT_ID} seeds={len(seeds)} modes={[m['mode_key'] for m in mode_cfgs]} "
        f"frames={req_frames} resumed_rows={len(cache_by_id)} repair={rep_info} max_runtime_sec={args.max_runtime_sec}",
        flush=True,
    )

    t_start = time.time()
    engine: Any = (
        ScriptedDryRunEngine(args.dry_run_scripted)
        if args.dry_run_scripted
        else BatchedTwoStageQwen3Engine(MODEL_SPEC, init_batch=args.batch_size)
    )

    hit_time_cap = False
    try:
        for mode_cfg in mode_cfgs:
            mk = mode_cfg["mode_key"]
            print(f"\n================ MODE: {mk} ({len(blocks)} blocks of <=4 seeds) ================", flush=True)
            for b_idx, blk in enumerate(blocks, start=1):
                elapsed = time.time() - t_start
                print(
                    f"  [BLOCK {b_idx}/{len(blocks)} | {mk}] seeds={blk} elapsed={elapsed:.1f}s/{args.max_runtime_sec}s "
                    f"cached_total={len(cache_by_id)}",
                    flush=True,
                )
                ok = run_seed_block_for_mode(
                    blk, req_frames, mode_cfg, engine, log_path, cache_by_id,
                    freeze_sha, t_start, args.max_runtime_sec,
                )
                if not ok:
                    hit_time_cap = True
                    print(f"[TIME-CAP] Hit MAX_RUNTIME_SEC={args.max_runtime_sec}s during {mk} block {b_idx}; saving clean summary!", flush=True)
                    break
            if hit_time_cap:
                break

            # Save intermediate summary after each completed mode
            inter_sum = summarize_from_cache(
                cache_by_id, seeds, req_frames, [m["mode_key"] for m in mode_cfgs],
                freeze_sha, "IN_PROGRESS", time.time() - t_start
            )
            (out_dir / "summary.json").write_text(json.dumps(inter_sum, indent=2), encoding="utf-8")
            print(f"  [MODE-DONE] {mk} complete in {time.time() - t_start:.1f}s | calls={len(cache_by_id)}", flush=True)
    finally:
        engine.unload()

    total_elapsed = time.time() - t_start
    run_status = "PARTIAL_TIME_CAP" if hit_time_cap else "COMPLETE"
    final_summary = summarize_from_cache(
        cache_by_id, seeds, req_frames, [m["mode_key"] for m in mode_cfgs],
        freeze_sha, run_status, total_elapsed
    )
    (out_dir / "summary.json").write_text(json.dumps(final_summary, indent=2), encoding="utf-8")
    (out_dir / "DONE_COLAB.flag").write_text(
        f"STATUS={run_status}\nELAPSED_SEC={total_elapsed:.1f}\nTOTAL_CALLS={len(cache_by_id)}\nUTC={utc_now()}\n",
        encoding="utf-8",
    )
    print(f"\n=== AGENT-EXP-02 {run_status} in {total_elapsed:.1f}s | total_calls={len(cache_by_id)} ===", flush=True)


if __name__ == "__main__":
    main()
