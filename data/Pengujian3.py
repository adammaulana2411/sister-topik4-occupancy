import argparse
import base64
import datetime
import hashlib
import hmac
import socket
import ssl
import time
import urllib.parse
from typing import Dict, Any, List

import paho.mqtt.client as mqtt


def timestamp_utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_sas_token(hub_host: str, device_id: str, primary_key_b64: str, ttl_sec: int = 300) -> str:
    sr = urllib.parse.quote(f"{hub_host}/devices/{device_id}", safe="")
    se = int(time.time()) + ttl_sec
    to_sign = f"{sr}\n{se}".encode("utf-8")
    sig_raw = hmac.new(base64.b64decode(primary_key_b64), to_sign, hashlib.sha256).digest()
    sig = urllib.parse.quote(base64.b64encode(sig_raw).decode("utf-8"), safe="")
    return f"SharedAccessSignature sr={sr}&sig={sig}&se={se}"


def test_plaintext_port_1883(hub_host: str, timeout_sec: int = 5) -> Dict[str, Any]:
    outcome: Dict[str, Any] = {
        "case_id": "SEC3-A",
        "description": "Penolakan koneksi MQTT plaintext pada port 1883",
        "timestamp": timestamp_utc(),
    }
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout_sec)
    try:
        sock.connect((hub_host, 1883))
        outcome["detail"] = "Port 1883 menerima koneksi TCP (perlu inspeksi lanjut)"
        outcome["passed"] = False
    except (socket.timeout, ConnectionRefusedError, OSError) as exc:
        outcome["detail"] = f"Koneksi port 1883 ditolak/diblokir: {type(exc).__name__} ({exc})"
        outcome["passed"] = True
    finally:
        sock.close()
    return outcome


def test_tls_handshake_and_cert(hub_host: str, port: int = 8883, timeout_sec: int = 8) -> Dict[str, Any]:
    outcome: Dict[str, Any] = {
        "case_id": "SEC3-B",
        "description": "Validasi sertifikat TLS & cipher suite pada port 8883",
        "timestamp": timestamp_utc(),
    }
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED

    try:
        with socket.create_connection((hub_host, port), timeout=timeout_sec) as raw_sock:
            with ctx.wrap_socket(raw_sock, server_hostname=hub_host) as tls_sock:
                cert = tls_sock.getpeercert()
                cipher = tls_sock.cipher()
                tls_ver = tls_sock.version()
                not_after = cert.get("notAfter", "N/A")
                subject = dict(x[0] for x in cert.get("subject", ()))
                cn = subject.get("commonName", "N/A")

                outcome["detail"] = (
                    f"TLS valid | versi={tls_ver} | cipher={cipher[0]} ({cipher[2]} bit) "
                    f"| CN={cn} | kedaluwarsa_sertifikat={not_after}"
                )
                outcome["passed"] = tls_ver in ("TLSv1.2", "TLSv1.3")
    except Exception as exc:
        outcome["detail"] = f"Handshake TLS gagal: {type(exc).__name__}: {exc}"
        outcome["passed"] = False
    return outcome


def test_mismatched_client_id(
    hub_host: str,
    auth_device: str,
    fake_client_id: str,
    device_key_b64: str,
    port: int = 8883,
    timeout_sec: int = 10,
) -> Dict[str, Any]:
    outcome: Dict[str, Any] = {
        "case_id": "SEC3-C",
        "description": f"Ketidakcocokan client_id ({fake_client_id} vs {auth_device})",
        "timestamp": timestamp_utc(),
    }
    sas = create_sas_token(hub_host, auth_device, device_key_b64, ttl_sec=300)
    username = f"{hub_host}/{auth_device}/?api-version=2021-04-12"
    observed = {"connect_rc": None, "done": False}

    def on_connect(client, userdata, flags, reason_code, properties=None):
        observed["connect_rc"] = str(reason_code)
        observed["done"] = True
        client.disconnect()

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=fake_client_id,
        protocol=mqtt.MQTTv311,
    )
    client.username_pw_set(username=username, password=sas)
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLSv1_2)
    client.on_connect = on_connect

    try:
        client.connect(hub_host, port=port, keepalive=20)
        client.loop_start()
        deadline = time.time() + timeout_sec
        while time.time() < deadline and not observed["done"]:
            time.sleep(0.2)
    except Exception as exc:
        outcome["detail"] = f"Koneksi ditolak/error: {type(exc).__name__}: {exc}"
        outcome["passed"] = True
        return outcome
    finally:
        client.loop_stop()
        try:
            client.disconnect()
        except Exception:
            pass

    rc = observed["connect_rc"]
    outcome["detail"] = f"Broker merespons connect rc={rc}"
    outcome["passed"] = rc not in (None, "0", "Success")
    return outcome


def write_summary(results: List[Dict[str, Any]], log_file: str) -> None:
    lines = [f"=== LAPORAN PENGUJIAN KEAMANAN 3 (TRANSPORT & CLIENT ID) | {timestamp_utc()} ==="]
    for item in results:
        label = "LULUS (AMAN)" if item["passed"] else "PERLU CEK"
        lines.append(f"\n[{item['case_id']}] {item['description']}")
        lines.append(f"  Waktu  : {item['timestamp']}")
        lines.append(f"  Status : {label}")
        lines.append(f"  Detail : {item['detail']}")

    output = "\n".join(lines) + "\n"
    print(output)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(output + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pengujian Keamanan 3 - Transport TLS & Integritas Client ID")
    parser.add_argument("--hostname", default="IoTHUBKel7.device.azure-devices.net")
    parser.add_argument("--device-id", default="occupancykel8")
    parser.add_argument(
        "--device-key",
        default="e52qBfUen3AOiEDongOke/iX1d7hNk04kONFQfWj10s=",
        help="Primary key (base64) perangkat uji",
    )
    parser.add_argument("--fake-client-id", default="PerangkatPalsu99")
    parser.add_argument("--log-file", default="hasil_uji_keamanan_3.log")
    args = parser.parse_args()

    results = [
        test_plaintext_port_1883(args.hostname),
        test_tls_handshake_and_cert(args.hostname),
        test_mismatched_client_id(
            hub_host=args.hostname,
            auth_device=args.device_id,
            fake_client_id=args.fake_client_id,
            device_key_b64=args.device_key,
        ),
    ]
    write_summary(results, args.log_file)


if __name__ == "__main__":
    main()