"""Long-run search worker (runs inside a Kaggle CPU kernel, or locally for tests).

The RL allocator (src/learn.py) writes plan.json with one job list per worker slot:
  {"workers": [{"slot": 0, "arm": "ctx|tw_restart", "engine": "tw_restart", "ids": [...], "secs": 1800, "seed": 17}, ...]}
Each puzzle gets `secs` of one core. Engines (all start from the current best program and only ever return a program the
referee accepts that is strictly shorter):
  tw_std    triwalk (goodpjw2008's annealer) with the settings the public frontier uses, one long run
  tw_cycles same, with 6 reheating cycles (up-move probability decays pu0 -> pu1 six times)
  tw_hot    higher temperature / more up-moves: wider plateau exploration
  tw_chain  rounds of triwalk; each round restarts from the previous round's equal-length variant ("V"), i.e. a
            plateau walk at the scale of whole programs (the long-run behaviour the public frontier comes from)
  rp49      register-pressure relax (49 registers) + repair to 48 (src/regpress.py)
  qd        MAP-Elites over value sets (src/qd.py): an archive of diverse near-frontier stepping stones, expanded by
            short triwalk runs from curiosity-picked elites. cut_bench 2026-12-08 at 600 s: 0/116 cuts -> not used.
  tw_restart 45 s triwalk restarts from the incumbent with fresh seeds (src/qd.py qd=False). Cut-bench recall
            was 3/116 at 600 s; that is not a frontier hit, and the notebook does not default to this engine.
Output: improved.csv (id,program; strictly shorter programs only), results.jsonl (per puzzle: arm, cpu_s, gain, variants).
A hard wall-clock stop (--hours) ends the run whatever the plan says.

python src/worker.py --plan plan.json --slot 0 --bank best.csv --puzzles puzzles.csv --out DIR [--hours 3] [--jobs 4]
"""
import argparse, json, os, random, subprocess, sys, time
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from merge import load_puzzles, read_bank, replay

TRI = os.environ.get("TRIWALK_EXE", str(Path(__file__).resolve().parents[1] / "bin/triwalk"))
BASE = "--cap 2 --T 0.2 --rb 0.85 --deep 0.4 --pu0 0.02 --pu1 0.0005"
ENGINES = {
    "tw_std":    (BASE, 1),
    "tw_cycles": (BASE + " --cycles 6", 1),
    "tw_hot":    ("--cap 2 --T 0.35 --rb 0.85 --deep 0.4 --pu0 0.05 --pu1 0.001", 1),
    "tw_chain":  (BASE, 4),
    "rp49":      (None, 1),
    "rpfit":     (None, 1),
    "qd":        (None, 1),
    "tw_restart": (None, 1),
    "tw_mix":    (None, 1),
}
RELAX = (49, 50, 52)            # rpfit: register limits the relaxed triwalk searches at (cycled per round)


def rpfit(k, p, prog, secs, seed):
    """relax to R' > 48 with triwalk, seat every shorter set into 48 with fit.cpp (ext/fit.cpp via src/fitseat.py)"""
    import regpress, fitseat
    t0 = time.time(); best = prog; rng = random.Random(hash((k, seed, "rpfit")) & 0xFFFFFFFF); st = {"near_miss": 0, "seated": 0}
    dump = os.environ.get("REGPRESS_DUMP")
    for rnd in range(64):
        left = t0 + secs - time.time()
        if left < 60: break
        rx = RELAX[rnd % len(RELAX)]
        relaxed = regpress.triwalk(k, p, best, rx, int(min(left * 0.5, 300)), rng.randrange(1, 1 << 30))
        if not relaxed or len(relaxed) >= len(best): continue
        st["near_miss"] += 1
        if dump:
            with open(dump, "a") as f: f.write(json.dumps({"id": k, "rx": rx, "prog": relaxed}) + "\n")
        steps = fitseat.steps_of(p, relaxed, rx)
        for lns in (True, False):
            got = fitseat.seat(k, p, steps, int(min(90, max(10, t0 + secs - time.time() - 5))), lns=lns, seed=rng.randrange(1, 1 << 30))
            if got and len(got) < len(best): best = got; st["seated"] += 1; break
    return best, st


def triwalk_bin():
    """Path of the annealer. Read at call time: the notebook sets TRIWALK_EXE after worker.py is imported, and the
    import-time default is projects/santa-2026/bin/triwalk locally but /kaggle/bin/triwalk inside the kernel."""
    return os.environ.get("TRIWALK_EXE") or TRI


def triwalk(k, p, prog, secs, seed, flags):
    """one triwalk run; returns (kind, program) with kind 'R' (shorter), 'V' (equal-length variant) or None"""
    st, tg, L, R = p
    exe = triwalk_bin()
    inp = " ".join(map(str, ["P", k, len(st), *st, len(tg), *tg, L, R, len(prog)])) + "\n" + "".join("%s %d %d %d\n" % tuple(x) for x in prog)
    try:
        r = subprocess.run([exe, "--time", str(secs), "--seed", str(seed), *flags.split()], input=inp, capture_output=True,
                           text=True, timeout=secs * 2 + 120)
    except subprocess.TimeoutExpired:
        return None, None
    except OSError as e:
        if not getattr(triwalk, "reported", False):
            triwalk.reported = True
            print("triwalk failed to start:", exe, e, flush=True)
        return None, None
    lines = r.stdout.split("\n")
    for i, ln in enumerate(lines):
        if ln[:2] in ("R ", "V "):
            n = int(ln.split()[3])
            return ln[0], [[o, int(x), int(y), int(d)] for o, x, y, d in (l.split() for l in lines[i + 1:i + 1 + n])]
    return None, None


# goodpjw2008's production mix (tri_driver.py --extra), each with our annealing schedule
MIX = [f + " --pu0 0.02 --pu1 0.0005" for f in (
    "--cap 1 --T 0.2 --rb 0.6 --deep 0.1", "--cap 1 --T 0.2 --rb 0.85 --deep 0.4", "--cap 2 --T 0.2 --rb 0.6 --deep 0.1",
    "--cap 2 --T 0.2 --rb 0.85 --deep 0.4", "--cap 3 --T 0.2 --rb 0.85 --deep 0.2", "--cap 2 --T 0.2 --rb 0.85 --deep 0")]
MIX_SECS = 45          # one short run; goodpjw2008: 30-60 s runs, about 1 shorter program per 1,000 runs
MIX_LINEAGE_P = 0.5    # share of runs that start from an alternative lineage instead of our best
_LIN = None


def lineages(k):
    """alternative public programs for puzzle k (src/lineages.py; file from env LINEAGES, loaded once per process)"""
    global _LIN
    if _LIN is None:
        _LIN = {}
        path = os.environ.get("LINEAGES")
        if path and Path(path).exists():
            for ln in open(path):
                r = json.loads(ln); _LIN.setdefault(r["k"], []).append(r["p"])
    return _LIN.get(k, [])


def tw_mix(k, p, prog, secs, seed, lin=None):
    """many short triwalk runs with mixed flags. Starts: our best or an equal-length variant of it, or (MIX_LINEAGE_P)
    an alternative lineage; lineages that triwalk shortens go back to the pool. Returns (best, stats)."""
    rng = random.Random(hash((k, seed, "mix")) & 0xFFFFFFFF); t0 = time.time()
    best = prog; plateau = [prog]; pool = [x for x in (lin if lin is not None else lineages(k)) if replay(p, x) is not None]
    st = {"variants": 0, "near_miss": 0, "runs": 0, "lineage_runs": 0, "lineage_gain": 0}
    while time.time() - t0 + 20 < secs:
        from_lin = bool(pool) and rng.random() < MIX_LINEAGE_P
        start = rng.choice(pool) if from_lin else rng.choice(plateau)
        run = int(min(MIX_SECS, secs - (time.time() - t0) - 5))
        kind, out = triwalk(k, p, start, run, rng.randrange(1, 1 << 30), rng.choice(MIX))
        st["runs"] += 1; st["lineage_runs"] += from_lin
        if out is None or replay(p, out) != len(out): continue
        if len(out) < len(best):
            best = out; plateau = [out]
        elif len(out) == len(best) and kind == "V" and len(plateau) < 16:
            plateau.append(out); st["variants"] += 1
        elif from_lin and len(out) < len(start):                       # the lineage itself moved: keep the shorter one
            st["lineage_gain"] += len(start) - len(out)
            pool[pool.index(start)] = out
    return best, st


def work(args):
    """(k, p, prog, secs, engine, seed) -> (k, best_prog, stats); the signature insight.search expects"""
    k, p, prog, secs, engine, seed = args
    t0 = time.time(); best = prog; cur = prog; variants = 0
    if engine == "rp49":
        import regpress
        _, best, st = regpress.work((k, p, prog, secs, 49, seed))
        # near miss: a shorter value set exists at 49 registers but could not be seated into 48 (dumped via REGPRESS_DUMP)
        return k, best, {"cpu_s": time.time() - t0, "variants": 0, "near_miss": st.get("relaxed_gain", 0),
                         "repair_fail": st.get("repair_fail", 0)}
    if engine in ("qd", "tw_restart"):
        import qd
        _, best, st = qd.work((k, p, prog, secs, seed), qd=(engine == "qd"))
        return k, best, {"cpu_s": time.time() - t0, "variants": st.get("variants", st["cells"]), "near_miss": 0, "cells": st["cells"],
                         "expansions": st["expansions"], "max_dist": st["max_dist"]}
    if engine == "rpfit":
        best, st = rpfit(k, p, prog, secs, seed)
        return k, best, {"cpu_s": time.time() - t0, "variants": 0, **st}
    if engine == "tw_mix":
        best, st = tw_mix(k, p, prog, secs, seed)
        return k, best, {"cpu_s": time.time() - t0, **st}
    flags, rounds = ENGINES[engine]
    rng = random.Random(hash((k, seed)) & 0xFFFFFFFF)
    for r in range(rounds):
        left = t0 + secs - time.time()
        if left < 5: break
        kind, out = triwalk(k, p, cur, max(5, int(left / (rounds - r))), rng.randrange(1, 1 << 30), flags)
        if out is None or replay(p, out) != len(out): continue
        if len(out) < len(best): best = cur = out
        elif kind == "V" and len(out) == len(best): cur = out; variants += 1     # walk the plateau
    return k, best, {"cpu_s": time.time() - t0, "variants": variants, "near_miss": 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True); ap.add_argument("--slot", type=int, required=True)
    ap.add_argument("--bank", required=True); ap.add_argument("--puzzles", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--hours", type=float, default=3.0); ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    a = ap.parse_args()
    deadline = time.time() + a.hours * 3600 - 300                     # hard wall-clock stop, 5 min to write results
    P = load_puzzles(a.puzzles); B = read_bank(a.bank)
    job = next(w for w in json.load(open(a.plan))["workers"] if w["slot"] == a.slot)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("REGPRESS_DUMP", str(out / "relaxed.jsonl"))     # keep every shorter >48-register set
    res = open(out / "results.jsonl", "a"); improved = {}
    ids = [k for k in job["ids"] if k in P and k in B]
    print(f"slot {a.slot} arm {job['arm']} | {len(ids)} puzzles x {job['secs']} s | {a.jobs} procs | stop in {a.hours} h", flush=True)
    todo = list(ids); running = {}
    with ProcessPoolExecutor(a.jobs) as ex:
        while todo or running:
            while todo and len(running) < a.jobs:
                k = todo.pop(0); secs = int(min(job["secs"], deadline - time.time() - 60))
                if secs < min(60, job["secs"]): todo.clear(); break
                running[ex.submit(work, (k, P[k], B[k], secs, job["engine"], job["seed"]))] = k
            if not running: break
            done, _ = wait(list(running), timeout=max(1, deadline - time.time()), return_when=FIRST_COMPLETED)
            if not done: break
            for f in done:
                k = running.pop(f)
                try: _, new, st = f.result()
                except Exception as e: print(k, "failed", repr(e), flush=True); continue
                g = len(B[k]) - len(new) if replay(P[k], new) == len(new) else 0
                if g > 0: improved[k] = new; print(f"{k} {len(B[k])} -> {len(new)}", flush=True)
                res.write(json.dumps({"id": k, "arm": job["arm"], "engine": job["engine"], "cpu_s": round(st["cpu_s"], 1),
                                      "gain": max(g, 0), "variants": st["variants"], "near_miss": st.get("near_miss", 0),
                                      **{x: st[x] for x in ("cells", "expansions", "max_dist", "runs", "lineage_runs", "lineage_gain") if x in st},
                                      "t": time.time()}) + "\n"); res.flush()
        for f in running: f.cancel()
    import csv
    with open(out / "improved.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["id", "program"])
        for k, prog in improved.items(): w.writerow([k, json.dumps(prog)])
    print(f"slot {a.slot} done: {len(improved)} puzzles improved, gain {sum(len(B[k]) - len(v) for k, v in improved.items())}", flush=True)
    os._exit(0)                                                        # do not wait on stuck triwalk children


if __name__ == "__main__":
    main()
