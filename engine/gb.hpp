// gb.hpp: shared core for the Gröbner basis engine over GF(p), grevlex.
//
// This file is FIXED: evolved code may call it but never changes it. All field arithmetic goes
// through `Fp`, whose operators increment global counters; the counters are the deterministic
// "work" scores. Trivial operations (adding 0, multiplying by 0 or 1, inverting 1) and exact
// cancellations (x - x, x + (-x): the known-zero leading term of a reduction step) are free, as in
// any real implementation, so only essential arithmetic is counted. Evolved code must not do coefficient arithmetic any other way (a lint stage
// rejects `%`, `raw_` and integer access to coefficients inside Evolve blocks).
#pragma once
#include <algorithm>
#include <cctype>
#include <tuple>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <queue>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace gb {

// ------------------------------------------------------------------ counters
struct Counters {
    uint64_t mul = 0, add = 0, inv = 0;
    uint64_t mono = 0;                    // monomial work: every operation on Mon (compare, equal, hash, divides, lcm, product, quotient, coprime, var_mon)
    uint64_t pairs_created = 0, pairs_processed = 0, zero_reductions = 0;
    uint64_t rounds = 0, max_rows = 0, max_cols = 0, max_nnz = 0, matrix_cells = 0;
    uint64_t basis_size = 0, max_degree = 0;
    uint64_t field_ops() const { return mul + add + inv; }
};
inline Counters C;

inline void note_matrix(uint64_t rows, uint64_t cols, uint64_t nnz) {
    C.rounds++;
    C.max_rows = std::max(C.max_rows, rows);
    C.max_cols = std::max(C.max_cols, cols);
    C.max_nnz = std::max(C.max_nnz, nnz);
    C.matrix_cells += rows * cols;
}

// ------------------------------------------------------------------ field
inline uint32_t P = 2147483647u;

class Fp {
    uint32_t v_ = 0;
    struct Raw {};
    Fp(uint32_t v, Raw) : v_(v) {}
public:
    Fp() = default;
    static Fp raw_from(uint64_t x) { return Fp(uint32_t(x % P), Raw{}); }   // parsing only
    static Fp zero() { return Fp(); }
    static Fp one() { return Fp(1, Raw{}); }
    uint32_t raw_value() const { return v_; }                              // printing only
    bool is_zero() const { return v_ == 0; }
    bool is_one() const { return v_ == 1; }
    bool operator==(const Fp& o) const { return v_ == o.v_; }
    bool operator!=(const Fp& o) const { return v_ != o.v_; }
    friend Fp operator+(Fp a, Fp b) { if (a.v_ && b.v_ && a.v_ + b.v_ != P) C.add++; uint32_t s = a.v_ + b.v_; if (s >= P) s -= P; return Fp(s, Raw{}); }
    friend Fp operator-(Fp a, Fp b) { if (a.v_ && b.v_ && a.v_ != b.v_) C.add++; return Fp(a.v_ >= b.v_ ? a.v_ - b.v_ : a.v_ + P - b.v_, Raw{}); }
    friend Fp operator-(Fp a) { return Fp(a.v_ ? P - a.v_ : 0, Raw{}); }
    friend Fp operator*(Fp a, Fp b) { if (a.v_ > 1 && b.v_ > 1) C.mul++; return Fp(uint32_t((uint64_t)a.v_ * b.v_ % P), Raw{}); }
    Fp inv() const {
        if (v_ != 1) C.inv++;
        int64_t t = 0, nt = 1, r = P, nr = v_;
        while (nr) { int64_t q = r / nr; std::tie(t, nt) = std::make_pair(nt, t - q * nt); std::tie(r, nr) = std::make_pair(nr, r - q * nr); }
        if (t < 0) t += P;
        return Fp(uint32_t(t), Raw{});
    }
};

// ------------------------------------------------------------------ monomials
#ifndef GB_MAXV
#define GB_MAXV 32
#endif
constexpr int MAXV = GB_MAXV;           // build with -DGB_MAXV=128 for systems with more variables
inline int NV = 0;                       // number of variables
inline std::vector<std::string> VARS;

struct Mon {
    uint8_t e[MAXV] = {0};
    uint16_t deg = 0;
    bool operator==(const Mon& o) const;
    bool operator!=(const Mon& o) const { return !(*this == o); }
};

inline bool Mon::operator==(const Mon& o) const { C.mono++; return deg == o.deg && std::memcmp(e, o.e, NV) == 0; }

// grevlex: higher degree first; ties broken by the last variable (smaller exponent is larger).
inline int cmp(const Mon& a, const Mon& b) {
    C.mono++;
    if (a.deg != b.deg) return a.deg > b.deg ? 1 : -1;
    for (int i = NV - 1; i >= 0; --i)
        if (a.e[i] != b.e[i]) return a.e[i] < b.e[i] ? 1 : -1;
    return 0;
}
inline bool operator<(const Mon& a, const Mon& b) { return cmp(a, b) < 0; }
inline bool operator>(const Mon& a, const Mon& b) { return cmp(a, b) > 0; }

inline Mon operator*(const Mon& a, const Mon& b) {
    C.mono++;
    Mon r;
    for (int i = 0; i < NV; ++i) {
        unsigned s = unsigned(a.e[i]) + b.e[i];
        if (s > 255) { std::fprintf(stderr, "exponent overflow\n"); std::exit(70); }
        r.e[i] = uint8_t(s);
    }
    r.deg = uint16_t(a.deg + b.deg);
    return r;
}
inline bool divides(const Mon& a, const Mon& b) {   // a | b
    C.mono++;
    if (a.deg > b.deg) return false;
    for (int i = 0; i < NV; ++i) if (a.e[i] > b.e[i]) return false;
    return true;
}
inline Mon quo(const Mon& b, const Mon& a) {         // b / a, assumes a | b
    C.mono++;
    Mon r;
    for (int i = 0; i < NV; ++i) r.e[i] = uint8_t(b.e[i] - a.e[i]);
    r.deg = uint16_t(b.deg - a.deg);
    return r;
}
inline Mon lcm(const Mon& a, const Mon& b) {
    C.mono++;
    Mon r; int d = 0;
    for (int i = 0; i < NV; ++i) { r.e[i] = std::max(a.e[i], b.e[i]); d += r.e[i]; }
    r.deg = uint16_t(d);
    return r;
}
inline bool coprime(const Mon& a, const Mon& b) {
    C.mono++;
    for (int i = 0; i < NV; ++i) if (a.e[i] && b.e[i]) return false;
    return true;
}
inline Mon var_mon(int i) { C.mono++; Mon m; m.e[i] = 1; m.deg = 1; return m; }

struct MonHash {
    size_t operator()(const Mon& m) const {
        C.mono++;
        uint64_t h = 1469598103934665603ull;
        for (int i = 0; i < NV; ++i) { h ^= m.e[i]; h *= 1099511628211ull; }
        return size_t(h);
    }
};

// ------------------------------------------------------------------ polynomials
struct Term { Mon m; Fp c; };
using Poly = std::vector<Term>;          // terms in strictly decreasing grevlex order, no zeros

inline const Mon& lm(const Poly& f) { return f.front().m; }
inline Fp lc(const Poly& f) { return f.front().c; }
inline int deg(const Poly& f) { int d = 0; for (auto& t : f) d = std::max<int>(d, t.m.deg); return d; }

inline void make_monic(Poly& f) {
    if (f.empty() || f[0].c.is_one()) return;
    Fp i = f[0].c.inv();
    f[0].c = Fp::one();
    for (size_t k = 1; k < f.size(); ++k) f[k].c = f[k].c * i;
}
inline Poly mul_term(const Poly& f, const Mon& m, Fp c) {
    Poly r; r.reserve(f.size());
    for (auto& t : f) r.push_back({t.m * m, c.is_one() ? t.c : t.c * c});
    return r;
}
inline Poly mul_mon(const Poly& f, const Mon& m) { return mul_term(f, m, Fp::one()); }

// a - c*m*b
inline Poly sub_mul(const Poly& a, Fp c, const Mon& m, const Poly& b) {
    Poly r; r.reserve(a.size() + b.size());
    size_t i = 0, j = 0;
    while (i < a.size() || j < b.size()) {
        if (j == b.size()) { r.push_back(a[i++]); continue; }
        Mon bm = b[j].m * m;
        if (i == a.size()) { r.push_back({bm, -(c * b[j].c)}); ++j; continue; }
        int s = cmp(a[i].m, bm);
        if (s > 0) r.push_back(a[i++]);
        else if (s < 0) { r.push_back({bm, -(c * b[j].c)}); ++j; }
        else { Fp v = a[i].c - c * b[j].c; if (!v.is_zero()) r.push_back({a[i].m, v}); ++i; ++j; }
    }
    return r;
}
inline Poly spoly(const Poly& f, const Poly& g) {
    Mon L = lcm(lm(f), lm(g));
    Poly a = mul_term(f, quo(L, lm(f)), lc(f).inv() * lc(g));   // lc(g)/lc(f) * (L/lm f) * f
    return sub_mul(a, Fp::one(), quo(L, lm(g)), g);
}

// Full reduction (top and tail) of f by G, first divisor in G's order. A generic helper.
inline Poly reduce_full(Poly f, const std::vector<Poly>& G) {
    Poly r;
    while (!f.empty()) {
        const Term& t = f.front();
        const Poly* d = nullptr;
        for (auto& g : G) if (!g.empty() && divides(lm(g), t.m)) { d = &g; break; }
        if (!d) { r.push_back(t); f.erase(f.begin()); continue; }
        Fp c = t.c * lc(*d).inv();
        f = sub_mul(f, c, quo(t.m, lm(*d)), *d);
    }
    return r;
}

// Reduced Gröbner basis from any Gröbner basis (used by the driver on every algorithm's output).
inline std::vector<Poly> reduce_basis(std::vector<Poly> G) {
    G.erase(std::remove_if(G.begin(), G.end(), [](const Poly& g) { return g.empty(); }), G.end());
    for (auto& g : G) make_monic(g);
    std::sort(G.begin(), G.end(), [](const Poly& a, const Poly& b) { return lm(a) < lm(b); });
    std::vector<Poly> M;                                      // minimal basis
    for (auto& g : G) {
        bool red = false;
        for (auto& h : M) if (divides(lm(h), lm(g))) { red = true; break; }
        if (!red) M.push_back(g);
    }
    for (size_t i = 0; i < M.size(); ++i) {
        std::vector<Poly> others;
        for (size_t j = 0; j < M.size(); ++j) if (j != i) others.push_back(M[j]);
        Poly tail(M[i].begin() + 1, M[i].end());
        Poly r = reduce_full(tail, others);
        r.insert(r.begin(), M[i][0]);
        M[i] = r;
    }
    return M;
}

// ------------------------------------------------------------------ I/O (msolve format)
// line 1: variables, comma separated; line 2: characteristic; rest: polynomials, comma separated.
inline Poly parse_poly(const std::string& s) {
    std::map<Mon, Fp, std::greater<Mon>> acc;
    size_t i = 0, n = s.size();
    auto skip = [&] { while (i < n && (s[i] == ' ' || s[i] == '\n' || s[i] == '\r' || s[i] == '\t')) ++i; };
    while (true) {
        skip();
        if (i >= n) break;
        bool neg = false;
        while (i < n && (s[i] == '+' || s[i] == '-')) { if (s[i] == '-') neg = !neg; ++i; skip(); }
        uint64_t coef = 1; bool have = false;
        Mon m;
        while (i < n && s[i] != '+' && s[i] != '-') {
            skip();
            if (std::isdigit((unsigned char)s[i])) {
                uint64_t v = 0;
                while (i < n && std::isdigit((unsigned char)s[i])) { v = (v * 10 + (s[i] - '0')) % P; ++i; }
                coef = have ? coef * v % P : v; have = true;
            } else {
                size_t st = i;
                while (i < n && (std::isalnum((unsigned char)s[i]) || s[i] == '_')) ++i;
                std::string name = s.substr(st, i - st);
                int vi = int(std::find(VARS.begin(), VARS.end(), name) - VARS.begin());
                if (vi >= NV) { std::fprintf(stderr, "unknown variable '%s'\n", name.c_str()); std::exit(65); }
                unsigned ex = 1;
                skip();
                if (i < n && s[i] == '^') { ++i; skip(); ex = 0; while (i < n && std::isdigit((unsigned char)s[i])) ex = ex * 10 + (s[i++] - '0'); }
                Mon x; x.e[vi] = uint8_t(ex); x.deg = uint16_t(ex);
                m = m * x;
            }
            skip();
            if (i < n && s[i] == '*') { ++i; continue; }
            skip();
            if (i < n && s[i] != '+' && s[i] != '-') { std::fprintf(stderr, "parse error near '%s'\n", s.substr(i, 20).c_str()); std::exit(65); }
        }
        Fp c = Fp::raw_from(neg ? (P - coef % P) % P : coef);
        uint64_t save[3] = {C.mul, C.add, C.inv};
        auto it = acc.find(m);
        if (it == acc.end()) acc[m] = c; else it->second = it->second + c;
        C.mul = save[0]; C.add = save[1]; C.inv = save[2];   // parsing is not counted
    }
    Poly f;
    for (auto& [m, c] : acc) if (!c.is_zero()) f.push_back({m, c});
    return f;
}

inline std::vector<std::string> split_top(const std::string& s, char sep) {
    std::vector<std::string> out; std::string cur;
    for (char ch : s) { if (ch == sep) { out.push_back(cur); cur.clear(); } else cur += ch; }
    if (!cur.empty()) out.push_back(cur);
    return out;
}

inline std::string read_file(const char* path) {
    FILE* f = std::fopen(path, "rb");
    if (!f) { std::fprintf(stderr, "cannot open %s\n", path); std::exit(66); }
    std::string s; char buf[65536]; size_t k;
    while ((k = std::fread(buf, 1, sizeof buf, f)) > 0) s.append(buf, k);
    std::fclose(f);
    return s;
}

// Reads an msolve input file, or (canon=true) msolve's "-g 2" output after the header.
inline std::vector<Poly> read_system(const std::string& text, bool msolve_output = false) {
    std::vector<std::string> lines;
    std::string body;
    size_t pos = 0; int ln = 0;
    while (pos < text.size()) {
        size_t e = text.find('\n', pos); if (e == std::string::npos) e = text.size();
        std::string line = text.substr(pos, e - pos); pos = e + 1;
        if (!line.empty() && line[0] == '#') continue;
        if (ln == 0) { VARS.clear(); for (auto& v : split_top(line, ',')) { std::string t; for (char ch : v) if (!std::isspace((unsigned char)ch)) t += ch; VARS.push_back(t); } NV = int(VARS.size()); }
        else if (ln == 1) { P = uint32_t(std::strtoul(line.c_str(), nullptr, 10)); }
        else body += line + "\n";
        ++ln;
    }
    if (NV > MAXV) { std::fprintf(stderr, "too many variables\n"); std::exit(65); }
    if (msolve_output) {
        for (char& ch : body) if (ch == '[' || ch == ']' || ch == ':') ch = ' ';
    }
    std::vector<Poly> F;
    for (auto& s : split_top(body, ',')) { Poly f = parse_poly(s); if (!f.empty()) F.push_back(f); }
    return F;
}

inline std::string poly_str(const Poly& f) {
    std::string s;
    for (size_t k = 0; k < f.size(); ++k) {
        if (k) s += "+";
        s += std::to_string(f[k].c.raw_value());
        for (int i = 0; i < NV; ++i) if (f[k].m.e[i]) { s += "*" + VARS[i]; if (f[k].m.e[i] > 1) s += "^" + std::to_string(f[k].m.e[i]); }
    }
    return s.empty() ? "0" : s;
}

}  // namespace gb
