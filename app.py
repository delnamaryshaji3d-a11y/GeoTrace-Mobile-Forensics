"""GeoTrace — Mobile Device Geolocation Evidence Simulator (Streamlit Workstation)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

import folium
import pandas as pd
import streamlit as st

from evidence_utils import (
    analyze_movement,
    compute_sha256_bytes,
    deduplicate_simulated_records,
    export_records_to_csv_bytes,
    filter_records_by_source,
    format_sha256_file_content,
    load_records_from_csv_file,
    normalize_timestamp_utc,
    prepare_analysis_records,
    verify_sha256_bytes,
)
from serial_reader import DEFAULT_BAUDRATE, DEFAULT_PORT, SerialEvidenceReader, list_available_ports

BASE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = BASE_DIR / "evidence"
SAMPLE_CSV_PATH = EVIDENCE_DIR / "sample_location_evidence.csv"
SAMPLE_SHA_PATH = EVIDENCE_DIR / "sample_location_evidence.sha256"
MODIFIED_CSV_PATH = EVIDENCE_DIR / "modified_sample_evidence.csv"

st.set_page_config(
    page_title="GeoTrace — Geolocation Evidence Simulator",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def inject_academic_styles() -> None:
    """Apply restrained light-themed forensic workstation styling."""
    st.markdown(
        """
        <style>
            .stApp {
                background-color: #ffffff;
                color: #1b2430;
                font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif;
            }
            .block-container {
                max-width: 1180px;
                padding-top: 1.5rem;
                padding-bottom: 2.5rem;
            }
            .geotrace-header {
                border-bottom: 2px solid #1f4e79;
                padding-bottom: 0.75rem;
                margin-bottom: 1.25rem;
            }
            .geotrace-title {
                font-size: 1.75rem;
                font-weight: 700;
                color: #16324f;
                margin: 0;
                line-height: 1.25;
            }
            .geotrace-subtitle {
                font-size: 0.92rem;
                color: #4a5568;
                margin-top: 0.35rem;
                margin-bottom: 0;
            }
            .section-heading {
                font-size: 1.2rem;
                font-weight: 600;
                color: #16324f;
                border-bottom: 1px solid #d8e0ea;
                padding-bottom: 0.3rem;
                margin-top: 1.6rem;
                margin-bottom: 0.85rem;
            }
            .status-strip {
                background-color: #f7f9fc;
                border: 1px solid #d8e0ea;
                border-radius: 4px;
                padding: 0.75rem 1rem;
                margin-top: 0.6rem;
                margin-bottom: 0.8rem;
            }
            .status-label {
                font-size: 0.75rem;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                color: #5a6778;
                margin-bottom: 0.15rem;
            }
            .status-value {
                font-size: 0.95rem;
                font-weight: 600;
                color: #1b2430;
            }
            .status-ok { color: #1e6f43; }
            .status-warn { color: #8a5300; }
            .status-err { color: #a61c1c; }
            .verdict-match {
                background-color: #edf7f1;
                border: 1px solid #1e6f43;
                color: #14532d;
                padding: 0.75rem 1rem;
                border-radius: 4px;
                font-weight: 600;
            }
            .verdict-mismatch {
                background-color: #fdf2f2;
                border: 1px solid #a61c1c;
                color: #7f1d1d;
                padding: 0.75rem 1rem;
                border-radius: 4px;
                font-weight: 600;
            }
            .forensic-note {
                background-color: #f7f9fc;
                border-left: 3px solid #1f4e79;
                padding: 0.65rem 0.9rem;
                font-size: 0.9rem;
                color: #2d3748;
                margin-top: 0.6rem;
                margin-bottom: 0.6rem;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def init_session_state() -> None:
    if "serial_reader" not in st.session_state:
        st.session_state["serial_reader"] = SerialEvidenceReader()
    if "dataset_origin" not in st.session_state:
        st.session_state["dataset_origin"] = "NONE"  # NONE | HARDWARE_SERIAL | LOCAL_SAMPLE
    if "sample_records" not in st.session_state:
        st.session_state["sample_records"] = []
    if "sample_load_errors" not in st.session_state:
        st.session_state["sample_load_errors"] = []
    if "ui_notice" not in st.session_state:
        st.session_state["ui_notice"] = None
    if "ui_error" not in st.session_state:
        st.session_state["ui_error"] = None
    if "last_reader_version" not in st.session_state:
        st.session_state["last_reader_version"] = -1
    if "show_tamper_demo" not in st.session_state:
        st.session_state["show_tamper_demo"] = False


def get_active_records(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Return records for the currently active session origin without mixing origins."""
    origin = st.session_state["dataset_origin"]
    if origin == "LOCAL_SAMPLE":
        return list(st.session_state["sample_records"])
    if origin == "HARDWARE_SERIAL":
        return list(snapshot["records"])
    return []


def build_records_dataframe(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Create a formatted DataFrame matching the required Evidence Dataset columns."""
    rows = [
        {
            "Record ID": rec["id"],
            "Timestamp": rec["timestamp"],
            "Latitude": f"{rec['latitude']:.6f}",
            "Longitude": f"{rec['longitude']:.6f}",
            "Location": rec["location"],
            "Source": rec["source"],
        }
        for rec in records
    ]
    return pd.DataFrame(
        rows,
        columns=["Record ID", "Timestamp", "Latitude", "Longitude", "Location", "Source"],
    )


def build_route_map(ordered_records: list[dict[str, Any]]) -> folium.Map:
    """Build an interactive light-themed Folium map with route polyline and markers."""
    lats = [r["latitude"] for r in ordered_records]
    lons = [r["longitude"] for r in ordered_records]
    center = [sum(lats) / len(lats), sum(lons) / len(lons)]

    route_map = folium.Map(
        location=center,
        zoom_start=14,
        tiles="OpenStreetMap",
        control_scale=True,
    )

    coordinates = [(r["latitude"], r["longitude"]) for r in ordered_records]
    if len(coordinates) >= 2:
        folium.PolyLine(
            locations=coordinates,
            color="#1f4e79",
            weight=3.5,
            opacity=0.85,
            tooltip="Chronological straight-line route estimate",
        ).add_to(route_map)

    total = len(ordered_records)
    for idx, rec in enumerate(ordered_records, start=1):
        role = "Start" if idx == 1 else ("End" if idx == total else f"Point {idx}")
        marker_color = "#1e6f43" if idx == 1 else ("#a61c1c" if idx == total else "#1f4e79")
        popup_html = (
            f"<div style='font-family:Segoe UI,sans-serif;font-size:12px;min-width:190px;'>"
            f"<strong>{html.escape(role)}: {html.escape(rec['location'])}</strong><br/>"
            f"Record ID: {rec['id']}<br/>"
            f"Timestamp: {html.escape(rec['timestamp'])}<br/>"
            f"Latitude: {rec['latitude']:.6f}<br/>"
            f"Longitude: {rec['longitude']:.6f}<br/>"
            f"Source: {html.escape(rec['source'])}"
            f"</div>"
        )
        tooltip_text = f"{idx}. {rec['location']} ({role}) — {rec['timestamp']}"

        folium.CircleMarker(
            location=[rec["latitude"], rec["longitude"]],
            radius=8 if idx in (1, total) else 6,
            color=marker_color,
            fill=True,
            fill_color=marker_color,
            fill_opacity=0.9,
            popup=folium.Popup(popup_html, max_width=280),
            tooltip=tooltip_text,
        ).add_to(route_map)

    if len(coordinates) >= 2:
        min_lat, max_lat = min(lats), max(lats)
        min_lon, max_lon = min(lons), max(lons)
        if abs(max_lat - min_lat) > 1e-6 or abs(max_lon - min_lon) > 1e-6:
            route_map.fit_bounds([[min_lat, min_lon], [max_lat, max_lon]], padding=(30, 30))

    return route_map


@st.fragment(run_every=2)
def live_capture_poller() -> None:
    """Poll the background serial reader while capture is active and trigger refresh on updates."""
    reader: SerialEvidenceReader = st.session_state["serial_reader"]
    snapshot = reader.get_snapshot()
    if snapshot["version"] != st.session_state["last_reader_version"]:
        st.rerun()


def render_section_a(reader: SerialEvidenceReader, snapshot: dict[str, Any]) -> None:
    st.markdown('<div class="section-heading">A. Evidence Acquisition</div>', unsafe_allow_html=True)

    detected_ports = list_available_ports()
    port_devices = [p["device"] for p in detected_ports]
    port_labels = {
        p["device"]: f"{p['device']} — {p['description']}" for p in detected_ports
    }

    manual_option = "Manual COM Port Entry"
    options = port_devices + [manual_option]
    default_index = port_devices.index(DEFAULT_PORT) if DEFAULT_PORT in port_devices else 0

    col_port, col_manual, col_baud, col_refresh = st.columns([2.4, 1.4, 1.1, 1.0])
    with col_port:
        selected_option = st.selectbox(
            "COM Port",
            options=options,
            index=default_index,
            format_func=lambda item: port_labels.get(item, item),
            disabled=snapshot["is_running"],
        )
    with col_manual:
        manual_port = st.text_input(
            "Manual Port",
            value=DEFAULT_PORT,
            disabled=snapshot["is_running"] or selected_option != manual_option,
            help="Used when Manual COM Port Entry is selected or when no port is auto-detected.",
        )
    with col_baud:
        st.text_input(
            "Baud Rate",
            value=str(DEFAULT_BAUDRATE),
            disabled=True,
            help="Configured ESP32-S3 firmware baud rate (115200).",
        )
    with col_refresh:
        st.markdown("<div style='height:1.72rem;'></div>", unsafe_allow_html=True)
        if st.button("Refresh Ports", width="stretch", disabled=snapshot["is_running"]):
            st.rerun()

    target_port = manual_port.strip() if selected_option == manual_option else selected_option

    btn_col1, btn_col2, btn_col3, btn_col4 = st.columns(4)
    with btn_col1:
        if st.button(
            "Start Capture",
            type="primary",
            width="stretch",
            disabled=snapshot["is_running"],
        ):
            st.session_state["ui_error"] = None
            st.session_state["ui_notice"] = None
            st.session_state["sample_records"] = []
            st.session_state["sample_load_errors"] = []
            ok, msg = reader.start(target_port, DEFAULT_BAUDRATE)
            if ok:
                st.session_state["dataset_origin"] = "HARDWARE_SERIAL"
                st.session_state["ui_notice"] = msg
            else:
                st.session_state["ui_error"] = msg
            st.rerun()

    with btn_col2:
        if st.button(
            "Stop Capture",
            width="stretch",
            disabled=not snapshot["is_running"],
        ):
            reader.stop()
            st.session_state["ui_notice"] = "Serial capture stopped and COM port released."
            st.session_state["ui_error"] = None
            st.rerun()

    with btn_col3:
        if st.button("Clear Session", width="stretch"):
            reader.clear_session()
            st.session_state["sample_records"] = []
            st.session_state["sample_load_errors"] = []
            if not reader.is_running:
                st.session_state["dataset_origin"] = "NONE"
            st.session_state["ui_notice"] = "Session evidence records cleared."
            st.session_state["ui_error"] = None
            st.rerun()

    with btn_col4:
        if st.button("Load Sample Dataset", width="stretch"):
            if reader.is_running:
                reader.stop()
            reader.clear_session()
            if not SAMPLE_CSV_PATH.exists():
                st.session_state["ui_error"] = f"Sample file not found: {SAMPLE_CSV_PATH}"
            else:
                records, errors = load_records_from_csv_file(SAMPLE_CSV_PATH)
                st.session_state["sample_records"] = records
                st.session_state["sample_load_errors"] = errors
                st.session_state["dataset_origin"] = "LOCAL_SAMPLE"
                st.session_state["ui_error"] = None
                st.session_state["ui_notice"] = (
                    f"Loaded {len(records)} simulated records locally from "
                    "evidence/sample_location_evidence.csv (offline demonstration, not acquired from hardware)."
                )
            st.rerun()

    if st.session_state["ui_error"]:
        st.error(st.session_state["ui_error"])
    if snapshot["last_error"]:
        st.error(snapshot["last_error"])
    if st.session_state["ui_notice"]:
        st.info(st.session_state["ui_notice"])

    origin = st.session_state["dataset_origin"]
    if origin == "LOCAL_SAMPLE":
        st.warning(
            "Offline Demonstration Dataset: The active records are SIMULATED and loaded locally "
            "from `evidence/sample_location_evidence.csv`. They were NOT acquired from the ESP32-S3 hardware."
        )

    conn_text = (
        f"Connected ({snapshot['port']} @ {snapshot['baudrate']})"
        if snapshot["connected"]
        else "Disconnected"
    )
    conn_cls = "status-ok" if snapshot["connected"] else "status-warn"

    if origin == "LOCAL_SAMPLE":
        mode_text = "OFFLINE SAMPLE (SIMULATED)"
        gps_status_text = "N/A (Offline File)"
        sat_text = "N/A"
    else:
        mode_text = snapshot["hardware_mode"]
        gps_status_text = snapshot["gps_status"]
        if snapshot["satellites"] is not None:
            sat_text = str(snapshot["satellites"])
            if snapshot["gps_chars"] is not None:
                sat_text += f" (chars: {snapshot['gps_chars']})"
        else:
            sat_text = "N/A"

    active_records = get_active_records(snapshot)
    sim_count = len(filter_records_by_source(active_records, "SIMULATED"))
    live_count = len(filter_records_by_source(active_records, "LIVE_GPS"))

    st.markdown(
        f"""
        <div class="status-strip">
            <div style="display:grid;grid-template-columns:repeat(5, minmax(0, 1fr));gap:0.75rem;">
                <div>
                    <div class="status-label">Connection Status</div>
                    <div class="status-value {conn_cls}">{html.escape(conn_text)}</div>
                </div>
                <div>
                    <div class="status-label">Hardware Mode</div>
                    <div class="status-value">{html.escape(mode_text)}</div>
                </div>
                <div>
                    <div class="status-label">GPS / Device Status</div>
                    <div class="status-value">{html.escape(gps_status_text)}</div>
                </div>
                <div>
                    <div class="status-label">Satellites</div>
                    <div class="status-value">{html.escape(sat_text)}</div>
                </div>
                <div>
                    <div class="status-label">Valid Records / Rejected</div>
                    <div class="status-value">{len(active_records)} ({sim_count} sim, {live_count} live) / {snapshot['malformed_count']}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if origin == "HARDWARE_SERIAL" and snapshot["records"]:
        recent = snapshot["records"][-5:]
        st.caption(f"Most recent incoming valid evidence records (showing latest {len(recent)} of {len(snapshot['records'])}):")
        st.dataframe(build_records_dataframe(recent), width="stretch", hide_index=True)

    if snapshot["status_log"]:
        with st.expander(f"Hardware Status Messages ({len(snapshot['status_log'])})", expanded=False):
            st.dataframe(pd.DataFrame(snapshot["status_log"]), width="stretch", hide_index=True)

    if not detected_ports:
        st.caption(
            "No active COM ports were detected. Connect the ESP32-S3 via USB and click Refresh Ports, "
            "or use Load Sample Dataset for offline demonstration."
        )


def render_section_b(active_records: list[dict[str, Any]]) -> None:
    st.markdown('<div class="section-heading">B. Evidence Dataset</div>', unsafe_allow_html=True)

    origin = st.session_state["dataset_origin"]
    if not active_records:
        st.info("No evidence records loaded yet. Start hardware capture or click Load Sample Dataset.")
        return

    origin_label = (
        "Locally loaded simulated sample dataset (not acquired from hardware)"
        if origin == "LOCAL_SAMPLE"
        else "Acquired from ESP32-S3 serial interface"
    )
    deduped_all = deduplicate_simulated_records(active_records)
    removed_dupes = len(active_records) - len(deduped_all)

    st.caption(
        f"Origin: {origin_label}. Valid records in session: {len(active_records)} "
        f"(unique after simulated-cycle deduplication: {len(deduped_all)})."
    )
    if removed_dupes > 0:
        st.caption(
            f"Note: {removed_dupes} repeated simulated record(s) with identical timestamp, coordinates, "
            "and source are present in raw capture and are automatically deduplicated during analysis."
        )

    df = build_records_dataframe(active_records)
    st.dataframe(df, width="stretch", hide_index=True)

    csv_bytes = export_records_to_csv_bytes(active_records)
    export_name = (
        "geotrace_sample_evidence.csv"
        if origin == "LOCAL_SAMPLE"
        else "geotrace_acquired_evidence.csv"
    )
    st.download_button(
        label="Export Session Evidence CSV",
        data=csv_bytes,
        file_name=export_name,
        mime="text/csv",
    )


def render_section_c_and_d(active_records: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    st.markdown('<div class="section-heading">C. Movement Reconstruction</div>', unsafe_allow_html=True)

    sim_raw = filter_records_by_source(active_records, "SIMULATED")
    live_raw = filter_records_by_source(active_records, "LIVE_GPS")

    source_choice = st.radio(
        "Select Evidence Source for Reconstruction and Analysis (simulated and live GPS routes are strictly separated):",
        options=["SIMULATED", "LIVE_GPS"],
        format_func=lambda s: (
            f"Simulated Evidence (SIMULATED) — {len(prepare_analysis_records(active_records, 'SIMULATED'))} unique record(s)"
            if s == "SIMULATED"
            else f"Live GPS Evidence (LIVE_GPS) — {len(live_raw)} record(s)"
        ),
        horizontal=True,
    )

    analysis = analyze_movement(active_records, source_choice)
    ordered = analysis["ordered_records"]

    if source_choice == "SIMULATED" and len(sim_raw) > len(ordered):
        st.caption(
            f"Deduplicated {len(sim_raw) - len(ordered)} repeated simulated record(s) using "
            "timestamp, coordinates, and source (ignoring repeating cycle Record IDs)."
        )

    if not ordered:
        if source_choice == "LIVE_GPS":
            st.info(
                "No live GPS evidence records are available in the current session. "
                "GeoTrace never substitutes simulated records when live GPS fixes are absent."
            )
        else:
            st.info("No simulated evidence records are available in the current session.")
    else:
        first_rec = ordered[0]
        last_rec = ordered[-1]
        col_start, col_end = st.columns(2)
        with col_start:
            st.markdown(
                f"**Start Location:** {first_rec['location']} "
                f"(`{first_rec['latitude']:.6f}, {first_rec['longitude']:.6f}`)  \n"
                f"**Start Timestamp:** `{first_rec['timestamp']}`"
            )
        with col_end:
            st.markdown(
                f"**End Location:** {last_rec['location']} "
                f"(`{last_rec['latitude']:.6f}, {last_rec['longitude']:.6f}`)  \n"
                f"**End Timestamp:** `{last_rec['timestamp']}`"
            )

        route_map = build_route_map(ordered)
        st.iframe(route_map._repr_html_(), height=430)

        st.markdown("**Chronological Movement Timeline**")
        timeline_rows = []
        for idx, rec in enumerate(ordered, start=1):
            utc_str = normalize_timestamp_utc(rec["timestamp"]).strftime("%Y-%m-%d %H:%M:%S UTC")
            timeline_rows.append(
                {
                    "Order": idx,
                    "Record ID": rec["id"],
                    "Original Timestamp": rec["timestamp"],
                    "UTC Normalized": utc_str,
                    "Location": rec["location"],
                    "Latitude": f"{rec['latitude']:.6f}",
                    "Longitude": f"{rec['longitude']:.6f}",
                    "Source": rec["source"],
                }
            )
        st.dataframe(pd.DataFrame(timeline_rows), width="stretch", hide_index=True)

    st.markdown('<div class="section-heading">D. Basic Forensic Analysis</div>', unsafe_allow_html=True)

    if analysis["record_count"] == 0:
        st.info(analysis["interpretation"])
        return source_choice, analysis

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Unique Location Records", analysis["record_count"])
    m2.metric("Total Elapsed Time", analysis["total_elapsed_formatted"])
    m3.metric("Estimated Distance (km)", f"{analysis['cumulative_distance_km']:.3f} km")
    m4.metric("Estimated Distance (m)", f"{analysis['cumulative_distance_m']:.1f} m")

    t1, t2 = st.columns(2)
    with t1:
        st.markdown(f"**First Recorded Timestamp:** `{analysis['first_timestamp']}`")
    with t2:
        st.markdown(f"**Last Recorded Timestamp:** `{analysis['last_timestamp']}`")

    if analysis["segments"]:
        st.markdown("**Consecutive Interval Breakdown (Haversine Straight-Line Estimates)**")
        seg_rows = [
            {
                "Interval": seg["segment"],
                "From": seg["from_location"],
                "To": seg["to_location"],
                "From Timestamp": seg["from_timestamp"],
                "To Timestamp": seg["to_timestamp"],
                "Elapsed Time": seg["elapsed_formatted"],
                "Distance (km)": f"{seg['distance_km']:.3f}",
                "Distance (m)": f"{seg['distance_m']:.1f}",
            }
            for seg in analysis["segments"]
        ]
        st.dataframe(pd.DataFrame(seg_rows), width="stretch", hide_index=True)

    st.markdown("**Automated Forensic Interpretation**")
    st.markdown(
        f'<div class="forensic-note">{html.escape(analysis["interpretation"])}</div>',
        unsafe_allow_html=True,
    )

    st.caption(
        "Methodological Limitations: (1) Haversine distances are straight-line great-circle estimates "
        "between recorded points, not confirmed road distances or verified travel routes. "
        "(2) Geolocation evidence indicates approximate device position only and cannot alone "
        "establish the identity of the person carrying the device."
    )

    return source_choice, analysis


def render_section_e(source_choice: str, analysis: dict[str, Any]) -> None:
    st.markdown(
        '<div class="section-heading">E. Evidence Integrity Verification (SHA-256)</div>',
        unsafe_allow_html=True,
    )

    ordered = analysis["ordered_records"]
    col_export, col_verify = st.columns(2, gap="large")

    with col_export:
        st.markdown("**1. Export Selected Evidence & Generate SHA-256 Digest**")
        if not ordered:
            st.info(
                f"No {source_choice} records are available to export and hash. "
                "Select a populated source or load the sample dataset."
            )
        else:
            csv_bytes = export_records_to_csv_bytes(ordered)
            digest = compute_sha256_bytes(csv_bytes)
            csv_filename = f"geotrace_{source_choice.lower()}_evidence.csv"
            sha_filename = f"geotrace_{source_choice.lower()}_evidence.sha256"
            sha_text = format_sha256_file_content(digest, csv_filename)

            st.caption(
                f"Selected evidence: {len(ordered)} unique {source_choice} record(s), "
                f"{len(csv_bytes)} bytes."
            )
            st.markdown("SHA-256 Hash of Exact Exported CSV Bytes:")
            st.code(digest, language="text")

            dl1, dl2 = st.columns(2)
            with dl1:
                st.download_button(
                    label="Download Evidence CSV",
                    data=csv_bytes,
                    file_name=csv_filename,
                    mime="text/csv",
                    width="stretch",
                )
            with dl2:
                st.download_button(
                    label="Download SHA-256 (.txt/.sha256)",
                    data=sha_text.encode("utf-8"),
                    file_name=sha_filename,
                    mime="text/plain",
                    width="stretch",
                )

    with col_verify:
        st.markdown("**2. Verify Uploaded CSV File Against Expected SHA-256 Hash**")
        uploaded_csv = st.file_uploader(
            "Upload CSV Evidence File",
            type=["csv"],
            key="integrity_csv_upload",
        )
        expected_hash_input = st.text_input(
            "Original Expected SHA-256 Hash",
            placeholder="Enter 64-character SHA-256 hex digest (or paste .sha256 line)",
            key="expected_sha256_input",
        )

        if uploaded_csv is not None and expected_hash_input.strip():
            file_bytes = uploaded_csv.getvalue()
            try:
                result = verify_sha256_bytes(file_bytes, expected_hash_input)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.markdown("Recalculated SHA-256:")
                st.code(result["actual_hash"], language="text")
                st.markdown("Expected SHA-256:")
                st.code(result["expected_hash"], language="text")
                if result["match"]:
                    st.markdown(
                        '<div class="verdict-match">VERIFICATION RESULT: MATCH — '
                        'The uploaded file is byte-for-byte identical to the originally hashed file.</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        '<div class="verdict-mismatch">VERIFICATION RESULT: MISMATCH — '
                        'The uploaded file differs from the originally hashed file (possible modification or corruption).</div>',
                        unsafe_allow_html=True,
                    )
        elif uploaded_csv is not None:
            file_bytes = uploaded_csv.getvalue()
            st.caption("Uploaded file SHA-256 (enter expected hash above to compare):")
            st.code(compute_sha256_bytes(file_bytes), language="text")

    st.markdown(
        '<div class="forensic-note">'
        "<strong>Forensic Interpretation of Hash Verification:</strong> A matching SHA-256 digest "
        "demonstrates bit-for-bit consistency with the original hashed CSV file. It does "
        "<strong>not</strong> prove the authenticity, accuracy, or unspoofed origin of the underlying "
        "location measurements prior to hashing."
        "</div>",
        unsafe_allow_html=True,
    )

    st.markdown("**3. Non-Destructive Tampering Demonstration (Sample Evidence)**")
    st.caption(
        "Compares the untouched original file (`evidence/sample_location_evidence.csv`) and a "
        "separate modified copy (`evidence/modified_sample_evidence.csv`) against the original "
        "reference digest (`evidence/sample_location_evidence.sha256`). Original evidence is never overwritten."
    )

    if st.button("Run Tampering Demonstration"):
        st.session_state["show_tamper_demo"] = True

    if st.session_state["show_tamper_demo"]:
        if not (SAMPLE_CSV_PATH.exists() and SAMPLE_SHA_PATH.exists() and MODIFIED_CSV_PATH.exists()):
            st.error("One or more sample evidence files are missing in the evidence/ directory.")
        else:
            ref_hash_text = SAMPLE_SHA_PATH.read_text(encoding="utf-8").strip()
            orig_bytes = SAMPLE_CSV_PATH.read_bytes()
            mod_bytes = MODIFIED_CSV_PATH.read_bytes()

            orig_check = verify_sha256_bytes(orig_bytes, ref_hash_text)
            mod_check = verify_sha256_bytes(mod_bytes, ref_hash_text)

            demo_df = pd.DataFrame(
                [
                    {
                        "Evidence File": "evidence/sample_location_evidence.csv (Original)",
                        "Recalculated SHA-256": orig_check["actual_hash"],
                        "Expected Reference SHA-256": orig_check["expected_hash"],
                        "Result": "MATCH" if orig_check["match"] else "MISMATCH",
                    },
                    {
                        "Evidence File": "evidence/modified_sample_evidence.csv (Modified Copy)",
                        "Recalculated SHA-256": mod_check["actual_hash"],
                        "Expected Reference SHA-256": mod_check["expected_hash"],
                        "Result": "MATCH" if mod_check["match"] else "MISMATCH",
                    },
                ]
            )
            st.dataframe(demo_df, width="stretch", hide_index=True)

            orig_lines = orig_bytes.decode("utf-8").splitlines()
            mod_lines = mod_bytes.decode("utf-8").splitlines()
            diffs = []
            for idx, (o_line, m_line) in enumerate(zip(orig_lines, mod_lines), start=1):
                if o_line != m_line:
                    diffs.append(
                        {"CSV Line": idx, "Original Row": o_line, "Modified Copy Row": m_line}
                    )
            if diffs:
                st.caption("Exact difference detected between original evidence and modified copy:")
                st.dataframe(pd.DataFrame(diffs), width="stretch", hide_index=True)


def main() -> None:
    inject_academic_styles()
    init_session_state()

    reader: SerialEvidenceReader = st.session_state["serial_reader"]
    snapshot = reader.get_snapshot()
    st.session_state["last_reader_version"] = snapshot["version"]

    st.markdown(
        """
        <div class="geotrace-header">
            <h1 class="geotrace-title">GeoTrace — Mobile Device Geolocation Evidence Simulator</h1>
            <p class="geotrace-subtitle">
                Delna Mary Shaji (26MSDFR007) &nbsp;|&nbsp;
                MSc Digital Forensics and Information Security &nbsp;|&nbsp;
                JAIN (Deemed-to-be University)
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if snapshot["is_running"]:
        live_capture_poller()

    active_records = get_active_records(snapshot)

    render_section_a(reader, snapshot)
    render_section_b(active_records)
    source_choice, analysis = render_section_c_and_d(active_records)
    render_section_e(source_choice, analysis)


if __name__ == "__main__":
    main()
