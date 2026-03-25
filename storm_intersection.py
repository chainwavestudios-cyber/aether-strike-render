"""
Flask blueprint: POST /storm-intersection
Oracle openaddresses table + Shapely point-in-polygon.

Loader (run locally with env set): load_openaddresses_ca(path_to_ca_csv)
"""

import os
import logging

import oracledb
from shapely.geometry import Point, shape
from flask import Blueprint, jsonify, request

logger = logging.getLogger(__name__)

storm_bp = Blueprint("storm", __name__)

_pool = None


def get_pool():
    global _pool
    if _pool is not None:
        return _pool

    user = os.environ["ORACLE_USER"]
    password = os.environ["ORACLE_PASSWORD"]
    dsn = os.environ["ORACLE_DSN"]
    wallet = os.environ.get("ORACLE_WALLET_DIR")

    params = {
        "user": user,
        "password": password,
        "dsn": dsn,
        "min": 1,
        "max": 4,
        "increment": 1,
    }

    if wallet:
        params["config_dir"] = wallet
        params["wallet_location"] = wallet
        params["wallet_password"] = os.environ.get("ORACLE_WALLET_PASSWORD", password)

    _pool = oracledb.create_pool(**params)
    logger.info("[Oracle] Connection pool created")
    return _pool


@storm_bp.route("/storm-intersection", methods=["POST"])
def storm_intersection():
    secret = request.headers.get("x-internal-secret", "")
    expected = os.environ.get("INTERNAL_SECRET", "")
    if expected and secret != expected:
        return jsonify({"error": "Unauthorized"}), 401

    body = request.get_json(force=True, silent=True) or {}
    polygon_coords = body.get("polygon")
    limit = min(int(body.get("limit", 1000)), 1000)

    if not polygon_coords or len(polygon_coords) < 3:
        return jsonify({"error": "polygon with at least 3 points required"}), 400

    lons = [p[0] for p in polygon_coords]
    lats = [p[1] for p in polygon_coords]
    bbox_xmin, bbox_xmax = min(lons), max(lons)
    bbox_ymin, bbox_ymax = min(lats), max(lats)

    polygon_geojson = {"type": "Polygon", "coordinates": [polygon_coords]}
    storm_polygon = shape(polygon_geojson)

    try:
        pool = get_pool()
    except Exception as e:
        logger.error(f"[Oracle] Pool creation failed: {e}")
        return jsonify({"error": "Database unavailable", "detail": str(e)}), 503

    try:
        with pool.acquire() as conn:
            with conn.cursor() as cur:
                sql = """
                    SELECT address, city, state, zip, lon, lat, year_built
                    FROM openaddresses
                    WHERE lon BETWEEN :xmin AND :xmax
                      AND lat BETWEEN :ymin AND :ymax
                      AND ROWNUM <= 50000
                """
                cur.execute(
                    sql,
                    {
                        "xmin": bbox_xmin,
                        "xmax": bbox_xmax,
                        "ymin": bbox_ymin,
                        "ymax": bbox_ymax,
                    },
                )

                columns = [col[0].lower() for col in cur.description]
                rows = cur.fetchall()

        logger.info(f"[Oracle] Bbox returned {len(rows)} candidate rows")

        results = []
        for row in rows:
            record = dict(zip(columns, row))
            lon = float(record.get("lon") or 0)
            lat = float(record.get("lat") or 0)
            if not lon or not lat:
                continue
            if storm_polygon.contains(Point(lon, lat)):
                results.append(
                    {
                        "address": record.get("address", ""),
                        "city": record.get("city", ""),
                        "state": record.get("state", "CA"),
                        "zip": record.get("zip", ""),
                        "lon": lon,
                        "lat": lat,
                        "year_built": record.get("year_built"),
                        "source": "openaddresses",
                    }
                )
                if len(results) >= limit:
                    break

        logger.info(f"[Oracle] PIP filtered to {len(results)} addresses inside polygon")

        return jsonify(
            {
                "addresses": results,
                "count": len(results),
                "candidates_checked": len(rows),
            }
        )

    except Exception as e:
        logger.error(f"[Oracle] Query failed: {e}")
        return jsonify({"error": "Query failed", "detail": str(e)}), 500


def load_openaddresses_ca(csv_path: str, batch_size: int = 10_000):
    """One-time OpenAddresses CA CSV loader; run locally with env vars set."""
    import csv

    pool = get_pool()

    with pool.acquire() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                BEGIN
                    EXECUTE IMMEDIATE '
                        CREATE TABLE openaddresses (
                            id         NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                            address    VARCHAR2(500),
                            city       VARCHAR2(120),
                            state      VARCHAR2(10) DEFAULT ''CA'',
                            zip        VARCHAR2(20),
                            lon        NUMBER(11,7),
                            lat        NUMBER(10,7),
                            year_built NUMBER(4)
                        )
                    ';
                EXCEPTION
                    WHEN OTHERS THEN
                        IF SQLCODE = -955 THEN NULL;
                        ELSE RAISE;
                        END IF;
                END;
            """
            )

            cur.execute(
                """
                BEGIN
                    EXECUTE IMMEDIATE 'CREATE INDEX oa_lon_idx ON openaddresses(lon)';
                EXCEPTION WHEN OTHERS THEN NULL;
                END;
            """
            )
            cur.execute(
                """
                BEGIN
                    EXECUTE IMMEDIATE 'CREATE INDEX oa_lat_idx ON openaddresses(lat)';
                EXCEPTION WHEN OTHERS THEN NULL;
                END;
            """
            )

            conn.commit()
            print("[Load] Table and indexes ready")

        batch = []
        total = 0
        skipped = 0

        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    lon = float(row.get("LON") or row.get("lon") or 0)
                    lat = float(row.get("LAT") or row.get("lat") or 0)
                    if not lon or not lat:
                        skipped += 1
                        continue

                    number = str(row.get("NUMBER") or "").strip()
                    street = str(row.get("STREET") or "").strip()
                    address = f"{number} {street}".strip()
                    city = str(row.get("CITY") or "").strip()[:120]
                    zip_ = str(row.get("POSTCODE") or "").strip()[:20]

                    batch.append((address[:500], city, "CA", zip_, lon, lat, None))

                    if len(batch) >= batch_size:
                        with conn.cursor() as cur:
                            cur.executemany(
                                "INSERT INTO openaddresses(address,city,state,zip,lon,lat,year_built) VALUES(:1,:2,:3,:4,:5,:6,:7)",
                                batch,
                            )
                        conn.commit()
                        total += len(batch)
                        batch = []
                        print(f"[Load] {total:,} rows inserted ({skipped:,} skipped)")

                except (ValueError, KeyError):
                    skipped += 1

        if batch:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO openaddresses(address,city,state,zip,lon,lat,year_built) VALUES(:1,:2,:3,:4,:5,:6,:7)",
                    batch,
                )
            conn.commit()
            total += len(batch)

        print(f"[Load] Done. {total:,} total rows, {skipped:,} skipped")
