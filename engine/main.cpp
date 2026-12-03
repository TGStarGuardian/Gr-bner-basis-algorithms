// main.cpp: FIXED driver. Links with one algorithm file that defines gb::groebner().
//   gbrun INPUT.ms [OUT.txt] [STATS.json]     compute; print the reduced GB, one polynomial per line
//   gbrun --canon INPUT.ms MSOLVE_OUTPUT [OUT]  canonicalise msolve "-g 2" output the same way
#include "gb.hpp"
#include <chrono>

namespace gb { std::vector<Poly> groebner(const std::vector<Poly>& F); }

using namespace gb;

static void write_basis(const std::vector<Poly>& G, const char* path) {
    FILE* f = path ? std::fopen(path, "w") : stdout;
    for (auto& g : G) std::fprintf(f, "%s\n", poly_str(g).c_str());
    if (path) std::fclose(f);
}

int main(int argc, char** argv) {
    if (argc >= 4 && std::string(argv[1]) == "--canon") {
        read_system(read_file(argv[2]));                     // variables and characteristic
        std::string body = read_file(argv[3]), keep;
        size_t pos = 0;
        while (pos < body.size()) {
            size_t e = body.find('\n', pos); if (e == std::string::npos) e = body.size();
            std::string line = body.substr(pos, e - pos); pos = e + 1;
            if (line.empty() || line[0] == '#') continue;
            for (char& ch : line) if (ch == '[' || ch == ']' || ch == ':') ch = ' ';
            keep += line + "\n";
        }
        std::vector<Poly> G;
        for (auto& s : split_top(keep, ',')) { Poly f = parse_poly(s); if (!f.empty()) G.push_back(f); }
        write_basis(reduce_basis(G), argc > 4 ? argv[4] : nullptr);
        return 0;
    }
    if (argc < 2) { std::fprintf(stderr, "usage: gbrun INPUT.ms [OUT] [STATS]\n"); return 64; }
    auto F = read_system(read_file(argv[1]));
    C = Counters{};
    auto t0 = std::chrono::steady_clock::now();
    auto G = groebner(F);
    uint64_t alg_ops = C.field_ops();
    auto R = reduce_basis(G);
    double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    C.basis_size = G.size();
    for (auto& g : G) if (!g.empty()) C.max_degree = std::max<uint64_t>(C.max_degree, deg(g));
    write_basis(R, argc > 2 ? argv[2] : nullptr);
    FILE* s = argc > 3 ? std::fopen(argv[3], "w") : stderr;
    std::fprintf(s,
        "{\"field_ops\": %llu, \"alg_field_ops\": %llu, \"mul\": %llu, \"add\": %llu, \"inv\": %llu, "
        "\"pairs_created\": %llu, \"pairs_processed\": %llu, \"zero_reductions\": %llu, \"rounds\": %llu, "
        "\"max_rows\": %llu, \"max_cols\": %llu, \"max_nnz\": %llu, \"matrix_cells\": %llu, "
        "\"basis_size\": %llu, \"reduced_size\": %zu, \"max_degree\": %llu, \"mono_ops\": %llu, \"seconds\": %.6f}\n",
        (unsigned long long)C.field_ops(), (unsigned long long)alg_ops, (unsigned long long)C.mul,
        (unsigned long long)C.add, (unsigned long long)C.inv, (unsigned long long)C.pairs_created,
        (unsigned long long)C.pairs_processed, (unsigned long long)C.zero_reductions,
        (unsigned long long)C.rounds, (unsigned long long)C.max_rows, (unsigned long long)C.max_cols,
        (unsigned long long)C.max_nnz, (unsigned long long)C.matrix_cells, (unsigned long long)C.basis_size,
        R.size(), (unsigned long long)C.max_degree, (unsigned long long)C.mono, secs);
    if (argc > 3) std::fclose(s);
    return 0;
}
