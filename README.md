# PostGIS GUI

A full-featured web-based GUI for PostgreSQL + PostGIS — built with FastAPI and vanilla JS.

## Features

- 🔌 **Connect** to any PostgreSQL server (host/port/user/password/database)
- 📁 **Schema browser** — switch databases, expand schemas, browse tables
- 📋 **Data tab** — paginated table view with search, sortable columns
- ✏️ **Full CRUD** — insert, edit, delete rows with auto-generated forms; geometry columns accept WKT
- 🔧 **Structure tab** — column types, indexes, constraints
- 💻 **SQL Editor** — run arbitrary SQL, results shown inline (Ctrl+Enter to run)
- 🗺️ **Map View** — PostGIS geometry rendered on Leaflet/OpenStreetMap; Points, LineStrings, Polygons all supported; click features for property popups

## Stack

| Layer | Tech |
|-------|------|
| Backend | FastAPI + psycopg2 |
| Frontend | Vanilla JS, Tailwind CSS (CDN), Leaflet.js (CDN) |
| Database | PostgreSQL 16 + PostGIS 3.4 |

## Quickstart

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000**, enter your connection details, and start exploring.

## API endpoints

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/connect` | Connect to a database |
| POST | `/api/disconnect` | Disconnect |
| GET | `/api/status` | Connection status |
| GET | `/api/databases` | List all databases |
| POST | `/api/switch_db` | Switch active database |
| GET | `/api/schemas` | List schemas |
| GET | `/api/tables?schema=` | List tables in a schema |
| GET | `/api/columns/{schema}/{table}` | Column info (type, PK, geometry flag) |
| GET | `/api/rows/{schema}/{table}` | Paginated rows with search + sort |
| POST | `/api/rows/{schema}/{table}` | Insert a row |
| PUT | `/api/rows/{schema}/{table}` | Update a row |
| DELETE | `/api/rows/{schema}/{table}` | Delete a row |
| POST | `/api/sql` | Execute arbitrary SQL |
| GET | `/api/geojson/{schema}/{table}` | GeoJSON for a geometry column |
| GET | `/api/postgis_info` | PostGIS version info |
