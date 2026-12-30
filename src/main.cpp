#include "batch.hpp"
#include <algorithm>
#include <charconv>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <numeric>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {
using namespace vl;
using Clock = std::chrono::steady_clock;
Id number(std::string_view s) {
    Id value;
    const auto end = s.data() + s.size();
    auto parsed = std::from_chars(s.data(), end, value);
    if (parsed.ec != std::errc{} || parsed.ptr != end) throw std::invalid_argument("expected unsigned integer");
    return value;
}

void compare_pruning(const Index& index, const Matrix& queries, Id k, bool sweep) {
    constexpr Pruning blocks[] = {{0}, {1}, {2}, {4}, {8}, {16}, {32}, {64}};
    constexpr Pruning paired[] = {{16, false}, {16, true}};
    const auto* modes = sweep ? blocks : paired;
    const auto count = sweep ? std::size(blocks) : std::size(paired);
    Work work[std::size(blocks)];
    std::vector<std::vector<Hit>> exact;
    exact.reserve(queries.size());
    for (std::size_t i = 0; i < queries.size(); ++i) {
        for (std::size_t m = 0; m < count; ++m) {
            auto mode = modes[m];
            if (sweep) mode.work = &work[m];
            auto result = index.search(queries, i, k, 0, nullptr, mode);
            if (!m) exact.push_back(std::move(result.hits));
            else if (result.hits != exact.back())
                throw std::logic_error("pruning changed Flat results at query " + std::to_string(i));
        }
    }
    std::cout << (sweep ? "round,block,queries,mean_us,mean_dims,mean_checks\n" : "round,prune,queries,mean_us\n")
              << std::setprecision(12);
    const double candidates = double(index.size()) * queries.size();
    for (int pass = 0; pass < 5; ++pass) {
        for (std::size_t slot = 0; slot < count; ++slot) {
            // Rotate by an odd stride to spread early/late positions across rounds.
            const auto m = (slot + 3 * pass) % count;
            const auto mode = modes[m];
            Clock::duration total{};
            for (std::size_t i = 0; i < queries.size(); ++i) {
                const auto start = Clock::now();
                const auto result = index.search(queries, i, k, 0, nullptr, mode);
                total += Clock::now() - start;
                if (result.hits != exact[i]) throw std::logic_error("inconsistent Flat results");
            }
            std::cout << pass + 1 << ',' << (sweep ? mode.block : Id(mode.enabled)) << ',' << queries.size() << ','
                      << std::chrono::duration<double, std::micro>(total).count() / queries.size();
            if (sweep) std::cout << ',' << work[m].dimensions / candidates << ',' << work[m].checks / candidates;
            std::cout << '\n';
        }
    }
}

// Both searches return unique hits sorted by (squared distance, original ID).
std::size_t count_hits(const std::vector<Hit>& exact, const std::vector<Hit>& found) {
    auto target = exact.begin();
    std::size_t matches = 0;
    for (const auto& hit : found) {
        while (target != exact.end() && *target < hit) ++target;
        if (target == exact.end()) break;
        if (*target == hit) {
            ++matches;
            ++target;
        }
    }
    return matches;
}

void benchmark(const Index& index, const Matrix& queries, Id k) {
    std::vector<std::vector<Hit>> exact;
    for (std::size_t i = 0; i < queries.size(); ++i)
        exact.push_back(index.search(queries, i, k, 0).hits);
    std::cout << "method,probes,queries,k,mean_candidates,recall_at_k,mean_us,p95_us,qps,perfect_queries,worst_query,worst_hits\n";
    for (Id p = 0;;) {
        for (std::size_t i = 0; i < std::min<std::size_t>(queries.size(), 10); ++i)
            index.search(queries, i, k, p);
        std::vector<double> times;
        times.reserve(5 * queries.size());
        std::size_t matches = 0, candidates = 0, perfect = 0, worst_query = 0, worst_hits = k;
        for (int pass = 0; pass < 5; ++pass) {
            for (std::size_t i = 0; i < queries.size(); ++i) {
                auto start = Clock::now();
                const auto r = index.search(queries, i, k, p);
                const auto elapsed = Clock::now() - start;
                times.push_back(std::chrono::duration<double, std::micro>(elapsed).count());
                // Repeats measure latency, not additional independent queries.
                if (pass != 0) continue;
                if (p == index.groups() && r.hits != exact[i]) throw std::logic_error("full probe differs from Flat");
                candidates += r.scanned;
                const auto hits = count_hits(exact[i], r.hits);
                matches += hits;
                perfect += hits == k;
                if (hits < worst_hits) {
                    worst_hits = hits;
                    worst_query = i;
                }
            }
        }
        std::sort(times.begin(), times.end());
        const double n = static_cast<double>(times.size());
        const double mean = std::accumulate(times.begin(), times.end(), 0.0) / n;
        std::cout << (p ? "ivf" : "flat") << ',' << p << ',' << queries.size() << ',' << k << ','
                  << double(candidates)/queries.size() << ',' << double(matches)/queries.size()/k << ',' << mean << ','
                  << times[times.size()-1-times.size()/20] << ',';
        if (mean > 0) std::cout << 1e6 / mean;
        std::cout << ',' << perfect << ',' << worst_query << ',' << worst_hits << '\n';
        if (p == index.groups()) break;
        p = !p ? 1 : p > index.groups()/2 ? index.groups() : 2*p;
    }
}
}

int main(int argc, char** argv) try {
    const std::string_view cmd = argc > 1 ? argv[1] : "";
    if (cmd == "build" && argc == 5) {
        auto base = read_vectors(argv[2]);
        auto start = Clock::now();
        auto index = Index::train(std::move(base), number(argv[3]));
        const auto ms = std::chrono::duration<double, std::milli>(Clock::now()-start).count();
        index.save(argv[4]);
        std::cout << "rows=" << index.size() << " dim=" << index.dim() << " groups=" << index.groups()
                  << " train_and_assign_ms=" << ms << '\n';
    } else if (cmd == "search" && argc >= 6) {
        const auto k = number(argv[4]), p = number(argv[5]);
        const char* filter = nullptr;
        Id threads = 1;
        bool packed = false, threads_set = false;
        for (int arg = 6; arg < argc; ++arg) {
            const std::string_view opt = argv[arg];
            if (opt == "--threads" && !threads_set && arg + 1 < argc) {
                threads = number(argv[++arg]);
                threads_set = true;
            } else if (opt == "--packed" && !packed && p) {
                packed = true;
            } else if (!filter && opt.substr(0, 2) != "--") {
                filter = argv[arg];
            } else throw std::invalid_argument("expected [ALLOWED_IDS] [--threads N] [--packed (IVF only)]");
        }
        auto index = Index::load(argv[2]);
        const auto queries = read_vectors(argv[3]);
        std::vector<bool> allowed;
        if (filter) {
            std::ifstream ids(filter);
            if (!ids) throw std::runtime_error("cannot open allowed IDs");
            allowed.resize(index.size());
            std::string token;
            while (ids >> token) {
                const auto id = number(token);
                if (id >= index.size()) throw std::invalid_argument("allowed ID outside index");
                allowed[id] = true;
            }
            if (ids.bad() || !ids.eof()) throw std::runtime_error("cannot read allowed IDs");
        }
        if (packed) index = index.packed_copy();
        print_search(index, queries, k, p, filter ? &allowed : nullptr, threads);
    } else if (cmd == "bench-batch" && argc == 7) {
        benchmark_batch(Index::load(argv[2]), read_vectors(argv[3]), number(argv[4]), number(argv[5]), number(argv[6]));
    } else if ((cmd == "compare-pruning" || cmd == "sweep-blocks") && argc == 5) {
        compare_pruning(Index::load(argv[2]), read_vectors(argv[3]), number(argv[4]), cmd == "sweep-blocks");
    } else if (cmd == "bench" && argc == 5) {
        benchmark(Index::load(argv[2]), read_vectors(argv[3]), number(argv[4]));
    } else {
        std::cerr << "vectorlab build BASE GROUPS NEW_INDEX\n"
                     "vectorlab search INDEX QUERIES K PROBES [ALLOWED_IDS] [--threads N] [--packed (IVF only)]  (0 = Flat)\n"
                     "vectorlab bench-batch INDEX QUERIES K PROBES THREADS\n"
                     "vectorlab bench INDEX QUERIES K\n"
                     "vectorlab compare-pruning INDEX QUERIES K\n"
                     "vectorlab sweep-blocks INDEX QUERIES K\n"
                     "BASE and QUERIES: whitespace text or little-endian .fvecs\n";
        return cmd == "--help" ? 0 : 2;
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << "vectorlab: " << e.what() << '\n';
    return 1;
}
