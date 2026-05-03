import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from bson import ObjectId
from flask import Flask, jsonify, request
from flask_cors import CORS
from pymongo import DESCENDING, MongoClient
from pymongo.collection import Collection
from pymongo.errors import PyMongoError


DEFAULT_ZONES = [
    "zona_norte",
    "zona_sur",
    "zona_carguio",
    "zona_ventilacion",
]
DEFAULT_CATEGORIES = ["produccion", "quimica", "seguridad"]


def get_env(name: str, default: str) -> str:
    value = os.getenv(name, default)
    return value.strip() if value else default


@lru_cache(maxsize=1)
def get_mongo_client() -> MongoClient:
    mongo_uri = get_env("MONGO_URI", "mongodb://mongodb:27017/")
    return MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)


def get_collection() -> Collection:
    mongo_db = get_env("MONGO_DB", "mineria_iot")
    mongo_collection = get_env("MONGO_COLLECTION", "sensor_readings")
    return get_mongo_client()[mongo_db][mongo_collection]


def create_app() -> Flask:
    app = Flask(__name__)
    CORS(app)

    mongo_db = get_env("MONGO_DB", "mineria_iot")
    mongo_collection = get_env("MONGO_COLLECTION", "sensor_readings")

    def serialize(value):
        if isinstance(value, list):
            return [serialize(item) for item in value]
        if isinstance(value, dict):
            return {key: serialize(item) for key, item in value.items()}
        if isinstance(value, datetime):
            return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        if isinstance(value, ObjectId):
            return str(value)
        return value

    def parse_limit(default: int = 100, max_value: int = 1000) -> int:
        raw_limit = request.args.get("limit", str(default))
        try:
            value = int(raw_limit)
        except ValueError:
            return default
        return max(1, min(value, max_value))

    def query_filters() -> dict:
        filters = {}
        zona = request.args.get("zona")
        categoria = request.args.get("categoria")
        if zona:
            filters["zona"] = zona
        if categoria:
            filters["categoria"] = categoria
        return filters

    @app.route("/health", methods=["GET"])
    def health() -> tuple:
        try:
            get_mongo_client().admin.command("ping")
            return (
                jsonify(
                    {
                        "status": "ok",
                        "mongo": "reachable",
                        "database": mongo_db,
                        "collection": mongo_collection,
                    }
                ),
                200,
            )
        except Exception as exc:
            return jsonify({"status": "error", "error": str(exc)}), 500

    @app.route("/api/readings", methods=["GET"])
    def readings() -> tuple:
        filters = query_filters()
        limit = parse_limit(default=100)
        items = list(
            get_collection()
            .find(filters)
            .sort("timestamp_recepcion", DESCENDING)
            .limit(limit)
        )
        return jsonify({"count": len(items), "items": serialize(items)}), 200

    @app.route("/api/readings/latest", methods=["GET"])
    def readings_latest() -> tuple:
        filters = query_filters()
        limit = parse_limit(default=1, max_value=100)
        items = list(
            get_collection()
            .find(filters)
            .sort("timestamp_recepcion", DESCENDING)
            .limit(limit)
        )
        return jsonify({"count": len(items), "items": serialize(items)}), 200

    @app.route("/api/zones", methods=["GET"])
    def zones() -> tuple:
        distinct_zones = sorted(set(DEFAULT_ZONES) | set(get_collection().distinct("zona")))
        return jsonify({"items": distinct_zones}), 200

    @app.route("/api/categories", methods=["GET"])
    def categories() -> tuple:
        distinct_categories = sorted(
            set(DEFAULT_CATEGORIES) | set(get_collection().distinct("categoria"))
        )
        return jsonify({"items": distinct_categories}), 200

    @app.route("/api/metrics", methods=["GET"])
    def metrics() -> tuple:
        filters = query_filters()
        total_readings = get_collection().count_documents(filters)
        active_zones = len(get_collection().distinct("zona", filters))

        latency_pipeline = []
        if filters:
            latency_pipeline.append({"$match": filters})
        latency_pipeline.append(
            {
                "$group": {
                    "_id": None,
                    "avg_latency_ms": {"$avg": "$latencia_ms"},
                    "latest_timestamp": {"$max": "$timestamp_recepcion"},
                }
            }
        )
        latency_result = list(get_collection().aggregate(latency_pipeline))

        one_minute_ago = datetime.now(timezone.utc) - timedelta(minutes=1)
        minute_filter = dict(filters)
        minute_filter["timestamp_recepcion"] = {"$gte": one_minute_ago}
        messages_per_minute = get_collection().count_documents(minute_filter)

        avg_latency_ms = 0.0
        latest_timestamp = None
        if latency_result:
            avg_latency_ms = round(latency_result[0].get("avg_latency_ms") or 0.0, 2)
            latest_timestamp = latency_result[0].get("latest_timestamp")

        estimated_storage_mb = round((total_readings * 1.0) / 1024, 2)

        return (
            jsonify(
                serialize(
                    {
                        "total_readings": total_readings,
                        "active_zones": active_zones,
                        "avg_latency_ms": avg_latency_ms,
                        "messages_per_minute": messages_per_minute,
                        "latest_timestamp": latest_timestamp,
                        "estimated_storage_mb": estimated_storage_mb,
                    }
                )
            ),
            200,
        )

    @app.route("/api/trends", methods=["GET"])
    def trends() -> tuple:
        filters = query_filters()
        limit = parse_limit(default=500, max_value=5000)
        items = list(
            get_collection()
            .find(filters)
            .sort("timestamp_recepcion", 1)
            .limit(limit)
        )
        return jsonify({"count": len(items), "items": serialize(items)}), 200

    @app.errorhandler(404)
    def not_found(error):
        return jsonify({"error": "Recurso no encontrado"}), 404

    @app.errorhandler(Exception)
    def handle_exception(error):
        if isinstance(error, PyMongoError):
            return jsonify({"error": "Error de base de datos", "detail": str(error)}), 500
        return jsonify({"error": "Error interno del servidor", "detail": str(error)}), 500

    return app


app = create_app()


if __name__ == "__main__":
    host = get_env("BACKEND_HOST", "0.0.0.0")
    port = int(get_env("BACKEND_PORT", "5000"))
    app.run(host=host, port=port, debug=False)