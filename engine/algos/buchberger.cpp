// Buchberger's algorithm with the Gebauer–Möller criteria and the sugar selection strategy.
#include "gb.hpp"

namespace gb {
// EVOLVE-BLOCK-START algorithm
struct Pair { int i, j; Mon L; int sugar; };

std::vector<Poly> groebner(const std::vector<Poly>& F) {
    std::vector<Poly> G;
    std::vector<int> sug;
    std::vector<char> active;
    std::vector<Pair> B;

    auto active_basis = [&] {
        std::vector<Poly> A;
        for (size_t k = 0; k < G.size(); ++k) if (active[k]) A.push_back(G[k]);
        return A;
    };

    // Gebauer–Möller update with a new element h of sugar s.
    auto update = [&](Poly h, int s) {
        make_monic(h);
        int t = int(G.size());
        G.push_back(h); sug.push_back(s); active.push_back(1);
        const Mon& lh = lm(h);
        // new pairs (i, t)
        std::vector<Pair> N;
        for (int i = 0; i < t; ++i) if (active[i]) {
            Mon L = lcm(lm(G[i]), lh);
            int si = sug[i] + (L.deg - lm(G[i]).deg), st = s + (L.deg - lh.deg);
            N.push_back({i, t, L, std::max(si, st)});
        }
        std::vector<char> keep(N.size(), 1);
        // chain criterion among new pairs: drop (i,t) if some (j,t) has lcm properly dividing it
        for (size_t a = 0; a < N.size(); ++a)
            for (size_t b = 0; b < N.size() && keep[a]; ++b)
                if (a != b && N[b].L != N[a].L && divides(N[b].L, N[a].L)) keep[a] = 0;
        // equal lcms: keep one, and none if any of them is coprime
        for (size_t a = 0; a < N.size(); ++a) if (keep[a]) {
            bool any_coprime = coprime(lm(G[N[a].i]), lh);
            std::vector<size_t> same{a};
            for (size_t b = a + 1; b < N.size(); ++b) if (keep[b] && N[b].L == N[a].L) {
                same.push_back(b); any_coprime |= coprime(lm(G[N[b].i]), lh);
            }
            for (size_t k = 1; k < same.size(); ++k) keep[same[k]] = 0;
            if (any_coprime) keep[a] = 0;
        }
        // old pairs: drop (i,j) if lm(h) | lcm(i,j) and both lcm(i,h), lcm(j,h) differ from it
        std::vector<Pair> B2;
        for (auto& p : B) {
            if (divides(lh, p.L) && lcm(lm(G[p.i]), lh) != p.L && lcm(lm(G[p.j]), lh) != p.L) continue;
            B2.push_back(p);
        }
        B.swap(B2);
        for (size_t a = 0; a < N.size(); ++a) if (keep[a]) { B.push_back(N[a]); C.pairs_created++; }
        // elements whose leading monomial is divisible by lm(h) are no longer needed for reduction
        for (int i = 0; i < t; ++i) if (active[i] && divides(lh, lm(G[i]))) active[i] = 0;
    };

    for (auto& f : F) {
        Poly h = reduce_full(f, active_basis());
        if (!h.empty()) update(h, deg(f));
    }
    while (!B.empty()) {
        // sugar strategy: smallest sugar, then smallest lcm
        size_t best = 0;
        for (size_t k = 1; k < B.size(); ++k)
            if (B[k].sugar < B[best].sugar || (B[k].sugar == B[best].sugar && B[k].L < B[best].L)) best = k;
        Pair p = B[best];
        B.erase(B.begin() + best);
        C.pairs_processed++;
        Poly h = reduce_full(spoly(G[p.i], G[p.j]), active_basis());
        if (h.empty()) { C.zero_reductions++; continue; }
        update(h, p.sugar);
    }
    return active_basis();
}
// EVOLVE-BLOCK-END
}  // namespace gb
