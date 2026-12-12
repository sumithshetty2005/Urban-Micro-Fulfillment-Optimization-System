<div align="center">

# Urban Micro-Fulfillment Optimization System (UMFOS)

**Multi-tenant Operations Research & Econometric Optimization Platform**

An end-to-end, multi-tenant operations platform combining causal price-elasticity estimation, automated pricing guardrails, asynchronous optimization, and road-network-aware fleet routing. JWT authentication and role-based access protect tenant-scoped data; `VIEWER` accounts read the latest stored pricing and routing snapshots without starting optimization jobs.

[![Live Demo](https://img.shields.io/badge/Live_Demo-Vercel-000000?style=flat-square&logo=vercel&logoColor=white)](https://urban-micro-fulfillment-optimizatio.vercel.app/)
[![API Docs](https://img.shields.io/badge/API_Docs-FastAPI_Swagger-009688?style=flat-square&logo=fastapi&logoColor=white)](https://urban-micro-fulfillment-optimization.onrender.com/docs)
[![Stack](https://img.shields.io/badge/Stack-React_%7C_FastAPI_%7C_Celery_%7C_PostGIS-1E293B?style=flat-square&logo=python&logoColor=white)](https://github.com/sumithshetty2005/Urban-Micro-Fulfillment-Optimization-System)
[![Solver](https://img.shields.io/badge/Solver-2SLS_%2B_OR--Tools_CVRP-0284C7?style=flat-square&logo=google&logoColor=white)](https://github.com/sumithshetty2005/Urban-Micro-Fulfillment-Optimization-System)

<br/>

[![01 Executive Summary](https://img.shields.io/badge/01-Executive_Summary-1E293B?style=flat-square)](#executive-summary--system-capabilities)
[![02 UI Showcase](https://img.shields.io/badge/02-UI_Showcase-1E293B?style=flat-square)](#operations-dashboard--interface-showcase)
[![03 Benchmarks](https://img.shields.io/badge/03-Benchmarks-1E293B?style=flat-square)](#operational-impact--empirical-benchmarks)
[![04 System HLD](https://img.shields.io/badge/04-System_HLD-1E293B?style=flat-square)](#high-level-design-hld)
[![05 System LLD](https://img.shields.io/badge/05-System_LLD-1E293B?style=flat-square)](#low-level-design-lld)
[![06 Math Formulations](https://img.shields.io/badge/06-Math_Formulations-1E293B?style=flat-square)](#mathematical-formulation)
[![07 Quick Start](https://img.shields.io/badge/07-Quick_Start-1E293B?style=flat-square)](#installation--local-reproduction)

</div>

> [!NOTE]
> The backend optimization service is hosted on a free-tier Render container instance. If dormant, please allow approximately 30–50 seconds for initial container cold-start spin-up upon the first API request.

---

## Executive Summary & System Capabilities

In high-density urban micro-fulfillment centers (MFCs), inventory pricing and last-mile dispatching are traditionally solved in decoupled operational silos. Static pricing heuristics ignore empirical price elasticity and weather-driven demand shocks, causing margin-diluting stockouts or punitive unsold inventory holding penalties. Simultaneously, greedy vehicle dispatching yields sub-optimal multi-drop routes, uneven payload distributions, and delivery SLA breaches.

**UMFOS** combines tenant-scoped data and role-aware access with asynchronous pricing and logistics optimization:
1. **Multi-tenant authentication and RBAC**: JWT login and self-service registration (`POST /api/auth/register`) support `ADMIN`, `PRICING_ANALYST`, `DISPATCHER`, and read-only `VIEWER` roles. Pricing and routing writes are role-guarded; viewers load the latest stored snapshots using `GET`.
2. **Causal pricing and guardrails**: A log-demand 2SLS estimator uses wholesale cost and lagged competitor-price shocks as instruments, with empirical-Bayes shrinkage for low-volume or weak-instrument estimates and an OLS fallback if the instruments do not identify price. Duan's smearing corrects back-transformed demand; recommendations apply a minimum margin/MAP floor, competitor ceiling, and daily price-change cap, with a surfaced warning if guardrails conflict.
3. **Asynchronous optimization**: FastAPI records jobs in PostgreSQL and dispatches Celery tasks through Redis. The worker runs `urban_mfc.optimize_pricing`, `urban_mfc.retrain_pricing`, and `urban_mfc.solve_routing`; clients poll job status or subscribe to its event stream.
4. **Road-network fleet routing**: OSRM travel-time/distance matrices feed the Google OR-Tools CVRP solver, with optional Google Maps matrix fallback. The interactive Navi Mumbai route map supports full-viewport inspection.
5. **Explainability**: Groq uses `openai/gpt-oss-120b` first, `qwen/qwen3.8-27b` on failure, and deterministic local analysis when neither model is available.

Dashboard module visibility and landing behavior:

| Role | Dashboard modules | Default module | Writes |
|---|---|---|---|
| `PRICING_ANALYST` | Pricing Elasticity only | Pricing Elasticity | Pricing optimization/retraining and transaction upload |
| `DISPATCHER` | Logistics & Routing only | Logistics & Routing | Routing solve |
| `ADMIN` | Both modules | Pricing Elasticity | Pricing, transaction upload, and routing |
| `VIEWER` | Both modules in read-only snapshot mode | Pricing Elasticity | No optimization jobs; reads latest pricing/routing snapshots |

---

## Operations Dashboard & Interface Showcase

<img align="left" width="56%" src="docs/images/pricing_tab.png" alt="Econometric Pricing Engine and Elasticity Simulator" />

### Pricing Engine & Elasticity Simulator
* **Causal Demand Estimation**: Estimates own-price elasticity with 2SLS using wholesale cost and lagged competitor-price shocks as instruments, and shrinks low-volume or weak-instrument estimates toward a pooled category mean. Duan's smearing factor is applied when converting log-demand predictions back to demand.
* **Guardrailed Profit Optimization**: Maximizes inventory-capped profit while applying a minimum-margin/MAP floor, competitor-price ceiling, and daily price-delta cap. Unsold inventory carries a configurable holding-cost penalty; conflicting guardrails are surfaced for review.
* **LLM Strategy Explainability**: Dispatches live simulation telemetry and macroeconomic covariates to Groq using `GROQ_MODEL` (`openai/gpt-oss-120b`) with `GROQ_FALLBACK_MODEL` (`qwen/qwen3.8-27b`) on provider errors or rate limits, then deterministic local analysis if both calls fail.

<br clear="both"/>

---

<img align="right" width="56%" src="docs/images/routing_tab.png" alt="Capacitated Vehicle Routing and Fleet Dispatch Cockpit" />

### Fleet Routing & Geographic Dispatch Module
* **Interactive Navi Mumbai Route Map**: Displays road-network route geometry from the central Navi Mumbai depot (`19.0330° N, 73.0297° E`) with pan/zoom and full-viewport map inspection.
* **OSRM + OR-Tools Routing**: Uses OSRM road distances and durations for Google OR-Tools' CVRP solver; Redis caches directed road-matrix pairs. Google Maps Distance Matrix and deterministic estimates are available as fallbacks.
* **Payload Utilization & Autoscaling**: Enforces vehicle capacity constraints, reports per-driver payload utilization, and can scale the active fleet when configured capacity is insufficient. Delivery time windows are modeled as soft constraints, so fulfillment and SLA outcomes depend on the input data and selected limits.

<br clear="both"/>

---

## Operational Impact & Empirical Benchmarks

The benchmark figures below are illustrative historical demo results, not service-level guarantees; actual optimization outcomes depend on tenant data, job parameters, and available road-network data.

| Performance Metric | Baseline Strategy (Static Pricing & Greedy Dispatch) | UMFOS Engine (2SLS + OR-Tools CVRP) | Operational Delta / Business Impact |
|---|---|---|---|
| **Pricing Strategy** | Static cost-plus markup ($16.18 on SKU_001) | Guardrailed elasticity-based profit optimization ($21.30) | **+$5.12 / unit margin optimization** |
| **Demand Elasticity ($\beta_1$)** | Unmodeled (assumed static inelastic demand) | Log-demand 2SLS with empirical-Bayes shrinkage | **Quantified empirical price sensitivity** |
| **SKU Revenue Realization** | $936.88 (Historical run-rate at default price) | $1,303.40 (Optimal price with inventory constraints) | **+$366.52 (+39.12% revenue uplift)** |
| **Fleet Sizing Policy** | Fixed 4-driver assignment (causes 29.59 kg overflow) | Dynamic feasibility autoscaling (7 active drivers) | **100% payload capacity feasibility** |
| **Total Route Transit Distance** | ~95.40 km (Greedy nearest-neighbor dispatch) | 66.33 km (OR-Tools Guided Local Search) | **-29.07 km (-30.47% transit mileage reduction)** |
| **Driver Payload Utilization** | Highly skewed (some drivers breached, some idle) | 85.3% average active driver payload utilization | **Uniform workload balancing under 15.0 kg cap** |
| **Order Service Level (SLA)** | 76.0% (6 orders unassigned due to capacity breaches) | 100.0% (25/25 orders fulfilled, 0 missed nodes) | **+24.0% service completion integrity** |

---

## High-Level Design (HLD)

UMFOS separates interactive clients, authenticated API requests, background computation, and durable tenant-scoped state. Optimization requests return immediately with a job ID; Celery workers consume Redis tasks, persist progress and snapshots in PostgreSQL/PostGIS, and expose polling plus server-sent event updates.

```mermaid
flowchart LR
    subgraph ClientTier["Client Presentation Tier (Vercel / Compose Nginx)"]
        UI["React 18 + Vite SPA"]
        AUTH["JWT Session + Role-Aware Navigation"]
        RC["Recharts Pricing Views"]
        GIS["Interactive Navi Mumbai Route Map"]
        UI --> AUTH
        UI --> RC
        UI --> GIS
    end

    subgraph GatewayTier["Authenticated API Tier (FastAPI deployment)"]
        FASTAPI["FastAPI + Pydantic"]
        JWT["JWT Authentication + Tenant Scoping"]
        RBAC["Role Guards: pricing/routing writes; VIEWER snapshot reads"]
        JOBAPI["Job Submit, Poll + SSE"]
        FASTAPI --> JWT --> RBAC --> JOBAPI
    end

    subgraph ComputeTier["Asynchronous Compute Tier (Celery Workers)"]
        direction TB
        subgraph PricingModule["Econometric Pricing Engine"]
            IV["2SLS Elasticity + Empirical-Bayes Shrinkage"]
            SMEAR["Duan Smearing + Demand Prediction"]
            GUARD["Profit Optimizer + Pricing Guardrails"]
            IV --> SMEAR --> GUARD
        end
        subgraph RoutingModule["Combinatorial Logistics Engine"]
            MATRIX["RoadMatrixClient + Redis Cache"]
            SOLVER["Google OR-Tools CVRP Solver"]
            GLS["Guided Local Search Metaheuristic"]
            MATRIX --> SOLVER
            SOLVER --> GLS
        end
    end

    subgraph StorageTier["Data + Queue Tier"]
        PG[("PostgreSQL / PostGIS<br/>Users, Transactions, Deliveries")]
        SNAP[("Pricing + Routing Snapshots<br/>Jobs + Tenant IDs")]
        REDIS[("Redis<br/>Celery Broker / Result Backend<br/>Road-Matrix Cache")]
    end
    OSRM["OSRM Road Matrix + Route Geometry<br/>Google Maps optional fallback"]
    LLM["Groq: GPT-OSS → Qwen → Local Fallback"]

    AUTH <-->|Bearer JWT / HTTPS| FASTAPI
    JOBAPI -->|202 Accepted| UI
    JOBAPI -->|Persist job + enqueue| PG
    JOBAPI -->|Celery task| REDIS
    REDIS -->|Dispatch tasks| ComputeTier
    ComputeTier -->|Progress, results, snapshots| PG
    RoutingModule -->|Road matrix / geometry requests| OSRM
    JOBAPI -->|Tenant-scoped polling / SSE| UI
    PricingModule -->|Explain| LLM
```

### Architectural Decision Records (ADRs)

* **ADR 01: Asynchronous Solver Execution**:
  * *Context*: Pricing estimation and CVRP search can take longer than a request/response cycle and should not block API workers.
  * *Decision*: Store job state in PostgreSQL, enqueue Celery tasks through Redis, and expose `202 Accepted`, tenant-scoped polling, and SSE updates.
  * *Consequences*: API responsiveness is independent of solver duration; worker capacity can scale separately. Terminal state and output are persisted with job records and optimization snapshots.

* **ADR 02: PostgreSQL / PostGIS as the Operational Source of Truth**:
  * *Context*: Tenant isolation, durable job tracking, pricing snapshots, and geographic delivery data require transactional storage.
  * *Decision*: Store users, transactions, deliveries, jobs, pricing runs, and routing runs in PostgreSQL; use PostGIS geography for delivery locations. Parquet remains an import/demo and optional cold-archive format, not the live query store.
  * *Consequences*: Data access and snapshots are tenant-scoped; spatial indexing and PostGIS functions support geographic delivery data.

* **ADR 03: Guided Local Search Metaheuristic with Time-Bounded Solver Ceilings**:
  * *Context*: Capacitated Vehicle Routing is NP-hard. Exact mixed-integer linear programming (MILP) solvers cannot guarantee timely convergence on dense urban customer clusters.
  * *Decision*: Employ Google OR-Tools using `PATH_CHEAPEST_ARC` for initial route generation, refined via `GUIDED_LOCAL_SEARCH` with a 3-second solver search limit (`search_parameters.time_limit.seconds = 3`).
  * *Consequences*: Bounds solver search time; the API remains responsive independently because routing runs as a background job.

* **ADR 04: JWT Authentication, Tenant Isolation, and Role-Based Authorization**:
  * *Context*: Shared workspaces need authenticated identities, tenant-scoped records, and distinct pricing/routing permissions.
  * *Decision*: Use JWT access/refresh tokens and enforce `ADMIN`, `PRICING_ANALYST`, and `DISPATCHER` permissions at write/solve endpoints. `VIEWER` reads stored snapshots only; self-service registration permits `VIEWER`, `PRICING_ANALYST`, or `DISPATCHER`, but not `ADMIN`.
  * *Consequences*: API write authorization is enforced server-side and tenant IDs derive from the authenticated user rather than request payloads.

* **ADR 05: Instrumental-Variable Pricing with Guardrails**:
  * *Context*: Observational retail prices can be endogenous, and noisy low-volume estimates should not drive unconstrained price changes.
  * *Decision*: Estimate elasticity using 2SLS with wholesale cost and lagged competitor-price shocks as instruments; apply empirical-Bayes shrinkage when volume is low or the first-stage F-statistic is weak. Use Duan's smearing factor for demand back-transformation and enforce margin/MAP floor, competitor ceiling, and daily delta cap in the optimizer.
  * *Consequences*: Price recommendations include auditable constraints, while weak or sparse estimates are pulled toward pooled category behavior.

* **ADR 06: OSRM Road Matrices for Fleet Routing**:
  * *Context*: Straight-line distances do not represent urban road travel or travel time.
  * *Decision*: Obtain road distances, durations, and route geometry from OSRM; cache directed matrix pairs in Redis, use Google Maps Distance Matrix when configured as a fallback, then deterministic estimates if external matrices are unavailable.
  * *Consequences*: OR-Tools optimizes against road-network costs when available, with explicit fallback modes.

---

## Low-Level Design (LLD)

### 1. Optimization & Routing Execution Pipeline

```mermaid
flowchart TD
    subgraph JobLifecycle["API + Celery Job Lifecycle"]
        J1["Authenticated request"] --> J2["Create tenant-scoped JobRecord in PostgreSQL"]
        J2 --> J3["Enqueue Celery task through Redis"]
        J3 --> J4["Worker updates job progress and final result"]
        J4 --> J5["GET polling or SSE stream; tenant-scoped result"]
    end

    subgraph PricingPipeline["Pricing Worker Pipeline (pricing.py + econometrics.py)"]
        P1["Input: sku_id, inventory, period"] --> P2["Read tenant-scoped transactions from PostgreSQL"]
        P2 --> P3["Estimate log-demand elasticity with 2SLS instruments"]
        P3 --> P4["Shrink low-volume / weak-IV estimate toward pooled category mean"]
        P4 --> P5["Apply Duan smearing and predict demand"]
        P5 --> P6["Optimize profit under margin/MAP, competitor, daily-delta constraints"]
        P6 --> P7["Persist PricingRun snapshot and complete job"]
    end

    subgraph RoutingPipeline["Routing Worker Pipeline (routing.py + road_matrix.py)"]
        R1["Input: fleet, capacity, orders, fuel and SLA settings"] --> R2["Read tenant-scoped pending deliveries from PostgreSQL / PostGIS"]
        R2 --> R3["Request road distance and duration matrix via RoadMatrixClient"]
        R3 --> R4["Solve CVRP with OR-Tools Guided Local Search (3s limit)"]
        R4 --> R5["Fetch OSRM route geometry; use fallback if unavailable"]
        R5 --> R6["Persist RoutingRun snapshot and complete job"]
    end
```

### 2. Data Schema & Analytical Entity Model

```mermaid
erDiagram
    USERS {
        int id PK
        string email
        string role
        string tenant_id
        boolean is_active
    }

    TRANSACTIONS {
        int id PK
        string sku_id
        string store_id
        datetime timestamp
        float unit_price
        float wholesale_cost
        float competitor_price
        int quantity
        string tenant_id
    }

    DELIVERIES {
        int id PK
        string order_id
        geography customer_location
        float weight_kg
        string status
        string tenant_id
    }

    JOBS {
        string id PK
        string task_name
        string status
        json result
        string tenant_id
    }

    PRICING_RUNS {
        int id PK
        string sku_id
        json parameters
        json output
        string tenant_id
    }

    ROUTING_RUNS {
        int id PK
        json parameters
        json output
        string tenant_id
    }

```

### 3. Component & REST API Contract Matrix

| Route | Method | Access | Request | Response / Lifecycle |
|---|---|---|---|---|
| `/api/auth/login` | `POST` | Public | Form fields `username` (email) and `password` | `200`: access/refresh tokens and user (`role`, `tenant_id`) |
| `/api/auth/register` | `POST` | Public | JSON `{email, password, tenant_id?, role?}`; password ≥ 8 chars | `201`: tokens and user. Self-service roles: `VIEWER`, `PRICING_ANALYST`, `DISPATCHER`; `ADMIN` registration is denied |
| `/api/auth/refresh` | `POST` | Public, refresh token required | JSON `{refresh_token}` | `200`: renewed access/refresh token pair |
| `/api/auth/me` | `GET` | Authenticated | Bearer access token | Current user identity, role, and tenant |
| `/api/skus` | `GET` | Authenticated; tenant-scoped | None | `{ "skus": [...] }` for the user's tenant |
| `/api/pricing/optimize` | `POST` | `ADMIN`, `PRICING_ANALYST` | JSON `{sku_id, inventory?, period?}` | `202 Accepted`: `{job_id, status:"PENDING"}`; runs `urban_mfc.optimize_pricing` |
| `/api/pricing/retrain` | `POST` | `ADMIN`, `PRICING_ANALYST` | JSON `{period?}` | `202 Accepted`: `{job_id, status:"PENDING"}`; runs `urban_mfc.retrain_pricing` |
| `/api/routing/solve` | `POST` | `ADMIN`, `DISPATCHER` | JSON `{num_drivers?, capacity_limit_kg?, num_orders?, fuel_price?, mileage?, max_delivery_time?, optimization_goal?, enable_priority?, driver_mode?}` | `202 Accepted`: `{job_id, status:"PENDING"}`; runs `urban_mfc.solve_routing` |
| `/api/jobs/{job_id}` | `GET` | Authenticated; tenant-scoped | UUID job ID | `status`, `progress`, `stage`, `result`, `error`, and timestamps; poll until `SUCCESS`, `FAILURE`, or `REVOKED` |
| `/api/jobs/{job_id}/stream` | `GET` | Authenticated; tenant-scoped | UUID job ID | Server-sent `status` events until a terminal state |
| `/api/pricing/latest/{sku_id}` | `GET` | Authenticated; tenant-scoped | SKU path parameter | Latest persisted pricing snapshot and its parameters; `404` if no snapshot exists. Used by `VIEWER` without submitting a job |
| `/api/routing/latest` | `GET` | Authenticated; tenant-scoped | None | Latest persisted routing snapshot and its parameters; `404` if no snapshot exists. Used by `VIEWER` without submitting a job |
| `/api/pricing/explain` | `GET` | Authenticated | Query: `sku_id`, `price`, `comp_price`, `promo`, `temp`, `rain`, `weekend`, `festival`, `holiday`, `tod`, `predicted_demand`, `predicted_revenue`, `predicted_profit`, `elasticity`, `unit_cost`, `inventory` | `{ "explanation": str }`; Groq primary, Groq fallback, then deterministic local analysis |
| `/api/transactions/upload`<br/>`/api/upload_transactions` | `POST` | `ADMIN`, `PRICING_ANALYST` | Multipart CSV or Parquet file (max 10 MB) | `{status, rows_ingested, archive}`; tenant ownership comes from the authenticated user |

### 4. End-to-End Execution Sequence Diagram

<details>
<summary><b>View Detailed Econometric & Solver Data Flow</b></summary>

```mermaid
sequenceDiagram
    autonumber
    actor User as Workspace User
    participant UI as React Dashboard
    participant API as FastAPI + JWT/RBAC
    participant DB as PostgreSQL / PostGIS
    participant Redis as Redis Broker
    participant Worker as Celery Worker
    participant OSRM as OSRM Road Service
    participant LLM as Groq model cascade

    Note over User,UI: Pricing Analyst or Admin submits a pricing run
    User->>UI: Select SKU, period, and inventory
    UI->>API: POST /api/pricing/optimize (Bearer JWT)
    API->>API: Authorize ADMIN or PRICING_ANALYST
    API->>DB: Create tenant-scoped PENDING job
    API->>Redis: Enqueue urban_mfc.optimize_pricing
    API-->>UI: 202 Accepted {job_id, status}
    Redis->>Worker: Dispatch pricing task
    Worker->>DB: Read tenant transactions
    Worker->>Worker: Estimate 2SLS + shrinkage; apply smearing and guardrails
    Worker->>DB: Save PricingRun snapshot and terminal job result
    loop Until terminal status
        UI->>API: GET /api/jobs/{job_id}
        API->>DB: Read tenant-scoped job state
        API-->>UI: status, progress, result or error
    end
    UI->>API: GET /api/pricing/explain (forecast context)
    API->>LLM: Try primary, then fallback model
    Note over API,LLM: If both fail, return deterministic local analysis
    API-->>UI: Explanation text

    Note over User,Worker: Dispatcher or Admin submits routing; task returns asynchronously
    User->>UI: Configure fleet and route constraints
    UI->>API: POST /api/routing/solve (Bearer JWT)
    API->>API: Authorize ADMIN or DISPATCHER
    API->>DB: Create tenant-scoped PENDING job
    API->>Redis: Enqueue urban_mfc.solve_routing
    API-->>UI: 202 Accepted {job_id, status}
    Redis->>Worker: Dispatch routing task
    Worker->>DB: Read tenant-scoped pending deliveries
    Worker->>OSRM: Request road matrix and route geometry
    Worker->>Worker: Solve CVRP with OR-Tools Guided Local Search
    Worker->>DB: Save RoutingRun snapshot and terminal job result
    UI->>API: GET /api/jobs/{job_id}/stream (SSE) or poll job
    API-->>UI: Progress and terminal status

    Note over User,DB: Viewer loads stored snapshots only; no optimization POST
    UI->>API: GET /api/pricing/latest/{sku_id}
    API->>DB: Read latest tenant pricing snapshot
    DB-->>API: Snapshot or 404
    UI->>API: GET /api/routing/latest
    API->>DB: Read latest tenant routing snapshot
    DB-->>API: Snapshot or 404
    API-->>UI: Read-only snapshot data
```

</details>

---

## Mathematical Formulation

### Econometric Log-Log Demand Forecasting

To capture constant price elasticity across varying pricing regimes, the log-demand specification is estimated by 2SLS. Log price is treated as endogenous; wholesale cost and the lagged competitor-price shock are excluded instruments, while competitor price, promotion, weather, event, and temporal controls enter the model:

$$\ln(\text{Quantity Sold}_i + 1) = \beta_0 + \beta_1 \ln(\text{Price}_i) + \beta_2 \ln(\text{Competitor Price}_i) + \beta_3 \text{Promotion}_i + \sum_{k} \gamma_k X_{ki} + \epsilon_i$$

Where:
* $\beta_1 = \frac{\partial \ln(Q)}{\partial \ln(P)}$ represents the **own-price elasticity coefficient** ($\beta_1 < 0$).
* $\beta_2$ represents the **cross-price elasticity** relative to competitor pricing.
* $\beta_3$ captures promotional lift.
* $X_{ki}$ denotes exogenous environmental covariates: local ambient temperature, precipitation indicators, weekend flags, festival markers, holiday flags, and categorical diurnal time-of-day shifts (Morning, Afternoon, Evening, Night).

When the first stage cannot identify the price coefficient, the implementation falls back to OLS. For low-volume or weak-instrument samples, the estimate is shrunk toward a pooled category mean using an empirical-Bayes weight:

$$\hat{\beta}_{EB} = \alpha \hat{\beta}_{SKU} + (1-\alpha)\hat{\beta}_{category}, \qquad 0 \leq \alpha \leq 0.8$$

The weight decreases for smaller samples and is further reduced when the first-stage F-statistic is below 10. Demand back-transformation applies Duan's smearing factor $S = \frac{1}{n}\sum_i \exp(\hat{\epsilon}_i)$ and clips log-demand predictions to the observed training range, so $\hat{Q}(P) = \max(0, S\exp(\hat{y}(P)) - 1)$ within those bounds.

#### Constrained Profit Optimization

Holding exogenous variables at their sample means, the optimizer searches for profit within configured price guardrails. The daily-change interval is $[P_{\text{current}}(1-\delta), P_{\text{current}}(1+\delta)]$; the lower bound is also constrained by the minimum-margin/MAP floor and the upper bound by the competitor ceiling:

$$P_{\min} = \max(P_{\text{current}}(1-\delta), \, P_{\text{MAP}}, \, c(1+m)), \qquad P_{\max} = \min(P_{\text{current}}(1+\delta), \, P_{\text{competitor}}(1+\rho))$$

The optimization objective maximizes net gross profit $\Pi(P)$ penalized by holding depreciation on unsold warehouse inventory:

$$\max_{P \in [P_{\min}, P_{\max}]} \quad \Pi(P) = (P - c) \cdot \min(I, \, \hat{Q}(P)) - h \cdot c \cdot \max(0, \, I - \hat{Q}(P))$$

Where $c$ is the unit marginal acquisition cost, $I$ is available warehouse stock inventory, $h = 0.20$ is the default unsold stock holding penalty rate, $\delta$ is the configured daily price-change cap, $m$ is the minimum margin, and $\rho$ is the maximum premium over competitor price. If the floor and ceiling conflict, the optimizer preserves the minimum margin/MAP floor, which may exceed the daily cap or competitor ceiling, and reports a guardrail-conflict warning. It then rounds to configured psychological price endings where a valid ending fits the guardrails.

---

### Capacitated Vehicle Routing Problem (CVRP)

Let $N = \{0\} \cup C$ denote the set of all geographic nodes, where node $0$ represents the central Navi Mumbai MFC depot $(19.0330^\circ\text{ N}, 73.0297^\circ\text{ E})$ and $C = \{1, 2, \dots, n\}$ denotes the set of customer delivery locations. Let $V = \{1, 2, \dots, K\}$ represent the fleet of homogeneous delivery vehicles.

#### Objective Function

Minimize aggregate fleet transit expenses, vehicle fixed mobilization wages, and overtime delivery penalties:

$$\min \quad \sum_{v \in V} \sum_{i \in N} \sum_{j \in N} c_{ij} x_{ijv} + \sum_{v \in V} F_v y_v$$

Subject to the following operational constraints:

$$\sum_{v \in V} \sum_{j \in N, j \neq i} x_{ijv} = 1 \quad \forall i \in C \quad \text{(Every customer is visited exactly once)}$$

$$\sum_{j \in C} x_{0jv} = y_v \quad \forall v \in V \quad \text{(Active vehicles depart exclusively from the depot)}$$

$$\sum_{i \in N, i \neq p} x_{ipv} - \sum_{j \in N, j \neq p} x_{pjv} = 0 \quad \forall p \in C, \, \forall v \in V \quad \text{(Flow conservation at each customer node)}$$

$$\sum_{i \in C} q_i \sum_{j \in N, j \neq i} x_{ijv} \le Q_v y_v \quad \forall v \in V \quad \text{(Payload limit: 15.0 kg per vehicle)}$$

$$x_{ijv} \in \{0, 1\}, \quad y_v \in \{0, 1\} \quad \forall i, j \in N, \, \forall v \in V$$

#### Great-Circle Distance Fallback

The production routing solver uses OSRM road-network distances and durations when available. Its deterministic fallback computes the Haversine spherical geodesic distance ($R = 6371.0\text{ km}$), applies a $1.35$ road-circuity factor, and estimates duration at $22\text{ km/h}$. The Haversine component is:

$$d(i, j) = 2 R \arcsin \left( \sqrt{\sin^2\left(\frac{\phi_j - \phi_i}{2}\right) + \cos(\phi_i)\cos(\phi_j)\sin^2\left(\frac{\lambda_j - \lambda_i}{2}\right)} \right)$$

---

## Technology Stack

| Architecture Layer | Component | Technologies | Engineering Purpose |
|---|---|---|---|
| **Presentation Layer** | Single Page Application (SPA) | React 18, Vite 5, Tailwind CSS | High-frequency reactive dashboard with modular telemetry cards and glassmorphic UI. |
| **Data Visualization & GIS** | Dynamic Charting & Vector Maps | Recharts 2, Native SVG Canvas | Zero-dependency interactive GIS map of Navi Mumbai and real-time regression curve plotting. |
| **API & Identity** | Authenticated REST API | FastAPI, Uvicorn, Pydantic, PyJWT, SQLAlchemy | JWT access/refresh tokens, tenant-scoped queries, role guards, and OpenAPI documentation. |
| **Background Orchestration** | Asynchronous Optimization Jobs | Celery, Redis | Dispatches pricing optimization, retraining, and routing tasks; supports polling and SSE progress. |
| **Statistical Econometrics** | Causal Demand Engine | Statsmodels, NumPy, Pandas, SciPy | 2SLS elasticity, empirical-Bayes shrinkage, Duan's smearing, and demand prediction. |
| **Pricing Controls** | Constrained Profit Optimizer | SciPy, NumPy | Profit maximization with minimum-margin/MAP, competitor-price, and daily-delta guardrails. |
| **Operations Research** | Combinatorial Routing Engine | Google OR-Tools | CVRP optimization using road distances, capacity constraints, and Guided Local Search. |
| **Road Network & Geospatial Data** | Route Matrix + Geometry | OSRM, PostGIS / GeoAlchemy2, optional Google Maps | Road-aware distances, durations, route geometry, and geographic delivery storage. |
| **Operational Data Store** | Tenant-Scoped Relational Storage | PostgreSQL, PostGIS, SQLAlchemy, Alembic | Users, transactions, deliveries, jobs, and pricing/routing snapshots; Parquet is used for imports and cold archives. |
| **Generative Intelligence** | Pricing Explainability | Groq API: `openai/gpt-oss-120b` → `qwen/qwen3.8-27b` | Deterministic local analysis when the API key is absent or both model calls fail. |
| **Quality & Observability** | Test and Runtime Telemetry | Pytest, Vitest, Prometheus, OpenTelemetry | Backend and frontend verification, metrics, structured logs, and optional distributed tracing. |

---

## Repository Architecture

<details>
<summary><b>View Repository Directory Layout</b></summary>

```
Urban-Micro-Fulfillment-Optimization-System/
├── backend/
│   ├── api/                     # Shared API route/schema package
│   ├── routers/auth.py          # Login and self-service registration endpoints
│   ├── database/                # SQLAlchemy models, Postgres sessions, legacy query helpers
│   ├── engines/
│   │   ├── pricing.py           # Pricing analysis and constrained profit recommendations
│   │   ├── routing.py           # Google OR-Tools CVRP solver
│   │   └── optimization.py      # Optimization helper module
│   ├── services/
│   │   ├── transactions.py      # Tenant-aware transaction normalization and persistence
│   │   └── explainability.py    # Groq model cascade and deterministic fallback
│   ├── security.py              # JWT authentication and role dependencies
│   ├── config.py                # Environment-backed application settings
│   ├── main.py                  # FastAPI routes, async job API, and snapshots
│   └── Dockerfile               # Backend and Celery worker image
├── app/
│   ├── worker.py                # Celery task declarations and job execution
│   └── services/
│       ├── econometrics.py      # 2SLS, shrinkage, and smearing
│       └── road_matrix.py       # OSRM/Google road-matrix client and cache
├── migrations/                  # Alembic database migrations
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── PricingEngine.jsx # Pricing dashboard and viewer snapshot mode
│   │   │   └── RoutingModule.jsx # Routing dashboard and full-view map
│   │   ├── api/client.js         # Authenticated API client and token refresh
│   │   ├── hooks/useJobPoller.js # Async optimization job polling
│   │   ├── App.jsx               # Role-based navigation and module guards
│   │   └── main.jsx              # React DOM entrypoint
│   ├── package.json             # NPM dependencies & build scripts
│   ├── vite.config.js           # Vite server settings and API reverse proxy
│   └── Dockerfile               # Frontend production image specification
├── data/
│   └── raw/
│       ├── transactions.parquet # Optional demo/bootstrap transaction data
│       └── pending_deliveries.parquet # Optional demo/bootstrap delivery data
├── docs/
│   ├── images/
│   │   ├── pricing_tab.png      # Production framed screenshot: Pricing Engine
│   │   └── routing_tab.png      # Production framed screenshot: Routing Engine
│   ├── ARCHITECTURE_REVIEW.md   # Principal Architect enterprise scalability review
│   └── EXPLANATION.md           # Mathematical guide & component breakdown
├── scripts/
│   ├── seed_demo_users.py       # Demo users and Navi Mumbai sample-data seeding
│   └── create_user.py           # Create a user, including the first ADMIN
├── tests/                       # Backend tests
├── docker-compose.yml           # Multi-container local orchestration
├── requirements.txt             # Python runtime dependencies
├── vercel.json                  # Production Vercel deployment & API rewrite proxy
└── README.md                    # Executive engineering specification & case study
```

</details>

---

## Installation & Local Reproduction

### Prerequisites

For the recommended local setup, install **Docker Engine/Desktop with Docker Compose v2** and **Git**. The Compose stack runs the frontend, FastAPI backend, Celery worker, PostgreSQL/PostGIS, and Redis.

### Docker Compose Quick Start

1. **Clone the repository**:
   ```bash
   git clone https://github.com/sumithshetty2005/Urban-Micro-Fulfillment-Optimization-System.git
   cd Urban-Micro-Fulfillment-Optimization-System
   ```

2. **Configure environment (optional for a basic local run)**. Copy `.env.example` to `.env`. Set a private `JWT_SECRET` before exposing the service, and configure `GROQ_API_KEY` if you want hosted LLM explanations. Relevant settings include:
   ```bash
   DATABASE_URL=postgresql+asyncpg://urban:urban@db:5432/urban_mfc
   REDIS_URL=redis://redis:6379/0
   JWT_SECRET=replace-with-a-long-random-secret
   OSRM_BASE_URL=https://router.project-osrm.org
   GOOGLE_MAPS_API_KEY=
   GROQ_API_KEY=
   GROQ_MODEL=openai/gpt-oss-120b
   GROQ_FALLBACK_MODEL=qwen/qwen3.8-27b
   MIN_MARGIN=0.12
   MAX_DAILY_DELTA=0.05
   MAX_PREMIUM_PCT=0.03
   ```
   The database, Redis, and routing values above are the local Compose defaults; use the Compose service hostnames (`db` and `redis`) for internal connections. Replace the JWT placeholder with a strong secret before exposing the service. Groq uses the primary model, then the fallback model, then deterministic local analysis; without `GROQ_API_KEY`, it uses the local analysis directly.

   Additional supported settings: `JWT_ALGORITHM`, `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`; `MAP_PRICES`, `PRICING_CURRENCY_ENDINGS`, and `PRICING_CURRENCY` (alias of `DEFAULT_CURRENCY`); `COLD_STORAGE_DIR`, `S3_BUCKET`, `S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY` for cold archives; `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_CONSOLE_EXPORT` for tracing. `GROQ_PRIMARY_MODEL` is also accepted as an alias for `GROQ_MODEL`. The demo UI uses build-time `VITE_ENABLE_DEMO_LOGIN` and `VITE_DEMO_USER_PASSWORD`; Compose supplies the latter from `DEMO_USER_PASSWORD`.

3. **Build and start the services**:
   ```bash
   docker compose up -d --build
   ```
   The dashboard is at **http://localhost:5173** and the API's interactive documentation is at **http://localhost:8000/docs**.

4. **Create the database schema and seed demo data**:
   ```bash
   docker compose exec backend alembic upgrade head
   docker compose exec backend python scripts/generate_mock_data.py
   docker compose exec backend python scripts/seed_demo_users.py
   ```
   `seed_demo_users.py` creates the pricing analyst, dispatcher, and viewer accounts and imports available sample transaction/delivery data into the `mfc_navi_mumbai` tenant. The generator is deterministic and can be skipped if you have already prepared the parquet inputs.

### Demo Login and Self-Service Registration

To show the three one-click demo-role buttons, set `VITE_ENABLE_DEMO_LOGIN=true` in `.env`, choose `DEMO_USER_PASSWORD` (default: `DemoPass123!`), and rebuild the frontend with `docker compose up -d --build frontend`. Seed the accounts using the same password:
   ```bash
   docker compose exec backend python scripts/seed_demo_users.py
   ```
   The demo accounts are `analyst@demo.urbanmfc.io`, `dispatcher@demo.urbanmfc.io`, and `viewer@demo.urbanmfc.io`; all use the configured demo password. No demo `ADMIN` is created. Create an administrator explicitly with `docker compose exec backend python scripts/create_user.py --email admin@example.com --role ADMIN --tenant-id mfc_navi_mumbai`; the script prompts for a password.

The login screen's **Create account** mode calls `POST /api/auth/register`. A registrant provides work email, password (at least 8 characters), workspace `tenant_id`, and one of `VIEWER`, `PRICING_ANALYST`, or `DISPATCHER`. Successful registration signs the user in immediately; `ADMIN` accounts cannot self-register.

Optional: run `docker compose --profile observability up -d` to add Prometheus (`http://localhost:9090`) and Grafana (`http://localhost:3000`). A local OSRM service is available with the `osrm` profile when `data/osrm/india-latest.osm.pbf` is present and `OSRM_BASE_URL=http://osrm:5000` is configured.

---

### Automated Verification & Testing

Backend tests are in `tests/`; frontend component, role-navigation, and snapshot tests are under `frontend/src/`.

1. **Run the backend test suite** (install development dependencies first if running outside Docker):
   ```bash
   python -m pip install -r requirements-dev.txt
   python -m pytest tests
   ```

2. **Run frontend tests and production build**:
   ```bash
   cd frontend
   npm ci
   npm test
   npm run build
   ```
3. **Stop the local stack** (database data remains in its named volume):
   ```bash
   docker compose down
   ```
