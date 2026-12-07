# 触读图工坊

市图书馆无障碍阅读小组把双面导览卡的点阵、纸格规格和装订偏好交给工坊。排版员冻结订单并出校样，操作员按纸号装夹和压印，核件员签发成品，下一班按原号交件。工坊使用本机 JSON HTTP 和 SQLite 模拟压印，以成功实压流水的事务提交为落压生效边界。

## 运行

使用 Python 3.11，在项目根目录执行。数据库路径指向可写位置，服务只监听本机回环地址。改变 `--shift` 后重开可以切换当前结件班次。

```sh
python3 -B -m production.http --db workshop.sqlite --port 8080 --shift day
python3 -B check_project.py
python3 -B -m tests.test_workflow --demo
```

平台物化项目时提供 `check_project.py`。直接运行完整原测试也可使用 `python3 -B -m unittest discover`。演示在独立临时数据库中启动 HTTP 服务，完成一轮交班后清理数据。

## 工作剧本

1. 发行样例订单 A。纸格为 5×1，正面有 `[0,0]`、`[3,0]`，背面稿有 `[0,0]`，批准偏移依次是 `[0,0]`、`[1,0]`。冻结订单可按订单号查回。
2. 以同向和样例正面占点校样。偏移 0 撞点，建议 `[1,0]`，投影点为 `[1,0]`。
3. 给 A 领用纸 S1 并同向装夹。先提背印会收到 `front_required`，原请求号可以续办。
4. 压正面，S1 的两个正面实压点与当次方向随首执保存。
5. 把 S1 反向装夹，再用原背印号续办。偏移 `[1,0]` 此时投到正面已有的 `[3,0]`，先批准的 `[0,0]` 投到空闲的 `[4,0]`。只批准 `[1,0]` 的对照纸仍待处理。
6. 按纸号查当前装夹和两面流水，以原背印号查首个成功实压。改用另一纸号重投会冲突。
7. 核对 S1 同纸的两面事实，签发成品 F-S1。未齐的对照纸留在待办，清单只列成功结件的纸。
8. 重开同库并设为下一班。原成品、首执及原班清单均可按号读回。

## HTTP 接口

POST 使用 UTF-8 JSON 对象，GET 使用表中的单个查询参数。订单号、纸号、请求号、成品号和班次均为非空字符串。`same` 表示同向，`reverse` 表示反向。

| 方法及路径 | 输入 | 成功或待办 |
| --- | --- | --- |
| POST `/release` | `order_id`, `width`, `height`, `artwork` 内的 `front` 和 `back`, `allowed_offsets` | 201，`status: released` 和冻结订单 |
| GET `/release` | `order_id` | 200，原纸格、面稿和有序许可 |
| POST `/proof` | `order_id`, `direction`, `front_points` | 200，`suggested` 及 `position`、`points`，或 `no_placement` 且两字段均为空 |
| POST `/mount` | `order_id`, `sheet_id`, `direction` | 200，该纸的当前装夹与已发生的实压。首次请求同时领作 |
| POST `/front` | `order_id`, `sheet_id`, `request_id` | 200，`impressed` 和首次正面 `impression` |
| POST `/back` | `order_id`, `sheet_id`, `request_id` | 200，`impressed` 和首次背面 `impression`。缺正面或许可均不可用时为 202 `pending` |
| GET `/sheet` | `sheet_id` 或 `request_id` | 200，纸张现态及流水，或请求身份和首执。待办请求的 `impression` 为空 |
| POST `/finish` | `order_id`, `sheet_id` | 200，固定成品号和双面快照。两面未齐时为 202 `faces_incomplete`，成品号为空 |
| GET `/pickup` | `finished_id` 或 `shift` | 200，原成品，或指定班次按结件顺序排列的成品清单 |

下面的请求发行样例订单。其余步骤可由演示命令完整重跑。

```sh
curl -X POST http://127.0.0.1:8080/release -H 'Content-Type: application/json' -d '{"order_id":"A","width":5,"height":1,"artwork":{"front":[[0,0],[3,0]],"back":[[0,0]]},"allowed_offsets":[[0,0],[1,0]]}'
```

实压单包含 `impression_id`、`order_id`、`sheet_id`、`face`、`direction`、`position`、`points` 和首次实际动作的 `request_id`。正面位置固定为 `[0,0]`，点位直接使用共同坐标。请求查询外层保留所查的请求号，内层实压单保留首次动作号。

输入格式、非法方向和越界面稿返回 400。未知订单、纸号、请求号或成品号返回 404。重复发行、纸号跨订单占用及请求号异参返回 409。有效背印待办分别用 `front_required` 和 `no_placement` 表示，保留请求身份以便按原参续办。SQLite 写入异常回滚整个事务，包含同次实压和成功首执。暂时忙碌返回 503，可用原参数重试。

## 点阵和持久化

坐标为零起点整数对，合法区间为 `0 <= x < width`、`0 <= y < height`。宽高是正整数，布尔值和小数不作为整数。面稿点阵去重并按 `(x,y)` 排序。显式空点阵是合法画稿，实压记录决定该面是否做过。偏移允许负值，按输入顺序保存。空偏移序列表示无批准位置。

每个候选先给全部背面稿点加同一偏移，任一点越界即跳过。反向映射为 `(width - 1 - x, y)`。投影后的全部点须避开正面占点，首个符合条件的候选生效。校样以传入的占点计算。压印在写事务中读取本纸当前方向和首次实压正面点，重装夹和落压使用同一种事务边界。重装夹只更新现态。上一个成功动作的点位、方向、位置及原号从首次记录读回。

重复初始化只补齐结构。已发行数据、纸张装夹、实压、待办请求、首执与成品都保留。成品快照冻结结件班次和同纸的两面事实。重复结件返回原归档。未知班次的清单为空。

## 回归定位

- `tests/test_orders.py` 检查发行、校样、坏输入、许可优先级和整图越界。
- `tests/test_press.py` 检查逐纸正面、双面前置、两种翻向时序、同校样不同许可、整图碰撞、续办与并发重投。
- `tests/test_delivery.py` 检查同纸核件、不可变快照、结件重投及班次清单。
- `tests/test_geometry.py` 检查两轴、负偏移、空点集及排序。`tests/test_persistence.py` 检查重复初始化和落压与首执的原子性。
- `tests/test_workflow.py` 按样例经 HTTP 走完发行至重开交班，以手算点位及固定业务状态做断言，并输出 `POINTWISE_SCENARIO` 实测记录。
