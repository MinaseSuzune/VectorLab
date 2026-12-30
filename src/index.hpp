#pragma once
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace vl {
using Id = std::uint32_t;
using Hit = std::pair<double, Id>; // squared L2, then original row id
struct Matrix {
    Id dim = 0;
    std::vector<float> data;
    std::size_t size() const { return dim ? data.size() / dim : 0; }
    const float* row(std::size_t i) const { return data.data() + i * dim; }
};
Matrix read_vectors(const std::string& path);
struct Result {
    std::vector<Hit> hits;
    std::size_t scanned = 0;
};
struct Work {
    std::uint64_t dimensions = 0, checks = 0;
};
struct Pruning {
    Id block = 16; // zero selects a plain loop with no threshold tests
    bool enabled = true; // false keeps the blocked loop but sets an infinite cutoff
    Work* work = nullptr; // optional counters for the untimed verification pass
};
class Index {
    Matrix base, centers;
    std::vector<std::vector<Id>> lists;
    // Empty for the original layout. IDs always refer to the input file, not physical rows.
    std::vector<Id> positions;
    const float* point(Id id) const { return base.row(positions.empty() ? id : positions[id]); }
    std::vector<Id> assignments() const;
    void group(const std::vector<Id>& labels);
public:
    static Index train(Matrix data, Id groups);
    static Index load(const std::string& path);
    Index packed_copy() const;
    void save(const std::string& path) const;
    Id groups() const { return static_cast<Id>(lists.size()); }
    std::size_t size() const { return base.size(); }
    Id dim() const { return base.dim; }
    Result search(const Matrix& queries, std::size_t row, Id k, Id probes,
                  const std::vector<bool>* allowed = nullptr, Pruning pruning = {}) const;
};
}
