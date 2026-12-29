#include "index.hpp"
#include <algorithm>
#include <charconv>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <stdexcept>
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

void compare_pruning(const Index& index, const Matrix& queries, Id k) {
    std::vector<std::vector<Hit>> exact;
    for (std::size_t i = 0; i < queries.size(); ++i) {
        exact.push_back(index.search(queries, i, k, 0, nullptr, false).hits);
        if (index.search(queries, i, k, 0).hits != exact.back())
            throw std::logic_error("pruning changed Flat results");
    }
    std::cout << "round,prune,queries,mean_us\n" << std::setprecision(12);
    for (int pass = 0; pass < 5; ++pass) {
        for (bool prune : {pass % 2 != 0, pass % 2 == 0}) {
            Clock::duration total{};
            for (std::size_t i = 0; i < queries.size(); ++i) {
                const auto start = Clock::now();
                const auto result = index.search(queries, i, k, 0, nullptr, prune);
                total += Clock::now() - start;
                if (result.hits != exact[i]) throw std::logic_error("inconsistent Flat results");
            }
            std::cout << pass + 1 << ',' << prune << ',' << queries.size() << ','
                      << std::chrono::duration<double, std::micro>(total).count() / queries.size() << '\n';
        }
    }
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
                const auto hits = static_cast<std::size_t>(std::count_if(r.hits.begin(), r.hits.end(), [&](Hit hit) {
                    return std::binary_search(exact[i].begin(), exact[i].end(), hit);
                }));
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
    } else if (cmd == "search" && (argc == 6 || argc == 7)) {
        auto index = Index::load(argv[2]);
        auto queries = read_vectors(argv[3]);
        auto k = number(argv[4]), p = number(argv[5]);
        std::vector<bool> allowed;
        if (argc == 7) {
            std::ifstream ids(argv[6]);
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
        std::cout << "query,id,squared_distance\n" << std::setprecision(17);
        for (std::size_t i = 0; i < queries.size(); ++i)
            for (auto hit : index.search(queries, i, k, p, argc == 7 ? &allowed : nullptr).hits)
                std::cout << i << ',' << hit.second << ',' << hit.first << '\n';
    } else if (cmd == "compare-pruning" && argc == 5) {
        compare_pruning(Index::load(argv[2]), read_vectors(argv[3]), number(argv[4]));
    } else if (cmd == "bench" && argc == 5) {
        benchmark(Index::load(argv[2]), read_vectors(argv[3]), number(argv[4]));
    } else {
        std::cerr << "vectorlab build BASE GROUPS NEW_INDEX\n"
                     "vectorlab search INDEX QUERIES K PROBES [ALLOWED_IDS]  (0 = Flat)\n"
                     "vectorlab bench INDEX QUERIES K\n"
                     "vectorlab compare-pruning INDEX QUERIES K\n"
                     "BASE and QUERIES: whitespace text or little-endian .fvecs\n";
        return cmd == "--help" ? 0 : 2;
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << "vectorlab: " << e.what() << '\n';
    return 1;
}
