# Bill of Materials (BOM)

## 1. Electronics & Power Modules

| Preview | Category | Component | Qty | Specification / Notes |
|---|---|---|---:|---|
| <img src="../Images/bom/esp32_c3.jpg" width="110" alt="ESP32-C3 Super Mini"> | **Microcontroller** | ESP32-C3 Super Mini | 1 | Native USB CDC (`GPIO 18` D-, `GPIO 19` D+) |
| <img src="../Images/bom/load_cell_20kg.jpg" width="110" alt="20kg Load Cell"> | **Load Cell** | Phaeton CZL-611N | 1 | 20 kg single-point aluminum strain gauge beam |
| <img src="../Images/bom/hx711.jpg" width="110" alt="HX711 Module"> | **ADC Amplifier** | HX711 Module | 1 | 24-bit precision load cell ADC |
| <img src="../Images/bom/lcd_16x2_i2c.jpg" width="110" alt="16x2 I2C LCD"> | **Display** | 16x2 Character LCD | 1 | HD44780 with PCF8574 I2C backpack (`0x27`) |
| <img src="../Images/bom/push_buttons.jpg" width="110" alt="Tactile Push Buttons"> | **Buttons** | Tactile Push Buttons | 3 | Mounted vertically on Veroboard (`PREV`, `SELECT`, `NEXT`) |
| <img src="../Images/bom/vero_board.jpg" width="110" alt="Veroboard / Zero PCB"> | **Prototyping PCB** | Veroboard / Zero PCB | 1 | 2.54 mm pitch perfboard (cut to size for the 3 push buttons) |
| <img src="../Images/bom/battery_21700.jpg" width="110" alt="21700 Li-Ion Battery"> | **Battery** | DMEGC INR21700-45E | 1 | 3.7 V, 4500 mAh Li-ion cell + 21700 holder |
| <img src="../Images/bom/tp4056.jpg" width="110" alt="TP4056 Protected Charger"> | **Charger / BMS** | TP4056 1 A Module | 1 | 6-pad version with DW01A + FS8205A protection |
| <img src="../Images/bom/mt3608.jpg" width="110" alt="MT3608 Boost Converter"> | **Boost Converter** | MT3608 2 A Module | 1 | Step-up DC-DC converter (tuned to `5.00 V`) |
| <img src="../Images/bom/usbc_breakout.jpg" width="110" alt="USB-C Breakout Board"> | **USB-C Connector** | USB-C Female Breakout | 1 | Pre-soldered `5.1 kOhm` CC resistors; exposes `VBUS`, `GND`, `D+`, `D-` |
| <img src="../Images/bom/toggle_switch.jpg" width="110" alt="6-Pin Toggle Switch"> | **Power Switch** | 6-Pin DPDT Toggle Switch | 1 | 3 A 250 V latching switch on `OUT+` to `VIN+` |

---

## 2. Brass Heat-Set Inserts (22 Total)

| Preview | Type | Thread & Length | Qty | Usage |
|---|---|---|---:|---|
| <img src="../Images/bom/insert_m3x3.jpg" width="110" alt="M3 x 3mm Brass Insert"> | **Brass Heat-Set Insert** | `M3 x 3 mm` | 4 | Internal mounting bosses |
| <img src="../Images/bom/insert_m3x4.jpg" width="110" alt="M3 x 4mm Brass Insert"> | **Brass Heat-Set Insert** | `M3 x 4 mm` | 10 | Case panels, LCD & PCB mounts (`4 + 4 + 2`) |
| <img src="../Images/bom/insert_m2x6.jpg" width="110" alt="M2 x 6mm Brass Insert"> | **Brass Heat-Set Insert** | `M2 x 6 mm` | 4 | Small module / breakout mounts (`2 + 2`) |
| <img src="../Images/bom/insert_m5x10.jpg" width="110" alt="M5 x 10mm Brass Insert"> | **Brass Heat-Set Insert** | `M5 x 10 mm` | 4 | Heavy-duty load cell mounting bosses |

---

## 3. Hex Screws (22 Total)

| Preview | Head Style | Thread & Length | Qty | Usage |
|---|---|---|---:|---|
| <img src="../Images/bom/screw_m5x20_button.jpg" width="110" alt="M5 x 20mm Button Head Hex Screw"> | **Button Head Hex Screw** | `M5 x 20 mm` | 4 | Fastens 20 kg load cell beam to base & platter |
| <img src="../Images/bom/screw_m3x6_button.jpg" width="110" alt="M3 x 6mm Button Head Hex Screw"> | **Button Head Hex Screw** | `M3 x 6 mm` | 6 | Internal brackets & board mounting |
| <img src="../Images/bom/screw_m3x6_csk.jpg" width="110" alt="M3 x 6mm Countersunk Hex Screw"> | **Countersunk (CSK) Hex Screw** | `M3 x 6 mm` | 2 | Flush exterior panel fastening |
| <img src="../Images/bom/screw_m3x8_csk.jpg" width="110" alt="M3 x 8mm Countersunk Hex Screw"> | **Countersunk (CSK) Hex Screw** | `M3 x 8 mm` | 6 | Flush outer shell / cover assembly |
| <img src="../Images/bom/screw_m2x5_socket.jpg" width="110" alt="M2 x 5mm Socket Head Hex Screw"> | **Socket Head Cap Hex Screw** | `M2 x 5 mm` | 4 | Small breakout / switch bracket mounting |
