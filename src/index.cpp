#include "index.hpp"
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <numeric>
#include <random>
#include <stdexcept>
#include <type_traits>

namespace vl {
namespace {
template<Id n> using Block = std::integral_constant<Id, n>;

// A partial sum above the cutoff cannot win. Equality still needs the ID tie-break.
template<Id block = 16, typename Counter = std::nullptr_t>
double distance2(const float* a, const float* b, Id dim,
                 double cutoff = std::numeric_limits<double>::infinity(), Counter work = nullptr) {
    double sum = 0;
    Id j = 0;
    if constexpr (block != 0) {
        while (dim - j >= block) {
            for (Id t = 0; t < block; ++t) {
                const double delta = double(a[j+t]) - b[j+t];
                sum += delta * delta;
            }
            j += block;
            if (sum > cutoff) {
                if constexpr (std::is_same_v<Counter, Work*>) {
                    work->dimensions += j;
                    work->checks += j / block;
                }
                return sum;
            }
        }
    }
    if constexpr (std::is_same_v<Counter, Work*>) {
        work->dimensions += dim;
        if constexpr (block != 0) work->checks += j / block;
    }
    for (; j < dim; ++j) {
        const double delta = double(a[j]) - b[j];
        sum += delta * delta;
    }
    return sum;
}

Id nearest(const Matrix& centers, const float* point) {
    Hit best{std::numeric_limits<double>::infinity(), 0};
    for (Id c = 0; c < centers.size(); ++c)
        best = std::min(best, Hit{distance2(point, centers.row(c), centers.dim), c});
    return best.second;
}
}

std::vector<Id> Index::assignments() const {
    std::vector<Id> labels(size());
    for (Id i = 0; i < size(); ++i) labels[i] = nearest(centers, base.row(i));
    return labels;
}

void Index::group(const std::vector<Id>& labels) {
    lists.resize(centers.size());
    std::vector<Id> counts(groups());
    for (Id label : labels) {
        if (label >= groups()) throw std::runtime_error("invalid cluster id");
        ++counts[label];
    }
    for (Id c = 0; c < groups(); ++c) lists[c].reserve(counts[c]);
    for (Id i = 0; i < size(); ++i) lists[labels[i]].push_back(i);
}

Index Index::packed_copy() const {
    Index packed;
    packed.centers = centers;
    packed.lists = lists;
    packed.base.dim = dim();
    packed.base.data.reserve(base.data.size());
    packed.positions.resize(size());
    Id pos = 0;
    for (const auto& ids : lists) {
        for (Id id : ids) {
            const auto* row = point(id);
            packed.base.data.insert(packed.base.data.end(), row, row + dim());
            packed.positions[id] = pos++;
        }
    }
    return packed;
}

Index Index::train(Matrix data, Id count) {
    if (!data.dim || data.data.size() % data.dim || !count || count > data.size() ||
        data.size() > std::numeric_limits<Id>::max() ||
        !std::all_of(data.data.begin(), data.data.end(), [](float x){ return std::isfinite(x); }))
        throw std::invalid_argument("invalid data or group count");
    Index index;
    index.base = std::move(data);
    auto& centers = index.centers;
    centers.dim = index.dim();
    std::vector<Id> sample(index.size());
    std::iota(sample.begin(), sample.end(), 0);
    std::mt19937 rng(42);
    std::shuffle(sample.begin(), sample.end(), rng);
    sample.resize(std::min(sample.size(), std::max<std::size_t>(2048, count)));
    for (Id c = 0; c < count; ++c) {
        const auto* p = index.base.row(sample[c]);
        centers.data.insert(centers.data.end(), p, p + centers.dim);
    }
    // Lloyd iterations on a bounded sample; keep the old center for empty clusters.
    for (int round = 0; round < 8; ++round) {
        std::vector<double> sums(centers.data.size());
        std::vector<Id> counts(count);
        for (Id i : sample) {
            const auto* p = index.base.row(i);
            const Id c = nearest(centers, p);
            ++counts[c];
            for (Id j = 0; j < centers.dim; ++j) sums[std::size_t(c)*centers.dim+j] += p[j];
        }
        for (std::size_t i = 0; i < sums.size(); ++i) {
            const auto n = counts[i / centers.dim];
            if (n) centers.data[i] = static_cast<float>(sums[i] / n);
        }
    }
    index.group(index.assignments());
    return index;
}

Result Index::search(const Matrix& queries, std::size_t row, Id k, Id probes,
                     const std::vector<bool>* allowed, Pruning pruning) const {
    if (allowed && allowed->size() != size()) throw std::invalid_argument("wrong filter size");
    if (queries.dim != dim() || row >= queries.size() || !k || k > size() || probes > groups())
        throw std::invalid_argument("check query dimension, row, k and probes");
    const auto* q = queries.row(row);
    if (!std::all_of(q, q + dim(), [](float x){ return std::isfinite(x); }))
        throw std::invalid_argument("non-finite query");
    Result result;
    auto& heap = result.hits;
    heap.reserve(k);
    auto visit = [&](Id id, const float* row_data, auto stride, auto work) {
        constexpr Id block = decltype(stride)::value;
        if (allowed && !(*allowed)[id]) return;
        ++result.scanned;
        const auto cutoff = pruning.enabled && heap.size() == k ? heap.front().first : std::numeric_limits<double>::infinity();
        Hit hit{distance2<block>(q, row_data, dim(), cutoff, work), id};
        if (heap.size() == k) {
            if (hit >= heap.front()) return;
            std::pop_heap(heap.begin(), heap.end());
            heap.pop_back();
        }
        heap.push_back(hit);
        std::push_heap(heap.begin(), heap.end());
    };
    if (!probes) {
        // Select a compile-time stride once per query, never inside the distance loop.
        auto scan = [&](auto stride) {
            if (pruning.work) {
                for (Id i = 0; i < size(); ++i) visit(i, point(i), stride, pruning.work);
            } else {
                for (Id i = 0; i < size(); ++i) visit(i, point(i), stride, nullptr);
            }
        };
        switch (pruning.block) {
        case 0:  scan(Block<0>{}); break;
        case 1:  scan(Block<1>{}); break;
        case 2:  scan(Block<2>{}); break;
        case 4:  scan(Block<4>{}); break;
        case 8:  scan(Block<8>{}); break;
        case 16: scan(Block<16>{}); break;
        case 32: scan(Block<32>{}); break;
        case 64: scan(Block<64>{}); break;
        default: throw std::invalid_argument("unsupported Flat block size");
        }
    } else {
        if (pruning.block != 16 || pruning.work) throw std::invalid_argument("block sweep requires Flat");
        std::vector<Hit> order;
        order.reserve(groups());
        for (Id c = 0; c < groups(); ++c) order.emplace_back(distance2(q, centers.row(c), dim()), c);
        std::partial_sort(order.begin(), order.begin() + probes, order.end());
        for (Id i = 0; i < probes; ++i) {
            const auto& ids = lists[order[i].second];
            if (ids.empty()) continue;
            if (positions.empty()) {
                for (Id id : ids) visit(id, base.row(id), Block<16>{}, nullptr);
            } else {
                const float* row_data = point(ids.front());
                for (Id id : ids) {
                    visit(id, row_data, Block<16>{}, nullptr);
                    row_data += dim();
                }
            }
        }
    }
    std::sort_heap(heap.begin(), heap.end());
    return result;
}
}
