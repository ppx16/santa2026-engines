// Modified for Stage 27 Apple arm64. Based on fleongg V2, Apache 2.0. See ../NOTICE.md.
// Trimmed to class definitions for Stage 27. fleongg V2, Apache 2.0.
// Grand-canonical annealing over value sets: spares are real particles with fugacity; adds and removals obey
// (approximate) detailed balance; the mean number of spares s(t) is cooled geometrically in cycles.
// usage: gc --jobs jobs.txt --best best.csv --secs 300 --threads 12 --shi 12 --slo 0.1 --cyc 30 [--rb frac] [--keep cur|best]
#include "walk.h"
#include "repair.h"
#ifdef WITH_GPU
#include "gpu.h"
#endif
static map<string, Puzzle> loadPuzzles(const string& path) {
    ifstream f(path); string line; map<string, Puzzle> out; getline(f, line);
    while (getline(f, line)) { if (line.empty()) continue;
        size_t c1 = line.find(','); string id = line.substr(0, c1);
        size_t a1 = line.find('[', c1), b1 = line.find(']', a1), a2 = line.find('[', b1), b2 = line.find(']', a2);
        Puzzle p; p.id = id; p.start = parseList(line.substr(a1, b1 - a1 + 1)); p.targets = parseList(line.substr(a2, b2 - a2 + 1));
        size_t c3 = line.find(',', b2), c4 = line.find(',', c3 + 1); p.L = stoull(line.substr(c3 + 1, c4 - c3 - 1)); out[id] = p; }
    return out;
}
struct Job { string id; double secs; u64 seed; vector<Ins> prog; int cfg = 0; };
struct Cfg { string name = "-"; map<string, double> kv; double get(const string& k, double d) const { auto it = kv.find(k); return it == kv.end() ? d : it->second; } };
struct GC : Walker {
    double shi = 12, slo = 0.1, cycT = 30, rbShare = 0; bool keepBest = true;
    double deepEvery = 0.03; bool gcm = true; bool chk = getenv("GC_CHECK") != nullptr; ll nChk = 0, nMiss = 0; ll nDeep = 0, nAdd = 0, nRem = 0, nTry = 0, nRb = 0; int cyc = 0; vector<int> ends;
    GC(const Puzzle& p, u64 s) : Walker(p, s) {} ~GC() { delete qz; }
    // ---- event-driven removal: the matrix gives the exact set of removable values, so every removal event succeeds
    bool evMode = true; ll nBad = 0;
    void evRemove() { PFS(17, "evRemove");
        int u = pickM(); nTry++;
        if (!tryRemove(u)) { nBad++; touchR(); return; }      // cannot happen (counted in the output as miss)
        recZeroed = false; commitRemove(u); recZeroed = true; rRemoved(u); nRem++;
    }
    bool addOne() { PFS(18, "addOne");
        syncPairs(); if (pt.cand.empty() || !canAdd()) return false;
        u64 w = pt.cand[rng(pt.cand.size())]; if (wSel) { for (int q = 0; q < abs(wSel); q++) { u64 w2 = pt.cand[rng(pt.cand.size())]; bool more = pt.count(w2) > pt.count(w); if (wSel > 0 ? more : w2 > w) w = w2; } } if (w > L || look(w) >= 0 || (!oldBranch.empty() && oldBranch.count(w))) return false;
        enumerate(w, pt.count(w)); bool der = w == 1; for (auto& r : rel) if (relDerives(r)) { der = true; break; }
        if (!der || rel.size() < 2) return false;
        if (gNow < 1 && w >> 14 && !(w >> 28) && (!gPriv || rel.size() == 2) && rng.u() >= gNow) { nGate++; return false; }   // L1: 15-28 bit (single-user) helpers are rarer while hot
        int s = addFull(w);
        double pm = -1, um = 1e18; int t = sup[s];
        if (t >= 0) { int m3[3] = {ta[t], tb[t], tc[t]}; for (int y : m3) if (y != s) pm = max(pm, posv[y]); }
        for (int t2 : inc[s]) { int n3[3] = {ta[t2], tb[t2], tc[t2]}; for (int y : n3) if (y != s && posv[y] > pm) um = min(um, posv[y]); }
        posv[s] = um < 1e17 ? pm + (um - pm) * (0.2 + 0.6 * rng.u()) : pm + 0.5;
        nAdd++; rAdded(s); return true;
    }
    void remOne() {
        int u = al[rng(nal)]; if (!removable(u) || u == one) return; nTry++;
        if (tryRemove(u)) { commitRemove(u); zeroed.clear(); rRemoved(u); nRem++; }
    }
    string ckpt; double lastCk = 0; bool resumed = false;   // production: state saved every minute, so pauses and reboots lose little
    void saveCk(double el) { FILE* f = fopen((ckpt + ".tmp").c_str(), "w"); if (!f) return; auto S = curSetOrdered(); fprintf(f, "%.1f %zu", el, S.size()); for (u64 v : S) fprintf(f, " %llu", v); fprintf(f, " END\n"); fclose(f); remove(ckpt.c_str()); rename((ckpt + ".tmp").c_str(), ckpt.c_str()); }
    double loadCk() { ifstream f(ckpt); double el; size_t n; if (!(f >> el >> n) || n > 2000) return 0; vector<u64> S(n); for (auto& v : S) if (!(f >> v)) return 0; string e; if (!(f >> e) || e != "END") return 0; vector<u64> old = curSetOrdered(); if (!loadSet(S)) { loadSet(old); return 0; } resumed = true; return el; }
    // one cooling from s = hi to lo within T seconds (started at clock value c0)
    void coolLoop(double c0, double T, double hi, double lo) {
        double shrT0 = clk(), shrU0 = shrT; double s = hi; double lastDeep = c0; gcMode = gcm; bool did = false;
        // rebuild moves get rbShare of the time: each event is followed by one with probability pRb, tuned from the measured costs
        u64 tc0 = __rdtsc(); double tEv = 0, tRb = 0, pRb = pRbL > 0 ? pRbL : min(1.0, rbShare); const ll nRb0 = nRb; u64 tl = tc0;
        ll det = detAdds; ll a0 = nAdd; double rbDue = 0; ll evs = 0;
        for (ll it = 0;; it++) {
            if ((it & 31) == 0 || did) { double fr; double tn = 0;
                if (det) { fr = (double)(nAdd - a0) / det; if (fr >= 1) break; }
                else { tn = clk(); fr = (tn - c0) / T; if (fr >= 1) break; }
                did = false; s = hi * pow(lo / hi, schP == 1 ? fr : pow(fr, schP)); sNow = s; gcUp = min(0.5, s / max((size_t)50, pt.cand.size())); trace(fr, s);
                gNow = gHot >= 1 || s <= 0.5 ? 1 : s >= 1 ? gHot : gHot + (1 - gHot) * (1 - s) * 2;
                if (shrShare > 0) { if (s >= shrS) shrT0 = tn; else if (shrT - shrU0 < shrShare * (tn - shrT0)) { shrinkCopy(); tl = __rdtsc(); } }
                if (!ckpt.empty() && tn - lastCk > 60) { lastCk = tn; saveCk(tn - c0); }
                if (gpu && tn - lastDeep > deepEvery) { int r = deepMove(rng.u() < multiP); lastDeep = r < 0 ? tn - deepEvery + 0.003 : clk(); if (r >= 0) { nDeep++; did = true; tl = __rdtsc(); } }
                if (!det && rbShare > 0 && rbShare < 1 && nRb - nRb0 > 20 && tEv > 0) { double ce = tEv / max<ll>(1, evs), cr = tRb / (nRb - nRb0); pRb = min(1.0, rbShare / (1 - rbShare) * ce / cr * (tRb < rbShare / (1 - rbShare) * tEv ? 1.25 : 0.8)); } }
            if (chk && it % 997 == 5) selfCheck();
            // rates: add s per unit time, one removal per removable value and unit time
            if (evMode) { ensureR(); double tot = s + nM; if (!nM || rng.u() * tot < s) addOne(); else evRemove(); }
            else { double tot = s + nal; if (rng.u() * tot < s) addOne(); else remOne(); }
            evs++;
            if (det) { rbDue = (double)(nAdd - a0) * detRb; if (nRb < rbDue) { rebuildMove(); nRb++; } continue; }
            if (rbShare > 0 && rng.u() < pRb) { u64 t1 = __rdtsc(); tEv += (double)(t1 - tl); rebuildMove(); nRb++; tl = __rdtsc(); tRb += (double)(tl - t1); }
        }
        if (det) { double t = nowSec() - c0; printf("DET %s %.3f s, %.0f adds/s\n", P.id.c_str(), t, (nAdd - a0) / t); }
        pRbL = pRb;
    }
#include "gc_inc.h"
    ll detAdds = getenv("GC_DET") ? atoll(getenv("GC_DET")) : 0; double detRb = getenv("GC_DETRB") ? atof(getenv("GC_DETRB")) : 0.18;   // test mode: schedule by number of adds
    // GC_CHECK=1: compares the incremental structures with their definition
    bool bruteRem(int u) {   // closure of the starts over values (no triples used) covers V \ u ?
        set<u64> have(P.start.begin(), P.start.end()); bool hasOne = look(1) >= 0 && look(1) != u; if (hasOne) have.insert(1);
        for (bool ch = true; ch;) { ch = false; for (int i = 0; i < nal; i++) if (al[i] != u && !have.count(av[i])) { bool ok = false; for (u64 h : have) { invOps(av[i], h, L, [&](u64 w, int) { if (have.count(w)) ok = true; }); if (ok) break; } if (ok) { have.insert(av[i]); ch = true; } } }
        for (int i = 0; i < nal; i++) if (al[i] != u && !have.count(av[i])) return false;
        return true;
    }
    void selfCheck() {
        ensureR(); vector<int> bad; nChk++;
        if (!closureFull()) { nMiss++; fprintf(stderr, "%s CHECK: closure broken\n", P.id.c_str()); }
        for (int i = 0; i < nal; i++) { int u = al[i]; bool m = Mset[u >> 6] >> (u & 63) & 1, r = removable(u) && u != one && tryRemove(u); ns.clear(); if (m != r) { nMiss++; bool bf = bruteRem(u); fprintf(stderr, "%s CHECK: removable set differs for %llu: matrix %d tryRemove %d brute force %d\n", P.id.c_str(), val[u], (int)m, (int)r, (int)bf); } }
        syncPairs(); map<u64, int> mp; for (int i = 0; i < nal; i++) for (int j = i; j < nal; j++) fwdOps(av[i], av[j], L, [&](u64 r) { mp[r]++; });
        set<u64> c1, c2(pt.cand.begin(), pt.cand.end()); for (auto& pr : mp) { if (pr.second >= 2) c1.insert(pr.first); if ((int)pt.count(pr.first) != pr.second) { nMiss++; fprintf(stderr, "%s CHECK: count of %llu: %u %d\n", P.id.c_str(), pr.first, pt.count(pr.first), pr.second); break; } }
        if (c1 != c2 || c2.size() != pt.cand.size() || pt.live != mp.size()) { nMiss++; fprintf(stderr, "%s CHECK: candidates differ %zu %zu live %zu %zu\n", P.id.c_str(), c1.size(), pt.cand.size(), pt.live, mp.size()); }
for (int i = 0; i < nal; i++) if ((i && av[i] <= av[i - 1]) || val[al[i]] != av[i] || ah[i] != av[i] * HC || look(av[i]) != al[i] || !flt1(vf, VW, ah[i])) { nMiss++; fprintf(stderr, "CHECK: member list\n"); break; }
    }
};
