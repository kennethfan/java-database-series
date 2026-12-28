# PolarDB 源码深挖 ②/8 · 共享存储 PolarFS 与 IO 路径：一次页读取在共享存储里走了多远？

**上一篇文章讲到：PolarDB 把数据文件与 Redo 放到共享存储，只读节点读同一份数据、回放 redo 更新 Buffer Pool。但“共享存储”不是一个黑盒：计算节点里 InnoDB 发起的一次 fil_io，怎么从本地文件接口变成远端块设备的读写？它要经过 libpfs、PolarSwitch、RDMA、Chunk Server、NVMe，可能还要面对“共享文件系统没有 AIO”的现实。本文沿着 MySQL/InnoDB 公共基线的 IO 栈一路往下，结合 PolarDB 官方技术内幕，拆解 PolarFS/PolarStore 的 Chunk、三副本、ParallelRaft、Bypass Kernel 与模拟 AIO 改造。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 PolarDB for MySQL 子系列第二篇（共 8 篇）。P1 讲了计算存储分离、只读节点不拷数据、代理路由；本篇讲**共享存储与 IO 路径**：PolarFS/PolarStore、Chunk Server、PolarSwitch、libpfs、PolarCtl、ParallelRaft、RDMA/NVMe、Bypass Kernel、模拟 AIO。下一篇 P3 讲只读节点如何回放 redo 与一致性读。
>
> **对象与源码口径**：对象为 **PolarDB for MySQL 企业版**（共享存储）。PolarDB MySQL 内核闭源；代码截图使用 **MySQL 8.0.40 公共基线**（mysql/mysql-server tag mysql-8.0.40）的 fil_io / os_file_* / log_write_buffer / buf_flush_write_block_low，用来标注 InnoDB IO 栈与共享存储改造的边界；PolarDB 的 PolarFS/PolarStore、ParallelRaft、Bypass Kernel、模拟 AIO 等实现以 **官方文档/PolarDB 技术内幕**（2026-12-28 读取）为准，不把 MySQL 基线代码当作 PolarDB 闭源实现。

---

## 一、先说人话：InnoDB 的 IO 在 PolarDB 里怎么走

在单机 MySQL 里，InnoDB 读页/刷脏页最终落到本地文件系统：Buffer Pool 缺页 → fil_io → os_file_*/AIO → 本地磁盘。PolarDB 把最后这一段换成了共享存储：

1. **计算节点**：InnoDB 通过 fil_io 发起页读/页写，或者 Redo writer 写 redo；
2. **文件/块设备层**：PolarDB 计算节点通过 **libpfs** 挂载远端 PolarStore 块设备，IO 不再是本地 read/pwrite，而是发往共享存储；
3. **路由**：本机 **PolarSwitch** 按 **Chunk** 把 IO 分发到对应的 **Chunk Server**；
4. **存储节点**：Chunk Server 读写本地 NVMe，每个 Chunk 维护 **3 副本**，副本间用 **ParallelRaft** 保证一致性；
5. **网络与内核**：计算节点与 Chunk Server 通过 **RDMA** 互联；存储侧采用 **Bypass Kernel**（用户态、状态机、NVMe/RDMA）降低 IO 延迟；
6. **元信息**：**PolarCtl** 维护/更新集群元信息。

![PolarDB 共享存储 IO 栈](02-共享存储PolarFS与IO路径-figs/fig1-io-stack.png)

一句话：**同样的 fil_io，在 PolarDB 里从“本地文件 IO”变成“经过 libpfs/PolarSwitch 到 Chunk Server 的分布式块 IO”；上层的 InnoDB 页/redo 语义尽量保持不变，底层换了实现。**

这也解释了 PolarDB 的一个设计原则：**把 SQL/InnoDB 的“语义”与“物理存放位置”分开**。页、redo、WAL 顺序、Buffer Pool 的规则仍然用数据库的语言表达；但页和 redo 到底落在哪台机器、复制几份、如何确认、如何发现故障，由存储层的 Chunk/ParallelRaft/PolarCtl 负责。这样同一个 MySQL 计算引擎可以挂到共享存储上，计算节点扩缩容不改变表结构，只读节点也无需再复制一份数据。


---

## 二、背景与误区

### 2.1 为什么不能用本地文件系统直接共享

共享存储要解决的不只是“把文件放到远端”：

- **延迟**：每次页读取都要跨网络；本地磁盘是微秒级，网络/存储栈如果不优化会变成瓶颈；PolarDB 用 RDMA + NVMe + Bypass Kernel 尽量减少软件栈开销。
- **一致性**：同一份数据被多个计算节点读写（主写、只读读），存储副本之间要强一致；PolarDB 用 ParallelRaft 而不是简单的主从异步复制。
- **IO 并发**：一个数据库实例的 IO 会散落到多个 Chunk/ChunkServer；IO 合并/调度策略如果不适配分布式存储，会把并发打到少数节点上（见下面模拟 AIO 的改造）。
- **无内核 AIO**：共享存储的文件系统不一定支持传统内核 AIO；PolarDB 采用/改造了 simulated AIO 逻辑。

### 2.2 五个常见误区

1. **“共享存储就是把本地磁盘挂成 NFS”**：不是。PolarStore 提供的是 Chunk 级块设备服务，计算节点通过 libpfs 挂载、PolarSwitch 分发，底层有多副本 + ParallelRaft，不是普通 NFS。
2. **“3 副本是计算节点写三份”**：不是。计算节点只发一次 IO（经过 libpfs/PolarSwitch），副本复制由 Chunk Server 侧的 ParallelRaft 完成。
3. **“ParallelRaft 就是 Raft 换皮”**：不是。ParallelRaft 针对块设备访问模式，允许无访问冲突的提案乱序确认/提交；有 Range 冲突的提案会被阻塞。它松动了 Raft 的顺序确认/提交要求来换吞吐。
4. **“共享存储没有 AIO，所以 IO 会退化成同步阻塞”**：不准确。PolarDB 有 simulated AIO，但为了适配分布式存储重新设计过：要合理做 IO 合并/拆解、用多节点并行，而不是把连续小 IO 合成大 IO 只打一个节点。
5. **“Bypass Kernel 就是不用内核网络”**：不是字面意思。它指 RDMA/NVMe 用户态访问、减少内核态切换与调度，用用户态状态机处理 IO 完成；不是“完全绕过操作系统”。


### 2.3 一次 IO 的粒度

InnoDB 以页为基本 IO 单位（MySQL 公共基线默认页大小为 16KB；PolarDB 的实际页大小/参数以官方配置为准），一次查询可能触发多个页读，一次 checkpoint/flush 会触发一批页写；Redo 则按日志块/字节区间写入。Chunk 是共享存储的复制与分发单位，不改变上层“页/redo 块”的语义：页还是要读进 Buffer Pool，redo 还是要按 LSN 写入/刷盘。因此排障时要先分清是“页读慢”“redo 写/fsync 慢”还是“脏页刷盘慢”，它们的比例和优化手段完全不同。

### 2.4 源码边界

PolarFS/PolarStore 的实现不在 MySQL 公共代码里；PolarDB MySQL 内核也闭源。本文的源码截图来自 MySQL 8.0.40 的 InnoDB fil_io / os_file_* / redo writer 等，用来说明**上层 IO 栈的语义与调用点**；共享存储层的 Chunk、ParallelRaft、PolarSwitch、Bypass Kernel、模拟 AIO 等描述来自官方技术内幕。两者不要混读为“PolarDB 源码”。

---

## 三、核心结构

### 3.1 从 InnoDB 到共享存储：分层

| 层次 | MySQL 公共基线（参考） | PolarDB 共享存储改造 |
|---|---|---|
| Buffer Pool / 页 | buf_read_page_low / buf_flush_write_block_low | 保留；页访问/刷盘仍遵循 WAL、脏页规则 |
| 表空间/文件抽象 | fil_io → Fil_shard::do_io | 仍以表空间/页为语义；底层 IO 进入 libpfs |
| OS 文件层 | os_file_write_page / os_file_read_page → os_file_pwrite/pread | 计算节点通过 libpfs 访问共享块设备；模拟 AIO |
| 存储路由 | 无（本地文件系统） | **PolarSwitch** 按 Chunk 分发到 Chunk Server |
| 存储服务 | 本地磁盘 | **PolarStore**：Chunk Server、NVMe、RDMA、3 副本 + ParallelRaft；**PolarCtl** 管元信息 |

### 3.2 Chunk Server 与 Chunk

官方技术内幕：

- 一组 **Chunk Server** 通过 RDMA 互连，向上提供块设备服务；数据按 **Chunk** 拆分；
- 计算节点通过 **libpfs** 挂载在 PolarStores 上；本机 **PolarSwitch** 按 Chunk 把 IO 分发到对应 Chunk Server；
- 每个 Chunk Server 维护一组 **Chunk 副本**，副本间用 **ParallelRaft** 保证一致性；
- 官方技术文章明确：存储采用 **三副本**；PolarCtl 维护集群元信息。

Chunk 是存储复制/调度的单位，而不是 SQL 层的表/分区；计算节点的页读写会被按 Chunk 路由到存储节点。

从请求视角看，一次 IO 的路由大致是：计算节点的页/redo 请求经 libpfs 进入共享存储网络，本机 PolarSwitch 根据目标 Chunk 选择对应的 Chunk Server；Chunk Server 收到后操作本地 NVMe，同时按 ParallelRaft 的提案/确认逻辑处理副本。PolarCtl 负责维护“哪个 Chunk 在哪个 Chunk Server、副本分布在哪些节点”等元信息；当发生扩容、故障或副本迁移时，控制面更新映射，数据面再按新映射路由。这套“控制面元信息 + 数据面按 Chunk 路由”的分工，使计算节点不需要知道副本的物理位置，也避免了在 SQL/InnoDB 层处理存储拓扑。


### 3.3 ParallelRaft：允许无冲突乱序确认/提交

官方技术内幕的要点：

- 标准 Raft 要求顺序确认、顺序提交；块设备访问有明确的访问 Range，PolarStore 利用这一点判断冲突；
- 在所有已确认的提案中，**与前序访问有 Range 冲突的提案会被 Block**，没有冲突的提案进入 Ready 并 commit；
- commit 后的提案继续反馈给 Scheduler；之前被 Block 的提案随后可能进入 Ready 并提交；
- 这样可以在保证访问语义的前提下提高并发/吞吐，而不是所有提案排队等前序。

![ParallelRaft：冲突阻塞，无冲突乱序提交](02-共享存储PolarFS与IO路径-figs/fig2-parallelraft.png)

### 3.4 Bypass Kernel 与硬件路径

- **NVMe + RDMA**：存储节点用 NVMe 做本地持久化，计算节点—存储节点用 RDMA 传输；
- **用户态**：芯片/网络/存储路径的 IO 尽量在用户态完成，减少系统调用、上下文切换和中断；
- **状态机**：PolarStore 在绑定 CPU、非阻塞 IO 模式下，用状态机替代线程调度，把 IO 的“等待/完成”做成事件驱动；
- 官方技术文章给出的动机：RDMA 带宽接近总线带宽，瓶颈从网络转向软件栈，所以要做 Bypass Kernel。

### 3.5 模拟 AIO 的改造

官方技术内幕指出：

- PolarDB 的共享存储文件系统没有传统 AIO，因此使用 **simulated AIO**；
- 但 MySQL 原版 simulated AIO 基于本地存储设计：它把目标地址连续的小 IO 合并成大 IO，以提升吞吐；
- 在分布式存储下，这种“按目标地址合并成大 IO”会让同一时刻只有一个或少量存储节点在工作，浪费其他节点；
- 同时分布式网络延迟大、inflight IO 多，原版 IO 数组在无序槽位下插入/删除开销大，高负载性能不稳定；
- PolarDB 重新设计：**合理选择 IO 合并/拆解**，充分利用多个存储节点；**建立状态有序的 IO 服务队列**，减少高负载下的服务开销。

![Bypass Kernel 与模拟 AIO](02-共享存储PolarFS与IO路径-figs/fig3-bypass-aio.png)

---

## 四、关键流程

### 4.1 读路径：Buffer Pool 缺页 → fil_io → 共享页

1. 查询需要某一页，Buffer Pool 未命中；
2. buf_read_page_low 分配 buffer page，发起 fil_io(READ)；
3. fil_io 按 table space 选 shard，调用 Fil_shard::do_io，进入 InnoDB 的 OS/AIO 层（MySQL 基线中最终是 os_file_read_page → pread/AIO）；
4. 在 PolarDB 上，这一段进入 **libpfs**；libpfs 把页 IO 按 Chunk 经 **PolarSwitch** 发给 Chunk Server；
5. Chunk Server 从本地 NVMe/副本读取对应块，经 RDMA 返回；计算节点把数据装入 Buffer Pool；
6. 只读节点读的是同一份共享数据；它能否看到最新页还要看 redo 回放/页面可见性（P3）。

```cpp
// storage/innobase/fil/fil0fil.cc（MySQL 8.0.40 公共基线；PolarDB MySQL 内核闭源）
dberr_t fil_io(const IORequest &type, bool sync, const page_id_t &page_id,
               const page_size_t &page_size, ulint byte_offset, ulint len,
               void *buf, void *message) {
  auto shard = fil_system->shard_by_id(page_id.space());
  ...
  auto const err = shard->do_io(type, sync, page_id, page_size, byte_offset,
                                len, buf, message);
  ...
  return err;
}
```

```cpp
// storage/innobase/os/os0file.cc（MySQL 8.0.40 公共基线）
[[nodiscard]] static dberr_t os_file_read_page(IORequest &type,
                                               const char *file_name,
                                               os_file_t file, void *buf,
                                               os_offset_t offset, ulint n,
                                               ulint *o, bool exit_on_err) {
  ...
  for (;;) {
    ssize_t n_bytes;
    n_bytes = os_file_pread(type, file, buf, n, offset, &err);
    ...
    if ((ulint)n_bytes == n) {
      ...
      return (err);
    }
    ...
  }
}
```

**PolarDB 边界**：MySQL 基线的 os_file_read_page 最终走本地 pread/AIO；PolarDB 在这里改为 libpfs/共享存储 IO，并针对分布式存储重做 simulated AIO 调度；上层 Buffer Pool/fil_io 的页语义不变。

![读路径：Buffer Pool 缺页到共享存储](02-共享存储PolarFS与IO路径-figs/fig4-read-path.png)

### 4.2 写路径：Redo 先写共享存储，脏页再刷

1. 事务修改 Buffer Pool 页（页变脏），生成 Redo；
2. 提交时 Redo writer 把 Redo 写到共享存储（WAL）：log_writer → log_write_buffer → 分布式存储；
3. 共享存储通过 Chunk 副本 + ParallelRaft 复制，返回确认；
4. 后台 page cleaner 刷脏页前，必须先保证对应 LSN 的 Redo 已刷盘（buf_flush_write_block_low 里的 log_write_up_to）；
5. 页写入共享存储（fil_io → os_file_write_page / libpfs → PolarSwitch → Chunk Server → NVMe）；
6. 存储层副本复制与确认由 Chunk Server 完成。

```cpp
// storage/innobase/log/log0write.cc（MySQL 8.0.40 公共基线）
static dberr_t log_write_buffer(log_t &log, byte *buffer, size_t buffer_size,
                                lsn_t start_lsn) {
  ...
  const auto real_offset = log.m_current_file.offset(start_lsn);
  ...
  auto write_size = compute_how_much_to_write(log, real_offset, buffer_size,
                                              write_from_log_buffer);
  ...
  prepare_full_blocks(log, buffer, write_size, start_lsn);
  ...
  if (write_from_log_buffer) {
    write_buf = buffer;
    ...
  } else {
    write_buf = log.write_ahead_buf;
    ...
  }
  ...
}
```

```cpp
// storage/innobase/buf/buf0flu.cc（MySQL 8.0.40 公共基线）
static void buf_flush_write_block_low(buf_page_t *bpage, buf_flush_t flush_type,
                                      bool sync) {
  ...
  /* Force the log to the disk before writing the modified block */
  if (!srv_read_only_mode) {
    const lsn_t flush_to_lsn = bpage->get_newest_lsn();
    if (log_sys->flushed_to_disk_lsn.load() < flush_to_lsn) {
      Wait_stats wait_stats =
          log_write_up_to(*log_sys, flush_to_lsn, true);
      ...
    }
  }
  ...
}
```

```cpp
// storage/innobase/os/os0file.cc（MySQL 8.0.40 公共基线）
[[nodiscard]] static dberr_t os_file_write_page(IORequest &type,
                                                const char *name,
                                                os_file_t file, const byte *buf,
                                                os_offset_t offset, ulint n,
                                                const file::Block *e_block) {
  dberr_t err(DB_ERROR_UNSET);
  ...
  ssize_t n_bytes = os_file_pwrite(type, file, buf, n, offset, &err, e_block);
  ...
  return (err);
}
```

```cpp
// storage/innobase/os/os0file.cc（MySQL 8.0.40 公共基线）
[[nodiscard]] static ssize_t os_file_io(const IORequest &in_type,
                                        os_file_t file, void *buf, ulint n,
                                        os_offset_t offset, dberr_t *err,
                                        const file::Block *e_block) {
  ...
  SyncFileIO sync_file_io(file, buf, n, offset);
  for (ulint i = 0; i < NUM_RETRIES_ON_PARTIAL_IO; ++i) {
    ssize_t n_bytes = sync_file_io.execute(type);
    ...
    if ((ulint)n_bytes + bytes_returned == n) {
      ...
    }
  }
  ...
}
```

![写路径：WAL 先于脏页写共享存储](02-共享存储PolarFS与IO路径-figs/fig5-write-path.png)

### 4.3 读写分离与共享存储的关系

- 只读节点与主节点共享同一份数据文件/redo；只读节点读页时同样走 libpfs/PolarSwitch，只是不写数据页/不产生事务提交；
- 主节点的 Redo 写到共享存储后，只读节点按 redo 位点回放（P3）；页面能否被读取决于 Buffer Pool 中的版本/回放状态，不能简单理解为“共享存储 = 自动一致”；
- 代理（PolarProxy）负责把读请求路由到只读节点，是否等待 redo 追平由一致性级别/路由策略决定。

### 4.4 共享存储的副本与故障语义

- 写入 Chunk Server 的数据通过 ParallelRaft 复制到 3 副本；无冲突提案可乱序确认/提交；
- 存储层多副本 + 多可用区部署提供数据可靠性（P5）；
- 共享存储快照支持无锁备份（P5）；
- 计算节点故障不等于数据丢失；主节点故障由只读节点接管（RTO<10s、RPO=0，P1/P5）。


### 4.5 慢节点、副本补齐与快照

- **慢节点/慢盘**：某个 Chunk Server 的 NVMe 或网络变慢，会拖慢落在它上面的 Chunk 的读写/复制；监控要能按 Chunk/Store 看延迟与队列，而不是只看全局平均；
- **副本补齐**：Chunk Server 故障后，副本会按 ParallelRaft/控制面调度补齐；补齐期间会占用网络与 NVMe 带宽，读写性能可能抖动；
- **快照/备份**：共享存储快照可以支撑无锁备份（P5）；快照会占用存储空间，备份读取也可能争用带宽，需与业务高峰错开；
- **IO 合并与劈裂**：模拟 AIO 会把小 IO 合并以提升吞吐，也会为利用多节点而拆解/分散；合并过度会变成少数存储节点的大 IO，拆解过度会增加请求数；实际效果取决于负载的 IO 大小分布、Chunk 分布和存储节点数量。

---

## 五、设计取舍

**1. 远程共享 IO vs 本地 IO。** 本地磁盘 IO 延迟低但数据要拷贝；共享存储让多计算节点共享数据、扩容不拷数据，但每次 IO 跨网络。PolarDB 用 RDMA、用户态 Bypass Kernel、NVMe 与 libpfs 把分布式 IO 延迟压下来，代价是硬件（RDMA 网卡、NVMe）和软件栈复杂度更高。

**2. ParallelRaft vs 严格 Raft。** 严格 Raft 顺序确认/提交，实现简单、正确性直观；ParallelRaft 利用块设备访问 Range 判断冲突，允许无冲突乱序提交以提升吞吐。代价是协议实现/验证更复杂，必须正确判定冲突 Range。

**3. 3 副本 vs 成本。** 3 副本提供高可靠/高可用（存储层可容忍故障），但存储成本 ×3；PolarDB 以共享存储 + 3 副本替代“每计算节点一份数据”，整体副本数仍可能更省（尤其只读节点多时）。P2 不展开计费，P6/P8 讲成本。

**4. 模拟 AIO 的改造 vs 直接内核 AIO。** 共享文件系统无内核 AIO，只能走 simulated AIO；直接照搬 MySQL 原版会把 IO 合并成少数节点的大 IO，浪费分布式并行度。重新设计增加开发/调优成本，但能利用多 Chunk Server，并在高并发下保持队列有序。

**5. Bypass Kernel vs 内核路径。** 用户态 RDMA/NVMe 减少上下文切换与中断，适合高吞吐/低延迟；但绑核、轮询/事件循环会占用 CPU，需要精细的 CPU 配额与状态机；对虚拟化/云环境的适配要求高。

**6. 共享存储层“透明” vs 内核改造。** 理想是 InnoDB 的页/redo 代码不动，底层换存储；实际需要为共享存储改造 AIO、redo/页可见性、只读回放、代理路由等。PolarDB 选择“SQL/事务尽量保持 MySQL 兼容，共享存储与复制重新实现”，这也是它能兼顾兼容与云原生弹性的原因。


**7. 共享存储的带宽/延迟 vs 计算节点缓存。** 数据在共享存储后，Buffer Pool 命中的价值更高：命中就是内存读，未命中才走 libpfs/RDMA/NVMe。只读节点冷启动或扩容后缓存未热，读延迟会显著高于热节点；但缓存本身也占用内存，需要按工作集规模配置。不能把“共享存储快”理解成“可以不要 Buffer Pool”。

**8. 副本数/副本布局 vs 成本与故障域。** 3 副本提供可靠性和读/写可用性，但副本跨机架/可用区会引入网络延迟；单可用区部署延迟低、跨可用区容灾强但成本/延迟高。ParallelRaft 的乱序提交提升吞吐，但也要求控制面与副本布局正确配合；运维变更（扩缩容、迁移、升级）要关注 Chunk 迁移与副本补齐，而不是只盯 SQL 层。

---

## 六、生产视角

**关注哪些 IO 指标**：

- 计算节点：Buffer Pool 命中率、页读/写延迟、redo 写延迟/fync、page cleaner 是否追不上、IO 队列长度；
- 共享存储/Chunk：读写 IOPS、带宽、平均/P99 延迟、Chunk 分布是否均衡、副本复制延迟、NVMe 利用率；
- 网络：RDMA 流量/错误/重传、PolarSwitch 分发是否出现单点/热点；
- 只读节点：redo 回放位点/延迟、Buffer Pool 冷启动/命中、读延迟（P3）；
- 代理：连接数、CPU、路由/重试、连接保持。

**典型 IO 问题**：

1. **读延迟高**：Buffer Pool 冷/命中低、共享存储读延迟/带宽、网络 RDMA、Chunk 分布不均；先区分是页读还是 redo 回放；
2. **写慢**：redo 写/fsync 慢、ParallelRaft 复制慢、NVMe 饱和、Chunk Server 负载不均、代理/主节点瓶颈；
3. **高并发下抖动**：模拟 AIO 的 IO 队列/合并策略、PolarSwitch 分发、RDMA 队列深度；参考官方技术内幕的“有序 IO 服务队列”；
4. **存储节点扩容/故障**：副本补齐、Chunk 迁移、多可用区；按 P5 的高可用/备份流程演练；
5. **备份/克隆**：共享存储快照（无锁、分钟级，P1/P5）；备份会占用存储带宽/快照空间，需错峰。

![IO 排障](02-共享存储PolarFS与IO路径-figs/fig6-ops.png)

**容量与压测建议**：压测不只看 QPS/TPS，还要看页读/redo 写/脏页刷盘分别的延迟与吞吐、Buffer Pool 命中率、Chunk 分布与单节点热点、RDMA 流量、模拟 AIO 队列、page cleaner 是否追不上。共享存储的瓶颈可能出现在“计算节点 IO 栈”“PolarSwitch 分发”“网络”“Chunk Server/NVMe”“副本复制”任意一段；用分层指标定位，比只改 SQL 或只扩计算节点更有效。

**关键数字/事实（官方文档口径）**：

| 项 | 值 | 说明 |
|---|---|---|
| 存储副本 | 3 副本 | 官方技术内幕 |
| 复制协议 | ParallelRaft | 无冲突提案可乱序确认/提交 |
| 网络 | RDMA | 计算节点—Chunk Server |
| 持久化 | NVMe | 存储节点本地介质 |
| 存储路径 | libpfs → PolarSwitch → Chunk Server | 计算节点挂载/路由 |
| 元信息 | PolarCtl | 集群元信息维护 |
| 模拟 AIO | 改造版 | 合并/拆解利用多节点；有序 IO 队列 |
| 一致性 | 存储层强一致 | 由 ParallelRaft 保证副本一致性 |

---

## 七、横向对比与面试映射

### 7.1 PolarFS/PolarStore vs 本地 InnoDB IO vs TiKV 存储

| 维度 | MySQL 本地 IO | PolarDB 共享存储 | TiKV |
|---|---|---|---|
| 数据位置 | 计算节点本地盘 | 远端 Chunk Server，3 副本 | 每 Region 在 TiKV 节点本地盘，多副本 |
| 页/日志 | 本地文件系统 | libpfs/PolarSwitch；共享块设备 | RocksDB WAL/SST；本地盘 |
| 复制 | 主从/binlog | 存储层 ParallelRaft（Chunk 副本） | Region Raft（每个 Region 独立） |
| 计算扩展 | 加从库要拷数据 | 加只读节点不拷数据 | 加 TiKV/Region 副本/调度 |
| 网络 | 本地/局域网 | RDMA | gRPC/网络 |
| 副本粒度 | 实例/库表 | Chunk | Region |
| 元数据/调度 | 无/外部 | PolarCtl/PolarSwitch | PD |

### 7.2 面试题

**问：PolarDB 的 IO 路径是怎样的？**
答：计算节点 InnoDB 通过 Buffer Pool/fil_io 发起页读写或 redo 写入；经 libpfs 挂载共享存储，PolarSwitch 按 Chunk 分发到 Chunk Server；Chunk Server 访问 NVMe，副本间用 ParallelRaft 做 3 副本复制/确认；网络用 RDMA，存储侧 Bypass Kernel 降低开销。

**问：PolarFS 有 AIO 吗？PolarDB 怎么处理？**
答：官方技术内幕说共享存储文件系统没有 AIO，所以用 simulated AIO；但 MySQL 原版 simulated AIO 按目标地址合并小 IO，会浪费分布式多节点、且高负载下队列开销大。PolarDB 重新设计 simulated AIO：合理 IO 合并/拆解、利用多个存储节点、建立状态有序的 IO 服务队列。

**问：ParallelRaft 和 Raft 有什么区别？**
答：标准 Raft 顺序确认/提交；ParallelRaft 利用块设备访问 Range 判断冲突：有前序冲突的提案 Block，无冲突的提案可 Ready/commit 乱序推进。它用更复杂的协议换更高吞吐，三副本仍是基础。

**问：共享存储下，计算节点写一次 IO 会写三份吗？**
答：计算节点只发一次 IO，经 libpfs/PolarSwitch 到 Chunk Server；三副本复制由 Chunk Server/ParallelRaft 完成，不是计算节点写三份。

**问：Bypass Kernel 是什么？**
答：用 RDMA/NVMe 用户态访问与状态机，减少内核态切换、线程调度与中断开销；不是“完全不用操作系统”，而是绕开内核数据路径中的部分开销。

**问：共享存储的读延迟会不会比本地盘高很多？为什么还能用？**
答：单次 IO 确实跨网络，理论上比本地 NVMe 慢；PolarDB 通过 RDMA、NVMe、Bypass Kernel 减少软件栈开销，并靠 Buffer Pool 命中避免大部分页读；同时共享存储换来了只读节点不拷数据、存储容量弹性、跨节点共享快照等收益。是否适合业务要看工作集命中、读写比例与延迟要求（P6/P8 会展开）。

### 7.3 容易答错的点

- 把 PolarFS 说成普通 NFS 或“本地盘挂远程”。
- 以为 ParallelRaft 只是 Raft 改名，忽略它的乱序确认/提交与 Range 冲突判断。
- 认为计算节点写三份副本（实际是存储层复制）。
- 忽略“共享存储文件系统无 AIO”，把 MySQL 原版 AIO 模型直接套用。
- 把模拟 AIO 的 IO 合并说成“越大越好”（在分布式存储中会浪费多节点并行）。

---

## 八、写在最后

P2 把“共享存储”从一句话拆成一条 IO 路径：

1. **上层不变**：Buffer Pool/页/flush/WAL 规则仍遵循 InnoDB 语义（fil_io、os_file_*、log_write_buffer、buf_flush_write_block_low 是基线参考）；
2. **中间换路**：PolarDB 计算节点通过 libpfs 挂载共享存储，PolarSwitch 按 Chunk 路由到 Chunk Server；存储侧用 RDMA/NVMe + Bypass Kernel 降低延迟；
3. **底层复制**：Chunk 3 副本 + ParallelRaft，无冲突可乱序确认/提交；
4. **AIO 适配**：共享存储无传统 AIO，PolarDB 改造 simulated AIO，让 IO 合并/拆解和队列适配分布式多节点。

关键数字速查：

| 数字/名称 | 含义 |
|---|---|
| 3 副本 | 存储层 Chunk 副本 |
| ParallelRaft | 按 Range 冲突决定乱序/阻塞 |
| RDMA / NVMe | 网络/介质 |
| libpfs / PolarSwitch / PolarCtl | 挂载 / 分发 / 元信息 |
| Bypass Kernel | 用户态状态机/减少内核开销 |
| 模拟 AIO | 无内核 AIO 下的分布式 IO 调度改造 |
| fil_io → os_file_* | MySQL 基线 IO 栈（PolarDB 在其下接共享存储） |

下一篇：**P3 · 只读节点与一致性读**——只读节点如何回放 redo 日志、LSN/位点、Buffer Pool 页面可见性，以及代理的最终/会话/全局一致性级别到底在等什么。

---

*来源与核验：PolarDB for MySQL 官方文档（2026-12-28 读取）：什么是PolarDB MySQL企业版、PolarDB技术内幕（共享存储、Chunk Server、PolarSwitch、libpfs、PolarCtl、ParallelRaft、RDMA、Bypass Kernel、模拟 AIO 改造、三副本）；代码引用自 MySQL 8.0.40 公共基线（mysql/mysql-server tag mysql-8.0.40）：storage/innobase/fil/fil0fil.cc、storage/innobase/os/os0file.cc、storage/innobase/log/log0write.cc、storage/innobase/buf/buf0flu.cc。PolarDB for MySQL 内核闭源，代码式样仅说明 InnoDB IO 栈的继承边界；PolarFS/PolarStore 与 ParallelRaft/Bypass Kernel/模拟 AIO 的实现以官方技术文档为准。*
