// Signature-based Gröbner basis algorithm in the GVW / sGB style (Gao–Volny–Wang 2016;
// Roune–Stillman 2012; Eder–Faugère 2017 survey). J-pairs are processed one signature at a time;
// for each signature the canonical rewriter is reduced by regular top reductions.
// Track A seed: the module order, the rewrite order, the pair order and the reduction policy are
// Evolve blocks. Correctness is checked externally against msolve.
#include "gb.hpp"

namespace gb {

struct Sig { Mon m; int idx; };                       // m * e_idx
inline Sig smul(const Mon& t, const Sig& s) { return {t * s.m, s.idx}; }
inline bool sdivides(const Sig& a, const Sig& b) { return a.idx == b.idx && divides(a.m, b.m); }
inline bool seq(const Sig& a, const Sig& b) { return a.idx == b.idx && a.m == b.m; }

struct Elem { Sig s; Poly p; };                       // labelled polynomial, p monic

struct State {                                        // what the hooks may read
    std::vector<Mon> lmf;                             // leading monomials of the input f_i
    std::vector<Elem> G;                              // basis, in insertion order
    std::vector<Sig> H;                               // known syzygy signatures
};

// EVOLVE-BLOCK-START module_order
// Strict module monomial order on signatures; must satisfy a < b => t*a < t*b. Default: position
// over term (incremental), larger index is larger, then grevlex on the monomial.
bool sig_less(const State& S, const Sig& a, const Sig& b) {
    if (a.idx != b.idx) return a.idx < b.idx;
    return a.m < b.m;
}
// EVOLVE-BLOCK-END

// EVOLVE-BLOCK-START rewriter
// Among basis elements k with sig(G[k]) | T (candidates, non-empty), return the one whose multiple
// (T/sig(G[k])) * G[k] is reduced for signature T. Default (GVW): smallest leading monomial of the
// multiple; ties go to the element added last.
int choose_rewriter(const State& S, const Sig& T, const std::vector<int>& cand) {
    int best = cand[0];
    Mon bl = quo(T.m, S.G[best].s.m) * lm(S.G[best].p);
    for (int k : cand) {
        Mon l = quo(T.m, S.G[k].s.m) * lm(S.G[k].p);
        if (l < bl || (l == bl && k > best)) { best = k; bl = l; }
    }
    return best;
}
// EVOLVE-BLOCK-END

// EVOLVE-BLOCK-START pair_order
// Priority of a pending J-pair with signature T and polynomial leading monomial L: the queue pops
// the pair for which pair_before(a, b) is false against every other b. Default: increasing
// signature (required by the classical correctness proof).
bool pair_before(const State& S, const Sig& Ta, const Mon& La, const Sig& Tb, const Mon& Lb) {
    return sig_less(S, Ta, Tb);
}
// EVOLVE-BLOCK-END

// EVOLVE-BLOCK-START reduction
// Regular reduction of h with signature T. A reducer k with lm(G[k]) | m (for a term m of h) is
// regular if t*sig(G[k]) < T with t = m / lm(G[k]). Default: top reductions only, first regular
// reducer in insertion order.
int find_reducer(const State& S, const Sig& T, const Mon& m) {
    for (int k = 0; k < (int)S.G.size(); ++k) {
        const Elem& g = S.G[k];
        if (!divides(lm(g.p), m)) continue;
        if (sig_less(S, smul(quo(m, lm(g.p)), g.s), T)) return k;
    }
    return -1;
}

Poly regular_reduce(const State& S, const Sig& T, Poly h) {
    while (!h.empty()) {
        int k = find_reducer(S, T, lm(h));
        if (k < 0) break;
        const Poly& g = S.G[k].p;
        h = sub_mul(h, lc(h), quo(lm(h), lm(g)), g);
    }
    return h;
}
// EVOLVE-BLOCK-END

// ------------------------------------------------------------------ fixed framework
struct JPair { Sig T; Mon L; int gen; };            // gen >= 0: basis element; gen < 0: input -gen-1

std::vector<Poly> groebner(const std::vector<Poly>& F) {
    State S;
    for (auto& f : F) S.lmf.push_back(lm(f));
    auto cmp = [&](const JPair& a, const JPair& b) { return pair_before(S, b.T, b.L, a.T, a.L); };
    std::priority_queue<JPair, std::vector<JPair>, decltype(cmp)> Q(cmp);
    auto syz = [&](const Sig& T) {
        for (auto& h : S.H) if (sdivides(h, T)) return true;
        return false;
    };
    for (int i = 0; i < (int)F.size(); ++i) { Mon one; Q.push({{one, i}, lm(F[i]), -i - 1}); C.pairs_created++; }

    bool have_last = false; Sig last{};
    while (!Q.empty()) {
        JPair jp = Q.top(); Q.pop();
        if (have_last && seq(jp.T, last)) continue;     // one J-pair per signature
        if (syz(jp.T)) continue;                        // syzygy criterion
        have_last = true; last = jp.T;
        // rewrite criterion: reduce the canonical rewriter's multiple
        std::vector<int> cand;
        for (int k = 0; k < (int)S.G.size(); ++k) if (sdivides(S.G[k].s, jp.T)) cand.push_back(k);
        Poly h;
        if (!cand.empty()) {
            int r = choose_rewriter(S, jp.T, cand);
            h = mul_mon(S.G[r].p, quo(jp.T.m, S.G[r].s.m));
        } else if (jp.gen < 0) {
            h = F[-jp.gen - 1];
        } else {
            h = mul_mon(S.G[jp.gen].p, quo(jp.T.m, S.G[jp.gen].s.m));
        }
        C.pairs_processed++;
        h = regular_reduce(S, jp.T, h);
        if (h.empty()) { S.H.push_back(jp.T); C.zero_reductions++; continue; }
        // singular (super) top reducibility: same leading monomial ratio and same signature
        bool singular = false;
        for (auto& g : S.G)
            if (divides(lm(g.p), lm(h)) && seq(smul(quo(lm(h), lm(g.p)), g.s), jp.T)) { singular = true; break; }
        if (singular) continue;
        make_monic(h);
        int t = int(S.G.size());
        S.G.push_back({jp.T, h});
        const Elem& gn = S.G[t];
        for (int i = 0; i < t; ++i) {
            const Elem& gi = S.G[i];
            // Koszul syzygy signature of the pair
            Sig a = smul(lm(gi.p), gn.s), b = smul(lm(gn.p), gi.s);
            if (!seq(a, b)) S.H.push_back(sig_less(S, a, b) ? b : a);
            // J-pair
            Mon L = lcm(lm(gi.p), lm(gn.p));
            Sig si = smul(quo(L, lm(gi.p)), gi.s), sn = smul(quo(L, lm(gn.p)), gn.s);
            if (seq(si, sn)) continue;
            JPair j = sig_less(S, si, sn) ? JPair{sn, L, t} : JPair{si, L, i};
            if (syz(j.T)) continue;
            Q.push(j); C.pairs_created++;
        }
    }
    std::vector<Poly> out;
    for (auto& g : S.G) out.push_back(g.p);
    return out;
}
}  // namespace gb
