# VectorLab

[![CI](https://github.com/MinaseSuzune/VectorLab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/MinaseSuzune/VectorLab/actions/workflows/ci.yml) · [MIT License](LICENSE)

**[在线演示](https://minasesuzune.github.io/VectorLab/)** · [下载离线版](https://github.com/MinaseSuzune/VectorLab/raw/refs/heads/main/VectorLab.html) · [快速开始](#快速开始) · [检索源码](src/index.cpp) · [性能测试](#性能测试)

VectorLab 是一个 C++17 向量检索工具。用同一份索引跑全库扫描（Flat）和分组检索（IVF），一条 `bench` 命令就能看到每档搜索范围的候选数、Recall@K、P95 延迟，以及**漏掉近邻最多的那条查询**。

## 演示

交互页面内置 1,600 张手写数字图片，可以在画板上写一个数字，直接对比 Flat 与 IVF 各自找出的 Top-10 结果。

默认样本里，橙色的 **#1376** 是全库第 5 名，它所在的组按中心距离却排第 8。只查前 4 组时，192 张候选图片里有 9 张来自全库前十。点 **「查到第 8 组」**，候选增至 461 张，#1376 回到第 5 名。再点「回到 4 组」，切换到「分组结果」，就能看到替它补位的 **#1340**。

把视角换到全部 197 个样本，查 4 组的平均召回率已经有 **97.72%**，但样本 #130 只找回了 **3/10**。点击「看最容易漏的样本」即可复现。

| 搜索范围 | 平均候选数 | Recall@10 | 找齐前十的查询 | 最少找回 |
|---|---:|---:|---:|---:|
| 4 组 | 214.86 | 97.72% | 169 / 197 | 3 / 10 |
| 8 组 | 412.55 | 99.85% | 194 / 197 | 9 / 10 |
| 全库 | 1,600 | 100% | 197 / 197 | 10 / 10 |

[演示页面](demo/explore.html)的常用档位回放 [C++ 导出的结果](demo/export.py)。手写输入和其余档位在浏览器本地计算。下载单个 HTML 文件即可离线使用。

## 快速开始

检索核心只依赖 C++17 标准库。构建需要 CMake 3.18+，默认启用的测试还需要 Python 3.9+。只编译命令行工具时，在第一条命令末尾加 `-DBUILD_TESTING=OFF`。

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

在仓库根目录运行下面的例子（POSIX shell）。将三个二维点分成两组，查询离 `(1, 0)` 最近的两个点。Windows 多配置构建请将程序路径换成 `build/Release/vectorlab.exe`。

```sh
printf '0 0\n1 1\n4 4\n' > base.txt
printf '1 0\n' > query.txt
./build/vectorlab build base.txt 2 example.vlb
./build/vectorlab search example.vlb query.txt 2 0
./build/vectorlab search example.vlb query.txt 2 1
./build/vectorlab bench example.vlb query.txt 2
```

`search` 末尾的 `2 0` 表示取前两名、搜索全库；改成 `2 1` 就只查最近的一组。全扫返回 ID `0` 和 `1`，平方距离均为 `1`，同距时 ID 小的在前。`bench` 自动比较全扫和不同探查组数下的结果。

<details>
<summary>自己的数据、ID 过滤与批量查询</summary>

输入支持小端 `.fvecs` 或空白分隔的文本，每行一个向量，行号从 0 开始作为 ID。`build` 用 K-Means 训练分组，先把索引写入暂存目录，再发布到新路径。数据变更后用新文件名重新建库。

```text
vectorlab search INDEX QUERIES K PROBES [ALLOWED_IDS] [--threads N] [--packed]
```

`ALLOWED_IDS` 是用空白分隔的 ID 文件。检索时先过滤，再维护 Top-K；符合条件的候选不足 K 条时，返回实际找到的条目。

```sh
printf '0 0\n1 0\n0 2\n2 2\n' > batch.txt
./build/vectorlab search example.vlb batch.txt 2 1 --threads 2 --packed
./build/vectorlab bench-batch example.vlb batch.txt 2 1 2
```

`--threads N` 按查询行并行计算，输出保留原行序。`--packed` 将 IVF 同组向量放到连续内存里，原 ID 和磁盘索引保持不变。`bench-batch` 最后三项依次为 K、探查组数和线程数。

</details>

## 性能测试

以下实验使用 [ANN-Benchmarks SIFT](https://ann-benchmarks.com/sift-128-euclidean.hdf5) 的 128 维向量，取 Top-10。复现时将数据文件放到仓库根目录，安装 `numpy`、`h5py`。计时环境为 Ryzen 7 5800H、Windows 11、Zig C++ / Clang 18.1.6、CMake Release。

### IVF 候选覆盖

在 SIFT1M 的 32 组索引上，查前 16 组已经覆盖了 1 万条查询中 **99,999 / 100,000** 个标准近邻。唯一漏掉的近邻属于查询 `#3328`，所在组的中心排第 17。

如果把所有查询统一调到 17 组，为找回这一个近邻，候选总数会增加 **255,199,530**。两档的候选覆盖率按百分比保留两位小数，显示的都是 100.00%。

<details>
<summary>复现 SIFT1M 候选覆盖统计</summary>

[coverage.py](benchmarks/coverage.py) 读取 C++ 训练的中心和组号，逐项核对标准近邻进入候选集所需的最小探查组数。脚本还会抽取查询调用 C++ 检索，核对实际返回的 ID，本次抽查了 22 条，含 `#3328`。

```sh
python -m pip install numpy h5py
python benchmarks/coverage.py ./build/vectorlab sift-128-euclidean.hdf5
```

</details>

### Flat 距离剪枝

在 1 万条 SIFT 向量、512 条查询的单线程测试中，开启剪枝后平均查询耗时从 **1,201.91 µs 降至 695.92 µs，降低 42.10%**。两种模式返回的 ID、顺序和平方距离逐项一致。

[检索内核](src/index.cpp) 用最大堆维护 Top-K。堆满后，每累加 16 维就将平方距离的部分和与堆顶比较。各维贡献非负，部分和一旦超过堆顶就可以提前结束；相等时继续计算，给同距但 ID 更小的候选保留机会。

<details>
<summary>剪枝开关、五轮数据与分块间隔</summary>

取前 10,000 条库向量和测试集第 3000–3511 行（从 0 起）。两种模式保留相同的 16 维分块循环，关闭剪枝时将阈值设为无穷大。预热后交替执行，取 5 轮平均查询耗时的中位数。计时只覆盖检索，结果在计时后核对。编译选项：`-O3 -DNDEBUG -Wall -Wextra -Wpedantic`。

```sh
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --compare-pruning --rows 10000 --offset 3000 --queries 512
```

每轮平均查询耗时（µs）：

| 剪枝 | 第 1 轮 | 第 2 轮 | 第 3 轮 | 第 4 轮 | 第 5 轮 | 中位数 |
|---|---:|---:|---:|---:|---:|---:|
| 关 | 1195.43 | 1202.69 | 1201.91 | 1205.43 | 1198.51 | 1201.91 |
| 开 | 695.92 | 698.23 | 689.80 | 698.97 | 691.13 | 695.92 |

`sweep-blocks` 另以无阈值判断的普通循环为基线，对比 1 到 64 维的检查间隔。先统计计算量，再关闭计数器轮换各档计时。表中工作量取第一批，耗时为各批 5 轮的中位数。

| 检查间隔 | 每个候选平均计算维数 | 每个候选平均检查次数 | 512 条查询 µs/条 | 另 128 条查询 µs/条 |
|---:|---:|---:|---:|---:|
| 不检查 | 128.00 | 0 | 1,213.14 | 1,216.36 |
| 1 | 51.34 | 51.34 | 755.90 | 766.76 |
| 2 | 51.90 | 25.95 | 753.49 | 768.64 |
| 4 | 52.96 | 13.24 | 746.36 | 757.16 |
| 8 | 55.14 | 6.89 | 747.91 | 755.99 |
| 16 | 59.20 | 3.70 | 742.67 | 780.28 |
| 32 | 67.93 | 2.12 | 703.97 | 739.42 |
| 64 | 79.03 | 1.23 | 785.32 | 794.61 |

逐维检查最早停下，每 32 维检查一次则在两批查询中都最快。短向量的选择不同：把第二批查询和库都截到 24 维时，32 维分块会直接算完，耗时 201.76 µs；16 维分块还有一次早停机会，耗时 156.67 µs。默认间隔取 16 维。

```sh
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --sweep-blocks --rows 10000 --offset 3000 --queries 512
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --sweep-blocks --rows 10000 --offset 8000 --queries 128
```

</details>

### 批量查询与内存布局

[批量检索](src/batch.cpp) 按查询分工，线程共享只读索引，每条查询单独维护一个堆。`--packed` 把同组向量按访问顺序排在一起，减少按原始 ID 跳转取数。

SIFT 前 10 万条向量，32 组查 4 组。下表是 **64 条查询的整批耗时**（ms），重排耗时单列。

| 测试集行号 | 原布局 1 线程 | 原布局 4 线程 | 连续布局 1 线程 | 连续布局 4 线程 | 另付一次重排 |
|---|---:|---:|---:|---:|---:|
| 8000–8063 | 113.378 | 29.406 | 60.572 | 16.691 | 18.969 |
| 9100–9163 | 148.814 | 44.100 | 72.070 | 20.768 | 34.027 |

以第一批为例，4 线程下连续布局每批节省 **12.715 ms**，重排一次花 **18.969 ms**。只跑这一批，原布局更快；若后续批次成本相近，复用同一份内存索引跑到第二批就能收回重排成本。

<details>
<summary>复现批量测试和小库对照</summary>

```sh
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 100000 --queries 64 --offset 8000 --batch 4 4
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 100000 --queries 64 --offset 9100 --batch 4 4
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 10000 --queries 128 --offset 8000 --batch 4 4
```

`--batch 4 4` 表示查 4 组、最多 4 线程。各组合预热一批，轮换顺序测 5 轮取中位数，计时包括启动线程、检索和收齐结果。重排单独测一次。每轮都以单线程原布局为基准核对扫描量和完整结果。

库缩到 1 万条、查询改为 128 条时，4 线程原布局和连续布局分别耗时 5.160 和 5.251 ms。因此命令行默认使用原布局，按需开启重排。重排期间新旧索引同时在内存中，重排后额外保留每条 4 字节的 ID 映射。单独启动一次 `search` 会重新载入索引。

</details>

### Faiss 对照

[评测脚本](benchmarks/sift.py) 将 VectorLab 训练的中心和每条向量的组号直接交给 Faiss `IndexIVFFlat`。两边搜索同一批候选，逐档核对选组、返回距离和 ID 归属，单独统计等距造成的 ID 差异。

<details>
<summary>VectorLab 与 Faiss 1.13.2 的召回率和查询耗时</summary>

SIFT 前 1 万条，查询 8000–8127，32 组。两边都用单线程逐条检索，预热后测 5 轮，计入 IVF 选组。召回率以 VectorLab Flat 的 ID 集为准。VectorLab 使用 C++ 内部计时、`double` 累加；Faiss 使用 `float32`，计时包含 Python 单次调用。

| 方法 | 平均候选 | Recall@10 | VectorLab 均值 µs | Faiss 1.13.2 均值 µs |
|---|---:|---:|---:|---:|
| Flat | 10,000 | 100% | 688.08 | 107.06 |
| IVF 查 4 组 | 1,361.36 | 94.14% | 136.73 | 22.32 |
| IVF 查 8 组 | 2,705.46 | 99.84% | 256.32 | 34.36 |

```sh
python -m pip install numpy h5py faiss-cpu==1.13.2
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 10000 --offset 8000 --queries 128 --groups 32
```

</details>

## 测试

```sh
ctest --test-dir build -C Release -V
```

[命令行测试](tests/cli.py)覆盖建库、过滤、并行保序、等距和损坏输入。[Python 对照测试](tests/candidates.py) 读取同一份索引的中心和分组标签，独立选组、全排序、过滤，逐项核对 C++ 返回的 ID、顺序和平方距离。

**2,240 次查询对照**覆盖 14 种维数、每维 10 条查询、4 种过滤与 K 的组合、4 个探查档位。本机共核对 10,479 个返回项，另有 183 次查询返回空集。

<details>
<summary>在 Linux 上用 GDB 和 Cachegrind 跟踪查询</summary>

沿用快速开始和批量查询的示例文件，在检索入口查看参数与调用栈：

```sh
g++ -g -O0 -std=c++17 -pthread src/*.cpp -o vectorlab-debug
gdb -nx -batch -ex 'break vl::Index::search' -ex run -ex 'print k' -ex 'print probes' -ex 'bt 3' -ex continue --args ./vectorlab-debug search example.vlb query.txt 2 1
```

对照两种布局的缓存模拟结果，统计范围包括载入和重排在内的整个进程：

```sh
valgrind --tool=cachegrind --cache-sim=yes ./vectorlab-debug search example.vlb batch.txt 2 1
valgrind --tool=cachegrind --cache-sim=yes ./vectorlab-debug search example.vlb batch.txt 2 1 --packed
```

</details>

## 数据与许可

交互演示采用 E. Alpaydin 与 C. Kaynak 的 [Optical Recognition of Handwritten Digits](https://doi.org/10.24432/C50P49)（UCI，1998，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)），移除标签并重新划分了查询集与向量库。SIFT 数据不随仓库分发。

本项目源代码以 [MIT License](LICENSE) 开源；附带的手写数字数据沿用上述 CC BY 4.0 许可。
