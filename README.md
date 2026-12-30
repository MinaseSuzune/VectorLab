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

一次查多行时，`search` 可加 `--threads N`，把不同查询分给不同线程，输出仍按查询行号排列。只查部分组时可以试 `--packed`，将同组向量放到连续内存里。两个选项都不改索引文件，也能与 ID 过滤一起用。默认单线程、原始布局。

```sh
printf '0 0\n1 0\n0 2\n2 2\n' > batch.txt
./build/vectorlab search example.vlb batch.txt 2 1 --threads 2 --packed
./build/vectorlab bench-batch example.vlb batch.txt 2 1 2
```

`bench-batch` 最后三项是 K、探查组数、线程数。它用同一个索引对比单线程与多线程；IVF 还比较两种内存布局。每轮都检查扫描数量和完整结果，和原布局单线程不一致就报错。小例子只用来检查功能，耗时见下方实测。

<details>
<summary>在 Linux 上跟一次查询</summary>

沿用上面的示例文件。用调试版在查询入口停下，核对 K 和探查组数，再从调用栈回到命令行参数解析处。

```sh
g++ -g -O0 -std=c++17 -pthread src/*.cpp -o vectorlab-debug
gdb -nx -batch -ex 'break vl::Index::search' -ex run -ex 'print k' -ex 'print probes' -ex 'bt 3' -ex continue --args ./vectorlab-debug search example.vlb query.txt 2 1
```

有 Valgrind 时可对同一批查询分别执行 `valgrind --tool=cachegrind --cache-sim=yes ./vectorlab-debug search example.vlb batch.txt 2 1` 和末尾加 `--packed` 的版本。统计覆盖整个进程，包括载入和重排。模拟的缓存事件用于分析访存，不是硬件计数；下面的时间均由 Release 版本单独测量。

</details>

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

### 批量查询：重排一次值不值？

IVF 先选组，再按每组的 ID 逐个取向量。原始行号可能隔得很远。`--packed` 只改变这些向量在内存中的位置，不改访问顺序、ID、中心或候选集。各线程共用只读索引，每个查询维护自己的堆，按行号写入各自的结果槽。

SIFT 前 10 万条，128 维，32 组查 4 组，Top-10。表中是 **64 条查询整批完成的毫秒数**，不是一次查询的延迟。Windows 11，Ryzen 7 5800H，Release 构建。

| 测试集行号 | 原布局 1 线程 | 原布局 4 线程 | 连续布局 1 线程 | 连续布局 4 线程 | 另付一次重排 |
|---|---:|---:|---:|---:|---:|
| 8000–8063 | 113.378 | 29.406 | 60.572 | 16.691 | 18.969 |
| 9100–9163 | 148.814 | 44.100 | 72.070 | 20.768 | 34.027 |

只查第一批，4 线程先重排再查要 35.660 ms，反而不如原布局的 29.406 ms。复用同一份重排结果才有机会收回成本。换成 1 万条库、128 条查询（8000–8127），4 线程原布局 5.160 ms，连续布局 5.251 ms，连查询本身也没更快。程序因此不自动重排。这些计时不等于硬件缓存未命中计数。

<details>
<summary>复现批量测试与读数边界</summary>

以下 SIFT 命令使用 [ANN-Benchmarks 数据](https://ann-benchmarks.com/sift-128-euclidean.hdf5)，安装 `numpy h5py` 即可。`--batch 4 4` 表示查 4 组、最多 4 线程，查 0 组表示 Flat。

```sh
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 100000 --queries 64 --offset 8000 --batch 4 4
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 100000 --queries 64 --offset 9100 --batch 4 4
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 10000 --queries 128 --offset 8000 --batch 4 4
```

每个组合预热一批，轮换顺序测 5 轮取中位数。计时包括建线程、计算、收齐结果；读盘、重排、校验与打印不计入。`pack_ms` 每次实验只测一次，表中每轮复用同一值。`qps` 是整批条数除以墙钟时间，不是在线服务的并发压测。线程数受查询数和系统报告的硬件线程数限制。

构造连续布局时会暂时同时持有新旧索引。重排后额外保留每条向量的原 ID 到物理位置映射（4 字节/条）。`search` 按窗口有序输出，多线程结果缓冲按约 16 MiB 估算，至少存一条查询；`bench-batch` 要同时保存整批参考结果和待验结果，空间随查询数 × K 增长。

</details>

### 和 Faiss 搜同一批候选

SIFT 前 1 万条，查询 8000–8127，K=10。固定单线程、一次一条查询。把 VectorLab 的中心和每条向量的组号交给 Faiss `IndexIVFFlat`，而非让两个库分别训练。每档核对选中的组、返回距离及 ID 归属。召回率统一对照 VectorLab Flat 的 ID 集；距离并列导致的 ID 集差异单独计数。

| 方法 | 平均候选 | Recall@10 | VectorLab 均值 µs | Faiss 1.13.2 均值 µs |
|---|---:|---:|---:|---:|
| Flat | 10,000 | 100% | 688.08 | 107.06 |
| IVF 查 4 组 | 1,361.36 | 94.14% | 136.73 | 22.32 |
| IVF 查 8 组 | 2,705.46 | 99.84% | 256.32 | 34.36 |

这批数据里，Faiss 全扫也快于 VectorLab 查 4 组。减少候选不能保证胜过另一种实现。两边都预热后测 5 轮，包含 IVF 选组，不含建库。VectorLab 使用 C++ 内部计时和 double 累加，Faiss 用 float32 并计入 Python 单次调用开销；不能从这张表推断某条 CPU 指令的贡献。

```sh
python -m pip install numpy h5py faiss-cpu==1.13.2
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --rows 10000 --offset 8000 --queries 128 --groups 32
```

### 单线程全扫：距离剪枝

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

### 每一维都检查，会更快吗？

在同一批 SIFT 查询里，逐维检查确实最早停下：平均只算 51.34 维。每 32 维检查要算到 67.93 维，却把平均检查次数从 51.34 次降到 2.12 次。后者在两批查询里的耗时中位数都最低。看单轮结果，32 维也并非每轮都快。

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

为什么仍默认 16？分块超过向量长度时，一次检查都做不了。把第二批查询和库都截到前 24 维做反例，16 维一组平均算了 16.52 维，耗时 156.67 µs；32 维一组算满 24 维，耗时 201.76 µs。截断改变了检索任务，只在同一维度内比较。这里测的是 Flat，不能据此给 IVF 或其他 CPU 选出通用最优值。

<details>
<summary>复现分块实验与读数说明</summary>

沿用上面的 Release 环境、前 1 万条库向量和 Top-10，查询分别取测试集的 3000–3511、8000–8127 行（从 0 开始）。无需 Faiss。

```sh
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --sweep-blocks --rows 10000 --offset 3000 --queries 512
python benchmarks/sift.py ./build/vectorlab sift-128-euclidean.hdf5 --sweep-blocks --rows 10000 --offset 8000 --queries 128
```

已有本地索引可直接运行 `./build/vectorlab sweep-blocks example.vlb query.txt 2`。先用不检查的全扫生成标准答案，再逐档核对 ID、顺序与平方距离。首遍统计实际参与累加的维数和到达完整分块末尾的次数，均除以总候选数，表中取第一批；这些是算法计数，不是 CPU 指令数。末尾不足一块的部分直接算完。计时关闭计数，每轮轮换起始档，逐条结果在计时区间外再次核对，取 5 轮平均查询耗时的中位数。

这里 `block=0` 是没有阈值判断的普通循环。上面的 `--compare-pruning` 则固定 16 维分块、只切换阈值，重跑得到 1,248.54 → 724.95 µs（下降 41.94%）。不同轮次和不同基线的数据不要交叉计算降幅。

</details>

## 数据来源

演示使用 E. Alpaydin 和 C. Kaynak 的 [Optical Recognition of Handwritten Digits](https://doi.org/10.24432/C50P49)（UCI，1998，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)），移除标签并重新划分查询与向量库。SIFT 数据不随仓库分发。

项目代码采用 [MIT 许可](LICENSE)。手写数字数据仍按上面的 CC BY 4.0 许可使用。
