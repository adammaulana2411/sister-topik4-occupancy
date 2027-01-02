import datetime
import json
import queue
import random
import threading
import time

import pandas as pd
import streamlit as st

try:
    from azure.eventhub import EventHubConsumerClient
    AZURE_SDK_OK = True
except ImportError:
    AZURE_SDK_OK = False

st.set_page_config(
    page_title="Dashboard OccupancyKel7",
    page_icon="🚪",
    layout="wide",
)

# ===================== STATE INIT =====================
if "data_queue" not in st.session_state:
    st.session_state.data_queue = queue.Queue()
if "history" not in st.session_state:
    st.session_state.history = []
if "listener_started" not in st.session_state:
    st.session_state.listener_started = False
if "last_conn_str" not in st.session_state:
    st.session_state.last_conn_str = ""


def parse_azure_event(partition_context, event):
    """Callback background thread untuk menerima telemetri dari IoTHUBKel7."""
    try:
        device_id = event.system_properties.get(b"iothub-connection-device-id", b"").decode("utf-8")
        raw_body = event.body_as_str(encoding="UTF-8")
        payload = json.loads(raw_body)
        record = {
            "waktu": datetime.datetime.now().strftime("%H:%M:%S"),
            "device": device_id or "OccupancyKel7",
            "occupancy": int(payload.get("occupancy", 0)),
            "relay": str(payload.get("relay", "OFF")),
            "event": str(payload.get("event", "heartbeat")),
            "uptime_s": round(int(payload.get("uptime_ms", 0)) / 1000, 1),
        }
        st.session_state.data_queue.put(record)
    except Exception:
        pass


def start_eventhub_listener(conn_str: str, consumer_group: str = "$Default"):
    def _worker():
        client = EventHubConsumerClient.from_connection_string(
            conn_str=conn_str,
            consumer_group=consumer_group,
        )
        with client:
            client.receive(on_event=parse_azure_event, starting_position="@latest")

    t = threading.Thread(target=_worker, daemon=True)
    t.start()


def generate_demo_record():
    last_occ = st.session_state.history[-1]["occupancy"] if st.session_state.history else 0
    ev = random.choices(["entry", "exit", "heartbeat"], weights=[0.4, 0.35, 0.25])[0]
    if ev == "entry":
        occ = last_occ + 1
    elif ev == "exit":
        occ = max(0, last_occ - 1)
    else:
        occ = last_occ
    return {
        "waktu": datetime.datetime.now().strftime("%H:%M:%S"),
        "device": "OccupancyKel7",
        "occupancy": occ,
        "relay": "ON" if occ > 0 else "OFF",
        "event": ev,
        "uptime_s": round((len(st.session_state.history) + 1) * 2.0, 1),
    }


# ===================== SIDEBAR KONTROL =====================
with st.sidebar:
    st.header("⚙️ Koneksi Data")
    mode = st.radio(
        "Sumber Data",
        ["Simulasi (Demo)", "Azure IoT Hub (Live)"],
        index=0,
    )

    device_filter = st.text_input("Filter Device ID", value="OccupancyKel7")
    auto_refresh = st.checkbox("Auto-refresh (2 detik)", value=True)

    if mode == "Azure IoT Hub (Live)":
        if not AZURE_SDK_OK:
            st.error("Package `azure-eventhub` belum terpasang. Jalankan: `pip install azure-eventhub`")
        conn_str = st.text_input(
            "Event Hub-compatible connection string",
            type="password",
            help="Ambil dari Portal Azure → IoTHUBKel7 → Built-in endpoints → Event Hub-compatible endpoint.",
        )
        consumer_group = st.text_input("Consumer Group", value="$Default")

        if conn_str and (not st.session_state.listener_started or st.session_state.last_conn_str != conn_str):
            if AZURE_SDK_OK:
                start_eventhub_listener(conn_str, consumer_group)
                st.session_state.listener_started = True
                st.session_state.last_conn_str = conn_str
                st.success("Listener Azure IoT Hub aktif!")

    if st.button("🗑️ Bersihkan Riwayat"):
        st.session_state.history.clear()
        st.rerun()

# ===================== AMBIL DATA TERBARU =====================
if mode == "Azure IoT Hub (Live)":
    while not st.session_state.data_queue.empty():
        rec = st.session_state.data_queue.get()
        if not device_filter or rec["device"] == device_filter:
            st.session_state.history.append(rec)
else:
    if auto_refresh or len(st.session_state.history) == 0:
        st.session_state.history.append(generate_demo_record())

# Batasi 200 titik data terakhir agar ringan
st.session_state.history = st.session_state.history[-200:]

# ===================== TAMPILAN UTAMA =====================
st.title("🚪 Monitoring Okupansi Ruangan — Kelompok 7")
st.caption("IoT Hub: `IoTHUBKel7.device.azure-devices.net` | Perangkat Utama: `OccupancyKel7`")

if not st.session_state.history:
    st.info("Menunggu data masuk dari perangkat `OccupancyKel7`...")
else:
    latest = st.session_state.history[-1]
    df = pd.DataFrame(st.session_state.history)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Jumlah Orang (Occupancy)", latest["occupancy"])
    col2.metric("Status Relay / Lampu", latest["relay"])
    col3.metric("Event Terakhir", latest["event"].upper())
    col4.metric("Uptime ESP8266", f"{latest['uptime_s']} s")

    st.divider()

    left, right = st.columns([2, 1])
    with left:
        st.subheader("📈 Grafik Riwayat Occupancy")
        chart_df = df[["waktu", "occupancy"]].set_index("waktu")
        st.line_chart(chart_df)

    with right:
        st.subheader("📊 Distribusi Event")
        ev_counts = df["event"].value_counts()
        st.bar_chart(ev_counts)

    st.subheader("📋 Log Telemetri Terbaru")
    st.dataframe(df.iloc[::-1], use_container_width=True, height=280)

# ===================== AUTO-REFRESH LOOP =====================
if auto_refresh:
    time.sleep(2)
    st.rerun()