# GeoTrace – Mobile Device Geolocation Evidence Simulator

## Project Overview

GeoTrace is a Mobile Device Forensics project designed to demonstrate the acquisition, organisation, analysis and reconstruction of timestamped geolocation evidence.

The project uses an ESP32-S3 development board and a Python-based application to demonstrate simulated location evidence processing and movement reconstruction.

## Project Category
A – Mobile Device Forensics

## Technologies Used
- ESP32-S3
- Arduino IDE
- Python 3
- GeoTrace
- GPS receiver (NEO-6M – project-listed hardware)
- SHA-256 integrity verification

## Key Features
- Serial evidence acquisition interface
- Simulated timestamped location records
- Chronological movement timeline
- GPS coordinate visualisation on a map
- Distance and elapsed-time calculations
- SHA-256 file integrity verification
- Separation of simulated and live GPS evidence

## Demonstration Results

The demonstrated simulated dataset contains:

- 6 unique location records
- 50 minutes of recorded elapsed time
- 5.234 km estimated cumulative straight-line distance
- 6 chronological location points
- Simulated evidence source

**Note:** The demonstrated location records are simulated. They should not be interpreted as actual GPS-collected movements.

## Project Structure

```text
GeoTrace-Mobile-Forensics/
│
├── Arduino/
├── GeoTrace/
├── Evidence/
├── Documentation/
├── Screenshots/
├── .gitignore
└── README.md
```

The folders will contain the corresponding project files as they are uploaded.

## Project Author

**Delna Mary Shaji**

MSc Digital Forensics and Information Security  
JAIN (Deemed-to-be University)

## Project Purpose

This project demonstrates how timestamped geolocation records can be organised, analysed and reconstructed as part of a mobile device forensic investigation.
