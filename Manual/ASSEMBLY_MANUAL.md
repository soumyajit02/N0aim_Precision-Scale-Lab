# Assembly & Wiring Manual

> **Video Walkthrough:** [Watch the full build on YouTube](https://www.youtube.com/watch?v=YOUR_VIDEO_ID)

![Wiring Diagram](../Images/wiring_diagram.png)

## 1. 3D Printing Parts & Guidelines
- **Material:** PETG or PLA+ (PETG recommended for load cell mounting stiffness).
- **Infill:** `30%-40%` Gyroid or Grid with `4` perimeters on `lower case.stl` and `upper scale.stl` to prevent flex under a 20 kg load.
- **Heat-Set Inserts:** Install the 22 brass inserts (`4x M3x3mm`, `10x M3x4mm`, `4x M2x6mm`, `4x M5x10mm`) flush using a soldering iron at `200-220 C`.

| STL File | Qty | Notes |
|---|---:|---|
| `lower case.stl` | 1 | Main base chassis housing battery, charger, and load cell mount |
| `upper scale.stl` | 1 | Top weighing platter mounted to the live end of the load cell |
| `Control Panel.stl` | 1 | Front bezel holding the 16x2 LCD and push-button assembly |
| `battery holder frame top.stl` | 1 | Retainer frame for the 21700 Li-ion cell |
| `Bottom gripper Left.stl` | 1 | Anti-slip bottom foot (left) |
| `Bottom gripper Right.stl` | 1 | Anti-slip bottom foot (right) |
| `lower key lock.stl` | 1 | Locking bracket for the lower enclosure |
| `keyboard pcb cover.stl` | 1 | Rear cover for the Veroboard tactile button PCB |
| `upper key.stl` | 1 | Button cap for `PREV` (`GPIO 3`) |
| `middle key.stl` | 1 | Button cap for `SELECT` (`GPIO 6`) |
| `bottom key.stl` | 1 | Button cap for `NEXT` (`GPIO 7`) |
| `LED status shower.stl` | 1 | Light pipe / diffuser for TP4056 charging status LEDs |

## 2. ESP32-C3 Super Mini Pinout
| Peripheral | Signal | ESP32-C3 GPIO | Connection Notes |
|---|---|---|---|
| **HX711 ADC** | `DT` | `GPIO 0` | Data output from HX711 |
| **HX711 ADC** | `SCK` | `GPIO 20` | Clock input (hardware RX pin used as digital GPIO) |
| **16x2 I2C LCD** | `SDA` | `GPIO 4` | I2C Data (`0x27`) |
| **16x2 I2C LCD** | `SCL` | `GPIO 5` | I2C Clock (`0x27`) |
| **Top Button** | `PREV` | `GPIO 3` | Mounted on Veroboard; connects `GPIO 3` to `GND` |
| **Middle Button** | `SELECT` | `GPIO 6` | Mounted on Veroboard; connects `GPIO 6` to `GND` (wakes from Light Sleep) |
| **Bottom Button** | `NEXT` | `GPIO 7` | Mounted on Veroboard; connects `GPIO 7` to `GND` |
| **Battery Monitor** | `BAT_ADC` | `GPIO 1` | Midpoint of `100 kOhm / 100 kOhm` divider across TP4056 `OUT+` / `OUT-` |
| **Charge Sense** | `CHG_SENSE` | `GPIO 10` | Midpoint of `56 kOhm` (to TP4056 `IN+`) and `100 kOhm` (to `GND`) |
| **USB-C Data** | `D-` / `D+` | `GPIO 18` / `GPIO 19` | Direct lines from USB-C breakout `D-` and `D+` |

## 3. Step-by-Step Wiring Procedure
1. **USB-C Power & Data Splitter:** The red USB-C breakout board already has `5.1 kOhm` (`512`) CC pull-down resistors installed. Wire `VBUS` and `GND` to TP4056 `IN+` and `IN-`, and wire `D-` and `D+` directly to `GPIO 18` and `GPIO 19`.
2. **Keypad Veroboard:** Cut a strip of `2.54 mm` Veroboard to match the button mounting holes, solder the 3 tactile push buttons (`PREV`, `SELECT`, `NEXT`) with a shared `GND` bus, and route the 3 signal wires to `GPIO 3`, `GPIO 6`, and `GPIO 7`.
3. **Battery & 5.00 V Boost Regulation:** Connect the 21700 holder to TP4056 `B+`/`B-`, route `OUT+` through your 6-pin DPDT toggle switch to MT3608 `VIN+`, and adjust the MT3608 potentiometer to **exactly `5.00 V`** before connecting the ESP32-C3, LCD, or HX711.
4. **Voltage Dividers:** Wire `100 kOhm` (TP4056 `OUT+` to `GPIO 1`) and `100 kOhm` (`GPIO 1` to `GND`) for battery monitoring. Wire `56 kOhm` (TP4056 `IN+` to `GPIO 10`) and `100 kOhm` (`GPIO 10` to `GND`) for charge detection.
5. **Load Cell & Calibration:** Fasten the Phaeton CZL-611N beam using the `M5 x 20 mm` button head screws, wire Red to `E+`, Black to `E-`, White to `A-`, Green to `A+`, and run the 2-step calibration from the LCD menu or PC app.

