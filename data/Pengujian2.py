import argparse
import base64
import datetime
import hashlib
import hmac
import json
import ssl
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import List

import paho.mqtt.client as mqtt


@dataclass
class CaseResult:
    case_id: str
    description: str
    connect_rc: str = "N/A"
    publish_status: str = "SKIPPED"
    disconnected_rc: str = "N/A"
    passed_security_check: bool = False
    logs: List[str] = field(default_factory=list)


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_sas_token(hub_host: str, device_id: str, primary_key_b64: str, offset_seconds: int) -> str:
    uri = urllib.parse.quote(f"{hub_host}/devices/{device_id}", safe="")
    expiry = int(time.time()) + offset_seconds
    raw_string = f"{uri}\n{expiry}".encode("utf-8")
    key_bytes = base64.b64decode(primary_key_b64)
    digest = hmac.new(key_bytes, raw_string, hashlib.sha256).digest()
    signature = urllib.parse.quote(base64.b64encode(digest).decode("utf-8"), safe="")
    return f"SharedAccessSignature sr={uri}&sig={signature}&se={expiry}"


class AzureSecurityCaseRunner:
    def __init__(self, hub_host: str, port: int = 8883, timeout_sec: int = 10):
        self.hub_host = hub_host
        self.port = port
        self.timeout_sec = timeout_sec

    def execute(
        self,
        case_id: str,
        description: str,
        auth_device: str,
        target_topic_device: str,
        sas_token: str,
        expect_connect_denied: bool,
    ) -> CaseResult:
        result = CaseResult(case_id=case_id, description=description)
        username = f"{self.hub_host}/{auth_device}/?api-version=2021-04-12"
        topic = f"devices/{target_topic_device}/messages/events/"
        payload = json.dumps({
            "occupancy": 99,
            "relay": "ON",
            "event": "security_probe",
            "case_id": case_id,
            "sent_at": now_iso(),
        })

        state = {"done": False, "connected": False}

        def handle_connect(client, userdata, flags, reason_code, properties=None):
            rc_str = str(reason_code)
            result.connect_rc = rc_str
            result.logs.append(f"[{now_iso()}] CONNECT rc={rc_str}")
            if reason_code == 0:
                state["connected"] = True
                info = client.publish(topic, payload=payload, qos=1)
                result.publish_status = f"ATTEMPTED(mid={info.mid}, rc={info.rc})"
                result.logs.append(f"[{now_iso()}] PUBLISH target={topic} mid={info.mid} rc={info.rc}")
            else:
                result.publish_status = "BLOCKED_ON_CONNECT"
                state["done"] = True
                client.disconnect()

        def handle_publish(client, userdata, mid, reason_code=None, properties=None):
            result.publish_status = f"PUBACK(mid={mid}, rc={reason_code})"
            result.logs.append(f"[{now_iso()}] PUBACK mid={mid} rc={reason_code}")

        def handle_disconnect(client, userdata, disconnect_flags, reason_code, properties=None):
            result.disconnected_rc = str(reason_code)
            result.logs.append(f"[{now_iso()}] DISCONNECT rc={reason_code}")
            state["done"] = True

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=auth_device,
            protocol=mqtt.MQTTv311,
        )
        client.username_pw_set(username=username, password=sas_token)
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLSv1_2)
        client.on_connect = handle_connect
        client.on_publish = handle_publish
        client.on_disconnect = handle_disconnect

        try:
            client.connect(self.hub_host, self.port, keepalive=20)
            client.loop_start()
            deadline = time.time() + self.timeout_sec
            while time.time() < deadline and not state["done"]:
                time.sleep(0.2)
        except Exception as exc:
            result.logs.append(f"[{now_iso()}] EXCEPTION {type(exc).__name__}: {exc}")
        finally:
            client.loop_stop()
            try:
                client.disconnect()
            except Exception:
                pass

        if expect_connect_denied:
            result.passed_security_check = (result.connect_rc not in ("0", "Success", "N/A"))
        else:
            result.passed_security_check = (
                state["connected"]
                and result.disconnected_rc != "N/A"
                and not result.publish_status.startswith("PUBACK")
            )

        return result


def save_and_print_report(results: List[CaseResult], log_file: str) -> None:
    lines = []
    header = f"=== LAPORAN PENGUJIAN KEAMANAN 2 (ACL & AUTH) | {now_iso()} ==="
    lines.append(header)
    for r in results:
        status = "AMAN (DITOLAK)" if r.passed_security_check else "PERLU CEK"
        lines.append(f"\n[{r.case_id}] {r.description}")
        lines.append(f"  Status Proteksi : {status}")
        lines.append(f"  Connect RC      : {r.connect_rc}")
        lines.append(f"  Publish Status  : {r.publish_status}")
        lines.append(f"  Disconnect RC   : {r.disconnected_rc}")
        for entry in r.logs:
            lines.append(f"    {entry}")

    report_text = "\n".join(lines) + "\n"
    print(report_text)
    with open(log_file, "a", encoding="utf-8") as fp:
        fp.write(report_text + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pengujian Keamanan 2 - Autentikasi & ACL Azure IoT Hub")
    parser.add_argument("--hostname", default="IoTHUBKel7.device.azure-devices.net")
    parser.add_argument("--legit-device", default="OccupancyKel7")
    parser.add_argument("--rogue-device", default="occupancykel8")
    parser.add_argument(
        "--rogue-key",
        default="e52qBfUen3AOiEDongOke/iX1d7hNk04kONFQfWj10s=",
        help="Primary key (base64) perangkat occupancykel8",
    )
    parser.add_argument("--log-file", default="hasil_uji_keamanan_2.log")
    args = parser.parse_args()

    runner = AzureSecurityCaseRunner(hub_host=args.hostname)
    results: List[CaseResult] = []

    # 1. Token kedaluwarsa untuk occupancykel8
    tok_expired = generate_sas_token(args.hostname, args.rogue_device, args.rogue_key, offset_seconds=-120)
    results.append(
        runner.execute(
            case_id="SEC2-A",
            description="Koneksi menggunakan SAS token kedaluwarsa",
            auth_device=args.rogue_device,
            target_topic_device=args.rogue_device,
            sas_token=tok_expired,
            expect_connect_denied=True,
        )
    )

    # 2. Pemalsuan signature lintas resource (sr=OccupancyKel7, key=occupancykel8)
    tok_forged = generate_sas_token(args.hostname, args.legit_device, args.rogue_key, offset_seconds=300)
    results.append(
        runner.execute(
            case_id="SEC2-B",
            description="SAS token lintas perangkat (signature tidak cocok)",
            auth_device=args.rogue_device,
            target_topic_device=args.legit_device,
            sas_token=tok_forged,
            expect_connect_denied=True,
        )
    )

    # 3. Isolasi ACL topik (login sah sebagai occupancykel8 -> publish ke OccupancyKel7)
    tok_valid_rogue = generate_sas_token(args.hostname, args.rogue_device, args.rogue_key, offset_seconds=300)
    results.append(
        runner.execute(
            case_id="SEC2-C",
            description="Isolasi ACL topik (login sah mencoba tulis ke topik perangkat lain)",
            auth_device=args.rogue_device,
            target_topic_device=args.legit_device,
            sas_token=tok_valid_rogue,
            expect_connect_denied=False,
        )
    )

    save_and_print_report(results, args.log_file)


if __name__ == "__main__":
    main()