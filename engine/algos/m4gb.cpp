// M4GB-style Buchberger (after Makarim–Stevens 2017): S-polynomials are reduced with a cache of
// reductors, one per reducible monomial m: a multiple of a basis element with leading monomial m
// whose tail was fully reduced when it was built. Pairs are handled with Gebauer–Möller and the
// sugar strategy.
#include "gb.hpp"

namespace gb {
// EVOLVE-BLOCK-START algorithm
struct Pair { int i, j; Mon L; int sugar; };

struct Cache {
    std::vector<Poly>* G;
    std::vector<char>* active;
    std::unordered_map<Mon, Poly, MonHash> red;           // m -> monic reductor with lm = m

    const Poly* get(const Mon& m) {
        auto it = red.find(m);
        if (it != red.end()) return &it->second;
        int k = -1;
        for (size_t q = 0; q < G->size(); ++q) if ((*active)[q] && divides(lm((*G)[q]), m)) { k = int(q); break; }
        if (k < 0) return nullptr;
        Poly r = mul_mon((*G)[k], quo(m, lm((*G)[k])));
        Poly tail(r.begin() + 1, r.end());
        Poly t = reduce(tail);
        t.insert(t.begin(), r[0]);
        return &(red[m] = std::move(t));
    }
    // full reduction: walk the terms from the top, subtracting cached reductors
    Poly reduce(Poly p) {
        Poly out;
        std::map<Mon, Fp, std::greater<Mon>> acc;
        for (auto& t : p) acc[t.m] = t.c;
        while (!acc.empty()) {
            auto it = acc.begin();
            Mon m = it->first; Fp c = it->second;
            acc.erase(it);
            const Poly* r = get(m);
            if (!r) { out.push_back({m, c}); continue; }
            for (size_t q = 1; q < r->size(); ++q) {
                auto& slot = acc[(*r)[q].m];
                slot = slot - c * (*r)[q].c;
                if (slot.is_zero()) acc.erase((*r)[q].m);
            }
        }
        return out;
    }
};

std::vector<Poly> groebner(const std::vector<Poly>& F) {
    std::vector<Poly> G;
    std::vector<int> sug;
    std::vector<char> active;
    std::vector<Pair> B;
    Cache cache{&G, &active, {}};

    auto update = [&](Poly h, int s) {
        make_monic(h);
        int t = int(G.size());
        G.push_back(h); sug.push_back(s); active.push_back(1);
        const Mon lh = lm(h);
        std::vector<Pair> N;
        for (int i = 0; i < t; ++i) if (active[i]) {
            Mon L = lcm(lm(G[i]), lh);
            N.push_back({i, t, L, std::max(sug[i] + L.deg - lm(G[i]).deg, s + L.deg - lh.deg)});
        }
        std::vector<char> keep(N.size(), 1);
        for (size_t a = 0; a < N.size(); ++a)
            for (size_t b = 0; b < N.size() && keep[a]; ++b)
                if (a != b && N[b].L != N[a].L && divides(N[b].L, N[a].L)) keep[a] = 0;
        for (size_t a = 0; a < N.size(); ++a) if (keep[a]) {
            bool any_coprime = coprime(lm(G[N[a].i]), lh);
            std::vector<size_t> same{a};
            for (size_t b = a + 1; b < N.size(); ++b) if (keep[b] && N[b].L == N[a].L) {
                same.push_back(b); any_coprime |= coprime(lm(G[N[b].i]), lh);
            }
            for (size_t k = 1; k < same.size(); ++k) keep[same[k]] = 0;
            if (any_coprime) keep[a] = 0;
        }
        std::vector<Pair> B2;
        for (auto& p : B) {
            if (divides(lh, p.L) && lcm(lm(G[p.i]), lh) != p.L && lcm(lm(G[p.j]), lh) != p.L) continue;
            B2.push_back(p);
        }
        B.swap(B2);
        for (size_t a = 0; a < N.size(); ++a) if (keep[a]) { B.push_back(N[a]); C.pairs_created++; }
        for (int i = 0; i < t; ++i) if (active[i] && divides(lh, lm(G[i]))) active[i] = 0;
        // cached reductors for multiples of lm(h) may now use deactivated elements: still valid
        // (any multiple with that leading monomial reduces it), so the cache is kept.
    };

    for (auto& f : F) {
        Poly h = cache.reduce(f);
        if (!h.empty()) update(h, deg(f));
    }
    while (!B.empty()) {
        size_t best = 0;
        for (size_t k = 1; k < B.size(); ++k)
            if (B[k].sugar < B[best].sugar || (B[k].sugar == B[best].sugar && B[k].L < B[best].L)) best = k;
        Pair p = B[best];
        B.erase(B.begin() + best);
        C.pairs_processed++;
        Poly h = cache.reduce(spoly(G[p.i], G[p.j]));
        if (h.empty()) { C.zero_reductions++; continue; }
        update(h, p.sugar);
    }
    std::vector<Poly> out;
    for (size_t k = 0; k < G.size(); ++k) if (active[k]) out.push_back(G[k]);
    return out;
}
// EVOLVE-BLOCK-END
}  // namespace gb
