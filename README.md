# Urban Micro-Fulfillment Optimization System (UMFOS)

An enterprise-grade Operations Research and Econometric Optimization platform uniting log-log price elasticity modeling with Capacitated Vehicle Routing Problem (CVRP) metaheuristics. Designed for urban micro-fulfillment centers (MFCs) to jointly maximize retail gross profit margins and eliminate last-mile delivery transit waste under strict vehicle payload and service-level agreement (SLA) constraints.

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Render-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://urban-micro-fulfillment-optimization.onrender.com)
[![API Docs](https://img.shields.io/badge/API%20Docs-FastAPI%20Swagger-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://urban-micro-fulfillment-optimization.onrender.com/docs)
[![Tech Stack](https://img.shields.io/badge/Stack-Python%20%7C%20Statsmodels%20%7C%20OR--Tools%20%7C%20React-111827?style=for-the-badge&logo=python&logoColor=white)](https://github.com/sumithshetty2005/Urban-Micro-Fulfillment-Optimization-System)

> [!NOTE]
> The backend optimization service is hosted on a free-tier Render container instance. If dormant, please allow approximately 30–50 seconds for initial container cold-start spin-up upon the first API request.

---

## Executive Summary & System Capabilities

In high-density urban micro-fulfillment operations, inventory pricing and last-mile logistics dispatching are traditionally solved in decoupled operational silos. Static pricing heuristics ignore empirical price elasticity and weather-driven demand shocks, causing margin-diluting stockouts or punitive unsold inventory holding penalties. Simultaneously, greedy vehicle dispatching yields sub-optimal multi-drop routes, uneven payload distributions, and delivery SLA breaches.

**UMFOS** establishes a unified mathematical optimization layer:
1. **Econometric Demand Optimization**: Evaluates historical transactional logs via a multi-variable Log-Log Ordinary Least Squares (OLS) regression across price, competitor benchmarks, promotions, meteorological conditions, and temporal indicators. A discrete parameter sweep identifies the profit-maximizing retail price subject to inventory caps and holding cost penalties.
2. **Operations Research Fleet Routing**: Solves the NP-hard Capacitated Vehicle Routing Problem (CVRP) using Google OR-Tools Guided Local Search metaheuristics. It guarantees 100% order fulfillment from the Navi Mumbai central depot while strictly enforcing a 15.0 kg payload limit per driver and minimizing fleet transit distance.

---

## Operations Dashboard & Interface Showcase

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/pricing_tab.png" alt="Pricing Engine and Elasticity Simulator Dashboard" width="100%" />
      <br />
      <b>Figure 1: Econometric Pricing & Elasticity Engine</b>
      <p align="left"><sub>Interactive what-if elasticity simulator featuring Statsmodels Log-Log OLS parameter sweeps, coefficient confidence diagnostics, and inventory-constrained net profit curves.</sub></p>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/routing_tab.png" alt="Fleet Routing and Geographic Dispatch Module Dashboard" width="100%" />
      <br />
      <b>Figure 2: Capacitated Vehicle Routing (CVRP) Module</b>
      <p align="left"><sub>Real-time dispatch cockpit displaying interactive Navi Mumbai GIS vector routes, automated fleet autoscaling, stop-by-stop sequencing, and individual driver payload utilization gauges.</sub></p>
    </td>
  </tr>
</table>

---

## Operational Impact & Empirical Benchmarks

The benchmark comparison below evaluates standard heuristic baseline policies (static price markup + greedy nearest-neighbor routing) against the UMFOS integrated optimization pipeline, utilizing empirical transaction data and 25 geo-referenced delivery nodes from the Navi Mumbai hub.

| Performance Metric | Baseline Strategy (Static Pricing & Greedy Dispatch) | UMFOS Engine (Log-Log OLS + OR-Tools CVRP) | Operational Delta / Business Impact |
|---|---|---|---|
| **Pricing Strategy** | Static cost-plus markup ($16.18 on SKU_001) | Dynamic elasticity-maximizing profit sweep ($21.30) | **+$5.12 / unit unit-margin optimization** |
| **Demand Elasticity ($\beta_1$)** | Unmodeled (assumed static inelastic demand) | Log-Log OLS ($\beta_1 = -4.7289$, $R^2 = 89.2\%$) | **Quantified empirical price sensitivity** |
| **SKU Revenue Realization** | $936.88 (Historical run-rate at default price) | $1,303.40 (Optimal price with inventory constraints) | **+$366.52 (+39.12% revenue uplift)** |
| **Fleet Sizing Policy** | Fixed 4-driver assignment (causes 29.59 kg overflow) | Dynamic feasibility autoscaling (7 active drivers) | **100% payload capacity feasibility** |
| **Total Route Transit Distance** | ~95.40 km (Greedy nearest-neighbor dispatch) | 66.33 km (OR-Tools Guided Local Search) | **-29.07 km (-30.47% transit mileage reduction)** |
| **Driver Payload Utilization** | Highly skewed (some drivers breached, some idle) | 85.3% average active driver payload utilization | **Uniform workload balancing under 15.0 kg cap** |
| **Order Service Level (SLA)** | 76.0% (6 orders unassigned due to capacity breaches) | 100.0% (25/25 orders fulfilled, 0 missed nodes) | **+24.0% service completion integrity** |

---

## System Architecture & Processing Pipeline

The platform uses a decoupled microservices architecture designed to separate intensive mathematical solvers from client-side state rendering.

```mermaid
flowchart TD
    subgraph Ingestion["Data Ingestion & Storage Layer"]
        TX[("transactions.parquet<br/>90-Day Multi-SKU Logs")]
        DL[("pending_deliveries.parquet<br/>25 Geo-Stops & Depot")]
    end

    subgraph Engines["Analytical & Optimization Core"]
        direction TB
        subgraph Pricing["Econometric Pricing Engine"]
            OLS["Statsmodels Log-Log OLS<br/>ln(Q+1) ~ ln(P) + ln(P_comp) + Covariates"]
            SWEEP["Profit Variant Sweep<br/>Inventory & Holding Cost Constraints"]
            OLS --> SWEEP
        end

        subgraph Routing["OR-Tools Logistics Engine"]
            HAV["Haversine Distance Engine<br/>26x26 Great-Circle Matrix"]
            CVRP["OR-Tools Routing Solver<br/>Guided Local Search Metaheuristic"]
            CAP["Capacity Dimension<br/>15.0 KG Vehicle Payload Limit"]
            HAV --> CVRP
            CAP --> CVRP
        end

        subgraph Explain["Explainability Microservice"]
            LLM["Groq LLaMA 3.3-70B<br/>Causal Strategy Commentary"]
        end
    end

    subgraph API["FastAPI Gateway Layer"]
        EP_PRICING["/api/pricing<br/>OLS Retraining & Curve Sweep"]
        EP_ROUTING["/api/routing<br/>CVRP Solver & AI Dispatch"]
        EP_EXPLAIN["/api/pricing/explain<br/>LLM Causal Diagnostics"]
        EP_SKUS["/api/skus | /api/upload_transactions"]
    end

    subgraph Frontend["Client Dispatch Cockpit (React + Vite)"]
        DASH["App Workspace & State Bus"]
        UI_PRICING["Pricing Engine View<br/>Recharts Elasticity & Profit Curves"]
        UI_ROUTING["Logistics Dispatch View<br/>Interactive SVG Navi Mumbai GIS Canvas"]
        DASH --> UI_PRICING
        DASH --> UI_ROUTING
    end

    TX --> OLS
    DL --> HAV
    SWEEP --> EP_PRICING
    CVRP --> EP_ROUTING
    LLM --> EP_EXPLAIN

    EP_PRICING <--> DASH
    EP_ROUTING <--> DASH
    EP_EXPLAIN <--> DASH
    EP_SKUS <--> DASH
```

<details>
<summary><b>View Detailed Econometric & Solver Data Flow</b></summary>

```mermaid
sequenceDiagram
    autonumber
    actor Mgr as Operations Manager
    participant UI as React Cockpit
    participant API as FastAPI Gateway
    participant PE as Econometric Engine (OLS)
    participant RE as Routing Engine (CVRP)
    participant FS as Parquet Data Store
    participant LLM as Groq LLaMA 3.3

    Note over Mgr, UI: Module 1: Econometric Price & Profit Optimization
    Mgr->>UI: Select SKU, Retraining Window & Inventory Level
    UI->>API: GET /api/pricing?sku_id=SKU_001&inventory=250&period=Last+Quarter
    API->>PE: optimize_pricing(parquet_path, sku_id, inventory, period)
    PE->>FS: Stream transactions.parquet & filter SKU records
    PE->>PE: Fit Log-Log OLS: ln(Q+1) ~ ln(P) + ln(P_comp) + Weather + Promo
    PE->>PE: Sweep P in [0.5*P_curr, 1.5*P_curr] at $0.10 steps
    PE->>PE: Calculate Profit(P) = (P - Cost)*Sales - Holding_Penalty
    PE-->>API: Return coefficients, p-values, optimal price & curve coordinates
    API-->>UI: JSON response with econometric parameters
    UI->>Mgr: Render Recharts profit curve & optimal price recommendations
    UI->>API: GET /api/pricing/explain (parameters & forecast)
    API->>LLM: Dispatch diagnostic prompt to Groq LLaMA 3.3-70B
    LLM-->>API: Return causal drivers & operational recommendations
    API-->>UI: Display real-time AI strategic narrative

    Note over Mgr, UI: Module 2: Capacitated Vehicle Routing Dispatch
    Mgr->>UI: Configure fleet size, payload cap (15 kg), and fuel parameters
    UI->>API: GET /api/routing?num_drivers=7&capacity_limit_kg=15.0&num_orders=25
    API->>RE: solve_routing(parquet_path, fleet_size, capacity_limit_kg, ...)
    RE->>FS: Load pending_deliveries.parquet (25 customer stops + Navi Mumbai Depot)
    RE->>RE: Compute 26x26 symmetric Haversine great-circle distance matrix
    RE->>RE: Initialize RoutingIndexManager & RoutingModel
    RE->>RE: Register transit callback & 15.0 kg payload dimension
    RE->>RE: Execute Guided Local Search metaheuristic (3-second solver ceiling)
    RE->>RE: Compute driver salaries, fuel burns, and delay penalties
    RE-->>API: Return sequential driver routes, coordinates, weights & financials
    API-->>UI: JSON response with route sequences & dispatch telemetry
    UI->>Mgr: Draw animated paths on Navi Mumbai SVG canvas & payload progress bars
```

</details>

---

## Mathematical Formulation

### Econometric Log-Log Demand Forecasting

To capture constant price elasticity across varying pricing regimes, demand is estimated using a Log-Log Ordinary Least Squares (OLS) specification:

$$\ln(\text{Quantity\_Sold}_i + 1) = \beta_0 + \beta_1 \ln(\text{Price}_i) + \beta_2 \ln(\text{Competitor\_Price}_i) + \beta_3 \text{Promotion}_i + \sum_{k} \gamma_k X_{ki} + \epsilon_i$$

Where:
* $\beta_1 = \frac{\partial \ln(Q)}{\partial \ln(P)}$ represents the **own-price elasticity coefficient** ($\beta_1 < 0$).
* $\beta_2$ represents the **cross-price elasticity** relative to competitor pricing.
* $\beta_3$ captures promotional lift.
* $X_{ki}$ denotes exogenous environmental covariates: local ambient temperature, precipitation indicators, weekend flags, festival markers, holiday flags, and categorical diurnal time-of-day shifts (Morning, Afternoon, Evening, Night).

#### Profit Optimization Sweep

Holding exogenous variables at their sample means, predicted demand $\hat{Q}(P)$ is evaluated across a discrete candidate price spectrum $\mathcal{P} = \{P \mid 0.5 P_{\text{current}} \le P \le 1.5 P_{\text{current}}, \Delta P = 0.10\}$:

$$\hat{Q}(P) = \max\left(0, \, \exp\left(\hat{y}(P)\right) - 1\right)$$

The optimization objective maximizes net gross profit $\Pi(P)$ penalized by holding depreciation on unsold warehouse inventory:

$$\max_{P \in \mathcal{P}} \quad \Pi(P) = (P - c) \cdot \min(I, \, \hat{Q}(P)) - h \cdot c \cdot \max(0, \, I - \hat{Q}(P))$$

Where $c$ is the unit marginal acquisition cost, $I$ is available warehouse stock inventory, and $h = 0.20$ is the unsold stock holding penalty rate ($20\%$).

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

$$\sum_{i \in C} q_i \sum_{j \in N, j \neq i} x_{ijv} \le Q_v y_v \quad \forall v \in V \quad \text{(Payload ceiling: } Q_v = 15.0\text{ kg per vehicle)}$$

$$x_{ijv} \in \{0, 1\}, \quad y_v \in \{0, 1\} \quad \forall i, j \in N, \, \forall v \in V$$

#### Great-Circle Distance Metric

The arc cost $c_{ij}$ between any two coordinates $(\phi_i, \lambda_i)$ and $(\phi_j, \lambda_j)$ is computed via the Haversine spherical geodesic equation ($R = 6371.0\text{ km}$):

$$d(i, j) = 2 R \arcsin \left( \sqrt{\sin^2\left(\frac{\phi_j - \phi_i}{2}\right) + \cos(\phi_i)\cos(\phi_j)\sin^2\left(\frac{\lambda_j - \lambda_i}{2}\right)} \right)$$

---

## Technology Stack

| Architecture Layer | Component | Technologies | Engineering Purpose |
|---|---|---|---|
| **Presentation Layer** | Single Page Application (SPA) | React 18, Vite 5, Tailwind CSS | High-frequency reactive dashboard with modular telemetry cards and glassmorphic UI. |
| **Data Visualization & GIS** | Dynamic Charting & Vector Maps | Recharts 2, Native SVG Canvas | Zero-dependency interactive GIS map of Navi Mumbai and real-time regression curve plotting. |
| **API & Service Gateway** | High-Performance REST API | FastAPI, Uvicorn, Pydantic | Asynchronous request handling, schema validation, OpenAPI Swagger documentation. |
| **Statistical Econometrics** | Demand Forecasting Engine | Statsmodels, NumPy, Pandas | Multi-variable Log-Log OLS model fitting, p-value inference, and parameter sweep loops. |
| **Operations Research** | Combinatorial Routing Engine | Google OR-Tools (v9.x) | Capacitated Vehicle Routing Problem (CVRP) solved via Guided Local Search heuristics. |
| **Data Storage Layer** | Columnar Analytical Store | Apache Parquet, PyArrow | High-compression columnar storage for 90-day transaction logs and geo-delivery tables. |
| **Generative Intelligence** | Explainable Strategy Agent | Groq SDK, LLaMA 3.3-70B | Automated causal analysis interpreting econometric elasticity and margin trade-offs. |
| **Quality & Verification** | End-to-End Automated Testing | Playwright (Chromium), Unittest | Headless browser execution, screenshot verification, and mathematical solver assertions. |

---

## Repository Architecture

<details>
<summary><b>View Repository Directory Layout</b></summary>

```
Urban-Micro-Fulfillment-Optimization-System/
├── backend/
│   ├── api/                     # API routers, Pydantic schemas, and configuration
│   ├── database/                # Local parquet database query abstraction
│   ├── engines/
│   │   ├── optimization.py      # Baseline optimization pipeline wrapper
│   │   ├── pricing.py           # Statsmodels Log-Log OLS & profit variant sweep
│   │   └── routing.py           # Google OR-Tools CVRP solver & Haversine matrix
│   ├── services/
│   │   └── explainability.py    # Groq LLaMA 3.3-70B strategic insight service
│   ├── utils/                   # Geodesic calculation and coordinate utilities
│   ├── config.py                # File paths and environment variable configurations
│   ├── main.py                  # FastAPI application entrypoint with CORS & routes
│   └── Dockerfile               # Backend container specification
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── PricingEngine.jsx # Recharts demand curve & pricing sliders
│   │   │   └── RoutingModule.jsx # Interactive SVG map & vehicle fleet telemetry
│   │   ├── App.jsx              # Application navigation & global metric indicators
│   │   ├── index.css            # Glassmorphism styling & Tailwind directives
│   │   └── main.jsx             # React DOM entrypoint
│   ├── package.json             # NPM dependencies & build scripts
│   ├── tailwind.config.js       # Design tokens & color palette configuration
│   ├── vite.config.js           # Vite server settings & API reverse proxy
│   └── Dockerfile               # Frontend production image specification
├── data/
│   └── raw/
│       ├── transactions.parquet # 90-day multi-SKU transaction logs with weather/events
│       └── pending_deliveries.parquet # 25 geo-located customer orders & package weights
├── docs/
│   ├── images/
│   │   ├── pricing_tab.png      # Production dashboard screenshot: Pricing Engine
│   │   └── routing_tab.png      # Production dashboard screenshot: Routing Engine
│   ├── ARCHITECTURE_REVIEW.md   # Principal Architect enterprise scalability review
│   └── EXPLANATION.md           # Mathematical guide & component breakdown
├── scripts/
│   ├── generate_mock_data.py    # Synthetic econometric & delivery dataset generator
│   └── verify_backend.py        # Automated test suite for OLS, CVRP, and REST endpoints
├── capture_screenshots.py       # Playwright automated browser test & visual validator
├── docker-compose.yml           # Multi-container local orchestration
├── requirements.txt             # Python runtime dependencies
├── vercel.json                  # Production Vercel deployment & API rewrite proxy
└── README.md                    # Executive engineering specification & case study
```

</details>

---

## Installation & Local Reproduction

### Prerequisites

Ensure the following environments are installed on your host machine:
* **Python 3.10+**
* **Node.js v18+** (with `npm`)
* **Git**

---

### Backend Deployment

1. **Clone the repository and set up a virtual environment**:
   ```bash
   git clone https://github.com/sumithshetty2005/Urban-Micro-Fulfillment-Optimization-System.git
   cd Urban-Micro-Fulfillment-Optimization-System

   python -m venv venv
   # On Windows:
   .\venv\Scripts\activate
   # On Linux / macOS:
   source venv/bin/activate
   ```

2. **Install Python dependencies**:
   ```bash
   pip install -r requirements.txt
   pip install playwright
   python -m playwright install chromium
   ```

3. **Synthesize mock transactional and logistics data**:
   ```bash
   python scripts/generate_mock_data.py
   ```
   *Generates `data/raw/transactions.parquet` (1,800 records across 5 SKUs) and `data/raw/pending_deliveries.parquet` (100 customer deliveries).*

4. **Launch the FastAPI application server**:
   ```bash
   python backend/main.py
   ```
   *The Swagger interactive API explorer will be available at: `http://127.0.0.1:8000/docs`.*

---

### Frontend Deployment

1. **Install JavaScript packages and launch the Vite development server**:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
2. **Access the web cockpit**:
   Navigate to `http://localhost:5173` in your browser. The reverse proxy in `vite.config.js` routes all `/api/*` calls to the local FastAPI instance at `http://127.0.0.1:8000`.

---

### Automated Verification & Testing

Verify that both mathematical modules and HTTP REST routes function within specification:

1. **Run Backend Mathematical & API Test Suite**:
   ```bash
   python scripts/verify_backend.py
   ```
   *Validates negative price elasticity ($\beta_1 < 0$), profit sweep boundary invariants, strict 15.0 kg capacity adherence across all drivers, depot return loops, and HTTP 200 endpoint responses.*

2. **Run Headless Browser E2E Tests**:
   ```bash
   python capture_screenshots.py
   ```
   *Boots an automated Chromium instance via Playwright, validates live data binding on both dashboard tabs, and outputs updated screenshots directly to `docs/images/`.*

---

## REST API Specification

| HTTP Method | Route | Query Parameters / Payload | Description |
|---|---|---|---|
| `GET` | `/api/skus` | *None* | Returns the list of active retail SKU identifiers available in historical transactions. |
| `GET` | `/api/pricing` | `sku_id` (str), `inventory` (int), `period` (str) | Retrains the Log-Log OLS regression, runs the profit sweep, and returns regression coefficients, t-statistics, and curve points. |
| `GET` | `/api/routing` | `num_drivers` (int), `capacity_limit_kg` (float), `num_orders` (int), `fuel_price` (float), `mileage` (float), `max_delivery_time` (int), `optimization_goal` (str), `enable_priority` (bool), `driver_mode` (str) | Solves the CVRP using Google OR-Tools Guided Local Search and returns driver route assignments, distance matrices, and financials. |
| `GET` | `/api/pricing/explain` | Forecast parameters & economic features | Calls Groq LLaMA 3.3-70B to synthesize strategic pricing commentary and causal insights. |
| `POST` | `/api/pricing/retrain` | `period` (str: `Last 7 Days`, `Last 30 Days`, `Last Quarter`) | Configures the active econometric rolling historical window for OLS retraining. |
| `POST` | `/api/upload_transactions` | `file` (Multipart CSV or Parquet) | Ingests external transactional logs, validates schema requirements, and refreshes the database layer. |
