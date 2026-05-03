import json
import logging
import os
import time
from datetime import datetime, timezone
from threading import Event

import paho.mqtt.client as mqtt
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError, PyMongoError


TOPIC_FILTER = "mina/+/+"
QOS = 1
CONNECTED = Event()
COLLECTION: Collection | None = None


def configure_logging() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s | %(levelname)s | mqtt_ingestor | %(message)s",
    )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def get_env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name, default)
    if value is not None:
        value = value.strip()
    return value or default


def validate_aws_config() -> tuple[bool, list[str]]:
    required = {
        "AWS_IOT_ENDPOINT": get_env("AWS_IOT_ENDPOINT"),
        "AWS_IOT_ROOT_CA": get_env("AWS_IOT_ROOT_CA"),
        "AWS_IOT_CERT": get_env("AWS_IOT_CERT"),
        "AWS_IOT_KEY": get_env("AWS_IOT_KEY"),
    }
    errors = []

    for key, value in required.items():
        if not value or value.startswith("xxxxxxxx"):
            errors.append(f"Variable no configurada o placeholder: {key}")

    for key in ("AWS_IOT_ROOT_CA", "AWS_IOT_CERT", "AWS_IOT_KEY"):
        path = required[key]
        if path and not path.startswith("xxxxxxxx") and not os.path.exists(path):
            errors.append(f"Archivo de certificado no encontrado: {path}")

    return (len(errors) == 0, errors)


def parse_iso_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def create_mongo_collection() -> Collection:
    mongo_uri = get_env("MONGO_URI", "mongodb://mongodb:27017/")
    mongo_db = get_env("MONGO_DB", "mineria_iot")
    mongo_collection = get_env("MONGO_COLLECTION", "sensor_readings")

    client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")

    collection = client[mongo_db][mongo_collection]
    collection.create_index("message_id", unique=True)
    collection.create_index(
        [("zona", ASCENDING), ("categoria", ASCENDING), ("timestamp_recepcion", DESCENDING)]
    )
    collection.create_index([("timestamp_recepcion", DESCENDING)])
    logging.info("Conexion a MongoDB lista e indices verificados")
    return collection


def validate_payload(payload: dict) -> list[str]:
    required_fields = [
        "message_id",
        "zona",
        "categoria",
        "timestamp_emision",
        "data",
    ]
    errors = []

    for field in required_fields:
        if field not in payload:
            errors.append(f"Falta campo requerido: {field}")

    if payload.get("categoria") not in {"produccion", "quimica", "seguridad"}:
        errors.append("Categoria invalida")

    if payload.get("zona") not in {
        "zona_norte",
        "zona_sur",
        "zona_carguio",
        "zona_ventilacion",
    }:
        errors.append("Zona invalida")

    if "timestamp_emision" in payload:
        try:
            parse_iso_datetime(payload["timestamp_emision"])
        except (TypeError, ValueError):
            errors.append("timestamp_emision invalido")

    if "data" in payload and not isinstance(payload["data"], dict):
        errors.append("data debe ser un objeto JSON")

    return errors


def on_connect(client: mqtt.Client, userdata, flags, rc) -> None:
    if rc == 0:
        CONNECTED.set()
        logging.info("Conectado a AWS IoT Core. Suscribiendo a %s", TOPIC_FILTER)
        client.subscribe(TOPIC_FILTER, qos=QOS)
        return

    CONNECTED.clear()
    logging.error("Fallo de conexion MQTT. Codigo de retorno: %s", rc)


def on_disconnect(client: mqtt.Client, userdata, rc) -> None:
    CONNECTED.clear()
    if rc != 0:
        logging.warning("Desconexion inesperada del broker. rc=%s", rc)
    else:
        logging.info("Desconexion MQTT controlada")


def on_message(client: mqtt.Client, userdata, message: mqtt.MQTTMessage) -> None:
    global COLLECTION

    if COLLECTION is None:
        logging.error("MongoDB no inicializado. Mensaje descartado")
        return

    try:
        raw_payload = message.payload.decode("utf-8")
        payload = json.loads(raw_payload)
        errors = validate_payload(payload)

        if errors:
            logging.error(
                "Mensaje invalido recibido en %s. Errores: %s",
                message.topic,
                "; ".join(errors),
            )
            return

        timestamp_emision = parse_iso_datetime(payload["timestamp_emision"])
        timestamp_recepcion = utc_now()
        raw_latency_ms = int((timestamp_recepcion - timestamp_emision).total_seconds() * 1000)
        latencia_ms = max(0, raw_latency_ms)

        if raw_latency_ms < 0:
            logging.warning(
                "Latencia negativa detectada para message_id=%s. Ajustando a 0 ms.",
                payload["message_id"],
            )

        document = {
            "message_id": payload["message_id"],
            "topic": payload.get("topic", message.topic),
            "zona": payload["zona"],
            "categoria": payload["categoria"],
            "timestamp_emision": timestamp_emision,
            "timestamp_recepcion": timestamp_recepcion,
            "latencia_ms": latencia_ms,
            "qos": message.qos,
            "data": payload["data"],
        }

        COLLECTION.insert_one(document)
        logging.info(
            "Mensaje insertado. message_id=%s zona=%s categoria=%s latencia_ms=%s",
            document["message_id"],
            document["zona"],
            document["categoria"],
            document["latencia_ms"],
        )
    except DuplicateKeyError:
        logging.warning(
            "Mensaje duplicado ignorado. message_id=%s",
            payload.get("message_id", "desconocido"),
        )
    except json.JSONDecodeError:
        logging.error("Payload no es JSON valido en topico %s", message.topic)
    except Exception as exc:
        logging.exception("Error procesando mensaje MQTT: %s", exc)


def create_client() -> mqtt.Client:
    client_id = get_env("AWS_IOT_CLIENT_ID_SUBSCRIBER", "mineria-mqtt-ingestor")
    endpoint = get_env("AWS_IOT_ENDPOINT")
    port = int(get_env("AWS_IOT_PORT", "8883"))
    root_ca = get_env("AWS_IOT_ROOT_CA")
    cert = get_env("AWS_IOT_CERT")
    key = get_env("AWS_IOT_KEY")

    client = mqtt.Client(client_id=client_id, clean_session=True)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.tls_set(ca_certs=root_ca, certfile=cert, keyfile=key)
    client.tls_insecure_set(False)
    client.connect(endpoint, port=port, keepalive=60)
    return client


def main() -> None:
    global COLLECTION

    configure_logging()

    while True:
        try:
            COLLECTION = create_mongo_collection()
            break
        except PyMongoError as exc:
            logging.error("MongoDB no disponible: %s. Reintentando en 10 segundos.", exc)
            time.sleep(10)

    while True:
        valid_config, errors = validate_aws_config()
        if not valid_config:
            for error in errors:
                logging.error(error)
            logging.error(
                "No fue posible iniciar el ingestor por configuracion incompleta de AWS IoT Core. Reintentando en 15 segundos."
            )
            time.sleep(15)
            continue

        client = None
        try:
            CONNECTED.clear()
            client = create_client()
            client.loop_forever(retry_first_connection=True)
        except Exception as exc:
            logging.exception("Fallo en el ingestor MQTT: %s", exc)
            time.sleep(10)
        finally:
            if client is not None:
                client.disconnect()


if __name__ == "__main__":
    main()