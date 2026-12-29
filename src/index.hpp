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
class Index {
    Matrix base, centers;
    std::vector<std::vector<Id>> lists;
    std::vector<Id> assignments() const;
    void group(const std::vector<Id>& labels);
public:
    static Index train(Matrix data, Id groups);
    static Index load(const std::string& path);
    void save(const std::string& path) const;
    Id groups() const { return static_cast<Id>(lists.size()); }
    std::size_t size() const { return base.size(); }
    Id dim() const { return base.dim; }
    Result search(const Matrix& queries, std::size_t row, Id k, Id probes,
                  const std::vector<bool>* allowed = nullptr, bool prune = true) const;
};
}
