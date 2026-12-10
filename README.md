# NetPulse — Predictive SDN Traffic Engineering & Congestion Forecasting

NetPulse is a production-grade Software-Defined Networking (SDN) traffic engineering and link-congestion forecasting platform for 2-tier spine-leaf (Clos) data-center fabrics. It replaces static 5-tuple hash-based ECMP with **forecast-guided path selection**, **hysteresis-guarded OpenFlow weight adjustments**, and **calibrated MC-Dropout uncertainty estimation**.

---

## Problem Statement

Traditional hash-based Equal-Cost Multi-Path (ECMP) routing is stateless: hash collisions or long-lived elephant flows can saturate individual spine uplinks while parallel paths remain underutilized. Reactive SDN controllers only reroute *after* queue buildup and packet loss have already occurred.

NetPulse addresses this by forecasting link utilization across a multi-step horizon ($H = 6$ steps / 12 seconds ahead) and proactively steering flows away from links predicted to cross the congestion threshold ($\ge 80\%$), while preventing route flapping via cooldown and hysteresis rollbacks.

---

## System Architecture

```mermaid
flowchart LR
    subgraph ControlPlane ["SDN Control Plane (Optional Linux/OVS)"]
        MN["Mininet Spine-Leaf"] -->|OpenFlow 1.3| RYU["Ryu Controller"]
        RYU -->|POST /api/v1/telemetry/ingest| ING["FastAPI Ingest"]
    end

    subgraph SimEngine ["Deterministic Fabric Simulator"]
        DEM["Multi-Regime Traffic"] --> QSIM["Queueing & Path Engine"]
        QSIM --> ING
    end

    subgraph Core ["FastAPI Application Core"]
        ING --> REPO["SQLite Telemetry & Policy Store"]
        ING --> FEAT["Causal Feature Engineering"]
        FEAT --> INF["LSTM Forecaster (MC-Dropout)"]
        INF --> POL["Hysteresis Policy Engine"]
        POL --> REPO
    end

    subgraph Presentation ["Operational Console"]
        REPO --> API["REST / OpenAPI v1"]
        INF --> API
        API --> UI["Modular Web Console"]
    end
```

See [docs/ARCHITECTURE_ADR.md](docs/ARCHITECTURE_ADR.md) for Architecture Decision Records (ADR-001 through ADR-004).

---

## AI/ML Methodology & Verified Benchmarks

### Pipeline Design
- **Dataset & Regimes:** Deterministic, physically coupled multi-regime telemetry generator (`app/ml/dataset.py`) modeling `normal`, `growth`, `microburst`, `ddos`, and `degradation` traffic across cyclic regimes so train, validation, and test splits all contain congestion events.
- **Causal Feature Engineering (`10` features):** Raw telemetry (`link_utilization_percent`, `latency_ms`, `packet_loss_percent`, `queue_depth`, `flow_count`) plus rolling 5-step mean/std utilization, 1-step utilization/latency deltas, and queue-pressure ratio.
- **Strict Temporal Hygiene:** Chronological `70% / 15% / 15%` train/validation/test split with `StandardScaler` fit *only* on training `X` and `y` (`FeatureTargetScaler`).
- **Uncertainty Estimation:** `LSTMForecaster` (`app/ml/models.py`) runs 20 stochastic MC-Dropout forward passes at inference to produce 90% prediction intervals (`lower_bound`, `upper_bound`).
- **Safe Artifact Loading:** Model weights are stored as `state_dict`-only `.pt` files loaded with `torch.load(..., weights_only=True)` alongside a JSON metadata sidecar.

### Held-Out Test Set Results (`scripts/train_and_benchmark.py`, 3,000 samples, seed=42)

| Model | RMSE | MAE | $R^2$ | Congestion F1 | p95 Latency (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `persistence` | 9.596 | 5.007 | 0.808 | 0.852 | 0.004 |
| `moving_average` | 10.212 | 5.346 | 0.782 | 0.846 | 0.019 |
| `ridge` (SVD) | 5.896 | 3.976 | 0.927 | 0.869 | 0.141 |
| `hist_gbr` | **4.677** | **3.046** | **0.954** | **0.905** | 10.682 |
| `lstm_mc_dropout` | 5.033 | 3.410 | 0.947 | 0.881 | **0.882** |

`lstm_mc_dropout` reduces RMSE by **47.6%** over the Persistence baseline while running **12x faster** at single-window inference than `HistGBR` (`0.882 ms` vs. `10.682 ms` p95) and providing calibrated prediction intervals.

---

## Technology Stack

- **API & Validation:** FastAPI, Uvicorn, Pydantic v2, `pydantic-settings`
- **AI / ML:** PyTorch, scikit-learn, pandas, NumPy
- **SDN & Graph:** NetworkX, Ryu OpenFlow 1.3 controllers & Mininet topology (`ryu_controllers/`)
- **Persistence:** SQLite (`app/storage/repository.py`)
- **Frontend:** Jinja2 + Vanilla ES6 Modules + HTML5 Canvas / SVG (`app/templates/`, `app/static/`)
- **Quality & Ops:** pytest, httpx, ruff, mypy, Docker, Docker Compose, GitHub Actions

---

## Quickstart

### Local Development (Python 3.11+)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Train model & generate held-out test benchmarks
python scripts/train_and_benchmark.py

# Start API & Operational Console
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` for the web console or `http://127.0.0.1:8000/docs` for interactive OpenAPI documentation.

### Docker Compose
```bash
docker compose up --build
```

---

## Testing & Quality Checks

```powershell
pytest -v
ruff check app scripts tests
mypy app scripts tests
```

---

## Known Limitations & Future Improvements

- **Ryu / Mininet Execution:** Live OpenFlow 1.3 switches require Linux/Open vSwitch; on Windows/macOS, NetPulse runs in `simulation` mode using the coupled discrete-time queueing engine.
- **Future Work:** Add WebSocket push streaming for sub-second telemetry updates, extend topology support to multi-pod k-ary Clos fabrics, and integrate Prometheus `/metrics` scraping.
