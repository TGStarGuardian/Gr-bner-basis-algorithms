// Lazard / XL: degree-by-degree Gaussian elimination of Macaulay matrices. At each degree bound D
// the row space is the span of all multiples of the input of degree <= D; the reduced echelon
// form gives a candidate basis, accepted once every S-polynomial reduces to zero.
#include "gb.hpp"

namespace gb {
// EVOLVE-BLOCK-START algorithm
// Reduced row echelon form of the span of `rows` (sparse elimination with a dense accumulator).
static std::vector<Poly> echelon(const std::vector<Poly>& rows) {
    std::unordered_map<Mon, int, MonHash> col;
    std::vector<Mon> mons;
    for (auto& f : rows) for (auto& t : f) if (col.emplace(t.m, 0).second) mons.push_back(t.m);
    std::sort(mons.begin(), mons.end(), [](const Mon& a, const Mon& b) { return a > b; });
    for (int c = 0; c < (int)mons.size(); ++c) col[mons[c]] = c;
    int n = int(mons.size());
    uint64_t nnz = 0;
    for (auto& f : rows) nnz += f.size();
    note_matrix(rows.size(), n, nnz);
    std::vector<std::vector<std::pair<int, Fp>>> piv(n);          // pivot row per column
    std::vector<Fp> acc(n);
    std::vector<int> order(rows.size());
    for (size_t k = 0; k < rows.size(); ++k) order[k] = int(k);
    std::sort(order.begin(), order.end(), [&](int a, int b) { return rows[a].size() < rows[b].size(); });
    for (int r : order) {
        for (auto& t : rows[r]) acc[col[t.m]] = t.c;
        int first = -1;
        for (int c = col[lm(rows[r])]; c < n; ++c) {
            if (acc[c].is_zero()) continue;
            if (piv[c].empty()) { if (first < 0) first = c; continue; }
            Fp f = acc[c]; acc[c] = Fp::zero();
            for (size_t q = 1; q < piv[c].size(); ++q) acc[piv[c][q].first] = acc[piv[c][q].first] - f * piv[c][q].second;
        }
        if (first < 0) { C.zero_reductions++; continue; }
        std::vector<std::pair<int, Fp>> row;
        for (int c = first; c < n; ++c) if (!acc[c].is_zero()) { row.push_back({c, acc[c]}); acc[c] = Fp::zero(); }
        Fp i = row[0].second.inv();
        for (auto& [c, v] : row) v = v * i;
        piv[first] = std::move(row);
    }
    // back substitution: make every pivot row reduced with respect to the later pivots
    for (int c = n - 1; c >= 0; --c) {
        if (piv[c].empty()) continue;
        for (auto& [q, v] : piv[c]) acc[q] = v;
        for (int d = c + 1; d < n; ++d) {
            if (acc[d].is_zero() || piv[d].empty()) continue;
            Fp f = acc[d]; acc[d] = Fp::zero();
            for (size_t q = 1; q < piv[d].size(); ++q) acc[piv[d][q].first] = acc[piv[d][q].first] - f * piv[d][q].second;
        }
        std::vector<std::pair<int, Fp>> row;
        for (int d = c; d < n; ++d) if (!acc[d].is_zero()) { row.push_back({d, acc[d]}); acc[d] = Fp::zero(); }
        piv[c] = std::move(row);
    }
    std::vector<Poly> out;
    for (int c = 0; c < n; ++c) if (!piv[c].empty()) {
        Poly f;
        for (auto& [q, v] : piv[c]) f.push_back({mons[q], v});
        out.push_back(std::move(f));
    }
    return out;
}

static bool is_groebner(const std::vector<Poly>& G) {
    for (size_t i = 0; i < G.size(); ++i)
        for (size_t j = i + 1; j < G.size(); ++j) {
            if (coprime(lm(G[i]), lm(G[j]))) continue;
            C.pairs_processed++;
            if (!reduce_full(spoly(G[i], G[j]), G).empty()) return false;
        }
    return true;
}

std::vector<Poly> groebner(const std::vector<Poly>& F) {
    int D = 1 << 30, Dmax = 0;
    for (auto& f : F) { D = std::min(D, deg(f)); Dmax = std::max(Dmax, deg(f)); }
    std::vector<Poly> F0;
    for (auto& f : F) if (deg(f) == D) F0.push_back(f);
    std::vector<Poly> E = echelon(F0);
    while (true) {
        // minimal candidate basis from the echelon form
        std::vector<Poly> Gc;
        std::vector<Poly> sorted = E;
        std::sort(sorted.begin(), sorted.end(), [](const Poly& a, const Poly& b) { return lm(a) < lm(b); });
        for (auto& g : sorted) {
            bool red = false;
            for (auto& h : Gc) if (divides(lm(h), lm(g))) { red = true; break; }
            if (!red) Gc.push_back(g);
        }
        if (D >= Dmax && is_groebner(Gc)) return Gc;   // every input is in the span from Dmax on
        // next degree: echelon rows plus every variable multiple of the rows of top degree
        D++;
        std::vector<Poly> rows = E;
        for (auto& f : E) {
            if (deg(f) != D - 1) continue;
            for (int v = 0; v < NV; ++v) rows.push_back(mul_mon(f, var_mon(v)));
        }
        for (auto& f : F) if (deg(f) == D) rows.push_back(f);
        E = echelon(rows);
    }
}
// EVOLVE-BLOCK-END
}  // namespace gb
