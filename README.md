# VectorLab

[![CI](https://github.com/MinaseSuzune/VectorLab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/MinaseSuzune/VectorLab/actions/workflows/ci.yml) · [MIT License](LICENSE)

用 C++17 写的向量检索工具，支持精确检索（Flat）和基于倒排索引的近似检索（IVF）。两种方法共用一份索引，可以直接比较同一条查询的搜索范围、耗时和召回率。

[在线演示](https://minasesuzune.github.io/VectorLab/) · [下载离线版](https://github.com/MinaseSuzune/VectorLab/raw/refs/heads/main/VectorLab.html) · [检索源码](src/index.cpp)

演示里有 1,600 张手写数字图片。可以在画板上写一个数字，看看两种方法各自找出的 10 张图片有什么不同。

默认样例里，橙色的 **#1376** 按距离排第 5，它所在的组却排第 8。IVF 按组中心到查询的距离选组，先查 4 组时，192 张候选图片里只有 9 张属于全库前十。改查 8 组后，候选增加到 461 张，刚好找回漏掉的那一张。

预置样例在常用档位下显示 C++ 的检索结果。手写输入和其他档位由浏览器本地计算，页面刷新时间不用于性能评测。

## 快速开始

需要 CMake 3.18 以上版本和支持 C++17 的编译器。默认构建包含测试，需要 Python 3.9 或更高版本；只编译命令行工具可加 `-DBUILD_TESTING=OFF`。

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

输入文件每行一个向量，分量用空格分隔，行号从 0 开始作为 ID。下面的例子将三个二维向量分成两组，查询离 `(1, 0)` 最近的两个点。

```sh
printf '0 0\n1 1\n4 4\n' > base.txt
printf '1 0\n' > query.txt
./build/vectorlab build base.txt 2 example.vlb
./build/vectorlab search example.vlb query.txt 2 0
./build/vectorlab search example.vlb query.txt 2 1
./build/vectorlab bench example.vlb query.txt 2
```

两条 `search` 命令只差最后一个参数：`0` 扫描全库，`1` 只搜索最近的一组。全扫会依次返回 ID 0 和 1，两者的平方距离都是 1，同距时 ID 小的排在前面。只查一组时，如果组内不足两个点，就只返回实际找到的结果。`bench` 会列出不同探查组数下的平均候选数、召回率和耗时。

以上命令使用 POSIX shell。Windows 多配置构建的可执行文件通常在 `build/Release/vectorlab.exe`。索引先写入暂存目录，完成后再发布到目标路径；重复建库需换一个文件名，已有索引不会被覆盖。当前不支持增量更新。

## 检索原理

建库时，K-Means 将向量分组，每组保存一份向量 ID 列表。Flat 直接遍历全库，IVF 只遍历选中组的列表。两者都支持按 ID 过滤，并用最大堆保留距离最近的 K 个结果。

堆满后，堆顶就是当前第 K 名的平方距离。计算下一个向量的距离时，每累加 16 维就与堆顶比较一次。由于各维的贡献非负，部分和一旦超过堆顶，就可以跳过剩下的维度。相等时仍要继续算，因为最终距离可能相同，而新向量的 ID 更小。

这两处优化对结果的影响不同：提前结束距离计算不会改变排序，少查几组则可能漏掉近邻。[SIFT1M 的一组实验](benchmarks/coverage.py)中，索引共 32 组，每次查 16 组。对照 1 万条查询的 Top-10 标准答案，10 万个目标中有 99,999 个进入候选集，唯一漏掉的那个恰好在中心排名第 17 的组里。

## 测试

```sh
ctest --test-dir build -C Release -V
```

[命令行测试](tests/cli.py)覆盖建库、检索、过滤和损坏输入等情况。[对照测试](tests/candidates.py)读取 C++ 写出的聚类中心和分组标签，在 Python 中独立选组、全排序，再按分组和 ID 过滤，逐项核对返回顺序、ID 和平方距离。两边共用聚类结果，因此这项测试只检查检索过程。

<details>
<summary>2,240 次查询对照的组成</summary>

固定随机种子 271227，在 14 种维数下各生成 10 条查询。每条查询分别测试 4 种 ID 过滤与 K 的组合，以及 4 种搜索范围（全扫、1 组、3 组、7 组）。本机共核对 10,479 个返回项，另有 183 次查询返回空集。不同 C++ 标准库的洗牌实现可能影响分组和返回项数。

</details>

## 性能测试

在 1 万条 128 维 SIFT 向量上，用 512 条查询做单线程 Flat Top-10 检索。开启距离剪枝后，单次查询的平均耗时从 **1,201.91 μs 降至 695.92 μs**（5 轮取中位数，降低 42.10%），返回的 ID、顺序和距离完全一致。

剪枝的收益取决于能多早排除候选。如果多数向量都要算到最后几维，额外的比较反而可能拖慢查询。

<details>
<summary>复现命令、测试环境和各轮耗时</summary>

下载 [ANN-Benchmarks SIFT](https://ann-benchmarks.com/sift-128-euclidean.hdf5) 到仓库根目录，使用 Release 构建。此模式不需要 Faiss。

```sh
python -m pip install numpy h5py
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --compare-pruning --rows 10000 --offset 3000 --queries 512
```

取训练集前 10,000 行和测试集第 3000–3511 行（从 0 起）。关闭剪枝时仍按 16 维分块，只把阈值设为无穷大。两种模式在同一索引上预热，每轮交换执行顺序。只计搜索耗时，结果核对、建库和文件读写均不计入。

本机：AMD Ryzen 7 5800H，Windows 11 build 26200，Zig C++ / Clang 18.1.6，CMake Release + Ninja，`-O3 -DNDEBUG -Wall -Wextra -Wpedantic`。下表是各轮每条查询的平均耗时（μs）。

| 剪枝 | 第 1 轮 | 第 2 轮 | 第 3 轮 | 第 4 轮 | 第 5 轮 | 中位数 |
|---|---:|---:|---:|---:|---:|---:|
| 关 | 1195.43 | 1202.69 | 1201.91 | 1205.43 | 1198.51 | 1201.91 |
| 开 | 695.92 | 698.23 | 689.80 | 698.97 | 691.13 | 695.92 |

将 `--queries` 改为 24 可复测较小的样本范围，本机结果为 1,192.50 → 683.01 μs。

</details>

## 数据来源

演示使用 E. Alpaydin 和 C. Kaynak 的 [Optical Recognition of Handwritten Digits](https://doi.org/10.24432/C50P49)（UCI，1998，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)），移除标签并重新划分查询与向量库。SIFT 数据不随仓库分发。

项目代码采用 [MIT 许可](LICENSE)。手写数字数据仍按上面的 CC BY 4.0 许可使用。
