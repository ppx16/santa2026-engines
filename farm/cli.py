""" santa2026 farm worker: fresh-program re-search over a slice of the puzzles.

    python -m farm.cli --puzzles data/puzzles.csv --base base/submission.csv --seeds base/seeds.jsonl.gz \
        --cuts data/cuts.csv --minutes 180 --seed 7 --slice 0/10 --out out

Writes out/improvements.jsonl.gz (strictly shorter, referee-validated programs), out/archive.jsonl.gz
(equal-length distinct programs, useful as later seeds) and out/summary.json.
Schedule (port of goodpjw2008's schedule8/17/20):
  1. fresh pass: puzzles whose public best changed in the last HOT days -> Atakan closure x3 settings,
     Atakan frontier x3 settings, the three seeded Wang Jakie strategies at 3000 rounds, from the best and
     from up to 8 near-length alternative programs;
  2. breadth: every puzzle of this slice in tiles of 40: both Atakan optimizers, the three seeded strategies
     at 4k rounds (one run started from an alternative lineage), the unseeded anneal and compact_rotate;
     every second tile also restarts Atakan frontier from an equal-length archive variant;
  3. deep: 20k rounds on the 10 hottest puzzles (slice 0 only), if time remains.
"""
import argparse
import csv
import datetime
import gzip
import json
import os
import random
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from farm.common import load_puzzles, load_submission, replay  # noqa: E402
from farm.engines import Engines, compile_engines, AK_SETTINGS, SEEDED  # noqa: E402

WJ_SEED_SLACK = 3
FRESH_ROUNDS, BREADTH_ROUNDS, DEEP_ROUNDS = 3000, 4000, 20000
FRESH_WJ_CAP, TILE, DEEP_N = 30, 40, 10
ROUND_CFG = {}
_cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "round_config.json")
if os.path.exists(_cfg_path):
    try:
        ROUND_CFG = json.load(open(_cfg_path, encoding="utf-8"))
    except Exception:
        ROUND_CFG = {}
GCG_SECS = int(os.environ.get("GCG_SECS", ROUND_CFG.get("gcg_secs", 4500)))
GCG_PUZZLES = int(os.environ.get("GCG_PUZZLES", ROUND_CFG.get("gcg_puzzles", 1)))
GCG_STARTS = int(os.environ.get("GCG_STARTS", ROUND_CFG.get("gcg_starts", 8)))
GCG_THREADS = int(os.environ.get("GCG_THREADS", ROUND_CFG.get("gcg_threads", 4)))
TW_MODE = os.environ.get("TW_MODE", str(ROUND_CFG.get("tw_mode", 0))) == "1"
TW_SECS = int(os.environ.get("TW_SECS", ROUND_CFG.get("tw_secs", 10800)))
TW_PUZZLES = int(os.environ.get("TW_PUZZLES", ROUND_CFG.get("tw_puzzles", 4)))
TW_JOBS = int(os.environ.get("TW_JOBS", ROUND_CFG.get("tw_jobs", 4)))
TW_ENGINES = [x.strip() for x in os.environ.get("TW_ENGINE", ROUND_CFG.get("tw_engine", "tw_mix")).split(",") if x.strip()]
J520_MODE = os.environ.get("J520_MODE", str(ROUND_CFG.get("j520_mode", 0))) == "1"
J520_SECS = int(os.environ.get("J520_SECS", ROUND_CFG.get("j520_secs", 9000)))
J520_INSTANCES = int(os.environ.get("J520_INSTANCES", ROUND_CFG.get("j520_instances", 4)))
J520_PUZZLES = int(os.environ.get("J520_PUZZLES", ROUND_CFG.get("j520_puzzles", 1)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--puzzles", required=True)
    ap.add_argument("--base", required=True, help="id,program CSV with the current best programs")
    ap.add_argument("--seeds", default="", help="jsonl.gz seed bank: {k, len, src, p}")
    ap.add_argument("--cuts", default="", help="program pool cuts.csv (id, day, len0, len1, ...)")
    ap.add_argument("--lens", default="", help="program pool lens_history.csv (per-day best lengths)")
    ap.add_argument("--minutes", type=float, default=180)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--slice", default="all", help="i/n: this worker takes the i-th of n parts of the breadth order")
    ap.add_argument("--out", default="out")
    ap.add_argument("--hot-days", type=int, default=3)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    T0 = time.time()
    DEADLINE = T0 + a.minutes * 60
    LOG = []

    def log(s):
        s = "[%6.0fs] %s" % (time.time() - T0, s)
        LOG.append(s)
        print(s, flush=True)

    P = load_puzzles(a.puzzles)
    BEST = load_submission(a.base, P)
    if len(BEST) != len(P):
        missing = [k for k in P if k not in BEST]
        raise SystemExit("base submission incomplete: %d missing (%s...)" % (len(missing), missing[:3]))
    log("puzzles %d | base total %d | slice %s | seed %d | %.0f min | workers %d" % (
        len(P), sum(map(len, BEST.values())), a.slice, a.seed, a.minutes, os.cpu_count()))
    SEEDS = {k: [] for k in P}
    if a.seeds and os.path.exists(a.seeds):
        with gzip.open(a.seeds, "rt", encoding="utf-8") as f:
            for ln in f:
                r = json.loads(ln)
                if r["k"] in P and len(r["p"]) <= len(BEST[r["k"]]) + 12:
                    SEEDS[r["k"]].append(r["p"])
        log("seeds %d" % sum(map(len, SEEDS.values())))
    # ---- hot list: puzzles whose public best moved recently
    today = datetime.date.today()
    hot = []
    if a.cuts and os.path.exists(a.cuts):
        for r in csv.DictReader(open(a.cuts, encoding="utf-8-sig")):
            try:
                d = datetime.date.fromisoformat(r["day"].strip())
            except Exception:
                continue
            if (today - d).days <= a.hot_days and r["id"] in P:
                hot.append(r["id"])
        log("cuts: %d cuts in last %d days" % (len(hot), a.hot_days))
    if a.lens and os.path.exists(a.lens):
        rd = csv.reader(open(a.lens, encoding="utf-8-sig"))
        hdr = next(rd)
        days = [datetime.date.fromisoformat(h) for h in hdr[1:] if h[:2] == "20"]
        for row in rd:
            if row[0] not in P:
                continue
            vals = [int(x) if x.strip().lstrip("-").isdigit() else None for x in row[1:len(days) + 1]]
            recent = [v for v, d in zip(vals, days) if (today - d).days <= a.hot_days and v is not None]
            older = [v for v, d in zip(vals, days) if (today - d).days > a.hot_days and v is not None]
            if recent and older and min(recent) < min(older):
                hot.append(row[0])
    hot = [k for k in dict.fromkeys(hot) if k in BEST]
    # Optional curated focus list (one puzzle id per line) overrides the recent-move list.
    # This lets successive farm rounds target known gap puzzles or other high-value sets.
    focus_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "focus_ids.txt")
    if os.path.exists(focus_path):
        focus = [ln.strip() for ln in open(focus_path, encoding="utf-8") if ln.strip() and not ln.startswith("#")]
        focus = [k for k in dict.fromkeys(focus) if k in BEST]
        if focus:
            hot = focus
            log("focus list overrides cuts/lens: %d puzzles" % len(hot))
    log("hot puzzles: %d" % len(hot))
    # ---- engines
    bins = compile_engines()
    if any(v is None for v in bins.values()):
        raise SystemExit("engine compile failed: %s" % [k for k, v in bins.items() if v is None])
    rnd = random.Random(a.seed)
    FOUND, ARCH, IMPR = {}, {k: set() for k in P}, []
    KNOWN = {k: {json.dumps(p, separators=(",", ":")) for p in [BEST[k]] + SEEDS[k]} for k in P}

    class E(Engines):
        base = BEST

    eng = E(P, replay, bins, log)

    def accept(k, progs, tag):
        """Count referee-valid outputs: strictly shorter ones are improvements, near-length distinct ones archive."""
        gain = 0
        for prog in progs:
            n = replay(P[k], prog)
            if n is None:
                continue
            cur = FOUND.get(k, BEST[k])
            if n < len(cur):
                FOUND[k] = prog
                IMPR.append((k, tag, len(BEST[k]), n))
                gain += len(cur) - n
                log("IMPROVED %s %d -> %d by %s" % (k, len(BEST[k]), n, tag))
            elif n <= len(BEST[k]) + 2:
                key = json.dumps(prog, separators=(",", ":"))
                if key not in KNOWN[k]:
                    KNOWN[k].add(key)
                    ARCH[k].add(key)
        return gain

    def key(p):
        return json.dumps(p, separators=(",", ":"))

    def alt_seeds(k):
        bk = key(BEST[k])
        c = [p for p in SEEDS[k] if len(p) <= len(BEST[k]) + WJ_SEED_SLACK and key(p) != bk]
        rnd.shuffle(c)
        return c[:8]

    def wj_job(name, k, rounds, variant):
        tapes = [BEST[k]] + alt_seeds(k)
        if variant and len(tapes) > 1:
            alt = rnd.choice(tapes[1:])
            tapes = [alt] + [t for t in tapes if t is not alt]
        timeout = max(300, rounds // 8)
        accept(k, eng.wj(name, k, rounds, rnd.randrange(1, 2**31), tapes if name in SEEDED else tapes[:1], timeout), name)

    def ak_job(engine, k, from_archive=False):
        start = None
        if from_archive and ARCH[k]:
            start = rnd.choice([json.loads(s) for s in ARCH[k] if len(json.loads(s)) == len(BEST[k])] or [None])
        accept(k, eng.ak(engine, k, rnd.choice(AK_SETTINGS[engine]), rnd.randrange(1, 2**31), timeout=600, start=start), engine)

    def gcg_pass():
        """Run fleongg's slow-cooling GCG on this slice's highest-priority puzzles."""
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        gcg_dir = os.path.join(base_dir, "third_party", "slow_cooling")
        exe = "/tmp/santa_gcg"
        if not os.path.exists(exe):
            cc = subprocess.run(["g++", "-O3", "-march=native", "-std=c++20", "-pthread",
                                 os.path.join(gcg_dir, "gcg.cpp"), "-o", exe],
                                capture_output=True, text=True, timeout=600)
            if cc.returncode != 0:
                log("gcg compile failed: " + cc.stderr[-300:])
                return
        targets = order[:min(len(order), GCG_PUZZLES)]
        jobs = []
        for k in targets:
            starts = [BEST[k]]
            bk = json.dumps(BEST[k], separators=(",", ":"))
            alts = [p for p in SEEDS[k] if len(p) <= len(BEST[k]) + 8 and json.dumps(p, separators=(",", ":")) != bk]
            rnd.shuffle(alts)
            starts.extend(alts[:max(0, GCG_STARTS - 1)])
            for prog in starts[:GCG_STARTS]:
                jobs.append((k, prog, rnd.randrange(1, 2**31)))
        if not jobs:
            return
        jobfile = "/tmp/gcg_jobs_%d.txt" % os.getpid()
        outfile = "/tmp/gcg_out_%d.txt" % os.getpid()
        with open(jobfile, "w", encoding="utf-8", newline="\n") as f:
            for k, prog, seed in jobs:
                f.write("J %s %d %d %d\n" % (k, GCG_SECS, seed, len(prog)))
                for op, x, y, d in prog:
                    f.write("%s %d %d %d\n" % (op, x, y, d))
        threads = min(GCG_THREADS, len(jobs))
        cmd = [exe, "--puzzles", os.path.abspath(a.puzzles), "--best", os.path.abspath(a.base),
               "--jobs", jobfile, "--threads", str(threads), "--secs", str(GCG_SECS),
               "--cyc", str(GCG_SECS), "--rb", "0.5", "--cfg", os.path.join(gcg_dir, "anneal.cfg"),
               "--out", outfile]
        timeout = max(60, min(GCG_SECS * ((len(jobs) + threads - 1) // threads) + 600, DEADLINE - time.time() + 5))
        log("gcg pass: %d jobs x %ds on %s threads=%d timeout=%.0fs" % (len(jobs), GCG_SECS, targets, threads, timeout))
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            log("gcg timeout")
        cur, pid = None, None
        try:
            for line in open(outfile, encoding="utf-8", errors="ignore"):
                w = line.split()
                if not w:
                    continue
                if w[0] == "R":
                    if cur is not None:
                        accept(pid, [cur], "gcg")
                    pid, cur = w[1], []
                elif cur is not None and len(w) >= 4 and w[0] in ("+", "-", "*", "/"):
                    cur.append([w[0], int(w[1]), int(w[2]), int(w[3])])
            if cur is not None:
                accept(pid, [cur], "gcg")
        except OSError:
            pass
        log("gcg pass done: improved=%d" % len(FOUND))

    def j520_pass():
        """Run jone520's value-set population search on this worker's focus target(s).

        Each instance gets a near-length value-set population (current best plus
        alternative-lineage seeds) and different RNG seeds / modes.  Output PLAN
        lines are parsed and exact-replayed before acceptance.  Returns False if
        the engine cannot be compiled, so the caller can fall back to GCG.
        """
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src_dir = os.path.join(base_dir, "third_party", "jone520", "engine")
        exe = "/tmp/santa_j520"
        if not os.path.exists(exe):
            # The upstream AVX-512 branch does not compile with GCC 15 (simd.h byteMask
            # type mismatch on several Actions runners).  Force the tested AVX2/BMI2
            # fallback with x86-64-v3 so every runner compiles deterministically.
            cc = subprocess.run(["g++", "-O3", "-march=x86-64-v3", "-std=c++20", "-pthread",
                                 "-I", src_dir, os.path.join(src_dir, "long.cpp"), "-o", exe],
                                capture_output=True, text=True, timeout=600)
            if cc.returncode != 0:
                log("j520 compile failed: " + (cc.stderr or "")[-500:])
                return False
        targets = order[:min(len(order), J520_PUZZLES)]
        if not targets:
            return False
        started = False
        for k in targets:
            st, tg, limit, regs_n = P[k]
            starts = set(st)
            cur = BEST[k]
            cur_len = len(cur)
            cand = [cur] + [p for p in SEEDS[k] if len(p) <= cur_len + 8]
            graphs, seen = [], set()
            for prog in cand:
                if replay(P[k], prog) is None:
                    continue
                regs = list(st) + [None] * (regs_n - len(st))
                produced = set(st)
                for op, i, j, d in prog:
                    x, y = regs[i], regs[j]
                    if op == "+":
                        v = x + y
                    elif op == "-":
                        v = x - y
                    elif op == "*":
                        v = x * y
                    else:
                        v = x // y
                    regs[d] = v
                    produced.add(v)
                vals = tuple(sorted(v for v in produced if v not in starts))
                if vals and vals not in seen:
                    seen.add(vals)
                    graphs.append(vals)
                if len(graphs) >= 40:
                    break
            if not graphs:
                log("j520 no valid graphs for " + k)
                continue
            remaining = DEADLINE - time.time()
            if remaining < 180:
                log("j520 no time left for " + k)
                break
            secs = min(J520_SECS, max(60, remaining - 300))
            procs = []
            for i in range(max(1, J520_INSTANCES)):
                cur_vals = graphs[0]
                alts = graphs[1:]
                if i == 0:
                    chosen = [cur_vals] + alts[:12]
                else:
                    subset = alts[i - 1::max(1, J520_INSTANCES - 1)] if alts else []
                    chosen = [cur_vals] + (subset or alts)[:8]
                # Keep order deterministic and remove duplicates.
                uniq, used = [], set()
                for g in chosen:
                    if g not in used:
                        used.add(g)
                        uniq.append(g)
                mode = 6 if i == J520_INSTANCES - 1 and J520_INSTANCES > 1 else 5
                seed = rnd.randrange(1, 2**31)
                inp = "/tmp/j520_%d_%s_%d.in" % (os.getpid(), k, i)
                outp = inp + ".out"
                with open(inp, "w", encoding="utf-8", newline="\n") as f:
                    f.write("%s %d %d %d %d %.1f 48.0 %d\n" % (
                        k, seed, mode, cur_len, cur_len - 1, secs, len(uniq)))
                    for vals in uniq:
                        f.write(str(len(vals)) + " " + " ".join(map(str, vals)) + "\n")
                fi = open(inp, "rb")
                fo = open(outp, "wb")
                pi = subprocess.Popen([exe], stdin=fi, stdout=fo, stderr=subprocess.STDOUT,
                                      cwd=base_dir, close_fds=True)
                fi.close()
                procs.append((pi, fo, outp))
            log("j520 %s: %d instances x %.0fs, seed graphs=%d" % (
                k, len(procs), secs, len(graphs)))
            started = True
            t0 = time.time()
            for pi, fo, outp in procs:
                try:
                    pi.wait(timeout=max(30, secs + 900 - (time.time() - t0)))
                except subprocess.TimeoutExpired:
                    pi.kill()
                    pi.wait()
                fo.close()
            for pi, fo, outp in procs:
                plans = 0
                rc = pi.returncode
                try:
                    for ln in open(outp, encoding="utf-8", errors="ignore"):
                        w = ln.split()
                        if len(w) >= 8 and w[0] == "PLAN":
                            try:
                                n = int(w[3])
                                prog = [[w[j], int(w[j + 1]), int(w[j + 2]), int(w[j + 3])]
                                        for j in range(4, len(w) - 3, 4)]
                            except Exception:
                                continue
                            if len(prog) != n:
                                continue
                            plans += 1
                            if n < len(BEST[k]) and replay(P[k], prog) == n:
                                accept(k, [prog], "j520")
                except OSError:
                    pass
                tail = ""
                if rc != 0:
                    try:
                        tail = open(outp, encoding="utf-8", errors="ignore").read()[-300:].replace("\n", " | ")
                    except OSError:
                        pass
                log("j520 %s %s rc=%s plans=%d improved=%d%s" % (
                    k, os.path.basename(outp), rc, plans, len(FOUND),
                    (" tail=" + tail) if tail else ""))
                try:
                    os.remove(outp)
                    os.remove(outp[:-4])
                except OSError:
                    pass
        return started

    def fresh_pass(tag):
        h = hot if si is None else hot[si::sn]
        if not h:
            return
        # Distribute the hot puzzles across slices; each slice spends one pass on its own share.
        focus, R = h[:FRESH_WJ_CAP], 1
        jobs = [(lambda e=e, k=k: ak_job(e, k)) for e in AK_SETTINGS for _ in range(R) for k in h]
        jobs += [(lambda n=n, k=k, r=r: wj_job(n, k, FRESH_ROUNDS, r % 2 == 1))
                 for n in SEEDED for r in range(R) for k in focus]
        eng.run(jobs, DEADLINE)
        log("%s fresh pass %d hot x%d: %s" % (tag, len(h), R, eng.stats))

    def triwalk_pass():
        """tw_mix phase powered by ghazarosbarseghyan91's triwalk worker (Apache-2.0)."""
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tri_dir = os.path.join(base_dir, "third_party", "triwalk")
        engine = TW_ENGINES[(si or 0) % len(TW_ENGINES)]
        exe = "/tmp/santa_triwalk"
        if not os.path.exists(exe):
            cc = subprocess.run(["g++", "-O3", "-march=native", "-std=c++20", "-pthread",
                                 os.path.join(tri_dir, "triwalk.cpp"), "-o", exe],
                                capture_output=True, text=True, timeout=600)
            if cc.returncode != 0:
                log("triwalk compile failed: " + cc.stderr[-500:])
                return
        targets = order[:min(len(order), TW_PUZZLES)]
        if not targets:
            return
        pre_lin = os.path.join(base_dir, "focus_lineages.jsonl")
        if os.path.exists(pre_lin) and os.path.getsize(pre_lin) > 0:
            lin_path = pre_lin
            log("using focus_lineages.jsonl (%d bytes)" % os.path.getsize(pre_lin))
        else:
            lin_path = "/tmp/tri_lineages_%d.jsonl" % os.getpid()
            with open(lin_path, "w", encoding="utf-8") as lf:
                for k in targets:
                    bestkey = key(BEST[k])
                    seen = set()
                    for prog in SEEDS[k]:
                        pk = key(prog)
                        if pk == bestkey or pk in seen:
                            continue
                        seen.add(pk)
                        lf.write(json.dumps({"k": k, "p": prog}, separators=(",", ":")) + "\n")
        plan_path = "/tmp/tri_plan_%d.json" % os.getpid()
        useed = a.seed * 100003 + (si or 0)
        json.dump({"workers": [{"slot": 0, "arm": engine, "engine": engine,
                                "ids": targets, "secs": TW_SECS, "seed": useed}]},
                  open(plan_path, "w"))
        out_dir = "/tmp/tri_out_%d" % os.getpid()
        os.makedirs(out_dir, exist_ok=True)
        remaining = DEADLINE - time.time()
        hours = max(0.02, (remaining + 210.0) / 3600.0)
        env = dict(os.environ, TRIWALK_EXE=exe, LINEAGES=lin_path, PYTHONUNBUFFERED="1")
        cmd = [sys.executable, os.path.join(tri_dir, "worker.py"), "--plan", plan_path, "--slot", "0",
               "--bank", os.path.abspath(a.base), "--puzzles", os.path.abspath(a.puzzles),
               "--out", out_dir, "--hours", str(hours), "--jobs", str(min(TW_JOBS, len(targets)))]
        log("triwalk %s: %d puzzles x up to %ds, jobs=%d, hours=%.3f" % (
            engine, len(targets), TW_SECS, min(TW_JOBS, len(targets)), hours))
        try:
            pr = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=base_dir,
                                timeout=max(60, remaining + 500))
            if pr.stdout:
                for ln in pr.stdout.strip().splitlines()[-12:]:
                    log("triwalk: " + ln)
            if pr.returncode != 0:
                log("triwalk rc=%d stderr=%s" % (pr.returncode, (pr.stderr or "")[-500:]))
        except subprocess.TimeoutExpired:
            log("triwalk timeout; parsing partial improved.csv")
        imp = os.path.join(out_dir, "improved.csv")
        if os.path.exists(imp):
            with open(imp, encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    try:
                        prog = json.loads(r["program"])
                    except Exception:
                        continue
                    accept(r["id"], [prog], engine)
        log("triwalk pass done: improved=%d" % len(FOUND))

    rank = {k: i for i, k in enumerate(hot)}
    order = sorted(P, key=lambda k: (rank.get(k, 10**6), abs(len(BEST[k]) - 120)))
    si = sn = None
    if a.slice != "all":
        si, sn = (int(x) for x in a.slice.split("/"))
        order = order[si::sn]
    log("breadth slice: %d puzzles" % len(order))
    dedicated_j520 = j520_pass() if J520_MODE else False
    if J520_MODE and not dedicated_j520:
        log("j520 unavailable; falling back to standard GCG farm schedule")
    if dedicated_j520:
        log("j520 dedicated round complete: improved=%d" % len(FOUND))
    elif TW_MODE:
        triwalk_pass()
    else:
        gcg_pass()
        fresh_pass("A")
        cycle = 0
        while time.time() < DEADLINE:
            for i in range(0, len(order), TILE):
                if time.time() > DEADLINE:
                    break
                sl = order[i:i + TILE]
                jobs = [(lambda e=e, k=k, fa=(i // TILE) % 2 == 1: ak_job(e, k, fa)) for e in AK_SETTINGS for k in sl]
                jobs += [(lambda n=n, k=k, r=r: wj_job(n, k, BREADTH_ROUNDS, r % 2 == 0 or n == "wj_anneal_diverse"))
                         for n in SEEDED for r in range(2) for k in sl]
                jobs += [(lambda k=k: wj_job("wj_anneal", k, 1500, False)) for k in sl]
                jobs += [(lambda k=k: wj_job("wj_compact_rotate", k, 600, False)) for k in sl]
                eng.run(jobs, DEADLINE)
                log("breadth tile %d (%d-%d): %s | improved %d" % (cycle * 1000 + i // TILE, i, i + len(sl), eng.stats, len(FOUND)))
                if time.time() > DEADLINE:
                    break
            if si in (None, 0) and hot:
                deep = hot[:DEEP_N]
                jobs = [(lambda n=n, k=k: wj_job(n, k, DEEP_ROUNDS, True)) for n in ("wj_anneal_diverse", "wj_anneal_seeded") for k in deep]
                eng.run(jobs, DEADLINE)
                log("deep %dk on %d hottest: %s | improved %d" % (DEEP_ROUNDS // 1000, len(deep), eng.stats, len(FOUND)))
            cycle += 1
            if eng.stats["skip"] > 0:
                break
    summary = dict(seed=a.seed, slice=a.slice, minutes=a.minutes, improved=len(FOUND),
                   gain=sum(len(BEST[k]) - len(FOUND[k]) for k in FOUND), total=sum(len(FOUND.get(k, BEST[k])) for k in P),
                   stats=eng.stats, archive=sum(len(v) for v in ARCH.values()), elapsed=round(time.time() - T0), log=LOG[-40:])
    with gzip.open(os.path.join(a.out, "improvements.jsonl.gz"), "wt", encoding="utf-8") as f:
        for k, p in FOUND.items():
            f.write(json.dumps({"k": k, "len": len(p), "p": p}, separators=(",", ":")) + "\n")
    with gzip.open(os.path.join(a.out, "archive.jsonl.gz"), "wt", encoding="utf-8") as f:
        for k, v in ARCH.items():
            for s in sorted(v):
                f.write(json.dumps({"k": k, "p": json.loads(s)}, separators=(",", ":")) + "\n")
    json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
    log("DONE improved=%d gain=%d total=%d archive=%d" % (summary["improved"], summary["gain"], summary["total"], summary["archive"]))


if __name__ == "__main__":
    main()
