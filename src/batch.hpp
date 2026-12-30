#pragma once
#include "index.hpp"

namespace vl {
void print_search(const Index& index, const Matrix& queries, Id k, Id probes,
                  const std::vector<bool>* allowed, Id threads);
void benchmark_batch(const Index& index, const Matrix& queries, Id k, Id probes, Id threads);
}
