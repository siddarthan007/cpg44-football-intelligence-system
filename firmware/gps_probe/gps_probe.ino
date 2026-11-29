// CPG44 bench tool: find out whether, where and at what speed the NEO-6M talks.
//
// Flash it in place of the vest firmware, open the USB serial monitor at
// 115200, and read the report it prints every cycle (about every 40 s). Nothing here drives
// GPIO 16 (the GPS TX wire): the UART that listens on GPIO 17 transmits on
// an unused pin, and UBX polls go out only on GPIO 17, the documented GPS RX
// wire. Reflash wearable_stream afterwards.
//
//   1. Line level on GPIO 16 and 17 with the ESP32's pull-down, then pull-up.
//      A powered NEO-6M TX is push-pull and idles high, so it reads 1 both
//      times; a pin that follows the pulls (0 then 1) has nothing driving it.
//   2. Edge count on every safe pin for 1.5 s: the pin with hundreds of edges
//      is where the GPS TX wire really is.
//   3. UART on GPIO 16 and on GPIO 17 at 4800 to 115200 baud: bytes, '$'
//      count, checksum-valid NMEA sentences, a text and hex preview.
//   4. A UBX MON-VER poll sent to the GPS at 9600 (and at the working baud);
//      a reply proves the RX wire (GPIO 17 -> 1 kOhm -> GPS RX) works too.
//
// USB commands: 'r' runs the report again, 'p' streams raw GPS text for 30 s,
// 'm' maps which pins are joined to which (bridges, uncut tracks),
// 'w' toggles the live pin watch, 't' the GPIO16 break tracer (the default), 'l' is a loopback test of the ESP32 side: unplug the GPS TX wire, jumper
// GPIO 17 straight to GPIO 16, type l.

#include <Arduino.h>
#include "driver/gpio.h"

const int GPS_TX_WIRE = 16;   // GPS TX -> ESP32 GPIO 16 (BUILD_GUIDE section 3)
const int GPS_RX_WIRE = 17;   // ESP32 GPIO 17 -> 1 kOhm -> GPS RX
const int SPARE_TX = 47;      // UART TX parked here when listening on GPIO 17

const uint32_t BAUDS[] = {9600, 4800, 19200, 38400, 57600, 115200};
const int SCAN_PINS[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18,
                         21, 38, 39, 40, 41, 42, 45, 46, 47, 48};
const size_t SCAN_N = sizeof(SCAN_PINS) / sizeof(int);

volatile uint32_t edges[SCAN_N];
volatile uint32_t lastUS[SCAN_N], minUS[SCAN_N];
void IRAM_ATTR onEdge(void *arg) {
  const uintptr_t i = reinterpret_cast<uintptr_t>(arg);
  const uint32_t t = micros(), d = t - lastUS[i];
  lastUS[i] = t;
  ++edges[i];
  if (d > 4 && d < minUS[i]) minUS[i] = d;
}

int bestPin = -1;
uint32_t bestBaud = 0;
int busyPins[4];
size_t busyN = 0;

// ---------------------------------------------------------------- 1. line level
void lineLevel(int pin) {
  // digital first: the plainest evidence
  pinMode(pin, INPUT_PULLDOWN);
  delay(3);
  const int dDown = digitalRead(pin);
  pinMode(pin, INPUT_PULLUP);
  delay(3);
  const int dUp = digitalRead(pin);
  pinMode(pin, INPUT);
  Serial.printf("  GPIO%-2d  digital: %d with pull-down, %d with pull-up -> %s\n", pin, dDown, dUp,
                dDown && dUp ? "driven HIGH (something powered is connected)"
                : !dDown && !dUp ? "driven LOW (connected, but its source has no power, or a short to GND)"
                : !dDown && dUp ? "FLOATING (nothing connected electrically)" : "odd");
  pinMode(pin, INPUT);
}

// ---------------------------------------------------------------- 2. edges
void edgeScan() {
  for (size_t i = 0; i < SCAN_N; ++i) {
    edges[i] = 0;
    minUS[i] = UINT32_MAX;
    lastUS[i] = micros();
    pinMode(SCAN_PINS[i], INPUT_PULLDOWN);
    attachInterruptArg(digitalPinToInterrupt(SCAN_PINS[i]), onEdge, reinterpret_cast<void *>(i), CHANGE);
  }
  delay(1500);
  bool any = false;
  busyN = 0;
  for (size_t i = 0; i < SCAN_N; ++i) {
    detachInterrupt(digitalPinToInterrupt(SCAN_PINS[i]));
    const bool level = digitalRead(SCAN_PINS[i]);
    pinMode(SCAN_PINS[i], INPUT);
    // GPS-like: a burst of edges whose shortest pulse is a UART bit (4800 to 115200 baud);
    // GPIO 2, 11 and 12 are the AD8232 and toggle on their own with the electrodes off
    const int pin = SCAN_PINS[i];
    if (edges[i] > 40 && minUS[i] >= 7 && minUS[i] <= 260 && pin != 2 && pin != 11 && pin != 12 &&
        pin != GPS_TX_WIRE && pin != GPS_RX_WIRE && busyN < 4) busyPins[busyN++] = pin;
    if (edges[i] == 0 && SCAN_PINS[i] != GPS_TX_WIRE && SCAN_PINS[i] != GPS_RX_WIRE) continue;
    any = true;
    const uint32_t bit = minUS[i];
    Serial.printf("  GPIO%-2d  %5lu edges, level %d with pull-down", SCAN_PINS[i], (unsigned long)edges[i], level);
    if (edges[i] > 20 && bit != UINT32_MAX) Serial.printf(", shortest pulse %lu us (about %lu baud)", (unsigned long)bit,
                                                          (unsigned long)(1000000UL / bit));
    Serial.println();
  }
  if (!any) Serial.println("  no edges on any pin");
  // A powered GPS TX idles high, so its pin reads 1 even against the pull-down.
  // Expected here anyway: GPIO0 (BOOT button pull-up), 4 and 5 (GY-87 I2C pull-ups).
  Serial.print("  held HIGH against the pull-down:");
  for (size_t i = 0; i < SCAN_N; ++i) {
    pinMode(SCAN_PINS[i], INPUT_PULLDOWN);
    delay(2);
    if (digitalRead(SCAN_PINS[i])) Serial.printf(" GPIO%d", SCAN_PINS[i]);
    pinMode(SCAN_PINS[i], INPUT);
  }
  Serial.println("   (0, 4, 5 are normal)");
}

// ---------------------------------------------------------------- 3. UART
int nmeaValid(const char *line) {                  // "$....*HH"
  if (line[0] != '$') return 0;
  const char *star = strchr(line, '*');
  if (!star || strlen(star) < 3) return 0;
  uint8_t sum = 0;
  for (const char *p = line + 1; p < star; ++p) sum ^= static_cast<uint8_t>(*p);
  return strtoul(star + 1, nullptr, 16) == sum;
}

void listen(int rxPin, uint32_t baud, uint32_t ms, bool print) {
  Serial1.end();
  Serial1.setRxBufferSize(2048);
  Serial1.begin(baud, SERIAL_8N1, rxPin, rxPin == GPS_TX_WIRE ? GPS_RX_WIRE : rxPin == SPARE_TX ? 21 : SPARE_TX);
  while (Serial1.available()) Serial1.read();
  char line[100];
  size_t len = 0;
  uint32_t bytes = 0, dollars = 0, valid = 0, printable = 0;
  uint8_t hex[24];
  size_t hexLen = 0;
  char text[81];
  size_t textLen = 0;
  const uint32_t end = millis() + ms;
  while (millis() < end) {
    while (Serial1.available()) {
      const int c = Serial1.read();
      ++bytes;
      if (hexLen < sizeof(hex)) hex[hexLen++] = c;
      if ((c >= 32 && c < 127) || c == '\r' || c == '\n') ++printable;
      if (textLen < sizeof(text) - 1) text[textLen++] = (c >= 32 && c < 127) ? c : '.';
      if (c == '$') { ++dollars; len = 0; }
      if (c == '\n' || c == '\r') {
        line[len] = 0;
        if (len) {
          if (nmeaValid(line)) {
            ++valid;
            if (print && valid <= 6) Serial.printf("      %s\n", line);
          }
        }
        len = 0;
      } else if (len < sizeof(line) - 1) {
        line[len++] = c;
      }
    }
    delay(2);
  }
  text[textLen] = 0;
  Serial.printf("  GPIO%-2d @ %6lu: %5lu bytes, %3lu%% printable, %3lu '$', %3lu valid NMEA", rxPin,
                (unsigned long)baud, (unsigned long)bytes, bytes ? (unsigned long)(100 * printable / bytes) : 0UL,
                (unsigned long)dollars, (unsigned long)valid);
  if (bytes) {
    Serial.print(" | hex ");
    for (size_t i = 0; i < hexLen; ++i) Serial.printf("%02X ", hex[i]);
    Serial.printf("| \"%s\"", text);
  }
  Serial.println();
  if (valid > 0 && bestPin < 0) { bestPin = rxPin; bestBaud = baud; }
}

// ---------------------------------------------------------------- 4. UBX
void sendUbx(uint8_t cls, uint8_t id, const uint8_t *payload, uint16_t len) {
  uint8_t a = 0, b = 0;
  auto ck = [&](uint8_t v) { a += v; b += a; };
  const uint8_t head[4] = {cls, id, uint8_t(len), uint8_t(len >> 8)};
  Serial1.write(0xB5);
  Serial1.write(0x62);
  for (uint8_t v : head) { Serial1.write(v); ck(v); }
  for (uint16_t i = 0; i < len; ++i) { Serial1.write(payload[i]); ck(payload[i]); }
  Serial1.write(a);
  Serial1.write(b);
  Serial1.flush();
}

void ubxPoll(uint32_t baud) {
  Serial1.end();
  Serial1.setRxBufferSize(2048);
  Serial1.begin(baud, SERIAL_8N1, GPS_TX_WIRE, GPS_RX_WIRE);
  delay(50);
  while (Serial1.available()) Serial1.read();
  sendUbx(0x0A, 0x04, nullptr, 0);                 // MON-VER poll
  uint8_t buf[256];
  size_t n = 0;
  const uint32_t end = millis() + 1500;
  while (millis() < end) {
    while (Serial1.available() && n < sizeof(buf)) buf[n++] = Serial1.read();
    delay(2);
  }
  for (size_t i = 0; i + 6 < n; ++i) {
    if (buf[i] == 0xB5 && buf[i + 1] == 0x62 && buf[i + 2] == 0x0A && buf[i + 3] == 0x04) {
      const char *sw = reinterpret_cast<const char *>(buf + i + 6);
      const char *hw = reinterpret_cast<const char *>(buf + i + 6 + 30);
      Serial.printf("  MON-VER reply at %lu baud: software \"%.30s\", hardware \"%.10s\" -> GPS RX wire works\n",
                    (unsigned long)baud, sw, hw);
      return;
    }
  }
  Serial.printf("  MON-VER at %lu baud: no reply (%u bytes heard, all NMEA or noise)\n", (unsigned long)baud, (unsigned)n);
}

// ---------------------------------------------------------------- report
void report() {
  bestPin = -1;
  bestBaud = 0;
  Serial.println();
  Serial.println("================ CPG44 GPS PROBE ================");
  Serial.println("1. Line level (a powered GPS holds its TX high between bursts)");
  lineLevel(GPS_TX_WIRE);
  lineLevel(GPS_RX_WIRE);
  Serial.println("2. Edges in 1.5 s on every safe pin (GPS sends a burst once a second)");
  edgeScan();
  Serial.println("3. UART listen, 2.2 s per pin and baud");
  for (int pin : {GPS_TX_WIRE, GPS_RX_WIRE})
    for (uint32_t baud : BAUDS) listen(pin, baud, 2200, false);
  for (size_t k = 0; k < busyN; ++k) {
    Serial.printf("  GPIO%d has a UART-like signal: trying it too\n", busyPins[k]);
    for (uint32_t baud : BAUDS) listen(busyPins[k], baud, 2200, false);
  }
  Serial.println("4. UBX MON-VER poll on GPIO17 (tests the ESP32 -> GPS RX direction)");
  ubxPoll(9600);
  if (bestPin >= 0 && bestBaud != 9600) ubxPoll(bestBaud);
  Serial.println("---------------- verdict ----------------");
  if (bestPin == GPS_TX_WIRE && bestBaud == 9600) {
    Serial.println("  GPS talks NMEA on GPIO16 at 9600 baud, exactly as the vest firmware expects.");
  } else if (bestPin >= 0) {
    Serial.printf("  GPS talks NMEA on GPIO%d at %lu baud (the vest expects GPIO16 at 9600).\n", bestPin,
                  (unsigned long)bestBaud);
  } else {
    Serial.println("  No valid NMEA on GPIO16 or GPIO17 at any baud. Read sections 1 and 2:");
    Serial.println("  FLOATING on GPIO16 + no edges anywhere = the GPS TX signal is not reaching the ESP32");
    Serial.println("  (wire, breadboard row, header pin, or the module is unpowered / dead).");
  }
  if (bestPin >= 0) {
    Serial.println("  Sample sentences:");
    listen(bestPin, bestBaud, 1500, true);
  }
  Serial.println("Type r to run again, p to stream raw GPS text for 30 s, l for the GPIO17->16 loopback test.");
}

void passthrough() {
  const int pin = bestPin >= 0 ? bestPin : GPS_TX_WIRE;
  const uint32_t baud = bestPin >= 0 ? bestBaud : 9600;
  Serial.printf("Raw GPS on GPIO%d at %lu baud for 30 s:\n", pin, (unsigned long)baud);
  Serial1.end();
  Serial1.begin(baud, SERIAL_8N1, pin, pin == GPS_TX_WIRE ? GPS_RX_WIRE : SPARE_TX);
  const uint32_t end = millis() + 30000;
  while (millis() < end) {
    while (Serial1.available()) Serial.write(Serial1.read());
    delay(1);
  }
  Serial.println("\n(end of raw stream)");
}

void loopback() {
  Serial.println("Loopback: GPIO17 -> GPIO16 jumper expected, GPS TX wire unplugged.");
  for (uint32_t baud : BAUDS) {
    Serial1.end();
    Serial1.begin(baud, SERIAL_8N1, GPS_TX_WIRE, GPS_RX_WIRE);
    delay(20);
    while (Serial1.available()) Serial1.read();
    const char msg[] = "$CPG44,LOOPBACK*00";
    Serial1.print(msg);
    Serial1.flush();
    char got[sizeof(msg)] = {0};
    size_t n = 0;
    const uint32_t end = millis() + 300;
    while (millis() < end && n < sizeof(msg) - 1) if (Serial1.available()) got[n++] = Serial1.read();
    Serial.printf("  %6lu baud: %s\n", (unsigned long)baud, strcmp(got, msg) == 0 ? "OK, GPIO16 receives" : "FAILED");
  }
}

// Live pin watch: once a second, every safe pin's state with pull-down, then
// pull-up, and its edges. Unplug and replug a wire and the pin it really
// reaches changes. F = floating (follows the pulls), H = held high, L = held
// low; a number = edges in the last 0.8 s (a GPS at 9600 baud gives hundreds).
bool watching = false;
void watchOnce() {
  for (size_t i = 0; i < SCAN_N; ++i) {
    edges[i] = 0;
    minUS[i] = UINT32_MAX;
    lastUS[i] = micros();
    pinMode(SCAN_PINS[i], INPUT_PULLDOWN);
    attachInterruptArg(digitalPinToInterrupt(SCAN_PINS[i]), onEdge, reinterpret_cast<void *>(i), CHANGE);
  }
  delay(800);
  char out[400];
  size_t k = snprintf(out, sizeof(out), "[watch %4lus]", (unsigned long)(millis() / 1000));
  for (size_t i = 0; i < SCAN_N; ++i) {
    const int pin = SCAN_PINS[i];
    detachInterrupt(digitalPinToInterrupt(pin));
    const bool dn = digitalRead(pin);
    pinMode(pin, INPUT_PULLUP);
    delayMicroseconds(300);
    const bool up = digitalRead(pin);
    pinMode(pin, INPUT);
    if (pin == 2 || pin == 11 || pin == 12) continue;          // AD8232, noisy with electrodes off
    const char st = dn && up ? 'H' : !dn && !up ? 'L' : !dn && up ? 'F' : '?';
    if (st == 'F' && edges[i] < 20) continue;                  // nothing there: keep the line short
    k += snprintf(out + k, sizeof(out) - k, " %d:%c", pin, st);
    if (edges[i] >= 20) k += snprintf(out + k, sizeof(out) - k, "/%lu", (unsigned long)edges[i]);
  }
  Serial.println(out);
}

// Connectivity map: drive one pin at a time (weakest drive, 1 ms) and see
// which other pins follow it. Finds solder bridges and uncut stripboard
// tracks. GPIO 16 is only driven high, its GPS TX wire's own idle level;
// the AD8232 outputs (2, 11, 12) are never driven.
void connectivityMap() {
  Serial.println("Connectivity map (pin -> pins that follow it):");
  bool any = false;
  for (size_t d = 0; d < SCAN_N; ++d) {
    const int drv = SCAN_PINS[d];
    if (drv == 2 || drv == 11 || drv == 12) continue;
    bool followHigh[SCAN_N] = {false}, followLow[SCAN_N] = {false};
    for (int level = 1; level >= 0; --level) {
      if (level == 0 && drv == GPS_TX_WIRE) break;
      bool base[SCAN_N];
      for (size_t r = 0; r < SCAN_N; ++r) {
        if (r == d) continue;
        pinMode(SCAN_PINS[r], level ? INPUT_PULLDOWN : INPUT_PULLUP);
      }
      delayMicroseconds(500);
      for (size_t r = 0; r < SCAN_N; ++r) if (r != d) base[r] = digitalRead(SCAN_PINS[r]);
      pinMode(drv, OUTPUT);
      gpio_set_drive_capability((gpio_num_t)drv, GPIO_DRIVE_CAP_0);
      digitalWrite(drv, level);
      delayMicroseconds(1000);
      for (size_t r = 0; r < SCAN_N; ++r) {
        if (r == d) continue;
        const bool now = digitalRead(SCAN_PINS[r]);
        if (level && !base[r] && now) followHigh[r] = true;
        if (!level && base[r] && !now) followLow[r] = true;
      }
      pinMode(drv, INPUT);
      for (size_t r = 0; r < SCAN_N; ++r) pinMode(SCAN_PINS[r], INPUT);
    }
    char line[200];
    size_t k = snprintf(line, sizeof(line), "  GPIO%-2d ->", drv);
    bool hit = false;
    for (size_t r = 0; r < SCAN_N; ++r) {
      if (followHigh[r] || followLow[r]) {
        hit = true;
        k += snprintf(line + k, sizeof(line) - k, " GPIO%d(%s%s)", SCAN_PINS[r], followHigh[r] ? "H" : "", followLow[r] ? "L" : "");
      }
    }
    if (hit) { Serial.println(line); any = true; }
  }
  if (!any) Serial.println("  no pin follows any other: no bridges between the scanned pins");
  Serial.println("(end of map)");
}

// Break tracer: GPIO 16 alternates its own pull-up and pull-down (about
// 45 kOhm, harmless to anything on the line) every 2 s. Anywhere a meter
// sees the voltage swing 0 <-> 3.3 V is still joined to the chip's GPIO16;
// where it stops swinging is the open joint. A GPS TX joined to the pin
// would hold it at 3.2 V and stop the swing everywhere.
bool tracing = true;
void traceOnce() {
  static uint32_t last = 0;
  static bool up = false;
  if (millis() - last < 2000) return;
  last = millis();
  up = !up;
  pinMode(GPS_TX_WIRE, up ? INPUT_PULLUP : INPUT_PULLDOWN);
  delay(2);
  Serial.printf("[trace] GPIO16 pull-%s, chip reads %d  (meter on the chip side: %s)\n", up ? "UP  " : "DOWN",
                digitalRead(GPS_TX_WIRE), up ? "about 3.3 V" : "about 0 V");
}

void setup() {
  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT
  Serial.setTxTimeoutMs(0);       // USB port: never block when no one is reading
#endif
  delay(1500);
  Serial.println("CPG44 GPS probe: break tracer on GPIO16 (t toggles it, w live pin watch, m map, r full report).");
  Serial.println("Only pins that are not floating are listed. 0, 4, 5 are always H here.");
  connectivityMap();
}

void loop() {
  if (Serial.available()) {
    const int c = Serial.read();
    if (c == 'r') report();
    if (c == 'p') passthrough();
    if (c == 'l') loopback();
    if (c == 'w') { watching = !watching; tracing = false; }
    if (c == 't') { tracing = !tracing; watching = false; }
    if (c == 'm') connectivityMap();
  }
  if (watching) watchOnce();
  if (tracing) traceOnce();
  delay(5);
}
