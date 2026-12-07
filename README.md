# 重大动物疫病防控系统

防疫员、检疫员和兽医主管共同管理养殖场免疫接种和疫情排查，记录抗体检测结果和扑杀处置，核验免疫密度后按防控方案启动应急响应。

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
| 养殖场登记 | `farm_register` | 场户档案 | 场户编号、场户名称、所在区域 |
| 疫苗管理 | `vaccine_manage` | 疫苗档案 | 疫苗名称、疫苗类型、生产厂家 |
| 免疫记录 | `immunity_record` | 免疫档案 | 关联场户、畜种、疫苗名称 |
| 抗体检测 | `antibody_test` | 检测报告 | 关联场户、样品编号、检测病种 |
| 疫情报告 | `outbreak_report` | 疫情档案 | 报告来源、疑似病种、发生场户 |
| 扑杀处置 | `cull_disposal` | 处置档案 | 关联疫情、扑杀畜种、扑杀数量 |
| 疫区划定 | `epidemic_zone` | 疫区档案 | 关联疫情、疫点范围、疫区范围 |
| 检疫监督 | `quarantine_check` | 检疫档案 | 检疫对象、检疫畜种、检疫数量 |
| 消毒灭源 | `disinfect_work` | 消毒记录 | 消毒对象、消毒范围、消毒药剂 |
| 流行病学调查 | `monitor_survey` | 流调档案 | 调查病种、调查区域、调查户数 |
| 应急物资 | `emergency_supply` | 物资档案 | 物资名称、物资类型、数量 |
| 人员培训 | `personnel_train` | 培训记录 | 培训主题、培训对象、培训讲师 |
| 实验室认证 | `lab_accredit` | 认证档案 | 实验室名称、认证项目、认证机构 |
| 信息报送 | `data_reporting` | 报送档案 | 报送单位、报送内容、报送时间 |
| 跨境联防 | `cross_border` | 联防档案 | 联防区域、参与单位、联防措施 |
| 扑杀补偿 | `compensation_fund` | 补偿档案 | 关联疫情、补偿对象、扑杀数量 |
| 风险评估 | `risk_assessment` | 评估报告 | 评估对象、评估病种、风险因素 |
| 年度总结 | `annual_summary` | 总结报告 | 总结年份、免疫密度、疫情次数 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 跨境联防会签（指定会议与单位的代表签认）

`cross_border` 的「参与单位」不再只是文字说明：新增了一条
**联防会议（本轮）→ 报送会签凭据 → 单位签收席 → 代表授权（会签/交接）→ 电子签领请求 → 会签回执**
的可核验链路，领域逻辑集中在 `backend/app/services/countersign.py`，专用路由在
`backend/app/routers/countersign.py`（先于通用 `/{module}` 路由注册）。

核心规则（均有 `backend/tests/test_countersign.py` 覆盖）：

1. 授权严格限定 `(会议, 单位)`：只能用于选中的联防会议和单位，跨单位/跨会议代理代签返回
   `AUTH_SCOPE_MISMATCH`。
2. 每个 `(会议, 单位)` 本轮至多一份**有效电子确认**（会签回执）；乙单位早已签过，换代理后
   再签返回 `UNIT_ALREADY_SIGNED` 并回传原回执，原单位、实际签认人与签认时间不变。
3. 单位登记的**交接授权**（`kind=handover`）即切换当前代理：接任者可携原签纸件交接，
   并补签尚未电子受理的同轮材料（`/api/countersign/materials/{id}/accept`）；
   旧授权置为 `superseded`，但旧代表已办结的线上签认仍归原人。
4. 甲原代理的电子签领请求区分两种对账分支：
   - 旧请求**已落库**：迟到回包 `POST /api/countersign/sign-requests/{ref}/callback`
     按原请求关联的原代理授权结算，回执归原人；重复回包幂等。
   - 旧请求**未落库**：回包返回 `SIGN_REQUEST_NOT_PERSISTED`，不凭空生成确认，
     由接任者凭交接授权 `/api/countersign/sign` 完成唯一确认。
5. 联防负责人签发凭据（`POST /api/countersign/credentials`）时勾选指定会议内单位；
   收件员在信息报送收件详情按凭据办理
   `POST /api/data_reporting/{id}/countersign/receive`，响应中的 `identified_units`
   给出待签单位与签收席；`GET /api/data_reporting/{id}/countersign` 聚合本轮代理权限、
   实际签认人和 `can_sign/can_handle`（谁还能办理）。

前端入口：跨境联防页页头「进入联防会签页」→ `/cross_border/countersign`
（`CountersignView.vue` + 共享的 `components/CsUnitBoard.vue`）；
信息报送列表每行「收件详情/会签回执」→ `/data_reporting/{id}`（`ReportingDetailView.vue`）。
种子数据预置了任务叙事：会议 `MTG-2026Q4-A-B`（关联联防档案 #1）、
甲单位 A县畜牧兽医局（旧代表周守正持纸件 `PAPER-A-2026Q4-01`、落库请求 `SQ-2026Q4-A01`）、
乙单位 B县畜牧兽医局（林敬之于 `2026-12-05 15:20:00` 已签回执 `HZ-2026Q4-B01`）、
市疫控中心（待签），凭据 `HSJ-2026Q4-001` 关联信息报送档案 #4 与收件员宁签收。
会签域也可经通用动作接口驱动，例如
`POST /api/cross_border/1/actions` `{"action":"登记交接授权","data":{...}}`、
`POST /api/data_reporting/4/actions` `{"action":"会签收件确认","data":{"clerk":"..."}}`。

自检：

```bash
cd backend && .venv/bin/pytest tests/ -q      # 9 个会签规则用例（独立临时 SQLite）
cd frontend && npm run build                    # vue-tsc 类型检查 + 生产构建
```

演示数据可通过 `POST /api/countersign/reset-demo` 恢复到上述种子初始状态。

