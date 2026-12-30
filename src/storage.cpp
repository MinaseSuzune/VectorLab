#include "index.hpp"
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <limits>
#include <sstream>
#include <stdexcept>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#endif

namespace vl {
namespace {
// TexMex fvecs: each row repeats its little-endian int32 dimension.
Matrix read_fvecs(const std::string& path) {
    const Id one = 1;
    if (*reinterpret_cast<const unsigned char*>(&one) != 1)
        throw std::runtime_error("fvecs requires a little-endian host");
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    if (!in) throw std::runtime_error("cannot open " + path);
    const std::streamoff bytes = in.tellg();
    in.seekg(0);
    Matrix m;
    if (bytes < 8 || !in.read(reinterpret_cast<char*>(&m.dim), sizeof m.dim) ||
        !m.dim || m.dim > std::numeric_limits<std::int32_t>::max())
        throw std::runtime_error("invalid fvecs header");
    const std::uint64_t stride = sizeof(Id) + std::uint64_t(m.dim) * sizeof(float);
    if (bytes % stride || bytes / stride > std::numeric_limits<Id>::max() ||
        bytes / stride > m.data.max_size() / m.dim)
        throw std::runtime_error("invalid fvecs size");
    m.data.resize(bytes / stride * m.dim);
    for (std::size_t i = 0; i < m.size(); ++i) {
        Id width;
        if (i && (!in.read(reinterpret_cast<char*>(&width), sizeof width) || width != m.dim))
            throw std::runtime_error("inconsistent fvecs dimension at row " + std::to_string(i + 1));
        if (!in.read(reinterpret_cast<char*>(m.data.data() + i * m.dim), m.dim * sizeof(float)))
            throw std::runtime_error("truncated fvecs row");
    }
    if (!std::all_of(m.data.begin(), m.data.end(), [](float x){ return std::isfinite(x); }))
        throw std::runtime_error("non-finite fvecs data in " + path);
    return m;
}
}

Matrix read_vectors(const std::string& path) {
    if (path.size() >= 6 && path.compare(path.size() - 6, 6, ".fvecs") == 0) return read_fvecs(path);
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open " + path);
    Matrix m;
    std::string line;
    while (std::getline(in, line)) {
        std::istringstream row(line);
        const auto begin = m.data.size();
        while (row >> std::ws && !row.eof()) {
            float value;
            if (!(row >> value) || !std::isfinite(value))
                throw std::runtime_error("invalid number at row " + std::to_string(begin / std::max(1u,m.dim) + 1));
            m.data.push_back(value);
        }
        const auto width = m.data.size() - begin;
        if (!width || width > std::numeric_limits<Id>::max() || (m.dim && width != m.dim))
            throw std::runtime_error("empty or inconsistent vector in " + path);
        m.dim = static_cast<Id>(width);
    }
    if (in.bad() || !m.size()) throw std::runtime_error("empty or unreadable file: " + path);
    return m;
}

namespace {
// Local cache format: four 32-bit header words, floats, group IDs, FNV-1a checksum.
static_assert(sizeof(float) == 4);
constexpr Id magic = 0x31424c56; // VLB1 on little-endian hosts
void hash_bytes(Id& hash, const char* p, std::size_t n) {
    for (std::size_t i = 0; i < n; ++i) hash = (hash ^ static_cast<unsigned char>(p[i])) * 16777619u;
}
}

void Index::save(const std::string& path) const {
    namespace fs = std::filesystem;
    const fs::path target(path);
    if (fs::exists(target)) throw std::runtime_error("choose a new index path; file exists");
    const fs::path staging(path + ".building");
    const auto pending = staging / "index";
    if (!fs::create_directory(staging)) throw std::runtime_error("index staging directory already exists");
    struct Cleanup {
        const fs::path& file;
        const fs::path& dir;
        ~Cleanup() {
            std::error_code ignored;
            fs::remove(file, ignored);
            fs::remove(dir, ignored);
        }
    } cleanup{pending, staging};
    std::ofstream out(pending, std::ios::binary);
    out.exceptions(std::ios::failbit | std::ios::badbit);
    Id hash = 2166136261u;
    auto put = [&](const auto* p, std::size_t n) {
        auto bytes = reinterpret_cast<const char*>(p);
        out.write(bytes, n*sizeof(*p));
        hash_bytes(hash, bytes, n*sizeof(*p));
    };
    const Id header[] = {magic, dim(), static_cast<Id>(size()), groups()};
    put(header, 4);
    if (positions.empty()) put(base.data.data(), base.data.size());
    else for (Id id = 0; id < size(); ++id) put(point(id), dim());
    put(centers.data.data(), centers.data.size());
    std::vector<Id> labels(size());
    for (Id c = 0; c < groups(); ++c)
        for (Id i : lists[c]) labels[i] = c;
    put(labels.data(), labels.size());
    out.write(reinterpret_cast<const char*>(&hash), sizeof hash);
    out.close();
    // The target might have appeared during the write. Never replace it.
#ifdef _WIN32
    if (!MoveFileW(pending.c_str(), target.c_str()))
        throw std::system_error(GetLastError(), std::system_category(), "cannot publish index");
#else
    fs::create_hard_link(pending, target);
#endif
}

Index Index::load(const std::string& path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    if (!in) throw std::runtime_error("cannot open index: " + path);
    const std::streamoff length = in.tellg();
    in.seekg(0);
    Id hash = 2166136261u;
    auto get = [&](auto* p, std::size_t n) {
        auto bytes = reinterpret_cast<char*>(p);
        if (!in.read(bytes, n*sizeof(*p))) throw std::runtime_error("truncated index");
        hash_bytes(hash, bytes, n*sizeof(*p));
    };
    Id h[4];
    get(h, 4);
    const std::uint64_t dim = h[1], n = h[2], count = h[3];
    if (h[0] != magic || !dim || !count || count > n || length < 20 || length % 4)
        throw std::runtime_error("invalid index header");
    const std::uint64_t words = length / 4 - 5;
    if (words < n || (words - n) / dim != n + count || (words - n) % dim)
        throw std::runtime_error("index size mismatch");
    Index index;
    index.centers.dim = index.base.dim = h[1];
    index.base.data.resize(n * dim);
    index.centers.data.resize(count * dim);
    std::vector<Id> labels(n);
    get(index.base.data.data(), n * dim);
    get(index.centers.data.data(), count * dim);
    get(labels.data(), n);
    Id expected;
    if (!in.read(reinterpret_cast<char*>(&expected), sizeof expected) || hash != expected)
        throw std::runtime_error("index checksum mismatch");
    for (const Matrix* m : {&index.base, &index.centers})
        if (!std::all_of(m->data.begin(), m->data.end(), [](float x){ return std::isfinite(x); }))
            throw std::runtime_error("non-finite index data");
    index.group(labels);
    return index;
}
}
