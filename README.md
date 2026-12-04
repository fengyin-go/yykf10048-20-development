# 租约调度网关

接收执行请求，按任务类型分配带过期时间的租约并核对抗体回执与超时回收。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 接收端点 | `endpoint` | 接收端点 | 端点地址、协议类型、认证方式 |
| 租约分配 | `lease` | 租约 | 租约编号、任务类型、分配时间 |
| 回执核验 | `callback` | 回执 | 回执编号、关联租约、回执状态 |
| 超时回收 | `timeout` | 超时回收 | 租约编号、超时时长、回收时间 |
| 队列管理 | `queue` | 队列 | 队列名称、最大长度、当前积压 |
| 重试策略 | `retry` | 重试策略 | 策略名称、最大次数、退避间隔 |
| 流量控制 | `throttle` | 流量控制 | 控制名称、窗口时长、请求上限 |
| 执行器状态 | `worker` | 执行器 | 执行器编号、运行状态、当前任务、待办通知编号 |
| 路由规则 | `routing` | 路由规则 | 规则名称、匹配条件、目标队列 |
| 审计日志 | `audit` | 审计日志 | 事件时间、事件类型、租约编号 |
| 黑名单 | `blacklist` | 黑名单 | 来源标识、封禁原因、封禁时间 |
| 配额配置 | `quota` | 配额 | 配额名称、周期类型、最大调用 |
| 定时任务 | `schedule` | 定时任务 | 任务名称、cron表达式、上次执行 |
| 依赖检查 | `dependency` | 依赖检查 | 检查名称、前置任务、超时阈值 |
| 优雅停服 | `drain` | 优雅停服 | 停服时间、排空窗口、未完成任务 |
| 告警规则 | `alert` | 告警规则 | 规则名称、监控指标、告警阈值 |
| 检查点 | `checkpoint` | 检查点 | 检查点名称、快照时间、恢复位置 |
| 死信队列 | `deadletter` | 死信 | 死信编号、原始队列、失败原因 |
| 命名空间 | `namespace` | 命名空间 | 空间名称、隔离级别、资源限制 |
| 熔断规则 | `circuit` | 熔断规则 | 规则名称、失败阈值、半开探测 |
| 心跳记录 | `heartbeat` | 心跳记录 | 执行器编号、当前任务、心跳时间、心跳结果、心跳分钟 |
| 告警接续查询单 | `handoff` | 接续单据 | 查询单号、孤立任务、触发心跳编号、通知编号、办理状态 |
| 接手通知 | `notify` | 接手通知 | 通知编号、接手人、通知状态、领取结果、触发心跳编号 |

## 告警接续查询单

执行器状态本身没有「按孤立任务定位待办告警」的入口，告警接续查询单补上这条链路，
让告警规则能核对哪些孤立任务仍要触发接手通知：

1. **定位依据**：在「告警接续查询单」按执行器、任务、时间区间查询，服务依据「心跳记录」
   筛出仍未恢复的孤立任务，并把命中的异常心跳编号写回单据，筛选结果可追溯到触发时心跳。
2. **幂等通知**：同一轮异常（同执行器+任务+异常心跳）重复受理只生成一份有效接手通知，
   通知重试读到的始终是首次办理编号（`NT-xxxx`）。
3. **回写待办**：受理后把通知编号、接续单号回写到「执行器状态」待办。
4. **恢复拦截**：出现恢复心跳后，未回执通知冻结，旧单不能再发通知，新一轮查询也被拦截，
   经办人无法对已恢复任务叫第二个人；其他未恢复执行器仍可正常派人。
5. **迟到回执**：接手人补送「是否接受」后，按原通知号回写单据与执行器待办；
   「仍可派人的任务」对照表给出谁还可以接手该任务。

专属流程接口（见 `backend/app/routers/handoff.py`）：

| 接口 | 作用 |
| --- | --- |
| `GET /api/handoff/locate` | 按执行器/任务/区间预览孤立任务与触发心跳 |
| `POST /api/handoff/query` | 发起接续查询（已恢复或无异常依据时拒绝） |
| `POST /api/handoff/{id}/notify` | 受理并幂等发出接手通知 |
| `POST /api/handoff/{id}/recovery` | 同步恢复心跳，关闭单据并冻结通知 |
| `POST /api/notify/{id}/receipt` | 补送接手人是否接受的回执 |
| `GET /api/handoff/dispatchable` | 对照原通知号列出仍可派人的任务 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
