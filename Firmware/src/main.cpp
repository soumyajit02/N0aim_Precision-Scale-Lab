#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Preferences.h>
#include <esp_sleep.h>
#include <driver/gpio.h>
#include "HX711.h"

// --- Hardware Pins (ESP32-C3 Super Mini) ---
#define HX711_DT_PIN     0
#define HX711_SCK_PIN    20  // RX pin (free digital GPIO)
#define BAT_ADC_PIN      1   // 100k / 100k divider from TP4056 OUT+ to OUT-
#define BTN_PREV_PIN     3   // Top Button
#define I2C_SDA_PIN      4
#define I2C_SCL_PIN      5
#define BTN_SEL_PIN      6   // Middle Button (Also wakes from Light Sleep)
#define BTN_NEXT_PIN     7   // Bottom Button
#define CHG_SENSE_PIN    10  // 56k (top) / 100k (bottom) divider from TP4056 IN+ to OUT-

// --- User Customization ---
#define WELCOME_USER     "USER"  // Max 12 chars, will be truncated if longer
const float GRAVITY_G = 9.80665f; // m/s^2

// --- Power & Sleep Tuning ---
const float BAT_DIVIDER_RATIO        = 2.011f;  // Calibrated against multimeter (4.122V)
const float BAT_EMPTY_V              = 3.20f;   // 0% & software low-battery cutoff
const float BAT_FULL_V               = 4.18f;   // 100% battery voltage
const float BAT_CHG_FULL_V           = 4.16f;   // Threshold to display FULL while on charger
const float CHG_VOLT_OFFSET          = 0.04f;   // Peak CC charging voltage lift (tapers to 0V at 4.18V)
const unsigned long CHG_ANIM_MS      = 10000;   // 10 seconds charging animation before sleep
const unsigned long MIN_SLEEP_SEC    = 10;      // Minimum active auto-sleep timeout (seconds)
const unsigned long MAX_SLEEP_SEC    = 3600;    // Maximum auto-sleep timeout (1 hour)

unsigned long autoSleepSec           = 120;     // Default 120s (0 = OFF / Never Sleep)
long tempSleepSec                    = 120;

HX711 scale;
LiquidCrystal_I2C lcd(0x27, 16, 2);
Preferences prefs;

// --- Custom LCD Bitmaps for Skull Animation (Slots 1 & 2) ---
const byte skullClosed[8] = {
  0b01110,
  0b11111,
  0b10101,
  0b11011,
  0b01110,
  0b01110,
  0b01010,
  0b00000
};

const byte skullOpen[8] = {
  0b01110,
  0b11111,
  0b10101,
  0b11011,
  0b01110,
  0b00000,
  0b01110,
  0b01010
};

// --- Custom LCD Bitmaps for Power Status (Slots 3-6) ---
const byte iconBatLow[8] = {
  0b01110,
  0b11011,
  0b10001,
  0b10001,
  0b10001,
  0b10001,
  0b11111,
  0b11111
};

const byte iconBatMid[8] = {
  0b01110,
  0b11011,
  0b10001,
  0b10001,
  0b11111,
  0b11111,
  0b11111,
  0b11111
};

const byte iconBatFull[8] = {
  0b01110,
  0b11111,
  0b11111,
  0b11111,
  0b11111,
  0b11111,
  0b11111,
  0b11111
};

const byte iconBolt[8] = {
  0b00010,
  0b00100,
  0b01000,
  0b11111,
  0b00010,
  0b00100,
  0b01000,
  0b00000
};

// --- Power Telemetry & Filter State ---
enum PowerMode {
  PWR_USB_DIRECT,
  PWR_BATTERY,
  PWR_CHARGING,
  PWR_FULL
};

PowerMode cachedPowerMode     = PWR_BATTERY;
float cachedPinVolts          = 0.00f;
float cachedBatVolts          = 3.80f;
bool  batFilterInit           = false;
float filteredBatVolts        = 0.00f;
float lastLockedPctVolts      = 0.00f;
int cachedBatPct              = 50;
unsigned long lastPowerReadMs = 0;
unsigned long lowBatStartMs   = 0;
unsigned long lastActivityMs  = 0;
unsigned long chgAnimStartMs  = 0;
float lastStableGrams         = 0.0f;

// --- Weight Adaptive Smoothing & Hysteresis State ---
bool  weightFilterInit        = false;
float smoothedGrams           = 0.0f;
float lockedGrams             = 0.0f;

// --- Hardware LCD State Machine ---
enum ScaleState {
  STATE_WEIGHING,
  STATE_MENU,
  STATE_UNIT_MENU,
  STATE_WEIGHT_UNIT_SELECT,
  STATE_FORCE_UNIT_SELECT,
  STATE_ACCURACY_SELECT,
  STATE_CAL_ZERO,
  STATE_CAL_SPAN,
  STATE_FACTORY_RESET,
  STATE_SLEEP_TIME_SELECT,
  STATE_CHARGING_ANIM
};
ScaleState currentState = STATE_WEIGHING;

// --- PC Serial CLI State Machine ---
enum PcSerialState {
  PC_STATE_MAIN,
  PC_STATE_WEIGHT_SUBMENU,
  PC_STATE_FORCE_SUBMENU,
  PC_STATE_ACCURACY_SUBMENU,
  PC_STATE_SLEEP_SUBMENU,
  PC_STATE_RESET_CONFIRM
};
PcSerialState pcState = PC_STATE_MAIN;

// --- Main Menu (8 Options) ---
const int TOTAL_MENU_ITEMS = 8;
const char* menuList[TOTAL_MENU_ITEMS] = {
  "1. Tare / Zero",
  "2. Change Unit",
  "3. Accuracy",
  "4. Calibrate",
  "5. Fact. Reset",
  "6. Sleep Timer",
  "7. Sleep Now",
  "8. Exit Menu"
};
int menuIndex = 0;
unsigned long menuLastInteraction = 0;
const unsigned long MENU_TIMEOUT_MS = 15000;

// --- Unit Submenu ---
const int TOTAL_UNIT_MENU_ITEMS = 3;
const char* unitMenuList[TOTAL_UNIT_MENU_ITEMS] = {
  "1. Weight Unit",
  "2. Force Unit",
  "3. Back"
};
int unitMenuIndex = 0;

// --- Weight Units ---
enum WeightUnit { UNIT_G = 0, UNIT_KG = 1, UNIT_LB = 2, UNIT_OZ = 3 };
WeightUnit activeWeightUnit = UNIT_KG;
const int TOTAL_WEIGHT_UNITS = 4;
const char* weightUnitNames[TOTAL_WEIGHT_UNITS] = {
  "Grams (g)",
  "Kilograms (kg)",
  "Pounds (lb)",
  "Ounces (oz)"
};
int tempWeightIndex = 0;

// --- Force Units ---
enum ForceUnit { FORCE_N = 0, FORCE_KGF = 1, FORCE_LBF = 2 };
ForceUnit activeForceUnit = FORCE_N;
const int TOTAL_FORCE_UNITS = 3;
const char* forceUnitNames[TOTAL_FORCE_UNITS] = {
  "Newtons (N)",
  "Kg-force (kgf)",
  "Pound-force (lbf)"
};
int tempForceIndex = 0;

// --- Decimal / Accuracy Definitions ---
struct ResolutionOption {
  const char* label;
  float stepGrams;
  uint8_t decimals;
};

const ResolutionOption RES_KG[] = {
  { "0.2 kg",   200.0f, 1 },
  { "0.1 kg",   100.0f, 1 },
  { "0.02 kg",   20.0f, 2 },
  { "0.01 kg",   10.0f, 2 },
  { "0.005 kg",   5.0f, 3 },
  { "0.002 kg",   2.0f, 3 },
  { "0.001 kg",   1.0f, 3 }
};
const int TOTAL_RES_KG = sizeof(RES_KG) / sizeof(RES_KG[0]);

const ResolutionOption RES_G[] = {
  { "100 g",    100.0f, 0 },
  { "50 g",      50.0f, 0 },
  { "20 g",      20.0f, 0 },
  { "10 g",      10.0f, 0 },
  { "5 g",        5.0f, 0 },
  { "2 g",        2.0f, 0 },
  { "1 g",        1.0f, 0 }
};
const int TOTAL_RES_G = sizeof(RES_G) / sizeof(RES_G[0]);

const ResolutionOption RES_LB[] = {
  { "0.2 lb",    90.718f, 1 },
  { "0.1 lb",    45.359f, 1 },
  { "0.02 lb",    9.072f, 2 },
  { "0.01 lb",    4.536f, 2 },
  { "0.005 lb",   2.268f, 3 }
};
const int TOTAL_RES_LB = sizeof(RES_LB) / sizeof(RES_LB[0]);

const ResolutionOption RES_OZ[] = {
  { "2.0 oz",    56.699f, 1 },
  { "1.0 oz",    28.350f, 1 },
  { "0.5 oz",    14.175f, 1 },
  { "0.2 oz",     5.670f, 1 },
  { "0.1 oz",     2.835f, 1 }
};
const int TOTAL_RES_OZ = sizeof(RES_OZ) / sizeof(RES_OZ[0]);

int unitAccuracyIdx[4] = { 6, 6, 4, 4 }; // Default to 1g / 0.001kg
int tempAccuracyIdx = 0;

float calibrationFactor = 106.62f;
long knownWeightGrams = 100;
bool pcLoggingActive    = false;
bool pcLabLoggingActive = false;

// Serial Buffer
String serialRxBuffer = "";

// --- Button Handler ---
struct Button {
  uint8_t pin;
  bool lastRawState;
  bool stableState;
  unsigned long lastDebounceTime;
};

Button btnPrev = { BTN_PREV_PIN, HIGH, HIGH, 0 };
Button btnSel  = { BTN_SEL_PIN,  HIGH, HIGH, 0 };
Button btnNext = { BTN_NEXT_PIN, HIGH, HIGH, 0 };
const unsigned long DEBOUNCE_DELAY = 40;

bool checkPressed(Button &btn) {
  bool currentRaw = digitalRead(btn.pin);
  bool triggered = false;

  if (currentRaw != btn.lastRawState) {
    btn.lastDebounceTime = millis();
    btn.lastRawState = currentRaw;
  }

  if ((millis() - btn.lastDebounceTime) > DEBOUNCE_DELAY) {
    if (btn.stableState == HIGH && currentRaw == LOW) {
      triggered = true;
    }
    btn.stableState = currentRaw;
  }
  return triggered;
}

void printLcd(uint8_t row, const String &str) {
  char buffer[17];
  snprintf(buffer, sizeof(buffer), "%-16s", str.substring(0, 16).c_str());
  lcd.setCursor(0, row);
  lcd.print(buffer);
}

void loadPowerIcons() {
  lcd.createChar(3, (uint8_t*)iconBatLow);
  lcd.createChar(4, (uint8_t*)iconBatMid);
  lcd.createChar(5, (uint8_t*)iconBatFull);
  lcd.createChar(6, (uint8_t*)iconBolt);
}

unsigned long sanitizeSleepSec(long s) {
  if (s <= 0) return 0; // 0 = OFF / Disabled
  if (s < (long)MIN_SLEEP_SEC) return MIN_SLEEP_SEC;
  if (s > (long)MAX_SLEEP_SEC) return MAX_SLEEP_SEC;
  return (unsigned long)s;
}

// ============================================================
// POWER TELEMETRY, 21700 CURVE & LIGHT SLEEP ENGINE
// ============================================================
float readBatteryVoltage() {
  uint32_t mvSum = 0;
  for (int i = 0; i < 16; i++) {
    mvSum += analogReadMilliVolts(BAT_ADC_PIN);
    delayMicroseconds(200);
  }
  cachedPinVolts = (mvSum / 16.0f) / 1000.0f;
  return cachedPinVolts * BAT_DIVIDER_RATIO;
}

int computeBatteryPercent(float v) {
  static const float volts[] = { 3.20f, 3.40f, 3.55f, 3.65f, 3.72f, 3.80f, 3.90f, 4.00f, 4.10f, 4.18f };
  static const int   pcts[]  = {     0,     8,    18,    30,    45,    58,    71,    82,    92,   100 };
  const int N = sizeof(volts) / sizeof(volts[0]);

  if (v <= volts[0])     return 0;
  if (v >= volts[N - 1]) return 100;

  for (int i = 0; i < N - 1; i++) {
    if (v >= volts[i] && v <= volts[i + 1]) {
      float t = (v - volts[i]) / (volts[i + 1] - volts[i]);
      return (int)round(pcts[i] + t * (pcts[i + 1] - pcts[i]));
    }
  }
  return 100;
}

float getDynamicChgOffset(float v) {
  if (v <= 3.95f) return CHG_VOLT_OFFSET;
  if (v >= BAT_FULL_V) return 0.0f;
  float ratio = (BAT_FULL_V - v) / (BAT_FULL_V - 3.95f);
  return CHG_VOLT_OFFSET * ratio;
}

const char* getPowerModeName(PowerMode m) {
  if (m == PWR_USB_DIRECT) return "USB Direct (Battery Isolated)";
  if (m == PWR_CHARGING)   return "Charging";
  if (m == PWR_FULL)       return "Charge Complete (Full)";
  return "Battery";
}

void updatePowerStatus() {
  float rawVolts = readBatteryVoltage();
  bool usbToCharger = (digitalRead(CHG_SENSE_PIN) == HIGH);

  if (rawVolts < 1.0f || (rawVolts > 4.40f && !usbToCharger)) {
    cachedPowerMode = PWR_USB_DIRECT;
    cachedBatVolts  = rawVolts;
    cachedBatPct    = 0;
    lowBatStartMs   = 0;
    batFilterInit   = false;
    return;
  }

  if (!batFilterInit) {
    filteredBatVolts   = rawVolts;
    float pctVolts     = usbToCharger ? (filteredBatVolts - getDynamicChgOffset(filteredBatVolts)) : filteredBatVolts;
    lastLockedPctVolts = pctVolts;
    cachedBatPct       = computeBatteryPercent(pctVolts);
    batFilterInit      = true;
  } else {
    filteredBatVolts = (filteredBatVolts * 0.85f) + (rawVolts * 0.15f);
    float pctVolts   = usbToCharger ? (filteredBatVolts - getDynamicChgOffset(filteredBatVolts)) : filteredBatVolts;

    if (abs(pctVolts - lastLockedPctVolts) >= 0.018f) {
      lastLockedPctVolts = pctVolts;
      cachedBatPct       = computeBatteryPercent(pctVolts);
    }
  }

  cachedBatVolts = filteredBatVolts;

  if (usbToCharger) {
    cachedPowerMode = (cachedBatVolts >= BAT_CHG_FULL_V) ? PWR_FULL : PWR_CHARGING;
    lowBatStartMs   = 0;
  } else {
    cachedPowerMode = PWR_BATTERY;
  }
}

void enterSleepMode(bool allowUsbWake) {
  Serial.println("SYS_SLEEP");
  Serial.flush();
  delay(50);

  lcd.noBacklight();
  lcd.noDisplay();
  scale.power_down();

  while (digitalRead(BTN_SEL_PIN) == LOW) {
    delay(20);
  }
  delay(50);

  gpio_wakeup_enable((gpio_num_t)BTN_SEL_PIN, GPIO_INTR_LOW_LEVEL);
  if (allowUsbWake && digitalRead(CHG_SENSE_PIN) == LOW) {
    gpio_wakeup_enable((gpio_num_t)CHG_SENSE_PIN, GPIO_INTR_HIGH_LEVEL);
  } else {
    gpio_wakeup_disable((gpio_num_t)CHG_SENSE_PIN);
  }
  esp_sleep_enable_gpio_wakeup();

  esp_light_sleep_start();

  gpio_wakeup_disable((gpio_num_t)BTN_SEL_PIN);
  gpio_wakeup_disable((gpio_num_t)CHG_SENSE_PIN);

  bool wokeBySel = (digitalRead(BTN_SEL_PIN) == LOW);
  bool wokeByUsb = (!wokeBySel && digitalRead(CHG_SENSE_PIN) == HIGH);

  scale.power_up();
  lcd.display();
  lcd.backlight();
  loadPowerIcons();

  while (digitalRead(BTN_SEL_PIN) == LOW) {
    delay(20);
  }
  btnPrev.lastRawState = HIGH; btnPrev.stableState = HIGH; btnPrev.lastDebounceTime = millis();
  btnSel.lastRawState  = HIGH; btnSel.stableState  = HIGH; btnSel.lastDebounceTime  = millis();
  btnNext.lastRawState = HIGH; btnNext.stableState = HIGH; btnNext.lastDebounceTime = millis();

  lastActivityMs   = millis();
  lowBatStartMs    = 0;
  batFilterInit    = false;
  weightFilterInit = false;
  updatePowerStatus();

  if (wokeByUsb && cachedPowerMode != PWR_USB_DIRECT) {
    chgAnimStartMs = millis();
    currentState = STATE_CHARGING_ANIM;
  } else {
    currentState = STATE_WEIGHING;
  }
}

int getTotalResOptions(WeightUnit u) {
  if (u == UNIT_KG) return TOTAL_RES_KG;
  if (u == UNIT_LB) return TOTAL_RES_LB;
  if (u == UNIT_OZ) return TOTAL_RES_OZ;
  return TOTAL_RES_G;
}

ResolutionOption getResOption(WeightUnit u, int idx) {
  int total = getTotalResOptions(u);
  if (idx < 0 || idx >= total) idx = 0;

  if (u == UNIT_KG) return RES_KG[idx];
  if (u == UNIT_LB) return RES_LB[idx];
  if (u == UNIT_OZ) return RES_OZ[idx];
  return RES_G[idx];
}

void sanitizeIndices() {
  if (activeWeightUnit < 0 || activeWeightUnit >= TOTAL_WEIGHT_UNITS) activeWeightUnit = UNIT_KG;
  if (activeForceUnit  < 0 || activeForceUnit  >= TOTAL_FORCE_UNITS)  activeForceUnit  = FORCE_N;

  if (unitAccuracyIdx[UNIT_G]  < 0 || unitAccuracyIdx[UNIT_G]  >= TOTAL_RES_G)  unitAccuracyIdx[UNIT_G]  = TOTAL_RES_G - 1;
  if (unitAccuracyIdx[UNIT_KG] < 0 || unitAccuracyIdx[UNIT_KG] >= TOTAL_RES_KG) unitAccuracyIdx[UNIT_KG] = TOTAL_RES_KG - 1;
  if (unitAccuracyIdx[UNIT_LB] < 0 || unitAccuracyIdx[UNIT_LB] >= TOTAL_RES_LB) unitAccuracyIdx[UNIT_LB] = TOTAL_RES_LB - 1;
  if (unitAccuracyIdx[UNIT_OZ] < 0 || unitAccuracyIdx[UNIT_OZ] >= TOTAL_RES_OZ) unitAccuracyIdx[UNIT_OZ] = TOTAL_RES_OZ - 1;

  autoSleepSec = sanitizeSleepSec((long)autoSleepSec);
}

void saveConfig() {
  sanitizeIndices();
  prefs.begin("scale_v2", false);
  prefs.putFloat("c_fac",  calibrationFactor);
  prefs.putInt("w_unit",   (int)activeWeightUnit);
  prefs.putInt("f_unit",   (int)activeForceUnit);
  prefs.putInt("acc_g",    unitAccuracyIdx[UNIT_G]);
  prefs.putInt("acc_kg",   unitAccuracyIdx[UNIT_KG]);
  prefs.putInt("acc_lb",   unitAccuracyIdx[UNIT_LB]);
  prefs.putInt("acc_oz",   unitAccuracyIdx[UNIT_OZ]);
  prefs.putULong("slp_sec", autoSleepSec);
  prefs.end();
}

void loadConfig() {
  prefs.begin("scale_v2", true);
  calibrationFactor = prefs.getFloat("c_fac", 106.62f);
  activeWeightUnit  = (WeightUnit)prefs.getInt("w_unit", UNIT_KG);
  activeForceUnit   = (ForceUnit)prefs.getInt("f_unit", FORCE_N);

  unitAccuracyIdx[UNIT_G]  = prefs.getInt("acc_g",  6);
  unitAccuracyIdx[UNIT_KG] = prefs.getInt("acc_kg", 6);
  unitAccuracyIdx[UNIT_LB] = prefs.getInt("acc_lb", 4);
  unitAccuracyIdx[UNIT_OZ] = prefs.getInt("acc_oz", 4);
  autoSleepSec             = prefs.getULong("slp_sec", 120);
  prefs.end();

  sanitizeIndices();
}

// ============================================================
// ANIMATED BOOT SEQUENCE (LOCKED)
// ============================================================
void runBootSequence() {
  lcd.createChar(1, (uint8_t*)skullClosed);
  lcd.createChar(2, (uint8_t*)skullOpen);

  lcd.clear();

  String l0 = "WeightScale V1";
  String l1 = "Made By N0aim ";

  lcd.setCursor(0, 0); lcd.print("|"); lcd.setCursor(15, 0); lcd.print("|");
  lcd.setCursor(0, 1); lcd.print("|"); lcd.setCursor(15, 1); lcd.print("|");

  for (int i = 0; i < l0.length(); i++) {
    lcd.setCursor(i + 1, 0);
    lcd.print(l0[i]);
    delay(60);
  }

  for (int i = 0; i < l1.length(); i++) {
    lcd.setCursor(i + 1, 1);
    lcd.print(l1[i]);
    delay(60);
  }

  for (int b = 0; b < 3; b++) {
    lcd.setCursor(14, 1);
    lcd.print("_");
    delay(250);
    lcd.setCursor(14, 1);
    lcd.print(" ");
    delay(250);
  }

  lcd.clear();

  lcd.setCursor(0, 0); lcd.print("||"); lcd.setCursor(14, 0); lcd.print("||");
  lcd.setCursor(0, 1); lcd.print("||"); lcd.setCursor(14, 1); lcd.print("||");

  String w1 = "WELCOME";
  String w2 = String(WELCOME_USER).substring(0, 12);

  int t0 = (12 - w1.length()) / 2;
  int t1 = (12 - w2.length()) / 2;

  for (int step = 0; step <= 10; step++) {
    int curr0 = -(int)w1.length() + (t0 + (int)w1.length()) * step / 10;
    int curr1 = 12 - (12 - t1) * step / 10;

    String topStr = "";
    for (int i = 0; i < 12; i++) {
      if (i >= curr0 && i < curr0 + (int)w1.length()) topStr += w1[i - curr0];
      else topStr += " ";
    }
    lcd.setCursor(2, 0); lcd.print(topStr);

    String botStr = "";
    for (int i = 0; i < 12; i++) {
      if (i >= curr1 && i < curr1 + (int)w2.length()) botStr += w2[i - curr1];
      else botStr += " ";
    }
    lcd.setCursor(2, 1); lcd.print(botStr);

    delay(100);
  }

  delay(800);

  for (int c = 2; c <= 13; c++) {
    lcd.setCursor(c, 0);
    lcd.write((c % 2 == 0) ? byte(1) : byte(2));
    if (c > 2) {
      lcd.setCursor(c - 1, 0);
      lcd.print("-");
    }
    delay(150);
  }
  lcd.setCursor(13, 0); lcd.print("-");

  for (int c = 13; c >= 2; c--) {
    lcd.setCursor(c, 1);
    lcd.write((c % 2 == 0) ? byte(1) : byte(2));
    if (c < 13) {
      lcd.setCursor(c + 1, 1);
      lcd.print("-");
    }
    delay(150);
  }
  lcd.setCursor(2, 1); lcd.print("-");

  delay(400);
  lcd.clear();
}

// ============================================================
// PC SERIAL DASHBOARDS & SUBMENUS
// ============================================================
void printSerialMainMenu() {
  sanitizeIndices();
  ResolutionOption opt = getResOption(activeWeightUnit, unitAccuracyIdx[activeWeightUnit]);

  Serial.println("");
  Serial.println("===================================================");
  Serial.println("          WEIGHT SCALE V1 - PC DASHBOARD           ");
  Serial.println("===================================================");
  Serial.println(" [1] TARE / ZERO SCALE");
  Serial.printf( " [2] WEIGHT UNITS         (Current: %s)\n", weightUnitNames[activeWeightUnit]);
  Serial.printf( " [3] FORCE UNITS          (Current: %s)\n", forceUnitNames[activeForceUnit]);
  Serial.printf( " [4] ACCURACY / STEP      (Current: %s)\n", opt.label);
  Serial.println(" [5] START TELEMETRY      (Type 'X' + Enter to stop)");
  Serial.println(" [6] CALIBRATE ZERO       (Unloaded scale reference)");
  Serial.println(" [7] CALIBRATE SPAN       (Usage: CAL <grams>, e.g. CAL 500.00)");
  Serial.println(" [8] FACTORY RESET        (Wipe all saved settings)");
  if (autoSleepSec == 0) {
    Serial.println(" [9] SLEEP TIMER          (Current: OFF)");
  } else {
    Serial.printf( " [9] SLEEP TIMER          (Current: %lu s)\n", autoSleepSec);
  }
  Serial.println(" [S] SYSTEM STATUS        (ADC, Weight, Force & Battery)");
  Serial.println(" [M] SHOW THIS MENU");
  Serial.println("---------------------------------------------------");
  Serial.println(" Direct Lab Cmds: LAB | SET_CAL <val> | SET_SLEEP <sec>");
  Serial.println("===================================================");
  Serial.println("Type an option and press Enter: ");
}

void printPcWeightSubmenu() {
  Serial.println("");
  Serial.println("===================================================");
  Serial.println("                SELECT WEIGHT UNIT                 ");
  Serial.println("===================================================");
  for (int i = 0; i < TOTAL_WEIGHT_UNITS; i++) {
    Serial.printf(" [%d] %s%s\n", i + 1, weightUnitNames[i], (activeWeightUnit == i) ? "  <-- Active" : "");
  }
  Serial.println(" [B] BACK / RETURN TO MAIN MENU");
  Serial.println("===================================================");
  Serial.print("Enter choice: ");
}

void printPcForceSubmenu() {
  Serial.println("");
  Serial.println("===================================================");
  Serial.println("                 SELECT FORCE UNIT                 ");
  Serial.println("===================================================");
  for (int i = 0; i < TOTAL_FORCE_UNITS; i++) {
    Serial.printf(" [%d] %s%s\n", i + 1, forceUnitNames[i], (activeForceUnit == i) ? "  <-- Active" : "");
  }
  Serial.println(" [B] BACK / RETURN TO MAIN MENU");
  Serial.println("===================================================");
  Serial.print("Enter choice: ");
}

void printPcAccuracySubmenu() {
  sanitizeIndices();
  int totalOpts = getTotalResOptions(activeWeightUnit);
  int activeIdx = unitAccuracyIdx[activeWeightUnit];
  const char* uTag = (activeWeightUnit == UNIT_KG) ? "kg" :
                     (activeWeightUnit == UNIT_LB) ? "lb" :
                     (activeWeightUnit == UNIT_OZ) ? "oz" : "g";

  Serial.println("");
  Serial.println("===================================================");
  Serial.printf( "         SELECT ACCURACY / STEP SIZE (%s)          \n", uTag);
  Serial.println("===================================================");
  for (int i = 0; i < totalOpts; i++) {
    ResolutionOption opt = getResOption(activeWeightUnit, i);
    Serial.printf(" [%d] %s%s\n", i + 1, opt.label, (activeIdx == i) ? "  <-- Active" : "");
  }
  Serial.println(" [B] BACK / RETURN TO MAIN MENU");
  Serial.println("===================================================");
  Serial.print("Enter choice: ");
}

void printPcSleepSubmenu() {
  Serial.println("");
  Serial.println("===================================================");
  Serial.println("               CONFIGURE SLEEP TIMER               ");
  Serial.println("===================================================");
  if (autoSleepSec == 0) {
    Serial.println(" Current Timeout: OFF (Never Auto-Sleep)");
  } else {
    Serial.printf( " Current Timeout: %lu seconds\n", autoSleepSec);
  }
  Serial.printf(" Enter seconds (%lu-%lu), 0 for OFF, or 'B' to go back:\n", MIN_SLEEP_SEC, MAX_SLEEP_SEC);
  Serial.println("===================================================");
  Serial.print("Enter seconds: ");
}

// ============================================================
// SYSTEM STATUS: RAW ADC, WEIGHT, FORCE, SLEEP & BATTERY
// ============================================================
void printSystemStatus() {
  sanitizeIndices();
  updatePowerStatus();
  ResolutionOption opt = getResOption(activeWeightUnit, unitAccuracyIdx[activeWeightUnit]);

  Serial.println("");
  Serial.println("--- SYSTEM STATUS ---");

  if (scale.wait_ready_timeout(1000)) {
    long rawAdc = scale.read();
    float rawGrams = scale.get_units(3);

    float roundedGrams = round(rawGrams / opt.stepGrams) * opt.stepGrams;
    if (abs(roundedGrams) < (opt.stepGrams * 0.5f)) {
      roundedGrams = 0.0f;
    }
    float massKg = roundedGrams / 1000.0f;

    float weightVal = 0.0f;
    const char* wSuffix = "kg";
    if (activeWeightUnit == UNIT_G) {
      weightVal = roundedGrams;
      wSuffix = "grams";
    } else if (activeWeightUnit == UNIT_KG) {
      weightVal = massKg;
      wSuffix = "kg";
    } else if (activeWeightUnit == UNIT_LB) {
      weightVal = roundedGrams * 0.00220462f;
      wSuffix = "lb";
    } else if (activeWeightUnit == UNIT_OZ) {
      weightVal = roundedGrams * 0.03527396f;
      wSuffix = "oz";
    }

    float forceVal = 0.0f;
    const char* fSuffix = "N";
    if (activeForceUnit == FORCE_N) {
      forceVal = massKg * GRAVITY_G;
      fSuffix = "N";
    } else if (activeForceUnit == FORCE_KGF) {
      forceVal = massKg;
      fSuffix = "kgf";
    } else if (activeForceUnit == FORCE_LBF) {
      forceVal = massKg * 2.20462f;
      fSuffix = "lbf";
    }

    Serial.printf(" Raw ADC Value:    %ld\n", rawAdc);
    Serial.printf(" Cal Factor:       %.4f\n", calibrationFactor);
    Serial.printf(" Converted Weight: %.*f %s\n", opt.decimals, weightVal, wSuffix);
    Serial.printf(" Converted Force:  %.3f %s\n", forceVal, fSuffix);
  } else {
    Serial.println(" Error: Sensor timed out / offline");
  }

  Serial.printf(" Power Mode:       %s\n", getPowerModeName(cachedPowerMode));
  Serial.printf(" ADC Pin (GPIO %d): %.3f V  (CHG_SENSE GPIO %d: %s)\n",
                BAT_ADC_PIN, cachedPinVolts, CHG_SENSE_PIN,
                (digitalRead(CHG_SENSE_PIN) == HIGH) ? "HIGH" : "LOW");
  Serial.printf(" Battery Voltage:  %.2f V (%d%%)\n", cachedBatVolts, cachedBatPct);
  if (autoSleepSec == 0) {
    Serial.println(" Auto-Sleep:       OFF");
  } else {
    Serial.printf( " Auto-Sleep:       %lu s\n", autoSleepSec);
  }
  Serial.println("---------------------");
  Serial.println("");
}

// ============================================================
// ASYNCHRONOUS SERIAL COMMAND PROCESSOR (ENTER-TO-MENU)
// ============================================================
void handleSerialCommands() {
  while (Serial.available() > 0) {
    lastActivityMs = millis();
    char c = Serial.read();

    if (pcLoggingActive || pcLabLoggingActive) {
      if (c == 'x' || c == 'X' || c == 'q' || c == 'Q') {
        pcLoggingActive = false;
        pcLabLoggingActive = false;
        serialRxBuffer = "";
        Serial.println("\n>>> Telemetry Stopped. Returning to PC Dashboard... <<<");
        pcState = PC_STATE_MAIN;
        printSerialMainMenu();
      }
      continue;
    }

    if (c == '\r') continue;

    if (c == '\n') {
      serialRxBuffer.trim();

      // Pressing Enter displays the active menu
      if (serialRxBuffer.length() == 0) {
        if (pcState == PC_STATE_RESET_CONFIRM) {
          Serial.println("\n[WARNING] Type 'YES' to wipe memory, or any other key to cancel.");
        } else if (pcState == PC_STATE_WEIGHT_SUBMENU) {
          printPcWeightSubmenu();
        } else if (pcState == PC_STATE_FORCE_SUBMENU) {
          printPcForceSubmenu();
        } else if (pcState == PC_STATE_ACCURACY_SUBMENU) {
          printPcAccuracySubmenu();
        } else if (pcState == PC_STATE_SLEEP_SUBMENU) {
          printPcSleepSubmenu();
        } else {
          printSerialMainMenu();
        }
        return;
      }

      String cmd = serialRxBuffer;
      serialRxBuffer = "";

      if (pcState == PC_STATE_MAIN) {
        if (cmd.equalsIgnoreCase("?") || cmd.equalsIgnoreCase("M") || cmd.equalsIgnoreCase("MENU")) {
          printSerialMainMenu();
        }
        else if (cmd.equalsIgnoreCase("1") || cmd.equalsIgnoreCase("T") || cmd.equalsIgnoreCase("TARE")) {
          Serial.print("[PC CMD] Taring scale... ");
          if (scale.wait_ready_timeout(1000)) {
            scale.tare(10);
            weightFilterInit = false;
            Serial.println("SUCCESS (Scale Zeroed)");
            printLcd(0, "PC CMD: TARE");
            printLcd(1, "Zero Confirmed");
            delay(400);
          } else {
            Serial.println("FAILED (Sensor Timeout)");
          }
        }
        else if (cmd.equalsIgnoreCase("2") || cmd.equalsIgnoreCase("W") || cmd.equalsIgnoreCase("WEIGHT")) {
          pcState = PC_STATE_WEIGHT_SUBMENU;
          printPcWeightSubmenu();
        }
        else if (cmd.equalsIgnoreCase("3") || cmd.equalsIgnoreCase("F") || cmd.equalsIgnoreCase("FORCE")) {
          pcState = PC_STATE_FORCE_SUBMENU;
          printPcForceSubmenu();
        }
        else if (cmd.equalsIgnoreCase("4") || cmd.equalsIgnoreCase("A") || cmd.equalsIgnoreCase("ACC")) {
          pcState = PC_STATE_ACCURACY_SUBMENU;
          printPcAccuracySubmenu();
        }
        else if (cmd.equalsIgnoreCase("5") || cmd.equalsIgnoreCase("L") || cmd.equalsIgnoreCase("TELEMETRY")) {
          pcLoggingActive = true;
          pcLabLoggingActive = false;
          Serial.println("");
          Serial.println("=======================================================");
          Serial.println("              TELEMETRY STREAM ACTIVE                  ");
          Serial.println("            >>> TYPE 'X' TO STOP <<<                   ");
          Serial.println("=======================================================");
          Serial.println("Time (mS), Weight, Force");
        }
        else if (cmd.equalsIgnoreCase("LAB")) {
          pcLabLoggingActive = true;
          pcLoggingActive = false;
          Serial.println("LAB_START");
        }
        else if (cmd.equalsIgnoreCase("6") || cmd.equalsIgnoreCase("CALZERO")) {
          Serial.println("[PC CMD] Performing Zero Reference Calibration...");
          scale.set_scale();
          if (scale.wait_ready_timeout(1500)) {
            scale.tare(15);
            weightFilterInit = false;
            Serial.println("[PC CMD] Zero Captured! Now place weight and send 'CAL <grams>'");
          } else {
            Serial.println("[PC CMD] ERROR: Sensor timed out.");
          }
        }
        else if (cmd.startsWith("SET_CAL ") || cmd.startsWith("set_cal ")) {
          float newCal = cmd.substring(8).toFloat();
          if (newCal != 0.0f) {
            calibrationFactor = newCal;
            scale.set_scale(calibrationFactor);
            saveConfig();
            Serial.printf("[PC CMD] Cal Factor Saved: %.4f\n", calibrationFactor);
          } else {
            Serial.println("[PC CMD] ERROR: Invalid calibration factor.");
          }
        }
        else if (cmd.startsWith("SET_SLEEP ") || cmd.startsWith("set_sleep ")) {
          long reqSec = cmd.substring(10).toInt();
          autoSleepSec = sanitizeSleepSec(reqSec);
          saveConfig();
          if (autoSleepSec == 0) {
            Serial.println("[PC CMD] Auto-Sleep Saved: OFF");
          } else {
            Serial.printf("[PC CMD] Auto-Sleep Saved: %lu s\n", autoSleepSec);
          }
        }
        else if (cmd.startsWith("CAL ") || cmd.startsWith("cal ")) {
          float targetMass = cmd.substring(4).toFloat();
          if (targetMass <= 0.0f) {
            Serial.println("[PC CMD] Invalid weight! Example: CAL 500.00");
          } else {
            Serial.printf("[PC CMD] Sampling mass for %.2f grams reference... Hold still...\n", targetMass);
            if (scale.wait_ready_timeout(2000)) {
              long raw = scale.get_value(15);
              if (raw != 0) {
                calibrationFactor = (float)raw / targetMass;
                scale.set_scale(calibrationFactor);
                saveConfig();
                Serial.printf("[PC CMD] Calibration SUCCESS! New Factor: %.4f\n", calibrationFactor);
                printLcd(0, "PC Cal Success!");
                printLcd(1, "Factor: " + String(calibrationFactor, 2));
                delay(1000);
              } else {
                Serial.println("[PC CMD] ERROR: Zero signal received.");
              }
            } else {
              Serial.println("[PC CMD] ERROR: Sensor timed out.");
            }
          }
        }
        else if (cmd.equalsIgnoreCase("8") || cmd.equalsIgnoreCase("RESET")) {
          pcState = PC_STATE_RESET_CONFIRM;
          Serial.println("\n===================================================");
          Serial.println("              FACTORY RESET WARNING                ");
          Serial.println("===================================================");
          Serial.println(" This will permanently erase your calibration");
          Serial.println(" factor, weight units, sleep timer, and accuracy.");
          Serial.println("");
          Serial.println(" Type 'YES' to confirm wipe, or 'X' to cancel.");
          Serial.println("===================================================");
        }
        else if (cmd.equalsIgnoreCase("9") || cmd.equalsIgnoreCase("SLEEP")) {
          pcState = PC_STATE_SLEEP_SUBMENU;
          printPcSleepSubmenu();
        }
        else if (cmd.equalsIgnoreCase("S") || cmd.equalsIgnoreCase("STATUS")) {
          printSystemStatus();
        }
        else {
          Serial.printf("[PC CMD] Unknown command: '%s'. Press Enter or type 'M' for menu.\n", cmd.c_str());
        }
      }
      else if (pcState == PC_STATE_RESET_CONFIRM) {
        if (cmd.equals("YES")) {
          Serial.println("\n>>> WIPING FLASH MEMORY... <<<");
          prefs.begin("scale_v2", false);
          prefs.clear();
          prefs.end();
          Serial.println(">>> REBOOTING... <<<");
          delay(500);
          ESP.restart();
        } else {
          Serial.println("\n>>> Reset Canceled. <<<");
          pcState = PC_STATE_MAIN;
          printSerialMainMenu();
        }
      }
      else if (pcState == PC_STATE_WEIGHT_SUBMENU) {
        if (cmd.equalsIgnoreCase("B") || cmd.equalsIgnoreCase("BACK") || cmd.equalsIgnoreCase("X") || cmd.equalsIgnoreCase("EXIT") || cmd.equals("0")) {
          pcState = PC_STATE_MAIN;
          printSerialMainMenu();
        } else {
          int choice = cmd.toInt();
          if (choice >= 1 && choice <= TOTAL_WEIGHT_UNITS) {
            activeWeightUnit = (WeightUnit)(choice - 1);
            saveConfig();
            Serial.printf("\n>>> [SAVED] Weight Unit set to: %s <<<\n", weightUnitNames[activeWeightUnit]);
            pcState = PC_STATE_MAIN;
            printSerialMainMenu();
          } else {
            Serial.println("Invalid selection. Enter 1-4, or 'B' to return.");
          }
        }
      }
      else if (pcState == PC_STATE_FORCE_SUBMENU) {
        if (cmd.equalsIgnoreCase("B") || cmd.equalsIgnoreCase("BACK") || cmd.equalsIgnoreCase("X") || cmd.equalsIgnoreCase("EXIT") || cmd.equals("0")) {
          pcState = PC_STATE_MAIN;
          printSerialMainMenu();
        } else {
          int choice = cmd.toInt();
          if (choice >= 1 && choice <= TOTAL_FORCE_UNITS) {
            activeForceUnit = (ForceUnit)(choice - 1);
            saveConfig();
            Serial.printf("\n>>> [SAVED] Force Unit set to: %s <<<\n", forceUnitNames[activeForceUnit]);
            pcState = PC_STATE_MAIN;
            printSerialMainMenu();
          } else {
            Serial.println("Invalid selection. Enter 1-3, or 'B' to return.");
          }
        }
      }
      else if (pcState == PC_STATE_ACCURACY_SUBMENU) {
        if (cmd.equalsIgnoreCase("B") || cmd.equalsIgnoreCase("BACK") || cmd.equalsIgnoreCase("X") || cmd.equalsIgnoreCase("EXIT") || cmd.equals("0")) {
          pcState = PC_STATE_MAIN;
          printSerialMainMenu();
        } else {
          int totalOpts = getTotalResOptions(activeWeightUnit);
          int choice = cmd.toInt();
          if (choice >= 1 && choice <= totalOpts) {
            unitAccuracyIdx[activeWeightUnit] = choice - 1;
            saveConfig();
            ResolutionOption opt = getResOption(activeWeightUnit, choice - 1);
            Serial.printf("\n>>> [SAVED] Accuracy set to: %s <<<\n", opt.label);
            pcState = PC_STATE_MAIN;
            printSerialMainMenu();
          } else {
            Serial.printf("Invalid selection. Enter 1-%d, or 'B' to return.\n", totalOpts);
          }
        }
      }
      else if (pcState == PC_STATE_SLEEP_SUBMENU) {
        if (cmd.equalsIgnoreCase("B") || cmd.equalsIgnoreCase("BACK") || cmd.equalsIgnoreCase("X") || cmd.equalsIgnoreCase("EXIT")) {
          pcState = PC_STATE_MAIN;
          printSerialMainMenu();
        } else if (cmd.equalsIgnoreCase("OFF") || cmd.equals("0")) {
          autoSleepSec = 0;
          saveConfig();
          Serial.println("\n>>> [SAVED] Auto-Sleep set to: OFF <<<");
          pcState = PC_STATE_MAIN;
          printSerialMainMenu();
        } else {
          long reqSec = cmd.toInt();
          if (reqSec >= (long)MIN_SLEEP_SEC && reqSec <= (long)MAX_SLEEP_SEC) {
            autoSleepSec = (unsigned long)reqSec;
            saveConfig();
            Serial.printf("\n>>> [SAVED] Auto-Sleep set to: %lu s <<<\n", autoSleepSec);
            pcState = PC_STATE_MAIN;
            printSerialMainMenu();
          } else {
            Serial.printf("Invalid value. Enter 0 (OFF) or %lu-%lu seconds, or 'B' to return.\n",
                          MIN_SLEEP_SEC, MAX_SLEEP_SEC);
          }
        }
      }
    } else {
      if (serialRxBuffer.length() < 32) {
        serialRxBuffer += c;
      }
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);

  pinMode(btnPrev.pin, INPUT_PULLUP);
  pinMode(btnSel.pin,  INPUT_PULLUP);
  pinMode(btnNext.pin, INPUT_PULLUP);

  analogReadResolution(12);
  analogSetPinAttenuation(BAT_ADC_PIN, ADC_11db);
  pinMode(CHG_SENSE_PIN, INPUT);

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  lcd.init();
  lcd.backlight();

  runBootSequence();
  loadPowerIcons();

  delay(100);
  loadConfig();
  updatePowerStatus();

  printLcd(0, "Init HX711...");
  printLcd(1, "Taring scale...");
  scale.begin(HX711_DT_PIN, HX711_SCK_PIN);
  scale.set_scale(calibrationFactor);

  if (scale.wait_ready_timeout(1500)) {
    scale.tare(5);
    weightFilterInit = false;
    printLcd(1, "Ready!");
  } else {
    printLcd(1, "HX711 Offline!");
    delay(1000);
  }

  delay(300);
  lastActivityMs = millis();
}

unsigned long lastDisplayTime = 0;

void loop() {
  handleSerialCommands();

  bool prevPressed = checkPressed(btnPrev);
  bool selPressed  = checkPressed(btnSel);
  bool nextPressed = checkPressed(btnNext);

  if (prevPressed || selPressed || nextPressed) {
    lastActivityMs = millis();
  }

  // Refresh battery & charging status once per second
  if (millis() - lastPowerReadMs >= 1000) {
    lastPowerReadMs = millis();
    updatePowerStatus();

    if (cachedPowerMode == PWR_BATTERY && cachedBatVolts <= BAT_EMPTY_V) {
      if (lowBatStartMs == 0) lowBatStartMs = millis();
      else if (millis() - lowBatStartMs >= 5000) {
        printLcd(0, "  LOW BATTERY!  ");
        printLcd(1, "  Sleeping...   ");
        delay(2000);
        enterSleepMode(true);
        return;
      }
    } else {
      lowBatStartMs = 0;
    }
  }

  // Inactivity Auto-Sleep (paused if autoSleepSec == 0, Direct-USB, or active PC telemetry)
  if (autoSleepSec > 0 && currentState == STATE_WEIGHING &&
      !pcLoggingActive && !pcLabLoggingActive && cachedPowerMode != PWR_USB_DIRECT) {
    if (millis() - lastActivityMs >= (autoSleepSec * 1000UL)) {
      if (cachedPowerMode == PWR_CHARGING || cachedPowerMode == PWR_FULL) {
        chgAnimStartMs = millis();
        currentState = STATE_CHARGING_ANIM;
      } else {
        enterSleepMode(true);
      }
      return;
    }
  }

  switch (currentState) {

    // ============================================================
    // 1. LIVE DISPLAY: ROW 0 = WEIGHT | ROW 1 = FORCE (F) + POWER
    // ============================================================
    case STATE_WEIGHING: {
      if (selPressed) {
        currentState = STATE_MENU;
        menuIndex = 0;
        menuLastInteraction = millis();
        break;
      }

      if (prevPressed) {
        printLcd(0, "Tare / Zero...");
        if (scale.is_ready()) {
          scale.tare(5);
          weightFilterInit = false;
          printLcd(1, "Zero Confirmed");
        } else {
          printLcd(1, "No Sensor");
        }
        delay(300);
      }

      // Bottom Button: Quick-cycle Weight Unit
      if (nextPressed) {
        activeWeightUnit = (WeightUnit)((activeWeightUnit + 1) % TOTAL_WEIGHT_UNITS);
        saveConfig();
      }

      if (millis() - lastDisplayTime >= 200) {
        lastDisplayTime = millis();

        // Build 5-char Power Status Tag for bottom-right
        char pwrPart[6];
        if (cachedPowerMode == PWR_USB_DIRECT) {
          snprintf(pwrPart, sizeof(pwrPart), "  USB");
        } else if (cachedPowerMode == PWR_FULL) {
          snprintf(pwrPart, sizeof(pwrPart), "%cFULL", (char)6);
        } else if (cachedPowerMode == PWR_CHARGING) {
          snprintf(pwrPart, sizeof(pwrPart), "%c%3d%%", (char)6, cachedBatPct);
        } else {
          char bIcon = (cachedBatPct >= 70) ? (char)5 : (cachedBatPct >= 25) ? (char)4 : (char)3;
          snprintf(pwrPart, sizeof(pwrPart), "%c%3d%%", bIcon, cachedBatPct);
        }

        if (scale.is_ready()) {
          // Single 2-sample read yields both raw 24-bit ADC and unrounded grams
          long rawAdc = scale.read_average(2);
          float rawGrams = (calibrationFactor != 0.0f)
                             ? ((float)(rawAdc - scale.get_offset()) / calibrationFactor)
                             : 0.0f;

          // Adaptive smoothing for steady 1g LCD display
          if (!weightFilterInit || abs(rawGrams - smoothedGrams) > 5.0f) {
            smoothedGrams    = rawGrams;
            lockedGrams      = rawGrams;
            weightFilterInit = true;
          } else {
            smoothedGrams = (smoothedGrams * 0.80f) + (rawGrams * 0.20f);
          }

          if (abs(smoothedGrams - lastStableGrams) > 5.0f) {
            lastStableGrams = smoothedGrams;
            lastActivityMs  = millis();
          }

          int curIdx = unitAccuracyIdx[activeWeightUnit];
          ResolutionOption opt = getResOption(activeWeightUnit, curIdx);

          // Deadband hysteresis (65% of active step)
          if (abs(smoothedGrams - lockedGrams) >= (opt.stepGrams * 0.65f)) {
            lockedGrams = smoothedGrams;
          }

          float roundedGrams = round(lockedGrams / opt.stepGrams) * opt.stepGrams;
          if (abs(roundedGrams) < (opt.stepGrams * 0.5f)) {
            roundedGrams = 0.0f;
          }

          float massKg = roundedGrams / 1000.0f;

          // Force conversions (LCD)
          float forceVal = 0.0f;
          const char* forceUnitStr = "N";
          if (activeForceUnit == FORCE_N) {
            forceVal = massKg * GRAVITY_G;
            forceUnitStr = "N";
          } else if (activeForceUnit == FORCE_KGF) {
            forceVal = massKg;
            forceUnitStr = "kgf";
          } else if (activeForceUnit == FORCE_LBF) {
            forceVal = massKg * 2.20462f;
            forceUnitStr = "lbf";
          }

          // Weight value in active unit (LCD)
          float weightVal = 0.0f;
          const char* wSuffix = "kg";
          if (activeWeightUnit == UNIT_G) {
            weightVal = roundedGrams;
            wSuffix = "grams";
          } else if (activeWeightUnit == UNIT_KG) {
            weightVal = massKg;
            wSuffix = "kg";
          } else if (activeWeightUnit == UNIT_LB) {
            weightVal = roundedGrams * 0.00220462f;
            wSuffix = "lb";
          } else if (activeWeightUnit == UNIT_OZ) {
            weightVal = roundedGrams * 0.03527396f;
            wSuffix = "oz";
          }

          // Standard Serial Monitor Telemetry Stream ([5])
          if (pcLoggingActive) {
            Serial.printf("%lu mS, %.*f %s, %.3f %s\n", millis(), opt.decimals, weightVal, wSuffix, forceVal, forceUnitStr);
          }

          // Lab Precision Stream (Raw 24-bit ADC + 4-decimal unrounded Weight & Force)
          if (pcLabLoggingActive) {
            float rawMassKg = rawGrams / 1000.0f;
            float rawWeightVal = (activeWeightUnit == UNIT_G)  ? rawGrams :
                                 (activeWeightUnit == UNIT_KG) ? rawMassKg :
                                 (activeWeightUnit == UNIT_LB) ? (rawGrams * 0.00220462f) :
                                                                 (rawGrams * 0.03527396f);
            float rawForceVal  = (activeForceUnit == FORCE_N)   ? (rawMassKg * GRAVITY_G) :
                                 (activeForceUnit == FORCE_KGF) ? rawMassKg :
                                                                  (rawMassKg * 2.20462f);
            Serial.printf("LAB,%lu,%ld,%.4f,%s,%.4f,%s\n",
                          millis(), rawAdc, rawWeightVal, wSuffix, rawForceVal, forceUnitStr);
          }

          // --- ROW 0: WEIGHT ONLY (16 chars) ---
          char line0[17];
          char numStr[10];
          snprintf(numStr, sizeof(numStr), "%.*f", opt.decimals, weightVal);
          const char* lcdSuffix = (activeWeightUnit == UNIT_G)  ? "g " :
                                  (activeWeightUnit == UNIT_KG) ? "kg" :
                                  (activeWeightUnit == UNIT_LB) ? "lb" : "oz";
          snprintf(line0, sizeof(line0), "Weight:%7s%s", numStr, lcdSuffix);

          // --- ROW 1: FORCE (10 chars) + SPACE (1) + POWER (5 chars) = 16 chars ---
          char forcePart[11];
          if (activeForceUnit == FORCE_N) {
            snprintf(forcePart, sizeof(forcePart), "F:%6.2fN", forceVal);
          } else {
            const char* fTag = (activeForceUnit == FORCE_KGF) ? "kgf" : "lbf";
            if (forceVal >= 100.0f || forceVal <= -10.0f) {
              snprintf(forcePart, sizeof(forcePart), "F:%5.1f%s", forceVal, fTag);
            } else {
              snprintf(forcePart, sizeof(forcePart), "F:%5.2f%s", forceVal, fTag);
            }
          }

          char line1[17];
          snprintf(line1, sizeof(line1), "%-10s %5s", forcePart, pwrPart);

          printLcd(0, line0);
          printLcd(1, line1);
        } else {
          char line1[17];
          snprintf(line1, sizeof(line1), "F: --.--   %5s", pwrPart);
          printLcd(0, "Weight: --.--   ");
          printLcd(1, line1);
        }
      }
      break;
    }

    // ============================================================
    // 2. MAIN SETTINGS MENU
    // ============================================================
    case STATE_MENU: {
      if (millis() - menuLastInteraction > MENU_TIMEOUT_MS) {
        currentState = STATE_WEIGHING;
        break;
      }

      if (prevPressed) {
        menuLastInteraction = millis();
        menuIndex--;
        if (menuIndex < 0) menuIndex = TOTAL_MENU_ITEMS - 1;
      }

      if (nextPressed) {
        menuLastInteraction = millis();
        menuIndex++;
        if (menuIndex >= TOTAL_MENU_ITEMS) menuIndex = 0;
      }

      printLcd(0, "[Menu] ^Prv vNxt");
      printLcd(1, String("> ") + menuList[menuIndex]);

      if (selPressed) {
        menuLastInteraction = millis();

        if (menuIndex == 0) {
          if (scale.wait_ready_timeout(500)) {
            scale.tare(10);
            weightFilterInit = false;
          }
          printLcd(1, "Done: Tared!");
          delay(600);
          currentState = STATE_WEIGHING;
        }
        else if (menuIndex == 1) {
          unitMenuIndex = 0;
          currentState = STATE_UNIT_MENU;
        }
        else if (menuIndex == 2) {
          tempAccuracyIdx = unitAccuracyIdx[activeWeightUnit];
          currentState = STATE_ACCURACY_SELECT;
        }
        else if (menuIndex == 3) {
          currentState = STATE_CAL_ZERO;
        }
        else if (menuIndex == 4) {
          currentState = STATE_FACTORY_RESET;
        }
        else if (menuIndex == 5) {
          tempSleepSec = (long)autoSleepSec;
          currentState = STATE_SLEEP_TIME_SELECT;
        }
        else if (menuIndex == 6) {
          updatePowerStatus();
          if (cachedPowerMode == PWR_CHARGING || cachedPowerMode == PWR_FULL) {
            chgAnimStartMs = millis();
            currentState = STATE_CHARGING_ANIM;
          } else {
            printLcd(0, "Entering Sleep..");
            printLcd(1, "Press SEL: Wake ");
            delay(600);
            enterSleepMode(true);
          }
        }
        else if (menuIndex == 7) {
          currentState = STATE_WEIGHING;
        }
      }
      break;
    }

    // ============================================================
    // 3. UNIT SUBMENU
    // ============================================================
    case STATE_UNIT_MENU: {
      if (millis() - menuLastInteraction > MENU_TIMEOUT_MS) {
        currentState = STATE_WEIGHING;
        break;
      }

      if (prevPressed) {
        menuLastInteraction = millis();
        unitMenuIndex--;
        if (unitMenuIndex < 0) unitMenuIndex = TOTAL_UNIT_MENU_ITEMS - 1;
      }

      if (nextPressed) {
        menuLastInteraction = millis();
        unitMenuIndex++;
        if (unitMenuIndex >= TOTAL_UNIT_MENU_ITEMS) unitMenuIndex = 0;
      }

      printLcd(0, "[Unit Menu] ^v");
      printLcd(1, String("> ") + unitMenuList[unitMenuIndex]);

      if (selPressed) {
        menuLastInteraction = millis();

        if (unitMenuIndex == 0) {
          tempWeightIndex = (int)activeWeightUnit;
          currentState = STATE_WEIGHT_UNIT_SELECT;
        }
        else if (unitMenuIndex == 1) {
          tempForceIndex = (int)activeForceUnit;
          currentState = STATE_FORCE_UNIT_SELECT;
        }
        else if (unitMenuIndex == 2) {
          currentState = STATE_MENU;
        }
      }
      break;
    }

    // ============================================================
    // 4. WEIGHT UNIT SELECTION
    // ============================================================
    case STATE_WEIGHT_UNIT_SELECT: {
      if (millis() - menuLastInteraction > MENU_TIMEOUT_MS) {
        currentState = STATE_WEIGHING;
        break;
      }

      if (prevPressed) {
        menuLastInteraction = millis();
        tempWeightIndex--;
        if (tempWeightIndex < 0) tempWeightIndex = TOTAL_WEIGHT_UNITS - 1;
      }

      if (nextPressed) {
        menuLastInteraction = millis();
        tempWeightIndex++;
        if (tempWeightIndex >= TOTAL_WEIGHT_UNITS) tempWeightIndex = 0;
      }

      printLcd(0, "Weight Unit: ^v");
      printLcd(1, String("> ") + weightUnitNames[tempWeightIndex]);

      if (selPressed) {
        activeWeightUnit = (WeightUnit)tempWeightIndex;
        saveConfig();
        printLcd(0, "Weight Saved!");
        printLcd(1, weightUnitNames[tempWeightIndex]);
        delay(800);
        menuLastInteraction = millis();
        currentState = STATE_UNIT_MENU;
      }
      break;
    }

    // ============================================================
    // 5. FORCE UNIT SELECTION
    // ============================================================
    case STATE_FORCE_UNIT_SELECT: {
      if (millis() - menuLastInteraction > MENU_TIMEOUT_MS) {
        currentState = STATE_WEIGHING;
        break;
      }

      if (prevPressed) {
        menuLastInteraction = millis();
        tempForceIndex--;
        if (tempForceIndex < 0) tempForceIndex = TOTAL_FORCE_UNITS - 1;
      }

      if (nextPressed) {
        menuLastInteraction = millis();
        tempForceIndex++;
        if (tempForceIndex >= TOTAL_FORCE_UNITS) tempForceIndex = 0;
      }

      printLcd(0, "Force Unit:  ^v");
      printLcd(1, String("> ") + forceUnitNames[tempForceIndex]);

      if (selPressed) {
        activeForceUnit = (ForceUnit)tempForceIndex;
        saveConfig();
        printLcd(0, "Force Saved!");
        printLcd(1, forceUnitNames[tempForceIndex]);
        delay(800);
        menuLastInteraction = millis();
        currentState = STATE_UNIT_MENU;
      }
      break;
    }

    // ============================================================
    // 6. ACCURACY / RESOLUTION SELECTION
    // ============================================================
    case STATE_ACCURACY_SELECT: {
      if (millis() - menuLastInteraction > MENU_TIMEOUT_MS) {
        currentState = STATE_WEIGHING;
        break;
      }

      int totalOptions = getTotalResOptions(activeWeightUnit);

      if (prevPressed) {
        menuLastInteraction = millis();
        tempAccuracyIdx++;
        if (tempAccuracyIdx >= totalOptions) tempAccuracyIdx = 0;
      }

      if (nextPressed) {
        menuLastInteraction = millis();
        tempAccuracyIdx--;
        if (tempAccuracyIdx < 0) tempAccuracyIdx = totalOptions - 1;
      }

      const char* uTag = (activeWeightUnit == UNIT_KG) ? "kg" :
                         (activeWeightUnit == UNIT_LB) ? "lb" :
                         (activeWeightUnit == UNIT_OZ) ? "oz" : "g";

      ResolutionOption curOpt = getResOption(activeWeightUnit, tempAccuracyIdx);

      printLcd(0, String("Accuracy: (") + uTag + ") ^v");
      printLcd(1, String("> ") + curOpt.label);

      if (selPressed) {
        unitAccuracyIdx[activeWeightUnit] = tempAccuracyIdx;
        saveConfig();
        printLcd(0, "Accuracy Saved!");
        printLcd(1, curOpt.label);
        delay(800);
        menuLastInteraction = millis();
        currentState = STATE_MENU;
      }
      break;
    }

    // ============================================================
    // 7. CALIBRATION - ZERO
    // ============================================================
    case STATE_CAL_ZERO: {
      bool bothHeld = (digitalRead(btnPrev.pin) == LOW && digitalRead(btnNext.pin) == LOW);
      static unsigned long cancelZeroTimer = 0;

      if (bothHeld) {
        if (cancelZeroTimer == 0) cancelZeroTimer = millis();
        else if (millis() - cancelZeroTimer > 2000) {
          printLcd(0, "Calibration");
          printLcd(1, "Canceled!");
          delay(1000);
          currentState = STATE_MENU;
          cancelZeroTimer = 0;
          break;
        }
      } else {
        cancelZeroTimer = 0;
      }

      printLcd(0, "Step 1: Unload");
      printLcd(1, "[SEL]OK ^+v:Exit");

      if (selPressed && !bothHeld) {
        printLcd(0, "Zeroing Scale...");
        printLcd(1, "Hold still...");
        scale.set_scale();
        if (scale.wait_ready_timeout(1000)) {
          scale.tare(15);
          weightFilterInit = false;
        }
        delay(400);
        currentState = STATE_CAL_SPAN;
      }
      break;
    }

    // ============================================================
    // 8. CALIBRATION - SPAN
    // ============================================================
    case STATE_CAL_SPAN: {
      static unsigned long cancelSpanTimer = 0;
      static unsigned long prevPressTime = 0;
      static unsigned long prevRepTime = 0;
      static bool prevIsHeld = false;
      static unsigned long nextPressTime = 0;
      static unsigned long nextRepTime = 0;
      static bool nextIsHeld = false;

      bool bothHeld = (digitalRead(btnPrev.pin) == LOW && digitalRead(btnNext.pin) == LOW);

      if (bothHeld) {
        if (cancelSpanTimer == 0) cancelSpanTimer = millis();
        else if (millis() - cancelSpanTimer > 2000) {
          printLcd(0, "Calibration");
          printLcd(1, "Canceled!");
          scale.set_scale(calibrationFactor);
          delay(1000);
          currentState = STATE_MENU;
          cancelSpanTimer = 0;
          break;
        }
        prevIsHeld = false;
        nextIsHeld = false;
      } else {
        cancelSpanTimer = 0;

        int inc = 0;
        if (prevPressed) {
          prevIsHeld = true;
          prevPressTime = millis();
          prevRepTime = millis();
          inc = 1;
        } else if (prevIsHeld && digitalRead(btnPrev.pin) == LOW) {
          unsigned long dur = millis() - prevPressTime;
          if (dur > 1500) {
            if (millis() - prevRepTime > 150) { inc = 100; prevRepTime = millis(); }
          } else if (dur > 500) {
            if (millis() - prevRepTime > 200) { inc = 10; prevRepTime = millis(); }
          }
        } else {
          prevIsHeld = false;
        }

        int dec = 0;
        if (nextPressed) {
          nextIsHeld = true;
          nextPressTime = millis();
          nextRepTime = millis();
          dec = 1;
        } else if (nextIsHeld && digitalRead(btnNext.pin) == LOW) {
          unsigned long dur = millis() - nextPressTime;
          if (dur > 1500) {
            if (millis() - nextRepTime > 150) { dec = 100; nextRepTime = millis(); }
          } else if (dur > 500) {
            if (millis() - nextRepTime > 200) { dec = 10; nextRepTime = millis(); }
          }
        } else {
          nextIsHeld = false;
        }

        knownWeightGrams += inc;
        knownWeightGrams -= dec;

        if (knownWeightGrams > 5000) knownWeightGrams = 5000;
        if (knownWeightGrams < 1) knownWeightGrams = 1;
      }

      String val = String(knownWeightGrams) + "g";
      String l0 = "Put:" + val;
      while (l0.length() < 11) l0 += " ";
      l0 += "^+v:X";
      printLcd(0, l0);

      printLcd(1, "^+  v-   [SEL]OK");

      if (selPressed && !bothHeld) {
        printLcd(0, "Sampling mass...");
        printLcd(1, "Hold still...");

        if (scale.wait_ready_timeout(2000)) {
          long rawValue = scale.get_value(15);
          if (rawValue != 0) {
            calibrationFactor = (float)rawValue / (float)knownWeightGrams;
            scale.set_scale(calibrationFactor);
            saveConfig();
            printLcd(0, "Cal Successful!");
            printLcd(1, "Factor: " + String(calibrationFactor, 2));
          } else {
            printLcd(0, "Cal Error!");
            printLcd(1, "Zero reading");
            scale.set_scale(calibrationFactor);
          }
        } else {
          printLcd(0, "Sensor Timeout!");
          printLcd(1, "Check wiring");
          scale.set_scale(calibrationFactor);
        }
        delay(1500);
        currentState = STATE_WEIGHING;
      }
      break;
    }

    // ============================================================
    // 9. FACTORY RESET CONFIGURATION
    // ============================================================
    case STATE_FACTORY_RESET: {
      static unsigned long resetTimer = 0;
      bool bothHeld = (digitalRead(btnPrev.pin) == LOW && digitalRead(btnNext.pin) == LOW);

      if (bothHeld) {
        if (resetTimer == 0) resetTimer = millis();
        else if (millis() - resetTimer > 2000) {
          printLcd(0, "Wiping Memory...");
          printLcd(1, "Rebooting...");
          prefs.begin("scale_v2", false);
          prefs.clear();
          prefs.end();
          delay(1000);
          ESP.restart();
        }
      } else {
        resetTimer = 0;
      }

      printLcd(0, "Factory Reset?");
      printLcd(1, "Hold ^+v  SEL:No");

      if (selPressed && !bothHeld) {
        currentState = STATE_MENU;
      }
      break;
    }

    // ============================================================
    // 10. SLEEP TIMER SELECTION (SECONDS / OFF)
    // ============================================================
    case STATE_SLEEP_TIME_SELECT: {
      static unsigned long prevPressTime = 0;
      static unsigned long prevRepTime   = 0;
      static bool prevIsHeld             = false;
      static unsigned long nextPressTime = 0;
      static unsigned long nextRepTime   = 0;
      static bool nextIsHeld             = false;

      if (millis() - menuLastInteraction > MENU_TIMEOUT_MS) {
        prevIsHeld = false;
        nextIsHeld = false;
        currentState = STATE_WEIGHING;
        break;
      }

      long inc = 0;
      if (prevPressed) {
        menuLastInteraction = millis();
        prevIsHeld    = true;
        prevPressTime = millis();
        prevRepTime   = millis();
        inc = 1;
      } else if (prevIsHeld && digitalRead(btnPrev.pin) == LOW) {
        menuLastInteraction = millis();
        unsigned long dur = millis() - prevPressTime;
        if (dur > 1500) {
          if (millis() - prevRepTime > 150) { inc = 60; prevRepTime = millis(); }
        } else if (dur > 500) {
          if (millis() - prevRepTime > 180) { inc = 10; prevRepTime = millis(); }
        }
      } else {
        prevIsHeld = false;
      }

      long dec = 0;
      if (nextPressed) {
        menuLastInteraction = millis();
        nextIsHeld    = true;
        nextPressTime = millis();
        nextRepTime   = millis();
        dec = 1;
      } else if (nextIsHeld && digitalRead(btnNext.pin) == LOW) {
        menuLastInteraction = millis();
        unsigned long dur = millis() - nextPressTime;
        if (dur > 1500) {
          if (millis() - nextRepTime > 150) { dec = 60; nextRepTime = millis(); }
        } else if (dur > 500) {
          if (millis() - nextRepTime > 180) { dec = 10; nextRepTime = millis(); }
        }
      } else {
        nextIsHeld = false;
      }

      if (inc > 0) {
        if (tempSleepSec == 0) tempSleepSec = (long)MIN_SLEEP_SEC;
        else tempSleepSec += inc;
        if (tempSleepSec > (long)MAX_SLEEP_SEC) tempSleepSec = (long)MAX_SLEEP_SEC;
      }
      if (dec > 0) {
        tempSleepSec -= dec;
        if (tempSleepSec < (long)MIN_SLEEP_SEC) tempSleepSec = 0; // Snap to OFF
      }

      printLcd(0, "Sleep Timer: ^v");
      if (tempSleepSec == 0) {
        printLcd(1, "> OFF (Never)");
      } else {
        printLcd(1, "> " + String(tempSleepSec) + " sec");
      }

      if (selPressed) {
        prevIsHeld = false;
        nextIsHeld = false;
        autoSleepSec = sanitizeSleepSec(tempSleepSec);
        saveConfig();
        printLcd(0, "Sleep Saved!");
        printLcd(1, (autoSleepSec == 0) ? "OFF (Never)" : (String(autoSleepSec) + " seconds"));
        delay(800);
        menuLastInteraction = millis();
        currentState = STATE_MENU;
      }
      break;
    }

    // ============================================================
    // 11. 10-SECOND CHARGING ANIMATION BEFORE SLEEP
    // ============================================================
    case STATE_CHARGING_ANIM: {
      static unsigned long lastAnimFrame = 0;
      static int animBars = 0;

      if (prevPressed || selPressed || nextPressed) {
        currentState = STATE_WEIGHING;
        break;
      }

      if (cachedPowerMode == PWR_BATTERY || cachedPowerMode == PWR_USB_DIRECT) {
        currentState = STATE_WEIGHING;
        break;
      }

      if (millis() - lastAnimFrame >= 350) {
        lastAnimFrame = millis();

        char l0[17];
        char l1[17];

        if (cachedPowerMode == PWR_FULL) {
          snprintf(l0, sizeof(l0), "%c BATTERY FULL! ", (char)6);
          snprintf(l1, sizeof(l1), "[========] %.2fV", cachedBatVolts);
        } else {
          int minBars = (cachedBatPct * 8) / 100;
          if (animBars < minBars) animBars = minBars;
          animBars++;
          if (animBars > 8) animBars = minBars;

          char bar[9];
          for (int i = 0; i < 8; i++) {
            bar[i] = (i < animBars) ? '=' : ' ';
          }
          bar[8] = '\0';

          snprintf(l0, sizeof(l0), "%c CHARGING %3d%% ", (char)6, cachedBatPct);
          snprintf(l1, sizeof(l1), "[%s] %.2fV", bar, cachedBatVolts);
        }

        printLcd(0, l0);
        printLcd(1, l1);
      }

      if (millis() - chgAnimStartMs >= CHG_ANIM_MS) {
        enterSleepMode(false);
      }
      break;
    }
  }
}