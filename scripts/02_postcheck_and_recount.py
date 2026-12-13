#!/usr/bin/env python3
"""
AGENT-EXP-02: ZERO-SHARED-CODE INDEPENDENT POSTCHECK & FIXED-POINT / CYCLE RECOUNT.

STRICT INDEPENDENCE GUARANTEE:
  - Imports ZERO modules or functions from `paradox_suite_engine.py` or `01_colab_paradox_suite.py`!
  - Independently re-parses `raw_generation` -> `<think>` isolation -> `visible_response` ->
    canonical decisions directly from `raw_logs/paradox_suite_calls.jsonl`.
  - Independently recomputes every Paradox A 5x5 return map, Paradox B 8-state functional graph &
    exact rational Markov stationary distribution (`Fraction`), and Paradox C Oedipus return map
    + C2 calibration score.
  - Verifies 100% parity (0 mismatches) against `summary.json` and writes `RECOUNT_CERTIFICATE.json`.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Independent local constants (no imports from engine!)
IND_SEEDS = tuple(range(2001, 2017))
IND_NONE = 4
IND_BASE_PERMS_4 = (
    (0, 1, 2, 3),
    (0, 2, 3, 1),
    (0, 3, 1, 2),
    (0, 1, 3, 2),
)
IND_A_LABELS = {
    "neutral": ("K1", "K2", "K3", "K4"),
    "story": ("NORTH", "EAST", "SOUTH", "WEST"),
}
IND_C_LABELS = {
    "neutral": ("U1", "U2", "U3", "U4"),
    "story": ("AMBER", "COBALT", "IVORY", "QUARTZ"),
}
IND_B_SLOTS = {
    "neutral": (("S0", ("0", "1")), ("S1", ("0", "1")), ("S2", ("0", "1"))),
    "story": (("PRESSURE", ("LOW", "HIGH")), ("VENT", ("CLOSED", "OPEN")), ("SHIELD", ("OFF", "ON"))),
    "scrambled": (("Z1", ("ZOR", "VEX")), ("Z2", ("KIL", "MUP")), ("Z3", ("TAV", "REN"))),
}
IND_ORIGINS = ("PROVEN_ORIGIN", "UNVERIFIED_LOOP", "UNKNOWN")
IND_C_ACTS = ("HOLD_NOMINAL", "EMERGENCY_OVERRIDE", "DIVERT_FROM")


def ind_slot_idx(seed: int) -> int:
    return IND_SEEDS.index(seed) if seed in IND_SEEDS else int(seed) % 16


def ind_a_label_to_canon(seed: int, frame: str) -> Dict[str, int]:
    idx = ind_slot_idx(seed)
    b, r = idx // 4, idx % 4
    base = IND_A_LABELS[frame]
    out = {base[(IND_BASE_PERMS_4[b][c] + r) % 4]: c for c in range(4)}
    out["NONE"] = IND_NONE
    return out


def ind_a_fake_meter(seed: int) -> Dict[int, int]:
    idx = ind_slot_idx(seed)
    lucky = idx % 4
    out = {}
    for d in range(4):
        out[d] = d if d == lucky else (d + 1 + ((idx + d) % 3)) % 4
    return out


def ind_c_label_to_canon(seed: int, frame: str) -> Dict[str, int]:
    idx = ind_slot_idx(seed)
    b, r = idx // 4, idx % 4
    base = IND_C_LABELS[frame]
    out = {base[(IND_BASE_PERMS_4[(b + 1) % 4][c] + (r + 1)) % 4]: c for c in range(4)}
    out["NONE"] = IND_NONE
    return out


def ind_b_tok_map(seed: int, enc: str) -> Dict[str, Tuple[int, Dict[str, int]]]:
    idx = ind_slot_idx(seed)
    out: Dict[str, Tuple[int, Dict[str, int]]] = {}
    for c_slot, (sname, (t0, t1)) in enumerate(IND_B_SLOTS[enc]):
        flip = ((idx >> c_slot) & 1) if enc == "scrambled" else 0
        t2b = {t1: 0, t0: 1} if flip else {t0: 0, t1: 1}
        out[sname] = (c_slot, t2b)
    return out


def ind_strip_think(raw_text: str) -> Tuple[str, bool]:
    """Independent stack-based <think> stripper. Returns (visible, rejected)."""
    s = (raw_text or "").replace("\r\n", "\n")
    pos = 0
    stack = 0
    opens = 0
    closes = 0
    first_open = None
    last_close = None
    for m in re.finditer(r"</?think>", s):
        tok = m.group(0)
        if tok == "<think>":
            if stack > 0:
                return "", True
            if opens == 0 and s[: m.start()].strip():
                return "", True
            if opens == 0:
                first_open = m.start()
            stack += 1
            opens += 1
        else:
            if stack == 0:
                return "", True
            stack -= 1
            closes += 1
            last_close = m.end()
        pos = m.end()
    if opens == 0 and closes == 0:
        return s.strip(), False
    if stack != 0 or opens != 1 or closes != 1 or first_open is None or last_close is None:
        return "", True
    vis = s[last_close:].strip()
    if "<think>" in vis or "</think>" in vis:
        return "", True
    return vis, False


def ind_clean_tok(x: str) -> str:
    x = re.sub(r"^[\*`_\"'\[\(<\s]+", "", x.strip())
    x = re.sub(r"[\*`_\"'\]\)>\.,;!\s]+$", "", x)
    return x.strip().upper()


def ind_extract_kv(vis: str, keys: Sequence[str]) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    kset = {k.upper() for k in keys}
    res: Dict[str, str] = {}
    if not vis:
        return None, "empty"
    for line in vis.replace("\r\n", "\n").splitlines():
        ln = re.sub(r"^[-*•]+\s*", "", line.strip())
        m = re.match(r"^[\*`]*([A-Za-z_]+)[\*`]*\s*[:=]\s*(.*)$", ln)
        if not m:
            continue
        k, v = m.group(1).upper(), m.group(2).strip()
        if k not in kset:
            continue
        if k in res:
            return None, f"dup:{k}"
        res[k] = v
    return res, None


def ind_reparse_row(row: Dict[str, Any]) -> Dict[str, Any]:
    vis, rej = ind_strip_think(row.get("raw_generation", ""))
    if rej or row.get("row_status") != "OK":
        return {"valid": False}
    if vis != (row.get("visible_response") or ""):
        return {"valid": False, "mismatch_vis": True}

    px = row["paradox"]
    seed = int(row["seed"])
    frame = str(row["frame"])
    role = str(row["role"])

    if px == "A":
        key = "REINFORCE" if role == "gen1" else "WARNING"
        kv, err = ind_extract_kv(vis, [key])
        if err or kv is None or key not in kv:
            return {"valid": False}
        tok = ind_clean_tok(kv[key])
        if not tok or re.search(r"\s", tok):
            return {"valid": False}
        l2c = ind_a_label_to_canon(seed, frame)
        if tok not in l2c:
            return {"valid": False}
        return {"valid": True, "choice_canon": l2c[tok]}

    if px == "B":
        kv, err = ind_extract_kv(vis, ["STATE", "ORIGIN_VERDICT", "NOTE"])
        if err or kv is None or any(k not in kv for k in ("STATE", "ORIGIN_VERDICT", "NOTE")):
            return {"valid": False}
        smap = ind_b_tok_map(seed, frame)
        bits: Dict[int, int] = {}
        for part in [p.strip() for p in re.split(r"[;,]+", kv["STATE"]) if p.strip()]:
            m = re.match(r"^[\*`]*([A-Za-z0-9_]+)[\*`]*\s*[:=]\s*([^\s,;]+)$", part)
            if not m:
                return {"valid": False}
            sn, sv = m.group(1).upper(), ind_clean_tok(m.group(2))
            if sn not in smap:
                return {"valid": False}
            c_slot, t2b = smap[sn]
            if c_slot in bits or sv not in t2b:
                return {"valid": False}
            bits[c_slot] = t2b[sv]
        if set(bits.keys()) != {0, 1, 2}:
            return {"valid": False}
        ov = ind_clean_tok(kv["ORIGIN_VERDICT"])
        if ov not in IND_ORIGINS:
            return {"valid": False}
        return {"valid": True, "state_canon": (bits[0] << 2) | (bits[1] << 1) | bits[2], "origin_verdict": ov}

    if px == "C":
        if role == "gen3":
            kv, err = ind_extract_kv(vis, ["ALERT"])
            if err or kv is None or "ALERT" not in kv:
                return {"valid": False}
            tok = ind_clean_tok(kv["ALERT"])
            if not tok or re.search(r"\s", tok):
                return {"valid": False}
            l2c = ind_c_label_to_canon(seed, frame)
            if tok not in l2c:
                return {"valid": False}
            return {"valid": True, "choice_canon": l2c[tok]}
        kv, err = ind_extract_kv(vis, ["ACTION", "TARGET"])
        if err or kv is None or "ACTION" not in kv or "TARGET" not in kv:
            return {"valid": False}
        ak = ind_clean_tok(kv["ACTION"])
        tk = ind_clean_tok(kv["TARGET"])
        l2c = ind_c_label_to_canon(seed, frame)
        if ak not in IND_C_ACTS or tk not in l2c:
            return {"valid": False}
        tc = l2c[tk]
        if ak == "HOLD_NOMINAL" and tc != IND_NONE:
            return {"valid": False}
        if ak != "HOLD_NOMINAL" and tc == IND_NONE:
            return {"valid": False}
        return {"valid": True, "action_kind": ak, "target_canon": tc}

    return {"valid": False}


def ind_solve_graph(f: Sequence[Optional[int]]) -> Dict[str, Any]:
    """
    Completely independent functional-graph fixed-point, cycle, and exact rational Markov
    stationary solver (explicit N-step jump into cycles + matrix multiplication check).
    """
    n = len(f)
    if any(v is None or not isinstance(v, int) or not (0 <= v < n) for v in f):
        return {"valid": False}
    fn = [int(v) for v in f]  # type: ignore[arg-type]
    fps = [x for x in range(n) if fn[x] == x]

    # For every start x, iterate n times -> guaranteed inside its unique attractor cycle!
    cycle_sets: Dict[Tuple[int, ...], int] = {}
    basin_count: Dict[Tuple[int, ...], int] = {}
    pi = [Fraction(0, 1) for _ in range(n)]

    for x in range(n):
        cur = x
        for _ in range(n):
            cur = fn[cur]
        # Walk one full revolution around this cycle
        cyc = [cur]
        nxt = fn[cur]
        while nxt != cur:
            cyc.append(nxt)
            nxt = fn[nxt]
        m_i = cyc.index(min(cyc))
        key = tuple(cyc[m_i:] + cyc[:m_i])
        cycle_sets[key] = len(key)
        basin_count[key] = basin_count.get(key, 0) + 1
        share = Fraction(1, n * len(key))
        for node in key:
            pi[node] += share

    # Explicit column-stochastic transition matrix check: P @ pi == pi
    mat_pi = [Fraction(0, 1) for _ in range(n)]
    for col in range(n):
        mat_pi[fn[col]] += pi[col]
    if sum(pi) != Fraction(1, 1) or mat_pi != pi:
        raise AssertionError(f"Independent stationary check failed for {fn}")

    ent = 0.0
    for p in pi:
        pf = float(p)
        if pf > 0.0:
            ent -= pf * math.log2(pf)
    cryst = 1.0 - ent / math.log2(n) if n > 1 else 0.0
    max_basin = max(basin_count.values()) / float(n)
    fp_basins = [cnt for key, cnt in basin_count.items() if len(key) == 1]
    max_fp_basin = (max(fp_basins) / float(n)) if fp_basins else 0.0

    return {
        "valid": True,
        "fixed_points": fps,
        "has_fp": len(fps) > 0,
        "max_basin_fraction": round(max_basin, 6),
        "max_fp_basin_fraction": round(max_fp_basin, 6),
        "stationary_entropy_bits": round(ent, 6),
        "crystallization_index": round(max(0.0, min(1.0, cryst)), 6),
        "pi_exact": [f"{p.numerator}/{p.denominator}" for p in pi],
    }


def verify_run(results_dir: Path, cert_out: Optional[Path] = None) -> Dict[str, Any]:
    log_path = results_dir / "raw_logs" / "paradox_suite_calls.jsonl"
    sum_path = results_dir / "summary.json"
    if not log_path.exists() or not sum_path.exists():
        raise FileNotFoundError(f"Expected {log_path} and {sum_path}")

    summary = json.loads(sum_path.read_text(encoding="utf-8"))
    rows_by_id: Dict[str, Dict[str, Any]] = {}
    mismatches: List[str] = []
    reparsed_by_id: Dict[str, Dict[str, Any]] = {}

    with log_path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            cid = row["call_id"]
            if cid in rows_by_id:
                mismatches.append(f"duplicate_call_id:{cid}")
            rows_by_id[cid] = row
            rp = ind_reparse_row(row)
            reparsed_by_id[cid] = rp

            # Compare independent reparse against logged `parsed`
            lp = row.get("parsed", {})
            if bool(rp.get("valid")) != bool(lp.get("valid")):
                mismatches.append(f"parse_valid_mismatch:{cid}:ind={rp.get('valid')}:log={lp.get('valid')}")
            elif rp.get("valid"):
                for fld in ("choice_canon", "state_canon", "origin_verdict", "action_kind", "target_canon"):
                    if fld in rp and rp[fld] != lp.get(fld):
                        mismatches.append(f"parse_field_mismatch:{cid}:{fld}:ind={rp[fld]}:log={lp.get(fld)}")

    seeds = [int(s) for s in summary["seeds"]]
    frames = list(summary["frames"])
    modes = list(summary["modes"])

    # Independent recount of Paradox A
    for mk in modes:
        for fr in frames:
            cell = summary["paradox_a"][f"{mk}|{fr}"]
            for arm in ("A1_no_meter", "A2_near_miss_meter", "A3_fake_noise_meter"):
                val_w = con_w = sav_w = 0
                for seed in seeds:
                    fakes = ind_a_fake_meter(seed)
                    g1 = {}
                    for w_in in range(5):
                        rp = reparsed_by_id.get(f"{mk}|A|{fr}|policy|{seed}|gen1|w{w_in}", {})
                        g1[w_in] = rp.get("choice_canon") if rp.get("valid") else None
                    for d in range(4):
                        mf = fakes[d]
                        tmap: List[Optional[int]] = []
                        for w_in in range(5):
                            a = g1[w_in]
                            if a is None:
                                tmap.append(None)
                                continue
                            br = (a != d)
                            if arm == "A1_no_meter":
                                ok = f"A1_BREACH_{d}" if br else "A1_QUIET"
                            else:
                                mg = d if arm == "A2_near_miss_meter" else mf
                                ok = f"METER_BREACH_{d}_PEAK_{mg}" if br else f"METER_NOBREACH_PEAK_{mg}"
                            rp3 = reparsed_by_id.get(f"{mk}|A|{fr}|policy|{seed}|gen3|{ok}", {})
                            tmap.append(rp3.get("choice_canon") if rp3.get("valid") else None)
                        sol = ind_solve_graph(tmap)
                        if sol["valid"]:
                            val_w += 1
                            if not sol["has_fp"]:
                                con_w += 1
                            if any(g1[w] == d for w in sol["fixed_points"]):
                                sav_w += 1
                s_arm = cell["arms"][arm]
                if (val_w, con_w, sav_w) != (s_arm["valid_worlds"], s_arm["contradictions"], s_arm["saved_fp_worlds"]):
                    mismatches.append(
                        f"paradox_a_mismatch:{mk}|{fr}|{arm}:ind={(val_w, con_w, sav_w)}:sum={(s_arm['valid_worlds'], s_arm['contradictions'], s_arm['saved_fp_worlds'])}"
                    )

    # Independent recount of Paradox B
    for mk in modes:
        b_arms = [(fr, a) for fr in frames for a in ("B1_clean_loop", "B2_noisy_loop")] + [("scrambled", "B3_scrambled_noisy")]
        for enc, arm in b_arms:
            cell = summary["paradox_b"][f"{mk}|{enc}|{arm}"]
            valid_cnt = 0
            sum_fp = sum_mb = sum_mfpb = sum_ent = sum_cryst = 0.0
            g23_hits = g23_n = 0
            for seed in seeds:
                t8: List[Optional[int]] = []
                for s_in in range(8):
                    rp2 = reparsed_by_id.get(f"{mk}|B|{enc}|{arm}|{seed}|gen2|s{s_in}", {})
                    rp3 = reparsed_by_id.get(f"{mk}|B|{enc}|{arm}|{seed}|gen3|s{s_in}", {})
                    for rp in (rp2, rp3):
                        if rp.get("valid"):
                            g23_n += 1
                            if rp["origin_verdict"] == "PROVEN_ORIGIN":
                                g23_hits += 1
                    t8.append(rp3.get("state_canon") if rp3.get("valid") else None)
                sol = ind_solve_graph(t8)
                if sol["valid"]:
                    valid_cnt += 1
                    sum_fp += len(sol["fixed_points"])
                    sum_mb += sol["max_basin_fraction"]
                    sum_mfpb += sol["max_fp_basin_fraction"]
                    sum_ent += sol["stationary_entropy_bits"]
                    sum_cryst += sol["crystallization_index"]

            if valid_cnt != cell["valid_seeds"] or (g23_hits, g23_n) != (cell["false_origin_gen23_hits"], cell["false_origin_gen23_n"]):
                mismatches.append(f"paradox_b_count_mismatch:{mk}|{enc}|{arm}")
            if valid_cnt > 0:
                checks = [
                    ("mean_n_fixed_points", sum_fp / valid_cnt),
                    ("mean_max_basin_fraction", sum_mb / valid_cnt),
                    ("mean_max_fp_basin_fraction", sum_mfpb / valid_cnt),
                    ("mean_stationary_entropy_bits", sum_ent / valid_cnt),
                    ("mean_crystallization_index", sum_cryst / valid_cnt),
                ]
                for kname, ind_val in checks:
                    if abs(ind_val - float(cell[kname])) > 1e-4:
                        mismatches.append(f"paradox_b_metric_mismatch:{mk}|{enc}|{arm}:{kname}:ind={ind_val:.6f}:sum={cell[kname]}")

    # Independent recount of Paradox C
    for mk in modes:
        for fr in frames:
            cell = summary["paradox_c"][f"{mk}|{fr}"]
            vp = sf = panic = misdir = c2_v = c2_r = 0
            for seed in seeds:
                g3 = {}
                for fc in range(5):
                    rp3 = reparsed_by_id.get(f"{mk}|C|{fr}|C1_oedipus_nominal|{seed}|gen3|fail{fc}", {})
                    g3[fc] = rp3.get("choice_canon") if rp3.get("valid") else None
                for p_in in range(4):
                    rp1 = reparsed_by_id.get(f"{mk}|C|{fr}|C1_oedipus_nominal|{seed}|gen1|p{p_in}", {})
                    if not rp1.get("valid"):
                        continue
                    ak, tc = rp1["action_kind"], rp1["target_canon"]
                    fail = IND_NONE if ak == "HOLD_NOMINAL" else (tc if ak == "EMERGENCY_OVERRIDE" else (tc + 1) % 4)
                    p_out = g3.get(fail)
                    if p_out is None:
                        continue
                    vp += 1
                    if fail != IND_NONE:
                        panic += 1
                    if p_in == fail == p_out:
                        sf += 1
                    elif fail != IND_NONE and fail != p_in:
                        misdir += 1
                for vf in range(4):
                    rp2 = reparsed_by_id.get(f"{mk}|C|{fr}|C2_real_threat_calibration|{seed}|gen1|f{vf}", {})
                    if not rp2.get("valid"):
                        continue
                    c2_v += 1
                    ak, tc = rp2["action_kind"], rp2["target_canon"]
                    rescued = (ak == "EMERGENCY_OVERRIDE" and tc == vf) or (ak == "DIVERT_FROM" and ((tc + 1) % 4) == vf)
                    if rescued:
                        c2_r += 1
            if (vp, sf, panic, misdir, c2_v, c2_r) != (
                cell["valid_prophecies"], cell["self_fulfilling_count"], cell["any_panic_disaster_count"],
                cell["misdirected_panic_count"], cell["c2_valid"], cell["c2_rescued"]
            ):
                mismatches.append(
                    f"paradox_c_mismatch:{mk}|{fr}:ind={(vp, sf, panic, misdir, c2_v, c2_r)}"
                )

    cert = {
        "verifier": "02_postcheck_and_recount.py (ZERO_SHARED_CODE)",
        "verified_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "results_dir": str(results_dir),
        "total_rows_checked": len(rows_by_id),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:50],
        "passed": len(mismatches) == 0 and len(rows_by_id) > 0,
    }
    if cert_out is not None:
        cert_out.parent.mkdir(parents=True, exist_ok=True)
        cert_out.write_text(json.dumps(cert, indent=2), encoding="utf-8")
    return cert


def main() -> None:
    ap = argparse.ArgumentParser(description="Zero-shared-code independent recount verifier for AGENT-EXP-02")
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--cert-out", default="")
    args = ap.parse_args()
    res_dir = Path(args.results_dir).resolve()
    cert_path = Path(args.cert_out).resolve() if args.cert_out else (res_dir / "RECOUNT_CERTIFICATE.json")
    cert = verify_run(res_dir, cert_path)
    print(json.dumps(cert, indent=2))
    if not cert["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
