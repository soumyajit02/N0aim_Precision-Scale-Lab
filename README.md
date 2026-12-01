# N0aim Precision Scale Lab

![N0aim Precision Scale Hero](Images/hero_scale.jpg)

An open-source, rechargeable **20 kg precision load cell scale** powered by an **ESP32-C3 Super Mini** and **HX711** 24-bit ADC, paired with a standalone **Python PC Telemetry & CSV Impulse Analyzer** desktop suite.

## Quick Navigation
| Resource | Description |
|---|---|
| **[YouTube Build Video](https://www.youtube.com/watch?v=YOUR_VIDEO_ID)** | Full hardware assembly, soldering, and calibration walkthrough |
| **[Assembly & Wiring Manual](Manual/ASSEMBLY_MANUAL.md)** | Pinout tables, USB-C splitter wiring, resistor dividers, and 5.00 V boost tuning |
| **[Bill of Materials (BOM)](BOM/BOM.md)** | Visual parts list with component photos, brass inserts, and hex screw counts |
| **[Editable CAD Files](CAD/)** | Original `.step` / `.f3d` source files for community modifications |
| **[Printable STLs](STLs/)** | Ready-to-slice 3D-printable enclosure parts |
| **[Firmware](Firmware/)** | PlatformIO C++ firmware for the ESP32-C3 Super Mini |
| **[PC Software & Installer](Software/)** | Python telemetry dashboard source + [Windows `.msi` Releases](../../releases) |

## Quick Start
1. **Hardware & Enclosure:** Print the parts in [`STLs/`](STLs/), gather components from [`BOM/BOM.md`](BOM/BOM.md), and follow [`Manual/ASSEMBLY_MANUAL.md`](Manual/ASSEMBLY_MANUAL.md).
2. **Flash Firmware:** Open the [`Firmware/`](Firmware/) folder in **VS Code + PlatformIO** and click **Upload**.
3. **Launch PC App:** Download `N0aim Precision Scale Lab-1.0.0-win64.msi` from **[Releases](../../releases)**, or run from source:
   ```bash
   cd Software
   pip install -r requirements.txt
   python scale_dashboard.py
   ```

## License & Commercial Royalty Terms
This project is released under a **[Non-Commercial & Commercial Royalty License](LICENSE)**.
- **Personal / DIY Builds:** Free to build, modify, and use for personal or educational purposes with attribution.
- **Commercial Sales & Kits:** Selling hardware, kits, or software derived from this project requires prior written permission and a royalty agreement.

**Commercial / Royalty & Project Inquiries:**
- **Email:** soumyajitmukherjee0201@gmail.com
- **Discord:** `N0aim #b737_max`
- **WhatsApp:** +91 8910238841
