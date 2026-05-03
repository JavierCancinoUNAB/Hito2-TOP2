import json
import logging
import os
import random
import time
import uuid
from datetime import datetime, timezone
from threading import Event

import paho.mqtt.client as mqtt


ZONAS = [
    "zona_norte",
    "zona_sur",
    "zona_carguio",
    "zona_ventilacion",
]

CATEGORIAS = ["produccion", "quimica", "seguridad"]
QOS = 1

CONNECTED = Event()


def configure_logging() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s | %(levelname)s | sensor_simulator | %(message)s",
    )


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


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


def generate_data(categoria: str) -> dict:
    if categoria == "produccion":
        return {
            "toneladas_extraidas_hora": round(random.uniform(650.0, 1450.0), 2),
            "ciclos_completados": random.randint(10, 28),
            "estado_maquinaria": random.choice(
                ["operativa", "mantenimiento_programado", "alerta_menor"]
            ),
        }

    if categoria == "quimica":
        return {
            "ph": round(random.uniform(5.8, 8.6), 2),
            "co2_ppm": round(random.uniform(320.0, 940.0), 2),
            "so2_ppm": round(random.uniform(0.8, 18.0), 2),
            "material_particulado": round(random.uniform(12.0, 185.0), 2),
        }

    return {
        "temperatura_c": round(random.uniform(4.0, 39.0), 2),
        "humedad_relativa": round(random.uniform(18.0, 88.0), 2),
        "vibracion_ms2": round(random.uniform(0.15, 8.5), 3),
    }


def build_topics() -> list[tuple[str, str, str]]:
    topics = []
    for zona in ZONAS:
        for categoria in CATEGORIAS:
            topics.append((f"mina/{zona}/{categoria}", zona, categoria))
    return topics


def on_connect(client: mqtt.Client, userdata, flags, rc) -> None:
    if rc == 0:
        CONNECTED.set()
        logging.info("Conectado a AWS IoT Core con cliente %s", client._client_id.decode())
        return

    CONNECTED.clear()
    logging.error("Fallo de conexion MQTT. Codigo de retorno: %s", rc)


def on_disconnect(client: mqtt.Client, userdata, rc) -> None:
    CONNECTED.clear()
    if rc != 0:
        logging.warning("Desconexion inesperada de AWS IoT Core. rc=%s", rc)
    else:
        logging.info("Desconexion MQTT controlada")


def create_client() -> mqtt.Client:
    client_id = get_env("AWS_IOT_CLIENT_ID_PUBLISHER", "mineria-sensor-publisher")
    endpoint = get_env("AWS_IOT_ENDPOINT")
    port = int(get_env("AWS_IOT_PORT", "8883"))
    root_ca = get_env("AWS_IOT_ROOT_CA")
    cert = get_env("AWS_IOT_CERT")
    key = get_env("AWS_IOT_KEY")

    client = mqtt.Client(client_id=client_id, clean_session=True)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.tls_set(ca_certs=root_ca, certfile=cert, keyfile=key)
    client.tls_insecure_set(False)
    client.connect(endpoint, port=port, keepalive=60)
    return client


def publish_cycle(client: mqtt.Client) -> None:
    for topic, zona, categoria in build_topics():
        payload = {
            "message_id": str(uuid.uuid4()),
            "topic": topic,
            "zona": zona,
            "categoria": categoria,
            "timestamp_emision": utc_now_iso(),
            "qos": QOS,
            "data": generate_data(categoria),
        }

        message = json.dumps(payload, ensure_ascii=True)
        result = client.publish(topic, message, qos=QOS)

        if result.rc == mqtt.MQTT_ERR_SUCCESS:
            result.wait_for_publish(timeout=5)
            logging.info(
                "Publicado mensaje %s en %s con QoS %s",
                payload["message_id"],
                topic,
                QOS,
            )
        else:
            logging.error(
                "Error publicando mensaje %s en %s. rc=%s",
                payload["message_id"],
                topic,
                result.rc,
            )


def main() -> None:
    configure_logging()
    interval = int(get_env("PUBLISH_INTERVAL_SECONDS", "5"))

    while True:
        valid_config, errors = validate_aws_config()
        if not valid_config:
            for error in errors:
                logging.error(error)
            logging.error(
                "No fue posible iniciar el simulador por configuracion incompleta de AWS IoT Core. Reintentando en 15 segundos."
            )
            time.sleep(15)
            continue

        client = None
        try:
            CONNECTED.clear()
            client = create_client()
            client.loop_start()

            if not CONNECTED.wait(timeout=10):
                raise TimeoutError("Timeout esperando conexion MQTT con AWS IoT Core")

            while True:
                if not CONNECTED.is_set():
                    raise ConnectionError("Conexion MQTT no disponible")
                cycle_started = time.monotonic()
                publish_cycle(client)
                elapsed = time.monotonic() - cycle_started
                sleep_seconds = max(0.0, interval - elapsed)

                if sleep_seconds == 0.0 and elapsed > interval:
                    logging.warning(
                        "El ciclo de publicacion tomo %.2f s y excedio el intervalo configurado de %s s.",
                        elapsed,
                        interval,
                    )

                time.sleep(sleep_seconds)
        except Exception as exc:
            logging.exception("Fallo en el simulador MQTT: %s", exc)
            time.sleep(10)
        finally:
            if client is not None:
                client.loop_stop()
                client.disconnect()


if __name__ == "__main__":
    main()