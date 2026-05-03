# Proyecto IoT Minería de Cobre

## 1. Título del proyecto

Sistema IoT distribuido para monitoreo de extracción minera en una mina de cobre a tajo abierto en Chile.

## 2. Descripción del problema

La alta gerencia de una operación minera requiere visibilidad casi en tiempo real sobre producción, condiciones químicas y seguridad operacional. Este proyecto implementa una arquitectura distribuida basada en MQTT, AWS IoT Core, MongoDB, Flask, Streamlit y Docker para capturar, transmitir, almacenar y visualizar datos relevantes por zona de la mina.

## 3. Arquitectura general

Arquitectura lógica:

Sensor Simulator -> AWS IoT Core MQTT -> MQTT Ingestor -> MongoDB -> Flask API -> Streamlit Dashboard

Componentes:

- Sensor Simulator: genera y publica lecturas sintéticas por zona y categoría.
- AWS IoT Core: broker MQTT administrado con TLS y certificados X.509.
- MQTT Ingestor: suscriptor que valida, calcula latencia y persiste en MongoDB.
- MongoDB: almacenamiento documental e indexado para consultas operacionales.
- Flask API: capa REST para exponer datos y métricas al dashboard.
- Streamlit Dashboard: visualización interactiva para toma de decisiones.

## 4. Flujo de datos

1. El simulador genera lecturas realistas para 4 zonas y 3 categorías.
2. Cada lectura se publica con QoS 1 en un tópico jerárquico de AWS IoT Core.
3. El ingestor se suscribe a mina/+/+ y recibe mensajes de todas las zonas/categorías.
4. El ingestor valida la estructura JSON, calcula timestamp_recepcion y latencia_ms.
5. El documento se inserta en MongoDB usando message_id como llave única para evitar duplicados.
6. El backend Flask consulta MongoDB y entrega JSON al dashboard.
7. El dashboard Streamlit muestra KPIs, tendencias y tabla de últimas lecturas.

## 5. Justificación de MQTT sobre REST

MQTT es más adecuado que REST para telemetría industrial por las siguientes razones:

- Menor overhead por mensaje, lo que reduce ancho de banda y latencia.
- Modelo publish/subscribe desacoplado, ideal para múltiples productores y consumidores.
- Mejor tolerancia a conexiones intermitentes y redes variables típicas de ambientes industriales.
- Soporte nativo para QoS, útil para balancear confiabilidad y costo operativo.
- Integración administrada con AWS IoT Core, lo que simplifica seguridad y escalabilidad.

REST se usa en este proyecto solamente en la capa de consulta para el dashboard, donde el patrón request/response es apropiado.

## 6. Justificación QoS 1

Se usa QoS 1 en publicación y suscripción porque entrega al menos una vez, adecuado para datos industriales donde no se quiere perder información. Puede duplicar mensajes, por eso se usa message_id único e índice único en MongoDB. No se usa QoS 2 porque agrega más overhead y complejidad. No se usa QoS 0 para datos críticos porque puede perder mensajes.

## 7. Tópicos jerárquicos

Se usa exactamente la siguiente estructura:

- mina/zona_norte/produccion
- mina/zona_norte/quimica
- mina/zona_norte/seguridad
- mina/zona_sur/produccion
- mina/zona_sur/quimica
- mina/zona_sur/seguridad
- mina/zona_carguio/produccion
- mina/zona_carguio/quimica
- mina/zona_carguio/seguridad
- mina/zona_ventilacion/produccion
- mina/zona_ventilacion/quimica
- mina/zona_ventilacion/seguridad

El ingestor se suscribe con el filtro:

- mina/+/+

## 8. Modelo de datos MongoDB

Base de datos: mineria_iot

Colección: sensor_readings

Documento de ejemplo:

```json
{
  "message_id": "8c8bd90d-8c52-4d70-b1c2-a4f2774d6af9",
  "topic": "mina/zona_norte/produccion",
  "zona": "zona_norte",
  "categoria": "produccion",
  "timestamp_emision": "2026-05-03T18:00:00.000Z",
  "timestamp_recepcion": "2026-05-03T18:00:00.245Z",
  "latencia_ms": 245,
  "qos": 1,
  "data": {
    "toneladas_extraidas_hora": 1280.5,
    "ciclos_completados": 17,
    "estado_maquinaria": "operativa"
  }
}
```

Índices creados:

- message_id único.
- zona + categoria + timestamp_recepcion.
- timestamp_recepcion descendente.

## 9. Métricas técnicas

- Latencia: timestamp_recepcion - timestamp_emision. Si se detecta desfase horario entre emision y recepcion, la latencia se acota a 0 ms para evitar valores negativos en monitoreo ejecutivo.
- Frecuencia: 4 zonas x 3 categorías = 12 mensajes cada 5 segundos = 144 mensajes/min. El simulador agenda cada lote completo sobre una cadencia fija de 5 segundos para mantener esta tasa objetivo.
- Volumen: 207.360 documentos/día si cada documento pesa aprox. 1 KB = 202 MB/día.
- Con índices, el almacenamiento mensual estimado se ubica entre 8 y 10 GB/mes.

## 10. Escalabilidad

- Agregar nuevas zonas implica incorporar nuevos tópicos siguiendo la misma jerarquía.
- El ingestor puede escalar horizontalmente usando partición lógica por tópico o grupos de consumidores según necesidad de procesamiento.
- Los índices MongoDB permiten acelerar consultas operacionales y analíticas recientes.
- Se puede particionar por zona o categoría si el volumen crece sostenidamente.
- Puede aplicarse retención histórica por ventanas temporales para controlar costo de almacenamiento.

## 11. Instrucciones de instalación

1. Copiar .env.example a .env si se requiere reconfigurar variables.
2. Colocar los certificados X.509 de AWS IoT Core dentro de la carpeta certs/.
3. Completar AWS_IOT_ENDPOINT en .env.
4. Ejecutar:

```bash
docker compose up -d --build
```

5. Abrir el dashboard en http://localhost:8501.
6. Verificar backend en http://localhost:5000/health.

## 12. Comandos útiles

```bash
docker compose ps
docker compose logs -f sensor-simulator
docker compose logs -f mqtt-ingestor
docker compose logs -f backend
docker compose down
```

## 13. Guion de defensa oral

1. Presentar el problema de negocio: necesidad de monitoreo minero cuasi real.
2. Explicar la arquitectura distribuida extremo a extremo.
3. Justificar por qué MQTT y AWS IoT Core son más adecuados que REST para telemetría.
4. Explicar por qué se usó QoS 1 y cómo se controlan duplicados con message_id.
5. Mostrar el modelo documental en MongoDB y sus índices.
6. Ejecutar docker compose y revisar logs del simulador e ingestor.
7. Abrir el dashboard, aplicar filtros y mostrar tendencias por zona.
8. Comentar latencia, frecuencia y estimación de volumen diario y mensual.
9. Cerrar con consideraciones de escalabilidad y operación en producción.

## 14. Checklist de demo

- Docker Compose levantado sin errores de sintaxis.
- Backend respondiendo en /health.
- Dashboard accesible en http://localhost:8501.
- Logs del simulador mostrando publicaciones MQTT.
- Logs del ingestor mostrando inserciones o duplicados controlados.
- MongoDB con documentos en mineria_iot.sensor_readings.
- Filtros del dashboard funcionando.
- KPIs y gráficos visibles.
- Explicación preparada para MQTT, QoS 1, MongoDB e índices.

## Estructura del proyecto

```text
mineria-iot-hito2/
├── docker-compose.yml
├── .env.example
├── .env
├── README.md
├── certs/
│   └── .gitkeep
├── sensor_simulator/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── publisher.py
├── mqtt_ingestor/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── subscriber.py
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app.py
└── dashboard/
    ├── Dockerfile
    ├── requirements.txt
    └── app.py
```