"""Run in RAM with mpremote; no calibration, inventory, Wi-Fi or file writes."""
from hx711 import HX711
from time import sleep_ms

sensor = HX711(18, 17)  # QT Py A0 DATA, A1 SCK
# Reset the HX711, then allow its 10 SPS output to settle.
sensor.clock.value(1)
sleep_ms(1)
sensor.clock.value(0)
sleep_ms(500)

while True:
    try:
        print('PANTRY_RAW:' + str(sensor.read_raw(2000)))
    except OSError as error:
        print('PANTRY_ERROR:' + str(error))
    sleep_ms(200)
