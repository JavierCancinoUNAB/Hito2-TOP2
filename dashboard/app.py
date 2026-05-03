import os
import time

import pandas as pd
import plotly.express as px
import requests
import streamlit as st


st.set_page_config(
    page_title="Dashboard IoT Minería - Monitoreo de Extracción de Cobre",
    layout="wide",
)

BACKEND_URL = os.getenv("BACKEND_URL", "http://backend:5000").rstrip("/")
DEFAULT_ZONES = ["zona_norte", "zona_sur", "zona_carguio", "zona_ventilacion"]
DEFAULT_CATEGORIES = ["produccion", "quimica", "seguridad"]


def fetch_json(path: str, params: dict | None = None) -> dict:
    response = requests.get(f"{BACKEND_URL}{path}", params=params, timeout=10)
    response.raise_for_status()
    return response.json()


def build_dataframe(items: list[dict]) -> pd.DataFrame:
    if not items:
        return pd.DataFrame()

    rows = []
    for item in items:
        row = {
            "message_id": item.get("message_id"),
            "topic": item.get("topic"),
            "zona": item.get("zona"),
            "categoria": item.get("categoria"),
            "timestamp_emision": item.get("timestamp_emision"),
            "timestamp_recepcion": item.get("timestamp_recepcion"),
            "latencia_ms": item.get("latencia_ms"),
            "qos": item.get("qos"),
        }
        data = item.get("data", {})
        for key, value in data.items():
            row[key] = value
        rows.append(row)

    df = pd.DataFrame(rows)
    if "timestamp_recepcion" in df.columns:
        df["timestamp_recepcion"] = pd.to_datetime(df["timestamp_recepcion"], errors="coerce")
    return df


def metric_chart(df: pd.DataFrame, categoria: str, metric: str, title: str):
    filtered = df[df["categoria"] == categoria].copy()
    if filtered.empty or metric not in filtered.columns:
        st.info(f"Sin datos disponibles para {title.lower()}.")
        return

    filtered = filtered.dropna(subset=[metric, "timestamp_recepcion"])
    if filtered.empty:
        st.info(f"Sin datos disponibles para {title.lower()}.")
        return

    fig = px.line(
        filtered,
        x="timestamp_recepcion",
        y=metric,
        color="zona",
        markers=True,
        title=title,
    )
    fig.update_layout(legend_title_text="Zona", margin=dict(l=20, r=20, t=60, b=20))
    st.plotly_chart(fig, use_container_width=True)


st.title("Dashboard IoT Minería – Monitoreo de Extracción de Cobre")
st.caption("Visualizacion operacional cuasi real para produccion, quimica y seguridad.")

st.sidebar.header("Filtros")
zona_options = ["todas"] + DEFAULT_ZONES
categoria_options = ["todas"] + DEFAULT_CATEGORIES
selected_zona = st.sidebar.selectbox("Zona", zona_options, index=0)
selected_categoria = st.sidebar.selectbox("Categoria", categoria_options, index=0)
limit = st.sidebar.slider("Cantidad de registros", min_value=10, max_value=500, value=120, step=10)
refresh_seconds = st.sidebar.slider("Auto-refresh (segundos)", min_value=5, max_value=60, value=10, step=5)
auto_refresh = st.sidebar.checkbox("Auto-actualizar", value=True)
manual_refresh = st.sidebar.button("Actualizar datos")

params = {"limit": limit}
if selected_zona != "todas":
    params["zona"] = selected_zona
if selected_categoria != "todas":
    params["categoria"] = selected_categoria

if manual_refresh:
    st.rerun()

try:
    health = fetch_json("/health")
    metrics = fetch_json("/api/metrics", params=params)
    readings = fetch_json("/api/readings", params=params)
    latest = fetch_json("/api/readings/latest", params={**params, "limit": 1})
    trends = fetch_json("/api/trends", params={**params, "limit": max(limit, 200)})
except requests.RequestException as exc:
    st.error(f"No fue posible conectar con el backend Flask: {exc}")
    st.stop()

st.success(
    f"Backend operativo. Estado: {health.get('status')} | MongoDB: {health.get('mongo')}"
)

col1, col2, col3, col4, col5, col6 = st.columns(6)
col1.metric("Total de lecturas", metrics.get("total_readings", 0))
col2.metric("Zonas activas", metrics.get("active_zones", 0))
col3.metric("Latencia promedio", f"{metrics.get('avg_latency_ms', 0)} ms")
col4.metric("Mensajes por minuto", metrics.get("messages_per_minute", 0))
col5.metric("Ultima lectura", metrics.get("latest_timestamp") or "Sin datos")
col6.metric("Volumen estimado", f"{metrics.get('estimated_storage_mb', 0)} MB")

trend_items = trends.get("items", [])
df = build_dataframe(trend_items)

if df.empty:
    st.info("Aun no existen lecturas almacenadas. Verifique los certificados de AWS IoT Core y espere la primera publicacion.")
else:
    left, right = st.columns(2)

    with left:
        metric_chart(
            df,
            categoria="produccion",
            metric="toneladas_extraidas_hora",
            title="Tendencia de toneladas extraidas por hora por zona",
        )
        metric_chart(
            df,
            categoria="seguridad",
            metric="vibracion_ms2",
            title="Tendencia de vibracion por zona",
        )

    with right:
        metric_chart(
            df,
            categoria="quimica",
            metric="co2_ppm",
            title="Tendencia de CO2 por zona",
        )

        latency_df = df.dropna(subset=["latencia_ms"]).groupby("zona", as_index=False)["latencia_ms"].mean()
        if latency_df.empty:
            st.info("Sin datos suficientes para latencia promedio por zona.")
        else:
            latency_df["latencia_ms"] = latency_df["latencia_ms"].round(2)
            latency_fig = px.bar(
                latency_df,
                x="zona",
                y="latencia_ms",
                color="zona",
                title="Latencia promedio por zona",
            )
            latency_fig.update_layout(showlegend=False, margin=dict(l=20, r=20, t=60, b=20))
            st.plotly_chart(latency_fig, use_container_width=True)

    category_counts = df.groupby("categoria", as_index=False).size().rename(columns={"size": "mensajes"})
    volume_fig = px.pie(
        category_counts,
        names="categoria",
        values="mensajes",
        title="Volumen de mensajes por categoria",
        hole=0.45,
    )
    st.plotly_chart(volume_fig, use_container_width=True)

st.subheader("Ultimas lecturas")
latest_items = readings.get("items", [])
latest_df = build_dataframe(latest_items)
if latest_df.empty:
    st.info("No hay lecturas para mostrar con los filtros seleccionados.")
else:
    visible_columns = [
        column
        for column in [
            "timestamp_recepcion",
            "zona",
            "categoria",
            "latencia_ms",
            "toneladas_extraidas_hora",
            "co2_ppm",
            "vibracion_ms2",
            "estado_maquinaria",
            "message_id",
        ]
        if column in latest_df.columns
    ]
    st.dataframe(latest_df[visible_columns], use_container_width=True, hide_index=True)

if latest.get("items"):
    st.caption(f"Ultimo message_id recibido: {latest['items'][0].get('message_id')}")

if auto_refresh:
    time.sleep(refresh_seconds)
    st.rerun()