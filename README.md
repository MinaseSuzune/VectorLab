# VectorLab

一个 C++17 向量检索实验：同一批向量，精确全扫与 IVF 分组检索各要看多少候选？少搜几组时，真正的近邻在哪一步被漏掉？

**[在线演示](https://minasesuzune.github.io/VectorLab/)** · [下载离线版](https://github.com/MinaseSuzune/VectorLab/raw/refs/heads/main/VectorLab.html) · [检索实现](src/index.cpp) · [命令行测试](tests/cli.py) · [评测脚本](benchmarks/)

打开演示，图中每个点代表一张手写数字图片。默认只查前 4 组时，192 个候选中找回 9 个真实近邻。橙色的 #1376 在全库排第 5，但它所在组的中心排第 8。点击「改查 8 组」，候选增至 461 个，#1376 回到前十。也可以清空画板，自己写一个数字再试。

预置样本的常用档位回放 C++ 结果；手绘输入及其他档位在浏览器计算。页面同时计算精确答案，刷新速度不是 C++ 查询耗时。

## 实现与实验

- **Flat / IVF**：用 K-Means 建立分组，按中心距离选组，以最大堆维护 Top-K。支持按 ID 过滤，距离相同时优先返回较小 ID。
- **平方 L2 剪枝**：堆满后每 16 维检查一次，部分和严格大于堆顶距离才提前退出。在 1 万条 SIFT 向量、24 条查询的单线程 Top-10 全扫对照中，5 轮平均耗时的中位数从 1,156.06 降至 679.50 μs（下降 41.22%）。这是特定数据和机器上的测量，不代表通用加速比。
- **漏检分析**：在 SIFT1M 的 32 组索引上，对照 1 万条查询的真实 Top-10 ID，探查 16 组覆盖 99,999 / 100,000 个目标。唯一漏例的组中心排名第 17。这里统计的是候选覆盖，不是 1 万次端到端检索计时。详见 [coverage.py](benchmarks/coverage.py)。
- **存储**：在暂存目录完成写入后发布，拒绝覆盖已有索引。适用于本地实验，不提供在线增量更新。

## 构建与测试

需要 C++17 编译器、CMake 3.18+ 和 Python 3.9+。Python 仅用于测试及辅助脚本；只编译程序可在配置阶段加 `-DBUILD_TESTING=OFF`。

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
ctest --test-dir build -C Release --output-on-failure
```

## 用三条向量试一次

在仓库根目录执行下列命令（POSIX shell、单配置生成器；Windows 多配置构建使用 `build/Release/vectorlab.exe`）。文本每行一个向量，ID 从 0 开始。索引路径必须尚不存在。

```sh
printf '0 0\n1 1\n4 4\n' > base.txt
printf '1 0\n' > query.txt
./build/vectorlab build base.txt 2 example.vlb
./build/vectorlab search example.vlb query.txt 2 0
./build/vectorlab search example.vlb query.txt 2 1
./build/vectorlab bench example.vlb query.txt 2
```

`search` 最后一项是探查组数，`0` 表示全扫。全扫时 ID 0 和 1 到查询的平方距离均为 1；只查一组时，候选不足会少返回。`bench` 比较各档位的召回率与查询耗时。

## 数据与说明

演示使用 E. Alpaydin 和 C. Kaynak 的 [Optical Recognition of Handwritten Digits](https://doi.org/10.24432/C50P49)（UCI，1998，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)），移除标签并重新划分查询与向量库。SIFT 数据不随仓库分发。项目使用 AI 编程工具辅助实现。
