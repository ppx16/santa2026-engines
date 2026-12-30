"""Exact referee + per-puzzle-best merge over every `id,program` CSV under given roots.

Usage: python src/merge.py --puzzles data/puzzles.csv --out merged.csv ROOT [ROOT ...]
Works locally and inside a Kaggle notebook (ROOT=/kaggle/input).
"""
import argparse, csv, json, sys
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(1 << 30)
SKIP = {"puzzles.csv", "practice_puzzles.csv", "sample_submission.csv"}


def load_puzzles(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {r["id"]: (json.loads(r["starting_values"]), json.loads(r["targets"]),
                          int(r["value_limit"]), int(r["registers"])) for r in csv.DictReader(f)}


def replay(p, prog):
    """Return program length if valid under the official rules, else None."""
    starts, targets, L, R = p
    if not isinstance(prog, list) or len(prog) > 4096:
        return None
    regs = list(starts) + [None] * (R - len(starts))
    need = set(targets) - set(starts)
    for ins in prog:
        if not (isinstance(ins, list) and len(ins) == 4):
            return None
        op, i, j, d = ins
        for r in (i, j, d):
            if type(r) is not int or not 0 <= r < R:
                return None
        a, b = regs[i], regs[j]
        if a is None or b is None:
            return None
        if op == "+": v = a + b
        elif op == "-": v = a - b
        elif op == "*": v = a * b
        elif op == "/":
            if b == 0 or a % b: return None
            v = a // b
        else:
            return None
        if not 1 <= v <= L:
            return None
        regs[d] = v
        need.discard(v)
    return None if need else len(prog)


def read_bank(path, stats=None):
    """{id: program} from an `id,program` CSV, None if the header is not exactly id,program.
    stats (a Counter, optional) receives bad_header / bad_row / json_fail counts instead of losing them silently."""
    stats = Counter() if stats is None else stats
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.reader(f)
        if next(rd, None) != ["id", "program"]:
            stats["bad_header"] += 1
            return None
        out = {}
        for row in rd:
            if len(row) != 2:
                stats["bad_row"] += 1; continue
            try: out[row[0]] = json.loads(row[1])
            except (ValueError, RecursionError): stats["json_fail"] += 1
        return out


def values_of(p, prog):
    """frozenset of the values a program writes that are not starting values (its value set); None if replay fails.
    Two programs with the same value set are the same structure up to scheduling / register naming."""
    if replay(p, prog) is None:
        return None
    st, _, _, R = p
    regs = list(st) + [None] * (R - len(st)); out = set()
    for op, i, j, d in prog:
        a, b = regs[i], regs[j]
        v = a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a // b
        regs[d] = v; out.add(v)
    return frozenset(out - set(st))


def jaccard(a, b):
    """value-set Jaccard similarity (1.0 for two empty sets)"""
    return len(a & b) / len(a | b) if (a or b) else 1.0


POOL_K, POOL_SLACK, POOL_SHORT = 24, 8, 4


def diverse_pool(p, progs, k=POOL_K, slack=POOL_SLACK, n_short=POOL_SHORT):
    """Top-k diverse pool for one puzzle: every program re-checked by replay(); programs longer than best + slack dropped;
    one program per distinct value set (the shortest, ties by JSON text); then the n_short shortest value sets, then greedy
    max-min value-set Jaccard distance to the programs already chosen (ties: shorter, then JSON text). Deterministic.
    -> list of programs, the best (shortest) first."""
    by_vs = {}
    for prog in progs:
        vs = values_of(p, prog)
        if vs is None:
            continue
        key = (len(prog), json.dumps(prog, separators=(",", ":")))
        if vs not in by_vs or key < by_vs[vs][0]:
            by_vs[vs] = (key, prog)
    if not by_vs:
        return []
    cands = sorted(((key, vs, prog) for vs, (key, prog) in by_vs.items()), key=lambda c: c[0])
    lim = cands[0][0][0] + slack
    cands = [c for c in cands if c[0][0] <= lim]
    chosen = cands[:max(1, min(n_short, k))]; rest = cands[len(chosen):]
    mind = [min(1 - jaccard(c[1], s[1]) for s in chosen) for c in rest]
    while rest and len(chosen) < k:
        i = min(range(len(rest)), key=lambda j: (-mind[j], rest[j][0]))
        c = rest.pop(i); mind.pop(i); chosen.append(c)
        mind = [min(m, 1 - jaccard(r[1], c[1])) for m, r in zip(mind, rest)]
    return [c[2] for c in chosen]


def pool_diversity(puz, pool, best=None):
    """Audit a pool {id: [programs]} against best {id: program} (default: pool[id][0]). Per puzzle: size, replay pass
    rate, value-set Jaccard of best vs each alternative (median / max), the mean pairwise Jaccard, and the Jaccard of the
    pool's own #1 vs its #2-#8 (median; the EDA's homogeneity number, 0.86 on the 2026-12-26 pool). -> (rows, summary)"""
    import statistics as stt
    rows = {}
    for k, progs in pool.items():
        if k not in puz or not progs:
            continue
        p = puz[k]; ref = best[k] if best and k in best else progs[0]
        vref = values_of(p, ref); vs = [values_of(p, q) for q in progs]; ok = [v for v in vs if v is not None]
        alt = [jaccard(vref, v) for v, q in zip(vs, progs) if v is not None and q != ref] if vref is not None else []
        pair = [jaccard(ok[i], ok[j]) for i in range(len(ok)) for j in range(i + 1, len(ok))]
        top = [jaccard(vs[0], v) for v in vs[1:8] if v is not None] if vs and vs[0] is not None else []
        lens = [len(q) for q, v in zip(progs, vs) if v is not None]
        rows[k] = dict(n=len(progs), replay_ok=len(ok), distinct_vs=len(set(ok)),
                       jac_best_median=stt.median(alt) if alt else None, jac_best_max=max(alt) if alt else None,
                       jac_pair_mean=sum(pair) / len(pair) if pair else None,
                       jac_1_vs_2to8=stt.median(top) if top else None, len1_minus_best=len(progs[0]) - len(ref),
                       len_best=len(ref), len_spread=(max(lens) - min(lens)) if lens else None)
    med = lambda f: stt.median([r[f] for r in rows.values() if r[f] is not None]) if any(r[f] is not None for r in rows.values()) else None
    n = sum(r["n"] for r in rows.values())
    summary = dict(puzzles=len(rows), programs=n, replay_pass_rate=(sum(r["replay_ok"] for r in rows.values()) / n) if n else None,
                   median_pool_size=med("n"), median_distinct_vs=med("distinct_vs"), median_jac_best=med("jac_best_median"),
                   median_jac_pair=med("jac_pair_mean"), median_jac_1_vs_2to8=med("jac_1_vs_2to8"),
                   median_len_spread=med("len_spread"), max_len1_minus_best=max((r["len1_minus_best"] for r in rows.values()), default=None))
    return rows, summary


def write_pool(pool, puz, out):
    """atomic gzip JSON {id: [programs]}; every program is replayed once more here and a rejected one is dropped"""
    import gzip, os
    tmp = f"{out}.tmp{os.getpid()}"; clean = {}
    for k in puz:
        clean[k] = [q for q in pool.get(k, []) if replay(puz[k], q) is not None]
    with gzip.open(tmp, "wt") as f:
        json.dump(clean, f, separators=(",", ":"))
    os.replace(tmp, out)
    return clean


def read_pool(path):
    """{id: [programs]} from pool.json(.gz); {} when the file is missing"""
    import gzip
    if not path or not Path(path).exists():
        return {}
    with (gzip.open(path, "rt") if str(path).endswith(".gz") else open(path)) as f:
        return {k: list(v) for k, v in json.load(f).items()}


def merge(puz, roots, verbose=True, stats=None, pool=None, pool_slack=POOL_SLACK):
    """Per-puzzle shortest replay-valid program over every bank under roots. Always prints one MERGE STATS line
    (files skipped by name, unreadable, bad header, empty; rows malformed / JSON failures; programs the referee rejects).
    pool (a dict, optional) receives {id: {json: program}} of every distinct replay-valid program within pool_slack of the
    running best, pruned as the best improves (input for diverse_pool). best / src are unchanged by it."""
    stats = Counter() if stats is None else stats
    examples = defaultdict(list)                     # stats key -> first few paths, printed with the summary
    best, src = {}, {}
    for root in roots:
        paths = [Path(root)] if Path(root).is_file() else sorted(Path(root).rglob("*.csv"))   # a file root is read itself
        for path in paths:
            stats["files"] += 1
            if path.name in SKIP:
                stats["skipped_name"] += 1; continue
            hdr = stats["bad_header"]
            try: bank = read_bank(path, stats)
            except Exception as e:
                bank = None; stats["read_error"] += 1; examples["read_error"].append(f"{path.name}:{type(e).__name__}")
            if bank is None:
                if stats["bad_header"] > hdr: examples["bad_header"].append(path.name)
                continue
            if not bank:
                stats["empty"] += 1; continue
            stats["banks"] += 1
            ok = tot = won = bad = 0
            for pid, p in puz.items():
                prog = bank.get(pid)
                if prog is None:
                    continue
                n = replay(p, prog)
                if n is None:
                    bad += 1; continue
                ok += 1; tot += n
                if pid not in best or n < len(best[pid]):
                    best[pid], src[pid] = prog, str(path); won += 1
                if pool is not None:
                    bucket = pool.setdefault(pid, {}); lim = len(best[pid]) + pool_slack
                    if n <= lim:
                        bucket.setdefault(json.dumps(prog, separators=(",", ":")), prog)
                        if len(bucket) > 64:           # prune what fell out of the window (cheap, rare)
                            for key in [x for x, q in bucket.items() if len(q) > lim]: del bucket[key]
            stats["invalid_replay"] += bad; stats["unknown_id"] += sum(1 for k in bank if k not in puz)
            if bad: examples["invalid_replay"].append(f"{path.name}:{bad}")
            if verbose and (ok or bad):
                print(f"{tot if ok == len(puz) else '-':>8} ok={ok:4d} invalid={bad:4d} new_best={won:4d} {path}", file=sys.stderr)
    keys = ("files", "banks", "skipped_name", "read_error", "bad_header", "empty", "bad_row", "json_fail", "invalid_replay", "unknown_id")
    print("MERGE STATS " + " ".join(f"{k}={stats[k]}" for k in keys), file=sys.stderr)
    for k in ("read_error", "bad_header", "invalid_replay"):
        if examples[k]: print(f"  {k}: {', '.join(examples[k][:6])}{' ...' if len(examples[k]) > 6 else ''}", file=sys.stderr)
    return best, src


def write(best, puz, out):
    """atomic: write a temp file next to out, then rename, so a reader never sees a half-written bank"""
    import os
    tmp = f"{out}.tmp{os.getpid()}"
    with open(tmp, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["id", "program"])
        for pid in puz:
            w.writerow([pid, json.dumps(best[pid], separators=(",", ":"))])
    os.replace(tmp, out)


def build_pool(puz, best, collected, seed_pool=None, k=POOL_K, slack=POOL_SLACK):
    """collected {id: {json: prog}} (from merge(pool=...)) + seed_pool {id: [progs]} -> {id: diverse top-k}, best[id] first.
    Programs the referee rejects never enter (diverse_pool replays each one)."""
    out = {}
    for pid in puz:
        progs = [best[pid]] if pid in best else []
        progs += list((collected or {}).get(pid, {}).values()) + list((seed_pool or {}).get(pid, []))
        sel = diverse_pool(puz[pid], progs, k=k, slack=slack)
        if pid in best and sel and len(sel[0]) == len(best[pid]) and sel[0] != best[pid]:
            vb = values_of(puz[pid], best[pid])                              # the written best.csv program leads;
            sel = [best[pid]] + [q for q in sel if values_of(puz[pid], q) != vb][:k - 1]   # its value-set twin goes
        out[pid] = sel
    return out


def audit(puz, pool, best, out_json=None):
    """print (and optionally write) the pool-vs-best diversity audit; -> summary dict"""
    rows, summ = pool_diversity(puz, pool, best)
    print("POOL AUDIT " + " ".join(f"{k}={round(v, 4) if isinstance(v, float) else v}" for k, v in summ.items()), file=sys.stderr)
    if out_json:
        with open(out_json, "w") as f: json.dump({"summary": summ, "puzzles": rows}, f, sort_keys=True, separators=(",", ":"))
    return summ


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--puzzles", required=True)
    ap.add_argument("--out", required=True, help="best.csv to write (with --audit-only: the best.csv to audit against)")
    ap.add_argument("roots", nargs="*")
    ap.add_argument("--pool-out", default="", help="also write a diverse top-K pool (pool.json.gz) here")
    ap.add_argument("--pool-in", default="", help="seed the pool with an existing pool.json(.gz) (its programs are re-replayed)")
    ap.add_argument("--pool-k", type=int, default=POOL_K)
    ap.add_argument("--pool-slack", type=int, default=POOL_SLACK, help="keep alternatives within best + this many instructions")
    ap.add_argument("--audit-pool", default="", help="pool.json(.gz) to audit for value-set Jaccard diversity vs --out")
    ap.add_argument("--audit-json", default="", help="write the per-puzzle audit here")
    ap.add_argument("--audit-only", action="store_true", help="no merge: only audit --audit-pool against the existing --out")
    ap.add_argument("--wins-out", default="", help="append (date, id, length, winning file) for puzzles a root other than the last one wins")
    a = ap.parse_args()
    puz = load_puzzles(a.puzzles)
    if a.audit_only:
        audit(puz, read_pool(a.audit_pool), read_bank(a.out), a.audit_json or None); sys.exit(0)
    if not a.roots: ap.error("at least one ROOT is required unless --audit-only")
    collected = {} if a.pool_out else None
    best, src = merge(puz, a.roots, pool=collected, pool_slack=a.pool_slack)
    missing = [k for k in puz if k not in best]
    assert not missing, f"{len(missing)} puzzles without a valid program"
    write(best, puz, a.out)
    if a.wins_out:                                    # win attribution: which public file beat the incumbent (the last root)
        import datetime
        inc = str(Path(a.roots[-1]).resolve()); old = read_bank(a.roots[-1]) or {}; new = Path(a.wins_out).exists(); day = datetime.date.today().isoformat()
        with open(a.wins_out, "a", newline="") as f:
            w = csv.writer(f)
            if not new: w.writerow(["date", "id", "length", "source"])
            for k in puz:
                if k in src and str(Path(src[k]).resolve()) != inc and (k not in old or len(best[k]) < len(old[k])):   # real gains only, not ties
                    w.writerow([day, k, len(best[k]), src[k]])
    print(f"MERGED total = {sum(len(best[k]) for k in puz):,}", file=sys.stderr)
    if a.pool_out:
        pool = write_pool(build_pool(puz, best, collected, read_pool(a.pool_in), a.pool_k, a.pool_slack), puz, a.pool_out)
        assert all(pool[k] and len(pool[k][0]) == len(best[k]) for k in puz), "pool leader must match best.csv length"
        print(f"POOL written {a.pool_out}: {sum(map(len, pool.values())):,} programs", file=sys.stderr)
    if a.audit_pool or a.pool_out:
        audit(puz, read_pool(a.audit_pool or a.pool_out), best, a.audit_json or None)
