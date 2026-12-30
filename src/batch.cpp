#include "batch.hpp"
#include <algorithm>
#include <chrono>
#include <future>
#include <iomanip>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>

namespace vl {
namespace {
using Clock = std::chrono::steady_clock;
using Batch = std::vector<Result>;

std::size_t worker_count(Id requested, std::size_t rows) {
    if (!requested) throw std::invalid_argument("threads must be positive");
    const auto hardware = std::max(1u, std::thread::hardware_concurrency());
    return std::min<std::size_t>({requested, rows, hardware});
}

// Read-only input, one writer per result. Futures join before the output is consumed.
Batch run(const Index& index, const Matrix& queries, Id k, Id probes,
          const std::vector<bool>* allowed, std::size_t first, std::size_t count, std::size_t workers) {
    Batch results(count);
    auto scan = [&](std::size_t worker) {
        for (std::size_t i = worker; i < count; i += workers)
            results[i] = index.search(queries, first + i, k, probes, allowed);
    };
    std::vector<std::future<void>> pending;
    pending.reserve(workers - 1);
    for (std::size_t i = 1; i < workers; ++i)
        pending.push_back(std::async(std::launch::async, scan, i));
    scan(0);
    for (auto& task : pending) task.get();
    return results;
}
}

void print_search(const Index& index, const Matrix& queries, Id k, Id probes,
                  const std::vector<bool>* allowed, Id threads) {
    const auto workers = worker_count(threads, queries.size());
    auto print = [](std::size_t i, const Result& result) {
        for (const auto& hit : result.hits)
            std::cout << i << ',' << hit.second << ',' << hit.first << '\n';
    };
    std::cout << "query,id,squared_distance\n" << std::setprecision(17);
    if (workers == 1) {
        for (std::size_t i = 0; i < queries.size(); ++i)
            print(i, index.search(queries, i, k, probes, allowed));
        return;
    }
    // Bound ordered output buffering even for a large K. One result must always fit.
    const auto window = std::max<std::size_t>(1, (16u << 20) / (sizeof(Result) + sizeof(Hit) * std::size_t(k)));
    for (std::size_t first = 0; first < queries.size();) {
        const auto count = std::min(window, queries.size() - first);
        const auto batch = run(index, queries, k, probes, allowed, first, count, std::min(workers, count));
        for (std::size_t i = 0; i < count; ++i) print(first + i, batch[i]);
        first += count;
    }
}

void benchmark_batch(const Index& index, const Matrix& queries, Id k, Id probes, Id threads) {
    const auto workers = worker_count(threads, queries.size());
    const auto reference = run(index, queries, k, probes, nullptr, 0, queries.size(), 1);
    auto verify = [&](const Batch& batch) {
        for (std::size_t i = 0; i < batch.size(); ++i)
            if (batch[i].scanned != reference[i].scanned || batch[i].hits != reference[i].hits)
                throw std::logic_error("batch differs at query " + std::to_string(i));
    };
    std::optional<Index> packed;
    double pack_ms = 0;
    if (probes) {
        const auto start = Clock::now();
        packed.emplace(index.packed_copy());
        pack_ms = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
    }
    struct Mode { const Index* data; std::size_t threads; };
    std::vector<Mode> modes{{&index, 1}};
    if (workers > 1) modes.push_back({&index, workers});
    if (packed) {
        modes.push_back({&*packed, 1});
        if (workers > 1) modes.push_back({&*packed, workers});
    }
    std::cout << "round,layout,threads,queries,k,probes,pack_ms,batch_ms,qps\n" << std::setprecision(10);
    for (int pass = 0; pass <= 5; ++pass) {
        for (const auto& mode : modes) {
            const auto start = Clock::now();
            const auto batch = run(*mode.data, queries, k, probes, nullptr, 0, queries.size(), mode.threads);
            const double ms = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
            verify(batch);
            if (!pass) continue; // one complete warm-up for each layout and thread count
            const bool grouped = mode.data != &index;
            std::cout << pass << ',' << (grouped ? "packed" : "original") << ',' << mode.threads << ','
                      << queries.size() << ',' << k << ',' << probes << ',' << (grouped ? pack_ms : 0) << ','
                      << ms << ',';
            if (ms > 0) std::cout << queries.size() * 1000.0 / ms;
            std::cout << '\n';
        }
        std::rotate(modes.begin(), modes.begin() + 1, modes.end());
    }
}
}
