"""
PostGIS GUI — FastAPI backend
Full-featured PostgreSQL/PostGIS administration GUI with CRUD, SQL editor, and map view.
"""

from fastapi import FastAPI, HTTPException, Body
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import Optional
import psycopg2
import psycopg2.extras
import json
import datetime
from decimal import Decimal
import uuid as _uuid
from pathlib import Path

app = FastAPI(title="PostGIS GUI")

# ─── Serialization ────────────────────────────────────────────────────────────

def _ser(obj):
    """Recursively make any value JSON-safe."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, (datetime.datetime, datetime.date, datetime.time)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, _uuid.UUID):
        return str(obj)
    if isinstance(obj, (bytes, bytearray)):
        return obj.hex()
    if isinstance(obj, memoryview):
        return bytes(obj).hex()
    if isinstance(obj, dict):
        return {k: _ser(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_ser(v) for v in obj]
    return str(obj)


# ─── Connection Manager ───────────────────────────────────────────────────────

class DBState:
    def __init__(self):
        self.conn = None
        self.params: dict = {}

    def connect(self, host: str, port: int, user: str, password: str, database: str):
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
        self.conn = psycopg2.connect(
            host=host, port=port, user=user,
            password=password, database=database,
            connect_timeout=10,
        )
        self.conn.autocommit = False
        self.params = dict(
            host=host, port=port, user=user,
            password=password, database=database,
        )

    def disconnect(self):
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
        self.conn = None
        self.params = {}

    def _ping(self):
        try:
            c = self.conn.cursor()
            c.execute("SELECT 1")
        except Exception:
            if self.params:
                self.connect(**self.params)
            else:
                raise

    def ensure(self):
        if not self.conn:
            raise HTTPException(400, "Not connected to a database")
        self._ping()

    def cursor(self):
        self.ensure()
        return self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    @property
    def connected(self):
        return self.conn is not None


db = DBState()

# ─── Pydantic models ──────────────────────────────────────────────────────────

class ConnectRequest(BaseModel):
    host: str = "localhost"
    port: int = 5432
    user: str = "postgres"
    password: str = ""
    database: str = "postgres"

# ─── Internal helpers ─────────────────────────────────────────────────────────

GEOM_TYPES = {"geometry", "geography"}


def _cols(schema: str, table: str) -> list[dict]:
    cur = db.cursor()
    cur.execute(
        """
        SELECT column_name, data_type, udt_name, is_nullable,
               column_default, character_maximum_length,
               numeric_precision, numeric_scale, ordinal_position
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
        """,
        (schema, table),
    )
    return [dict(r) for r in cur.fetchall()]


def _pks(schema: str, table: str) -> list[str]:
    cur = db.cursor()
    cur.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
             ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema   = kcu.table_schema
            AND tc.table_name     = kcu.table_name
        WHERE tc.constraint_type = 'PRIMARY KEY'
          AND tc.table_schema = %s AND tc.table_name = %s
        ORDER BY kcu.ordinal_position
        """,
        (schema, table),
    )
    return [r["column_name"] for r in cur.fetchall()]


def _is_geom(col: dict) -> bool:
    return col["udt_name"] in GEOM_TYPES


def _qt(schema: str, table: str) -> str:
    return f'"{schema}"."{table}"'


# ─── API: Connection ──────────────────────────────────────────────────────────

@app.post("/api/connect")
def api_connect(req: ConnectRequest):
    try:
        db.connect(req.host, req.port, req.user, req.password, req.database)
        return {"status": "connected", "database": req.database, "host": req.host}
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/disconnect")
def api_disconnect():
    db.disconnect()
    return {"status": "disconnected"}


@app.get("/api/status")
def api_status():
    if db.connected:
        safe = {k: v for k, v in db.params.items() if k != "password"}
        return {"connected": True, **safe}
    return {"connected": False}


# ─── API: Schema Browser ──────────────────────────────────────────────────────

@app.get("/api/databases")
def api_databases():
    cur = db.cursor()
    cur.execute(
        "SELECT datname FROM pg_database WHERE datistemplate=false ORDER BY datname"
    )
    return [r["datname"] for r in cur.fetchall()]


@app.post("/api/switch_db")
def api_switch_db(data: dict = Body(...)):
    database = data.get("database")
    if not database:
        raise HTTPException(400, "database required")
    try:
        db.connect(**{**db.params, "database": database})
        return {"status": "switched", "database": database}
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/schemas")
def api_schemas():
    cur = db.cursor()
    cur.execute(
        """
        SELECT schema_name FROM information_schema.schemata
        WHERE schema_name NOT IN ('pg_catalog','information_schema','pg_toast')
          AND schema_name NOT LIKE 'pg_temp_%'
          AND schema_name NOT LIKE 'pg_toast_temp_%'
        ORDER BY schema_name
        """
    )
    return [r["schema_name"] for r in cur.fetchall()]


@app.get("/api/tables")
def api_tables(schema: str = "public"):
    cur = db.cursor()
    cur.execute(
        """
        SELECT t.table_name, t.table_type,
               EXISTS (
                   SELECT 1 FROM information_schema.columns c
                   WHERE c.table_schema = t.table_schema
                     AND c.table_name   = t.table_name
                     AND c.udt_name IN ('geometry','geography')
               ) AS has_geometry
        FROM information_schema.tables t
        WHERE t.table_schema = %s
        ORDER BY t.table_type DESC, t.table_name
        """,
        (schema,),
    )
    return _ser(list(cur.fetchall()))


# ─── API: Columns ─────────────────────────────────────────────────────────────

@app.get("/api/columns/{schema}/{table}")
def api_columns(schema: str, table: str):
    cols = _cols(schema, table)
    pks = _pks(schema, table)
    for c in cols:
        c["is_pk"] = c["column_name"] in pks
        c["is_geom"] = _is_geom(c)
    return _ser(cols)


# ─── API: Rows (Read) ─────────────────────────────────────────────────────────

@app.get("/api/rows/{schema}/{table}")
def api_rows(
    schema: str,
    table: str,
    page: int = 1,
    limit: int = 100,
    search: str = "",
    sort_col: str = "",
    sort_dir: str = "ASC",
):
    cols = _cols(schema, table)
    pks = _pks(schema, table)

    # Enrich column metadata (needed by frontend for map/edit/pk detection)
    pks_set = set(pks)
    for c in cols:
        c["is_pk"] = c["column_name"] in pks_set
        c["is_geom"] = _is_geom(c)

    # SELECT: geometry → WKT
    selects = []
    for c in cols:
        n = c["column_name"]
        if _is_geom(c):
            selects.append(f'ST_AsText("{n}") AS "{n}"')
        else:
            selects.append(f'"{n}"')
    select_clause = ", ".join(selects) if selects else "*"

    tbl = _qt(schema, table)
    where_params: list = []
    where = ""

    if search:
        text_cols = [
            c["column_name"] for c in cols
            if c["data_type"] in (
                "character varying", "text", "character", "name", "citext"
            )
        ]
        if text_cols:
            conds = " OR ".join(f'"{c}"::text ILIKE %s' for c in text_cols)
            where = f"WHERE ({conds})"
            where_params = [f"%{search}%"] * len(text_cols)

    order = ""
    if sort_col:
        direction = "DESC" if sort_dir.upper() == "DESC" else "ASC"
        order = f'ORDER BY "{sort_col}" {direction}'

    offset = (page - 1) * limit
    cur = db.cursor()

    cur.execute(f"SELECT COUNT(*) AS cnt FROM {tbl} {where}", where_params)
    total = cur.fetchone()["cnt"]

    cur.execute(
        f"SELECT {select_clause} FROM {tbl} {where} {order} LIMIT %s OFFSET %s",
        where_params + [limit, offset],
    )
    rows = [dict(r) for r in cur.fetchall()]

    return {
        "total": total,
        "page": page,
        "limit": limit,
        "columns": _ser(cols),
        "primary_keys": pks,
        "rows": _ser(rows),
    }


# ─── API: Insert ──────────────────────────────────────────────────────────────

@app.post("/api/rows/{schema}/{table}")
async def api_insert(schema: str, table: str, data: dict = Body(...)):
    cols = _cols(schema, table)
    col_map = {c["column_name"]: c for c in cols}
    pks = _pks(schema, table)

    ins_cols, vals, placeholders = [], [], []
    for key, val in data.items():
        if key not in col_map or val == "" or val is None:
            continue
        col = col_map[key]
        ins_cols.append(f'"{key}"')
        vals.append(val)
        placeholders.append("ST_GeomFromText(%s)" if _is_geom(col) else "%s")

    if not ins_cols:
        raise HTTPException(400, "No valid data provided")

    tbl = _qt(schema, table)
    returning = ", ".join(f'"{p}"' for p in pks) if pks else None
    sql = (
        f"INSERT INTO {tbl} ({', '.join(ins_cols)}) "
        f"VALUES ({', '.join(placeholders)})"
    )
    if returning:
        sql += f" RETURNING {returning}"

    cur = db.cursor()
    try:
        cur.execute(sql, vals)
        result = {}
        if returning:
            result["pk"] = _ser(dict(cur.fetchone()))
        db.conn.commit()
        return {"status": "inserted", **result}
    except Exception as e:
        db.conn.rollback()
        raise HTTPException(400, str(e))


# ─── API: Update ──────────────────────────────────────────────────────────────

@app.put("/api/rows/{schema}/{table}")
async def api_update(schema: str, table: str, data: dict = Body(...)):
    pks = _pks(schema, table)
    if not pks:
        raise HTTPException(400, "Table has no primary key — cannot update")

    cols = _cols(schema, table)
    col_map = {c["column_name"]: c for c in cols}

    pk_vals = {}
    for pk in pks:
        if pk not in data:
            raise HTTPException(400, f"Primary key column '{pk}' missing")
        pk_vals[pk] = data[pk]

    set_parts, set_vals = [], []
    for key, val in data.items():
        if key in pks or key not in col_map:
            continue
        col = col_map[key]
        if _is_geom(col):
            set_parts.append(f'"{key}" = ST_GeomFromText(%s)')
        else:
            set_parts.append(f'"{key}" = %s')
        set_vals.append(None if val == "" else val)

    if not set_parts:
        raise HTTPException(400, "No columns to update")

    where_parts = [f'"{pk}" = %s' for pk in pks]
    where_vals = [pk_vals[pk] for pk in pks]

    tbl = _qt(schema, table)
    sql = (
        f"UPDATE {tbl} SET {', '.join(set_parts)} "
        f"WHERE {' AND '.join(where_parts)}"
    )

    cur = db.cursor()
    try:
        cur.execute(sql, set_vals + where_vals)
        n = cur.rowcount
        db.conn.commit()
        return {"status": "updated", "rows_affected": n}
    except Exception as e:
        db.conn.rollback()
        raise HTTPException(400, str(e))


# ─── API: Delete ──────────────────────────────────────────────────────────────

@app.delete("/api/rows/{schema}/{table}")
async def api_delete(schema: str, table: str, data: dict = Body(...)):
    pks = _pks(schema, table)
    if not pks:
        raise HTTPException(400, "Table has no primary key — cannot delete")

    where_parts = [f'"{pk}" = %s' for pk in pks]
    try:
        where_vals = [data[pk] for pk in pks]
    except KeyError as e:
        raise HTTPException(400, f"Missing primary key value: {e}")

    tbl = _qt(schema, table)
    sql = f"DELETE FROM {tbl} WHERE {' AND '.join(where_parts)}"

    cur = db.cursor()
    try:
        cur.execute(sql, where_vals)
        n = cur.rowcount
        db.conn.commit()
        return {"status": "deleted", "rows_affected": n}
    except Exception as e:
        db.conn.rollback()
        raise HTTPException(400, str(e))


# ─── API: SQL Editor ──────────────────────────────────────────────────────────

@app.post("/api/sql")
async def api_sql(data: dict = Body(...)):
    sql = data.get("sql", "").strip()
    if not sql:
        raise HTTPException(400, "SQL is required")

    cur = db.cursor()
    try:
        cur.execute(sql)
        if cur.description:
            col_names = [d[0] for d in cur.description]
            rows = [dict(r) for r in cur.fetchall()]
            db.conn.commit()
            return {
                "type": "select",
                "columns": col_names,
                "rows": _ser(rows),
                "row_count": len(rows),
            }
        else:
            db.conn.commit()
            return {
                "type": "command",
                "row_count": cur.rowcount,
                "message": f"Query OK — {cur.rowcount} row(s) affected",
            }
    except Exception as e:
        try:
            db.conn.rollback()
        except Exception:
            pass
        raise HTTPException(400, str(e))


# ─── API: GeoJSON (PostGIS map view) ─────────────────────────────────────────

@app.get("/api/geojson/{schema}/{table}")
def api_geojson(schema: str, table: str, geom_col: str = "geom", limit: int = 2000):
    cols = _cols(schema, table)
    prop_cols = [c["column_name"] for c in cols if not _is_geom(c)][:15]
    prop_select = (", ".join(f'"{c}"' for c in prop_cols) + ", ") if prop_cols else ""

    tbl = _qt(schema, table)
    sql = f"""
        SELECT {prop_select}
               ST_AsGeoJSON("{geom_col}"::geometry) AS __geojson__
        FROM {tbl}
        WHERE "{geom_col}" IS NOT NULL
        LIMIT %s
    """

    cur = db.cursor()
    try:
        cur.execute(sql, (limit,))
        rows = cur.fetchall()
    except Exception as e:
        raise HTTPException(400, str(e))

    features = []
    for row in rows:
        row = dict(row)
        gj = row.pop("__geojson__", None)
        if not gj:
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(gj),
                "properties": _ser(row),
            }
        )
    return {"type": "FeatureCollection", "features": features}


# ─── API: PostGIS metadata ────────────────────────────────────────────────────

@app.get("/api/postgis_info")
def api_postgis_info():
    cur = db.cursor()
    info: dict = {}
    try:
        cur.execute("SELECT PostGIS_Full_Version() AS v")
        info["version"] = cur.fetchone()["v"]
    except Exception:
        info["version"] = None
        info["note"] = "PostGIS extension not installed in this database"
    return info


@app.get("/api/indexes/{schema}/{table}")
def api_indexes(schema: str, table: str):
    cur = db.cursor()
    cur.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = %s AND tablename = %s
        ORDER BY indexname
        """,
        (schema, table),
    )
    return [dict(r) for r in cur.fetchall()]


@app.get("/api/constraints/{schema}/{table}")
def api_constraints(schema: str, table: str):
    cur = db.cursor()
    cur.execute(
        """
        SELECT tc.constraint_name, tc.constraint_type,
               string_agg(kcu.column_name, ', ' ORDER BY kcu.ordinal_position) AS columns,
               ccu.table_name AS foreign_table,
               string_agg(ccu.column_name, ', ') AS foreign_columns
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
         AND tc.table_name = kcu.table_name
        LEFT JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name
         AND ccu.table_schema = tc.table_schema
        WHERE tc.table_schema = %s AND tc.table_name = %s
        GROUP BY tc.constraint_name, tc.constraint_type, ccu.table_name
        ORDER BY tc.constraint_type, tc.constraint_name
        """,
        (schema, table),
    )
    return [dict(r) for r in cur.fetchall()]


# ─── Serve frontend ───────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def serve_frontend():
    p = Path(__file__).parent / "index.html"
    if p.exists():
        return p.read_text()
    return "<h1>index.html not found — run from pg_gui directory</h1>"
