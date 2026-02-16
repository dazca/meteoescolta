# WindScout — Wind Event Analysis Platform

Production-ready wind analysis tool for forensic storm investigation and live monitoring.

## Architecture

```
backend/          Python FastAPI server
  app/            Core application (config, DB, models, main entry)
  fetchers/       One module per weather data source
  analysis/       Wind profile, reliability scoring, TAF verification
  routes/         REST API endpoints
frontend/         TypeScript + Vite SPA dashboard
  src/            Components, state management, API client
data/             SQLite cache + runtime data
notebooks/        R&D Jupyter notebooks (kept for exploration)
output/           Generated reports (CSV, XLSX, HTML)
```

## Quick Start

```bash
# Backend
pip install -e ".[dev]"
uvicorn backend.app.main:app --reload --port 8000

# Frontend
cd frontend && npm install && npm run dev
```

## API

- `POST /api/analysis` — Run full wind analysis for a location + date
- `GET  /api/analysis/{id}/timeseries` — Time series data (paginated)
- `GET  /api/analysis/{id}/heatmap` — Spatial grid frames (lazy-loaded)
- `GET  /api/analysis/{id}/stations` — Station markers + reliability scores
- `GET  /api/analysis/{id}/export?format=csv` — Download data export
- `GET  /api/stations/discover` — Discover nearby stations (live)

## Data Sources

| Source | Type | Resolution | Coverage |
|--------|------|-----------|----------|
| Open-Meteo Archive | Reanalysis/NWP | Hourly, 9-25 km | Worldwide |
| Open-Meteo Forecast | NWP | Hourly, multi-height | Worldwide |
| AROME HD / HARMONIE / ICON-D2 | Hi-Res NWP | Hourly, 1.5-2 km | Europe |
| METAR (Iowa State) | Airport obs. | 30-min | Worldwide |
| TAF | Forecast verification | Per issuance | Worldwide |
| Meteocat XEMA (Socrata) | Automatic WX | 30-min | Catalonia |
| Meteoclimatic XML | Citizen science | Real-time snapshot | Spain |
| OGIMET SYNOP | WMO SYNOP | 3-hourly | Worldwide |
