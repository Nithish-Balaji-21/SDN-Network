# Architecture Decision Record (Phase 1)

## 1. Product Definition
**NetPulse** is a Predictive SDN Traffic Engineering & Congestion Forecasting Platform for 2-tier spine-leaf (Clos) data-center fabrics.

- **Problem:** Static 5-tuple hash-based ECMP cannot rebalance elephant flows or react to microbursts, leading to localized queue buildup and packet loss while parallel spine uplinks remain underutilized. Reactive SDN controllers only reroute *after* congestion has already degraded latency.
- **Target Users:** Network Engineers, SDN/Data-Center Architects, and NetOps/SREs.
- **Core Capabilities:**
  1. **Dual-Mode Telemetry Plane:** Accepts live OpenFlow 1.3 port/flow byte deltas from a Ryu controller (`live` mode) or runs a deterministic discrete-time queueing simulator (`simulation` mode) with identical data contracts.
  2. **Proactive Congestion Forecasting:** Multi-step link utilization forecasting ($H = 6$ steps ahead) with MC-Dropout prediction intervals, engineered temporal features, and systematic benchmarking against Persistence, Moving Average, Ridge, and Gradient Boosting baselines.
  3. **Hysteresis-Guarded Policy Engine:** Translates forecasts and link-state into OpenFlow `OFPGT_SELECT` bucket weight adjustments with cooldown/hysteresis and automatic rollback verification.

## 2. Key Architectural Decisions

### ADR-001: FastAPI + Pydantic v2 over Flask
- **Context:** The hackathon prototype used Flask with unvalidated dictionaries, `CORS(app)` wildcards, and `debug=True` reloader threads.
- **Decision:** Adopt FastAPI with Pydantic v2 schemas and `pydantic-settings` for environment-driven configuration.
- **Consequences:** Automatic OpenAPI 3.1 documentation, strict runtime validation of telemetry/ML payloads, and clean `lifespan` management without duplicate background threads.

### ADR-002: Unified Telemetry Contract for Live Ryu & Queueing Simulator
- **Context:** Previously, `ultimate_dashboard.py` generated `random.uniform()` values completely disconnected from Ryu/Mininet.
- **Decision:** Define a single canonical `TelemetrySample` and `FlowRecord` schema. Both the Ryu HTTP telemetry bridge (reporting per-interval byte/packet deltas) and the deterministic queueing simulator emit this exact schema.
- **Consequences:** All downstream ML feature engineering, routing policies, and UI visualizations work identically in Windows/Docker standalone mode and Linux/Mininet live mode.

### ADR-003: Modular Jinja2 + ES6 Frontend over SPA Build Chain
- **Context:** A separate Node/React build adds operational complexity without changing backend/ML capabilities.
- **Decision:** Serve clean Jinja2 templates with modular ES6 JavaScript and CSS (no inline 1,800-line monoliths, no gradients/emojis/buzzwords).
- **Consequences:** Zero Node.js runtime requirement in production while maintaining clean component separation and strict API contracts.

### ADR-004: Safe Model Registry & Chronological Evaluation
- **Context:** The original `lstm_predictor.py` left targets unscaled, lacked baseline comparisons, used `torch.load` without `weights_only=True`, and had no test split.
- **Decision:** Enforce chronological `70/15/15` train/val/test splits, fit scalers strictly on training data, benchmark against 4 classical baselines, and store versioned model metadata alongside `weights_only=True`-compatible state dicts.
