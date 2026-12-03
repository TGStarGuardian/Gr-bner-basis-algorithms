// Involutive completion with Janet division (Gerdt–Blinkov 1998, simplified). The result is a
// Janet basis, which is a Gröbner basis; the driver reduces it.
#include "gb.hpp"

namespace gb {
// EVOLVE-BLOCK-START algorithm
struct JElem { Poly p; int id; };

// Janet multiplicative variables of every element of U (variables x_0 > ... > x_{n-1}).
static std::vector<std::vector<char>> janet_mult(const std::vector<JElem>& U) {
    size_t N = U.size();
    std::vector<std::vector<char>> mult(N, std::vector<char>(NV, 0));
    for (size_t a = 0; a < N; ++a) {
        const Mon& u = lm(U[a].p);
        for (int i = NV - 1; i >= 0; --i) {
            // class: elements agreeing with u in every variable after i
            int mx = 0;
            for (size_t b = 0; b < N; ++b) {
                const Mon& v = lm(U[b].p);
                bool same = true;
                for (int j = i + 1; j < NV; ++j) if (v.e[j] != u.e[j]) { same = false; break; }
                if (same) mx = std::max<int>(mx, v.e[i]);
            }
            mult[a][i] = (u.e[i] == mx);
        }
    }
    return mult;
}

static bool inv_divides(const Mon& u, const std::vector<char>& mult, const Mon& m) {
    if (!divides(u, m)) return false;
    for (int i = 0; i < NV; ++i) if (m.e[i] > u.e[i] && !mult[i]) return false;
    return true;
}

// Full involutive normal form of p with respect to U.
static Poly inv_nf(Poly p, const std::vector<JElem>& U, const std::vector<std::vector<char>>& mult) {
    Poly r;
    while (!p.empty()) {
        const Term t = p.front();
        int k = -1;
        for (size_t a = 0; a < U.size(); ++a) if (inv_divides(lm(U[a].p), mult[a], t.m)) { k = int(a); break; }
        if (k < 0) { r.push_back(t); p.erase(p.begin()); continue; }
        p = sub_mul(p, t.c, quo(t.m, lm(U[k].p)), U[k].p);    // U[k] is monic
    }
    return r;
}

std::vector<Poly> groebner(const std::vector<Poly>& F) {
    std::vector<JElem> G;
    std::vector<Poly> Q(F.begin(), F.end());
    std::set<std::pair<int, int>> done;                 // (element id, variable) prolongations made
    int next_id = 0;
    while (true) {
        while (!Q.empty()) {
            size_t best = 0;
            for (size_t k = 1; k < Q.size(); ++k) if (lm(Q[k]) < lm(Q[best])) best = k;
            Poly p = Q[best];
            Q.erase(Q.begin() + best);
            C.pairs_processed++;
            Poly h = inv_nf(p, G, janet_mult(G));
            if (h.empty()) { C.zero_reductions++; continue; }
            make_monic(h);
            // elements whose leading monomial is a proper multiple of lm(h) go back to the queue
            std::vector<JElem> keep;
            for (auto& g : G) {
                if (divides(lm(h), lm(g.p)) && lm(h) != lm(g.p)) Q.push_back(g.p);
                else keep.push_back(g);
            }
            G.swap(keep);
            G.push_back({h, next_id++});
        }
        // non-multiplicative prolongations not yet examined
        auto mult = janet_mult(G);
        for (size_t a = 0; a < G.size(); ++a)
            for (int i = 0; i < NV; ++i)
                if (!mult[a][i] && done.insert({G[a].id, i}).second) {
                    Q.push_back(mul_mon(G[a].p, var_mon(i)));
                    C.pairs_created++;
                }
        if (Q.empty()) break;
    }
    std::vector<Poly> out;
    for (auto& g : G) out.push_back(g.p);
    return out;
}
// EVOLVE-BLOCK-END
}  // namespace gb
