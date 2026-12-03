// F4 (Faugère 1999) with Gebauer–Möller pair updates. Track A seed: the strategy hooks below are
// Evolve blocks; the framework between them is fixed. Correctness is checked externally against
// msolve, so a hook may do anything that keeps the output a Gröbner basis of the input ideal.
#include "gb.hpp"

namespace gb {

struct Pair { int i, j; Mon L; int sugar; };

struct State {                       // what the hooks may read
    std::vector<Poly> G;             // all basis elements ever added (monic)
    std::vector<char> active;        // active[k]: G[k] is still used for reduction and pairs
    std::vector<int> sugar;          // sugar degree of G[k]
    std::vector<Pair> B;             // pending pairs
    int round = 0;
};

struct Row { std::vector<int> col; std::vector<Fp> val; };   // sparse, columns increasing = monomials decreasing

// EVOLVE-BLOCK-START select_pairs
// Choose which pending pairs go into this round's matrix. Must return a non-empty subset of S.B
// (as indices into S.B). Default: the normal strategy, every pair of minimal lcm degree.
std::vector<int> select_pairs(const State& S) {
    int dmin = 1 << 30;
    for (auto& p : S.B) dmin = std::min<int>(dmin, p.L.deg);
    std::vector<int> sel;
    for (int k = 0; k < (int)S.B.size(); ++k) if (S.B[k].L.deg == dmin) sel.push_back(k);
    return sel;
}
// EVOLVE-BLOCK-END

// EVOLVE-BLOCK-START choose_reducer
// Symbolic preprocessing: pick the basis element whose multiple will reduce monomial m, or -1 for
// none. Any active k with lm(G[k]) | m is valid. Default: the first such element.
int choose_reducer(const State& S, const Mon& m) {
    for (int k = 0; k < (int)S.G.size(); ++k)
        if (S.active[k] && divides(lm(S.G[k]), m)) return k;
    return -1;
}
// EVOLVE-BLOCK-END

// EVOLVE-BLOCK-START row_order
// Order in which the non-pivot rows are reduced (indices into `rows`). Rows reduced earlier become
// pivots for later ones. Default: by leading column, then by fewest nonzeros.
void row_order(const State& S, const std::vector<Row>& rows, std::vector<int>& order) {
    std::stable_sort(order.begin(), order.end(), [&](int a, int b) {
        if (rows[a].col[0] != rows[b].col[0]) return rows[a].col[0] < rows[b].col[0];
        return rows[a].col.size() < rows[b].col.size();
    });
}
// EVOLVE-BLOCK-END

// EVOLVE-BLOCK-START after_round
// Called with the indices of the elements added in this round, after their pairs were created.
// May tail-reduce or otherwise post-process S.G (keeping each G[k] monic with the same leading
// monomial). Default: nothing.
void after_round(State& S, const std::vector<int>& added) {
}
// EVOLVE-BLOCK-END

// ------------------------------------------------------------------ fixed framework
static void add_element(State& S, Poly h, int s) {
    make_monic(h);
    int t = int(S.G.size());
    S.G.push_back(h); S.sugar.push_back(s); S.active.push_back(1);
    const Mon& lh = lm(S.G[t]);
    std::vector<Pair> N;
    for (int i = 0; i < t; ++i) if (S.active[i]) {
        Mon L = lcm(lm(S.G[i]), lh);
        N.push_back({i, t, L, std::max(S.sugar[i] + L.deg - lm(S.G[i]).deg, s + L.deg - lh.deg)});
    }
    std::vector<char> keep(N.size(), 1);
    for (size_t a = 0; a < N.size(); ++a)
        for (size_t b = 0; b < N.size() && keep[a]; ++b)
            if (a != b && N[b].L != N[a].L && divides(N[b].L, N[a].L)) keep[a] = 0;
    for (size_t a = 0; a < N.size(); ++a) if (keep[a]) {
        bool any_coprime = coprime(lm(S.G[N[a].i]), lh);
        std::vector<size_t> same{a};
        for (size_t b = a + 1; b < N.size(); ++b) if (keep[b] && N[b].L == N[a].L) {
            same.push_back(b); any_coprime |= coprime(lm(S.G[N[b].i]), lh);
        }
        for (size_t k = 1; k < same.size(); ++k) keep[same[k]] = 0;
        if (any_coprime) keep[a] = 0;
    }
    std::vector<Pair> B2;
    for (auto& p : S.B) {
        if (divides(lh, p.L) && lcm(lm(S.G[p.i]), lh) != p.L && lcm(lm(S.G[p.j]), lh) != p.L) continue;
        B2.push_back(p);
    }
    S.B.swap(B2);
    for (size_t a = 0; a < N.size(); ++a) if (keep[a]) { S.B.push_back(N[a]); C.pairs_created++; }
    for (int i = 0; i < t; ++i) if (S.active[i] && divides(lh, lm(S.G[i]))) S.active[i] = 0;
}

// One F4 round on the polynomials `L` (multiples of basis elements); returns new elements.
static std::vector<Poly> f4_reduce(State& S, std::vector<Poly> L) {
    std::unordered_map<Mon, int, MonHash> seen;          // monomial -> 1 once handled
    std::vector<Poly> rows = L;
    std::vector<Mon> todo;
    std::unordered_set<Mon, MonHash> leads;
    for (auto& f : L) leads.insert(lm(f));
    for (auto& f : L) for (auto& t : f) if (seen.emplace(t.m, 1).second && !leads.count(t.m)) todo.push_back(t.m);
    for (auto& m : leads) seen[m] = 1;
    while (!todo.empty()) {                               // symbolic preprocessing
        Mon m = todo.back(); todo.pop_back();
        int k = choose_reducer(S, m);
        if (k < 0) continue;
        Poly r = mul_mon(S.G[k], quo(m, lm(S.G[k])));
        for (size_t q = 1; q < r.size(); ++q) if (seen.emplace(r[q].m, 1).second) todo.push_back(r[q].m);
        rows.push_back(std::move(r));
    }
    std::vector<Mon> mons; mons.reserve(seen.size());
    for (auto& [m, _] : seen) mons.push_back(m);
    std::sort(mons.begin(), mons.end(), [](const Mon& a, const Mon& b) { return a > b; });
    std::unordered_map<Mon, int, MonHash> col;
    for (int c = 0; c < (int)mons.size(); ++c) col[mons[c]] = c;
    std::vector<Row> R(rows.size());
    uint64_t nnz = 0;
    for (size_t r = 0; r < rows.size(); ++r) {
        for (auto& t : rows[r]) { R[r].col.push_back(col[t.m]); R[r].val.push_back(t.c); }
        nnz += rows[r].size();
    }
    int ncols = int(mons.size());
    note_matrix(R.size(), ncols, nnz);
    // pivots: first row (reducers before pair rows) for each leading column
    std::vector<int> pivot(ncols, -1);
    std::vector<int> rest;
    for (int r = int(R.size()) - 1; r >= 0; --r) {          // reducer rows were appended last
        int c = R[r].col[0];
        if (pivot[c] < 0 && r >= (int)L.size()) pivot[c] = r;
    }
    for (int r = 0; r < (int)L.size(); ++r) {
        int c = R[r].col[0];
        if (pivot[c] < 0) pivot[c] = r; else rest.push_back(r);
    }
    for (int c = 0; c < ncols; ++c) if (pivot[c] >= 0 && !R[pivot[c]].val[0].is_one()) {   // make monic
        Row& p = R[pivot[c]]; Fp i = p.val[0].inv();
        for (auto& v : p.val) v = v * i;
    }
    row_order(S, R, rest);
    std::vector<Fp> acc(ncols);
    std::vector<Poly> out;
    for (int r : rest) {
        Row& row = R[r];
        for (size_t q = 0; q < row.col.size(); ++q) acc[row.col[q]] = row.val[q];
        int first = -1;
        for (int c = row.col[0]; c < ncols; ++c) {
            if (acc[c].is_zero()) continue;
            int pr = pivot[c];
            if (pr < 0) { if (first < 0) first = c; continue; }
            Fp f = acc[c];
            const Row& p = R[pr];
            acc[c] = Fp::zero();
            for (size_t q = 1; q < p.col.size(); ++q) acc[p.col[q]] = acc[p.col[q]] - f * p.val[q];
        }
        if (first < 0) { C.zero_reductions++; continue; }
        Row nr;
        for (int c = first; c < ncols; ++c) if (!acc[c].is_zero()) { nr.col.push_back(c); nr.val.push_back(acc[c]); acc[c] = Fp::zero(); }
        Fp i = nr.val[0].inv();
        for (auto& v : nr.val) v = v * i;
        R.push_back(nr);
        pivot[first] = int(R.size()) - 1;
        Poly h;
        for (size_t q = 0; q < nr.col.size(); ++q) h.push_back({mons[nr.col[q]], nr.val[q]});
        out.push_back(std::move(h));
    }
    return out;
}

std::vector<Poly> groebner(const std::vector<Poly>& F) {
    State S;
    std::vector<Poly> init(F.begin(), F.end());
    std::sort(init.begin(), init.end(), [](const Poly& a, const Poly& b) { return lm(a) < lm(b); });
    for (auto& f : init) {                                  // reduce inputs against each other
        std::vector<Poly> A;
        for (size_t k = 0; k < S.G.size(); ++k) if (S.active[k]) A.push_back(S.G[k]);
        Poly h = reduce_full(f, A);
        if (!h.empty()) add_element(S, h, deg(f));
    }
    while (!S.B.empty()) {
        S.round++;
        std::vector<int> sel = select_pairs(S);
        if (sel.empty()) sel.push_back(0);
        std::sort(sel.begin(), sel.end());
        sel.erase(std::unique(sel.begin(), sel.end()), sel.end());
        std::vector<Poly> L;
        std::unordered_set<std::string> dup;
        int s = 0;
        for (int k : sel) {
            const Pair& p = S.B[k];
            C.pairs_processed++;
            s = std::max(s, p.sugar);
            for (int g : {p.i, p.j}) {
                Mon u = quo(p.L, lm(S.G[g]));
                std::string key = std::to_string(g) + ":" + std::string((const char*)u.e, NV);
                if (dup.insert(key).second) L.push_back(mul_mon(S.G[g], u));
            }
        }
        std::vector<Pair> B2;
        std::vector<char> take(S.B.size(), 0);
        for (int k : sel) take[k] = 1;
        for (size_t k = 0; k < S.B.size(); ++k) if (!take[k]) B2.push_back(S.B[k]);
        S.B.swap(B2);
        std::vector<Poly> news = f4_reduce(S, L);
        std::sort(news.begin(), news.end(), [](const Poly& a, const Poly& b) { return lm(a) < lm(b); });
        std::vector<int> added;
        for (auto& h : news) { add_element(S, h, s); added.push_back(int(S.G.size()) - 1); }
        after_round(S, added);
    }
    std::vector<Poly> out;
    for (size_t k = 0; k < S.G.size(); ++k) if (S.active[k]) out.push_back(S.G[k]);
    return out;
}
}  // namespace gb
