import threading
import time
import serial
import serial.tools.list_ports as list_ports


class Arduino:
    def __init__(self, port=None, baud=9600):
        self.ser = None
        self.configured_port = port
        self.port = None
        self.baud = baud
        self._lock = threading.Lock()
        self._last_attempt = 0.0
        self._connect(initial=True)

    @property
    def connected(self):
        return self.ser is not None and self.ser.is_open

    @staticmethod
    def _auto_detect():
        for p in list_ports.comports():
            desc = (p.description or "") + " " + (p.manufacturer or "")
            if any(k in desc for k in ("Arduino", "CH340", "USB Serial", "USB-SERIAL", "FTDI", "CP210", "wch")):
                return p.device
        return None

    def _connect(self, initial=False):
        self._last_attempt = time.time()
        target = self.configured_port or self._auto_detect()
        if not target:
            if initial:
                print("[Arduino] not found - running without hardware")
            return False
        try:
            ser = serial.Serial(target, self.baud, timeout=1)
            time.sleep(2)            # Uno resets when the port opens
            self.ser = ser
            self.port = target
            print("[Arduino] connected on", target)
            return True
        except Exception as e:
            print("[Arduino] cannot open", target, "-", e)
            self.ser = None
            return False

    def send(self, code):
        with self._lock:
            if not self.ser or not self.ser.is_open:
                if time.time() - self._last_attempt >= 3.0:
                    self._connect(initial=False)
                if not self.ser:
                    return
            try:
                self.ser.write(code.encode())
            except Exception as e:
                print("[Arduino] write failed:", e)
                try:
                    self.ser.close()
                except Exception:
                    pass
                self.ser = None
