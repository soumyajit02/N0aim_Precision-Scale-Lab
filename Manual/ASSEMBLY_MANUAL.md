# Assembly & Wiring Manual

> **Video Walkthrough:** [Watch the full build on YouTube](https://www.youtube.com/watch?v=YOUR_VIDEO_ID)

![Wiring Diagram](../Images/wiring_diagram.png)

## 1. 3D Printing Guidelines
- **Material:** PETG or PLA+ (PETG recommended for higher stiffness around the load cell mounting bosses).
- **Infill:** `30%-40%` Gyroid or Grid with `4` perimeters on the load cell base and weighing platter so the frame does not flex under a 20 kg load.

## 2. ESP32-C3 Super Mini Pinout
| Peripheral | Signal | ESP32-C3 GPIO | Connection Notes |
|---|---|---|---|
| **HX711 ADC** | `DT` | `GPIO 0` | Data output from HX711 |
| **HX711 ADC** | `SCK` | `GPIO 20` | Clock input (hardware RX pin used as digital GPIO) |
| **16x2 I2C LCD** | `SDA` | `GPIO 4` | I2C Data (`0x27`) |
| **16x2 I2C LCD** | `SCL` | `GPIO 5` | I2C Clock (`0x27`) |
| **Top Button** | `PREV` | `GPIO 3` | Connect between `GPIO 3` and `GND` |
| **Middle Button** | `SELECT` | `GPIO 6` | Connect between `GPIO 6` and `GND` (wakes from Light Sleep) |
| **Bottom Button** | `NEXT` | `GPIO 7` | Connect between `GPIO 7` and `GND` |
| **Battery Monitor** | `BAT_ADC` | `GPIO 1` | Midpoint of `100 kOhm / 100 kOhm` divider across TP4056 `OUT+` / `OUT-` |
| **Charge Sense** | `CHG_SENSE` | `GPIO 10` | Midpoint of `56 kOhm` (to TP4056 `IN+`) and `100 kOhm` (to `GND`) |
| **USB-C Data** | `D-` / `D+` | `GPIO 18` / `GPIO 19` | Direct lines from USB-C breakout `D-` and `D+` |

## 3. Step-by-Step Wiring Procedure
1. **USB-C Power & Data Splitter:** Solder one `5.1 kOhm` resistor from `CC1` to `GND` and another from `CC2` to `GND`. Wire `VBUS`/`GND` to TP4056 `IN+`/`IN-`, and `D-`/`D+` to `GPIO 18`/`GPIO 19`.
2. **Battery & 5.00 V Boost Regulation:** Connect the 21700 holder to TP4056 `B+`/`B-`, route `OUT+` through your power switch to MT3608 `VIN+`, and adjust the MT3608 potentiometer to **exactly `5.00 V`** before connecting the ESP32-C3, LCD, or HX711.
3. **Voltage Dividers:** Wire `100 kOhm` (TP4056 `OUT+` to `GPIO 1`) and `100 kOhm` (`GPIO 1` to `GND`) for battery monitoring. Wire `56 kOhm` (TP4056 `IN+` to `GPIO 10`) and `100 kOhm` (`GPIO 10` to `GND`) for charge detection.
4. **Load Cell & Calibration:** Fasten the Phaeton CZL-611N beam with rigid spacers, wire Red to `E+`, Black to `E-`, White to `A-`, Green to `A+`, and run the 2-step calibration from the LCD menu or PC app.
