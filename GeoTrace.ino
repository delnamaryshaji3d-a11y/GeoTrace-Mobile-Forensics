
#include <TinyGPS++.h>

#define GPS_RX 16
#define GPS_TX 17
#define LED_PIN 4
#define BUTTON_PIN 5

TinyGPSPlus gps;
HardwareSerial gpsSerial(1);

bool simulated = true;
bool lastButton = HIGH;

unsigned long lastRecord = 0;
unsigned long lastPress = 0;

int recordID = 0;
int indexNo = 0;

struct Location {
  const char* timestamp;
  double latitude;
  double longitude;
  const char* place;
};

Location locations[] = {
  {"2026-12-11T09:00:00+05:30", 12.9352, 77.6245, "Location A"},
  {"2026-12-11T09:10:00+05:30", 12.9385, 77.6200, "Location B"},
  {"2026-12-11T09:20:00+05:30", 12.9450, 77.6150, "Location C"},
  {"2026-12-11T09:30:00+05:30", 12.9520, 77.6080, "Location D"},
  {"2026-12-11T09:40:00+05:30", 12.9600, 77.6010, "Location E"},
  {"2026-12-11T09:50:00+05:30", 12.9716, 77.5946, "Location F"}
};

const int total =
  sizeof(locations) / sizeof(locations[0]);

void sendRecord(
  const char* timestamp,
  double lat,
  double lon,
  const char* place,
  const char* source
) {
  recordID++;

  Serial.print("{\"id\":");
  Serial.print(recordID);

  Serial.print(",\"timestamp\":\"");
  Serial.print(timestamp);

  Serial.print("\",\"latitude\":");
  Serial.print(lat, 6);

  Serial.print(",\"longitude\":");
  Serial.print(lon, 6);

  Serial.print(",\"location\":\"");
  Serial.print(place);

  Serial.print("\",\"source\":\"");
  Serial.print(source);

  Serial.println("\"}");
}

void setup() {
  Serial.begin(115200);

  gpsSerial.begin(
    9600, SERIAL_8N1, GPS_RX, GPS_TX
  );

  pinMode(LED_PIN, OUTPUT);
  pinMode(BUTTON_PIN, INPUT_PULLUP);

  digitalWrite(LED_PIN, HIGH);

  delay(1000);

  Serial.println(
    "{\"status\":\"GEOTRACE_READY\"}"
  );

  Serial.println(
    "{\"mode\":\"SIMULATED\"}"
  );
}

void loop() {

  // Read incoming GPS data
  while (gpsSerial.available()) {
    gps.encode(gpsSerial.read());
  }

  // Check push button
  bool button = digitalRead(BUTTON_PIN);

  if (lastButton == HIGH &&
      button == LOW &&
      millis() - lastPress > 250) {

    simulated = !simulated;
    lastPress = millis();

    digitalWrite(
      LED_PIN, simulated ? HIGH : LOW
    );

    if (simulated) {
      Serial.println(
        "{\"mode\":\"SIMULATED\"}"
      );
    } else {
      Serial.println(
        "{\"mode\":\"LIVE_GPS\"}"
      );
    }
  }

  lastButton = button;

  // Generate one record every 3 seconds
  if (millis() - lastRecord < 3000) {
    return;
  }

  lastRecord = millis();

  if (simulated) {

    Location loc = locations[indexNo];

    sendRecord(
      loc.timestamp,
      loc.latitude,
      loc.longitude,
      loc.place,
      "SIMULATED"
    );

    indexNo = (indexNo + 1) % total;

  } else {

    if (gps.location.isValid() &&
        gps.location.age() < 5000 &&
        gps.date.isValid() &&
        gps.time.isValid() &&
        gps.date.age() < 5000 &&
        gps.time.age() < 5000) {

      char timestamp[30];

      snprintf(
        timestamp,
        sizeof(timestamp),
        "%04d-%02d-%02dT%02d:%02d:%02dZ",
        gps.date.year(),
        gps.date.month(),
        gps.date.day(),
        gps.time.hour(),
        gps.time.minute(),
        gps.time.second()
      );

      sendRecord(
        timestamp,
        gps.location.lat(),
        gps.location.lng(),
        "GPS Position",
        "LIVE_GPS"
      );

    } else {

      Serial.print(
        "{\"status\":\"WAITING_FOR_GPS_FIX\","
      );

      Serial.print("\"satellites\":");
      Serial.print(gps.satellites.value());

      Serial.print(",\"gps_chars\":");
      Serial.print(gps.charsProcessed());

      Serial.println("}");
    }
  }
}
