// AI Driver Drowsiness Detection - Arduino UNO firmware
// Receives one-character commands over USB serial from the Python app:
//   A = Awake   W = Drowsy warning   S = Sleeping   N = No face found
// If nothing is received for 5 s the board shows "No PC Signal" (fail-safe).
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

LiquidCrystal_I2C lcd(0x27, 16, 2);   // change to 0x3F if the LCD stays blank

const int PIN_GREEN  = 8;
const int PIN_RED    = 9;
const int PIN_YELLOW = 10;
const int PIN_BUZZER = 11;

char state = 'X';          // X = no signal yet
char shown = 0;            // last state drawn on the LCD
unsigned long lastRx = 0;

void showLcd(const char *l1, const char *l2) {
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(l1);
  lcd.setCursor(0, 1); lcd.print(l2);
}

void setup() {
  pinMode(PIN_GREEN, OUTPUT);
  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_YELLOW, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  Serial.begin(9600);
  lcd.init();
  lcd.backlight();
  showLcd("Drowsiness Det.", "Starting...");
  delay(1500);
  lastRx = millis();
}

void loop() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == 'A' || c == 'W' || c == 'S' || c == 'N') {
      state = c;
      lastRx = millis();
    }
  }
  if (millis() - lastRx > 5000) state = 'X';

  if (state != shown) {            // update LCD only when state changes
    shown = state;
    switch (state) {
      case 'A': showLcd("Driver Awake", "Status: OK");        break;
      case 'W': showLcd("Drowsy Warning", "Stay Alert!");     break;
      case 'S': showLcd("Driver Sleeping", "WAKE UP !!!");    break;
      case 'N': showLcd("No Face Found", "Check Camera");     break;
      default:  showLcd("No PC Signal", "Check USB/App");     break;
    }
  }

  unsigned long t = millis();
  bool green = false, yellow = false, red = false, buzz = false;
  switch (state) {
    case 'A': green = true; break;
    case 'W': yellow = true; buzz = (t % 1000) < 120; break;      // short beep / s
    case 'S': red = (t % 400) < 200; buzz = (t % 400) < 250; break; // fast alarm
    case 'N': yellow = (t % 1000) < 500; break;
    default:  break;
  }
  digitalWrite(PIN_GREEN,  green);
  digitalWrite(PIN_YELLOW, yellow);
  digitalWrite(PIN_RED,    red);
  digitalWrite(PIN_BUZZER, buzz);
}
