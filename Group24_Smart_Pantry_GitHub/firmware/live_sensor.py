"""Run in RAM with mpremote; no calibration, inventory, Wi-Fi or file writes."""
from hx711 import HX711
from time import sleep_ms

sensor = HX711(18, 17)  # QT Py A0 DATA, A1 SCK
# Reset the HX711, then allow its 10 SPS output to settle.
sensor.reset()

while True:
    try:
        a = sensor.read_raw(2000, channel='A')
        b = sensor.read_raw(2000, channel='B')
        # One complete pair; never publish half a pair as a fresh tray reading.
        print('PANTRY_AB:%s,%s' % (a, b))
    except OSError as error:
        print('PANTRY_ERROR:' + str(error))
    sleep_ms(200)
