#!/usr/bin/env python3
"""
PyQt GUI to control Matrix 7100 series AC power sources over a serial
interface.  The application automatically interrogates the connected device
for its capabilities and adjusts its controls to the appropriate voltage,
current and frequency ranges.

This program uses the ASCII protocol documented in the Matrix APS‑4000/APS‑7000
series user manual.  The relevant commands are summarised below for
reference:

    Command    Description
    -------    -----------
    ?MAXPOW    Read maximum output power (VA) of the machine
    ?MAXVOL    Read maximum output voltage
    ?MAXCUR    Read maximum output current (high range)
    ?MAXFRE    Read maximum output frequency
    ?MINFRE    Read minimum output frequency
    ?MODEL     Read model identifier, e.g. "APS‑7100"
    PON        Enable output
    POFF       Disable output
    SVOL n     Set output voltage to n volts (0–310 depending on model)
    SFRE n     Set output frequency to n hertz (45–500 depending on model)
    SCUR n     Set current limit to n amps
    ?SVOL      Query currently set output voltage
    ?SFRE      Query currently set output frequency
    ?SCUR      Query currently set current limit
    ?MVOL      Read measured output voltage
    ?MFRE      Read measured output frequency
    ?MCUR      Read measured output current
    ?MPF       Read measured power factor
    ?MP0W      Read measured real power
    SSHIFTL    Switch to low voltage range (0–150 V)
    SSHIFTH    Switch to high voltage range (0–310 V)

The device supports both ASCII and binary protocols; this GUI focuses on
the ASCII command set because it is human readable and sufficient for
setting the major operating parameters.  Upon connection the GUI polls
the device for its maximum ratings and adapts the ranges of its spin
controls accordingly.  It also displays real‑time measurements by
periodically querying the meter functions.

This script is designed to be run under Python 3 with PyQt5 installed.  It
relies on the `pyserial` package to provide serial port access.

For more details on the Matrix APS‑7000 series command protocol see the
user manual.
"""

import sys
import threading
from dataclasses import dataclass
from typing import Optional, Any

from PyQt5.QtCore import QObject, QThread, QSettings, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QMessageBox,
)


# Application identity for QSettings
ORG_NAME = "OpenLab"
APP_NAME = "MatrixAPS7100GUI"


try:
    import serial
    import serial.tools.list_ports
except ImportError:
    serial = None  # type: ignore


@dataclass
class DeviceInfo:
    """Holds capability information returned from the power source."""

    model: str
    max_power: float  # VA
    max_voltage: float  # volts (high range)
    max_current: float  # amps (high range)
    min_freq: float  # hertz
    max_freq: float  # hertz

    @property
    def low_range_current(self) -> float:
        """Compute the low‑range current using the rated power.

        The APS‑7000 specification table lists the maximum currents in the
        low (L) and high (H) voltage ranges.  For example, the 1 kVA
        model supplies 8.4 A at 120 V and 4.2 A at 240 V【648950413550741†L285-L302】.
        This suggests that the rated low‑range current is approximately
        `P / 120 V`, while the high‑range current is `P / 240 V`.  When
        the maximum power is known, computing `max_power / 120` yields
        a more accurate low‑range current.  If `max_power` is zero or
        unavailable, fall back to the doubling rule described in the
        manual’s discussion of range switching【648950413550741†L444-L447】.
        """
        # If we have a non‑zero power rating, derive the low‑range current
        if self.max_power > 0:
            return self.max_power / 120.0
        # Otherwise approximate by doubling the high‑range current
        return self.max_current * 2

    @property
    def low_range_voltage(self) -> float:
        """The low voltage range always spans 0–150 V for APS‑7000 series."""
        return 150.0


class Matrix7100Serial:
    """Handles low‑level communication with a Matrix 7100 series power source."""

    def __init__(
        self, port: str, baudrate: int = 9600, address: int = 1, timeout: float = 1.0
    ) -> None:
        self.port_name = port
        self.baudrate = baudrate
        self.address = address
        self.timeout = timeout
        self.ser: Optional[Any] = None
        self.lock = threading.Lock()

    def open(self) -> None:
        if serial is None:
            raise RuntimeError("pyserial is not available; cannot open serial port")
        self.ser = serial.Serial(self.port_name, self.baudrate, timeout=self.timeout)

    def close(self) -> None:
        if self.ser:
            self.ser.close()
            self.ser = None

    def send_command(self, cmd: str) -> str:
        """Send a command and return the response string.

        The APS‑7000 ASCII protocol expects commands terminated by CR/LF and
        returns lines terminated likewise.  We send the command, then read
        until a newline character or until the timeout expires.  Access is
        protected by a lock because the serial port is not threadsafe.
        """
        if not self.ser:
            raise RuntimeError("Serial port not open")
        full_cmd = f"{cmd}\r\n".encode("ascii")
        with self.lock:
            self.ser.write(full_cmd)
            # read a line of response; devices typically echo the command
            # followed by the value or just return the value.  We strip
            # whitespace from both ends.
            resp = self.ser.readline().decode("ascii", errors="ignore").strip()
        return resp

    # High‑level query methods
    def query_float(self, cmd: str) -> float:
        resp = self.send_command(cmd)
        try:
            return float(resp)
        except ValueError:
            raise RuntimeError(f"Unexpected response to {cmd!r}: {resp!r}")

    def get_model(self) -> str:
        return self.send_command("?MODEL")

    def get_max_power(self) -> float:
        return self.query_float("?MAXPOW")

    def get_max_voltage(self) -> float:
        return self.query_float("?MAXVOL")

    def get_max_current(self) -> float:
        return self.query_float("?MAXCUR")

    def get_min_frequency(self) -> float:
        return self.query_float("?MINFRE")

    def get_max_frequency(self) -> float:
        return self.query_float("?MAXFRE")

    def power_on(self) -> None:
        self.send_command("PON")

    def power_off(self) -> None:
        self.send_command("POFF")

    def set_voltage(self, volts: float) -> None:
        self.send_command(f"SVOL {volts:.2f}")

    def set_frequency(self, freq: float) -> None:
        self.send_command(f"SFRE {freq:.2f}")

    def set_current_limit(self, current: float) -> None:
        self.send_command(f"SCUR {current:.3f}")

    def switch_low_range(self) -> None:
        self.send_command("SSHIFTL")

    def switch_high_range(self) -> None:
        self.send_command("SSHIFTH")

    # Measurement queries
    def read_set_voltage(self) -> float:
        return self.query_float("?SVOL")

    def read_set_frequency(self) -> float:
        return self.query_float("?SFRE")

    def read_set_current(self) -> float:
        return self.query_float("?SCUR")

    def read_meas_voltage(self) -> float:
        return self.query_float("?MVOL")

    def read_meas_frequency(self) -> float:
        return self.query_float("?MFRE")

    def read_meas_current(self) -> float:
        return self.query_float("?MCUR")

    def read_meas_power(self) -> float:
        return self.query_float("?MP0W")

    def read_meas_pf(self) -> float:
        return self.query_float("?MPF")


class MeasurementWorker(QThread):
    """Background thread that periodically polls the device for measurements."""

    measurementUpdated = pyqtSignal(float, float, float, float, float)
    # emitted when a measurement error occurs; carries the exception message
    errorOccurred = pyqtSignal(str)

    def __init__(
        self,
        device: Matrix7100Serial,
        interval_ms: int = 1000,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.device = device
        self.interval_ms = interval_ms
        self.running = False

    def startPolling(self) -> None:
        self.running = True
        if not self.isRunning():
            self.start()

    def stopPolling(self) -> None:
        self.running = False
        self.wait()

    def run(self) -> None:
        while self.running:
            try:
                volts = self.device.read_meas_voltage()
                freq = self.device.read_meas_frequency()
                current = self.device.read_meas_current()
                power = self.device.read_meas_power()
                pf = self.device.read_meas_pf()
                self.measurementUpdated.emit(volts, freq, current, power, pf)
            except Exception as exc:
                # Emit an error message so the main window can log it
                self.errorOccurred.emit(str(exc))
            self.msleep(self.interval_ms)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Matrix APS‑7100 Series Controller")
        self.device: Optional[Matrix7100Serial] = None
        self.dev_info: Optional[DeviceInfo] = None
        self.poller: Optional[MeasurementWorker] = None
        self.settings = QSettings(ORG_NAME, APP_NAME)
        self._setup_ui()

    def _setup_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout()
        central.setLayout(main_layout)

        # Connection group
        conn_group = QGroupBox("Connection")
        conn_layout = QGridLayout()
        conn_group.setLayout(conn_layout)
        main_layout.addWidget(conn_group)

        # Port selection
        port_label = QLabel("Serial Port:")
        self.port_combo = QComboBox()
        self._refresh_ports()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self._refresh_ports)
        conn_layout.addWidget(port_label, 0, 0)
        conn_layout.addWidget(self.port_combo, 0, 1)
        conn_layout.addWidget(refresh_btn, 0, 2)

        # Baud rate
        baud_label = QLabel("Baud Rate:")
        self.baud_combo = QComboBox()
        for rate in [2400, 4800, 9600, 19200, 38400]:
            self.baud_combo.addItem(str(rate))
        self.baud_combo.setCurrentText("9600")
        conn_layout.addWidget(baud_label, 1, 0)
        conn_layout.addWidget(self.baud_combo, 1, 1)

        # Device ID
        addr_label = QLabel("Device ID:")
        self.addr_spin = QSpinBox()
        self.addr_spin.setRange(1, 30)
        self.addr_spin.setValue(1)
        conn_layout.addWidget(addr_label, 2, 0)
        conn_layout.addWidget(self.addr_spin, 2, 1)

        # Restore saved serial defaults
        try:
            last_port = self.settings.value("serial/port", "", type=str)
        except TypeError:
            # PyQt on some platforms may not accept type=; fallback
            last_port = str(self.settings.value("serial/port", ""))
        try:
            last_baud = self.settings.value("serial/baud", 9600, type=int)
        except TypeError:
            v = self.settings.value("serial/baud", 9600)
            last_baud = int(v) if v is not None else 9600
        try:
            last_addr = self.settings.value("serial/address", 1, type=int)
        except TypeError:
            v = self.settings.value("serial/address", 1)
            last_addr = int(v) if v is not None else 1

        if last_port:
            idx = self.port_combo.findText(last_port)
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
        idx_baud = self.baud_combo.findText(str(last_baud))
        if idx_baud >= 0:
            self.baud_combo.setCurrentIndex(idx_baud)
        try:
            self.addr_spin.setValue(int(last_addr))
        except Exception:
            pass

        # Connect/disconnect button
        self.conn_button = QPushButton("Connect")
        self.conn_button.clicked.connect(self.on_connect_clicked)
        conn_layout.addWidget(self.conn_button, 3, 0, 1, 3)

        # Device info group
        info_group = QGroupBox("Device Information")
        info_layout = QGridLayout()
        info_group.setLayout(info_layout)
        main_layout.addWidget(info_group)
        self.model_label = QLabel("Model: –")
        self.power_label = QLabel("Power: –")
        self.voltage_range_label = QLabel("Voltage range: –")
        self.current_range_label = QLabel("Current range: –")
        self.freq_range_label = QLabel("Frequency range: –")
        info_layout.addWidget(self.model_label, 0, 0)
        info_layout.addWidget(self.power_label, 0, 1)
        info_layout.addWidget(self.voltage_range_label, 1, 0)
        info_layout.addWidget(self.current_range_label, 1, 1)
        info_layout.addWidget(self.freq_range_label, 2, 0)

        # Control group
        ctrl_group = QGroupBox("Settings")
        ctrl_layout = QGridLayout()
        ctrl_group.setLayout(ctrl_layout)
        main_layout.addWidget(ctrl_group)

        # Voltage
        v_label = QLabel("Set Voltage (V):")
        self.vol_spin = QDoubleSpinBox()
        self.vol_spin.setDecimals(2)
        self.vol_spin.setRange(0.0, 310.0)
        self.vol_spin.setSingleStep(0.1)
        ctrl_layout.addWidget(v_label, 0, 0)
        ctrl_layout.addWidget(self.vol_spin, 0, 1)

        # Frequency
        f_label = QLabel("Set Frequency (Hz):")
        self.freq_spin = QDoubleSpinBox()
        self.freq_spin.setDecimals(2)
        self.freq_spin.setRange(45.0, 500.0)
        self.freq_spin.setSingleStep(0.1)
        ctrl_layout.addWidget(f_label, 1, 0)
        ctrl_layout.addWidget(self.freq_spin, 1, 1)

        # Current limit
        i_label = QLabel("Current Limit (A):")
        self.curr_spin = QDoubleSpinBox()
        self.curr_spin.setDecimals(3)
        self.curr_spin.setRange(0.0, 10.0)
        self.curr_spin.setSingleStep(0.1)
        ctrl_layout.addWidget(i_label, 2, 0)
        ctrl_layout.addWidget(self.curr_spin, 2, 1)

        # Range selection
        range_label = QLabel("Voltage Range:")
        self.range_combo = QComboBox()
        self.range_combo.addItems(["Low (0–150 V)", "High (0–310 V)"])
        self.range_combo.currentIndexChanged.connect(self.on_range_changed)
        ctrl_layout.addWidget(range_label, 3, 0)
        ctrl_layout.addWidget(self.range_combo, 3, 1)

        # Apply button
        self.apply_btn = QPushButton("Apply Settings")
        self.apply_btn.clicked.connect(self.on_apply_clicked)
        ctrl_layout.addWidget(self.apply_btn, 4, 0, 1, 2)

        # Output toggle
        self.output_btn = QPushButton("Output ON")
        self.output_btn.setCheckable(True)
        self.output_btn.clicked.connect(self.on_output_toggled)
        ctrl_layout.addWidget(self.output_btn, 5, 0, 1, 2)

        # Measurement group
        meas_group = QGroupBox("Measurements")
        meas_layout = QGridLayout()
        meas_group.setLayout(meas_layout)
        main_layout.addWidget(meas_group)
        self.meas_v_label = QLabel("V: –")
        self.meas_f_label = QLabel("F: –")
        self.meas_i_label = QLabel("I: –")
        self.meas_p_label = QLabel("P: –")
        self.meas_pf_label = QLabel("PF: –")
        meas_layout.addWidget(self.meas_v_label, 0, 0)
        meas_layout.addWidget(self.meas_i_label, 0, 1)
        meas_layout.addWidget(self.meas_p_label, 0, 2)
        meas_layout.addWidget(self.meas_f_label, 1, 0)
        meas_layout.addWidget(self.meas_pf_label, 1, 1)

        # Log output
        log_group = QGroupBox("Log")
        log_layout = QVBoxLayout()
        log_group.setLayout(log_layout)
        main_layout.addWidget(log_group)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        log_layout.addWidget(self.log_text)

    def _refresh_ports(self) -> None:
        self.port_combo.clear()
        if serial is None:
            self.port_combo.addItem("pyserial missing")
            return
        ports = serial.tools.list_ports.comports()
        for p in ports:
            self.port_combo.addItem(p.device)
        if not ports:
            self.port_combo.addItem("No ports found")

    def log(self, msg: str) -> None:
        self.log_text.append(msg)

    def on_connect_clicked(self) -> None:
        if self.device is None:
            # Connect
            port = self.port_combo.currentText()
            try:
                baud = int(self.baud_combo.currentText())
            except ValueError:
                baud = 9600
            addr = self.addr_spin.value()
            try:
                dev = Matrix7100Serial(port, baudrate=baud, address=addr)
                dev.open()
            except Exception as exc:
                QMessageBox.critical(self, "Connection Error", str(exc))
                return
            self.device = dev

            # Persist last-used connection parameters
            self.settings.setValue("serial/port", port)
            self.settings.setValue("serial/baud", baud)
            self.settings.setValue("serial/address", addr)
            self.conn_button.setText("Disconnect")
            self.log(f"Connected to {port} at {baud} baud")
            self._query_device_info()
            # start polling
            self.poller = MeasurementWorker(self.device, interval_ms=1000)
            # update measurement labels on each poll
            self.poller.measurementUpdated.connect(self.update_measurements)
            # append any error messages from the worker to the log
            self.poller.errorOccurred.connect(
                lambda msg: self.log(f"Measurement error: {msg}")
            )
            self.poller.startPolling()
        else:
            # Disconnect
            if self.poller:
                self.poller.stopPolling()
                self.poller = None
            if self.device:
                try:
                    self.device.close()
                except Exception:
                    pass
            self.device = None
            self.dev_info = None
            self.conn_button.setText("Connect")
            self.model_label.setText("Model: –")
            self.power_label.setText("Power: –")
            self.voltage_range_label.setText("Voltage range: –")
            self.current_range_label.setText("Current range: –")
            self.freq_range_label.setText("Frequency range: –")
            self.log("Disconnected")

    def _query_device_info(self) -> None:
        assert self.device is not None
        try:
            model = self.device.get_model()
            max_pow = self.device.get_max_power()
            max_vol = self.device.get_max_voltage()
            max_cur = self.device.get_max_current()
            min_freq = self.device.get_min_frequency()
            max_freq = self.device.get_max_frequency()
            self.dev_info = DeviceInfo(
                model=model,
                max_power=max_pow,
                max_voltage=max_vol,
                max_current=max_cur,
                min_freq=min_freq,
                max_freq=max_freq,
            )
            # Update UI ranges
            self.model_label.setText(f"Model: {model}")
            self.power_label.setText(f"Power: {max_pow:.0f} VA")
            self.voltage_range_label.setText(
                f"Voltage range: 0–{self.dev_info.low_range_voltage:.0f} V (low) / 0–{max_vol:.0f} V (high)"
            )
            self.current_range_label.setText(
                f"Current range: 0–{self.dev_info.low_range_current:.2f} A (low) / 0–{max_cur:.2f} A (high)"
            )
            self.freq_range_label.setText(
                f"Frequency range: {min_freq:.1f}–{max_freq:.1f} Hz"
            )
            # adjust spin ranges
            self.vol_spin.setRange(0.0, max_vol)
            self.freq_spin.setRange(min_freq, max_freq)
            self.curr_spin.setRange(0.0, self.dev_info.low_range_current)
            self.curr_spin.setValue(self.dev_info.low_range_current)
            # start in low range
            self.range_combo.setCurrentIndex(0)
            self.log(
                f"Device {model} detected: {max_pow} VA, {max_vol} V, {max_cur} A, freq {min_freq}-{max_freq} Hz"
            )
        except Exception as exc:
            QMessageBox.warning(
                self, "Query Error", f"Failed to read device info: {exc}"
            )

    def on_apply_clicked(self) -> None:
        if not self.device or not self.dev_info:
            return
        voltage = self.vol_spin.value()
        freq = self.freq_spin.value()
        current = self.curr_spin.value()
        try:
            self.device.set_voltage(voltage)
            self.device.set_frequency(freq)
            self.device.set_current_limit(current)
            self.log(
                f"Applied settings: V={voltage:.2f}, F={freq:.2f}, I={current:.3f}"
            )
        except Exception as exc:
            QMessageBox.warning(self, "Apply Error", str(exc))

    def on_output_toggled(self, checked: bool) -> None:
        if not self.device:
            self.output_btn.setChecked(False)
            return
        try:
            if checked:
                self.device.power_on()
                self.output_btn.setText("Output OFF")
                self.log("Output enabled")
            else:
                self.device.power_off()
                self.output_btn.setText("Output ON")
                self.log("Output disabled")
        except Exception as exc:
            QMessageBox.warning(self, "Output Error", str(exc))
            # revert state if command fails
            self.output_btn.setChecked(not checked)

    def on_range_changed(self, index: int) -> None:
        if not self.device or not self.dev_info:
            return
        try:
            if index == 0:
                # low range
                self.device.switch_low_range()
                self.vol_spin.setMaximum(self.dev_info.low_range_voltage)
                self.curr_spin.setMaximum(self.dev_info.low_range_current)
            else:
                # high range
                self.device.switch_high_range()
                self.vol_spin.setMaximum(self.dev_info.max_voltage)
                self.curr_spin.setMaximum(self.dev_info.max_current)
            rnge = "low" if index == 0 else "high"
            self.log(f"Switched to {rnge} voltage range")
        except Exception as exc:
            QMessageBox.warning(self, "Range Error", str(exc))

    def update_measurements(
        self, volts: float, freq: float, current: float, power: float, pf: float
    ) -> None:
        self.meas_v_label.setText(f"V: {volts:.2f} V")
        self.meas_f_label.setText(f"F: {freq:.2f} Hz")
        self.meas_i_label.setText(f"I: {current:.3f} A")
        self.meas_p_label.setText(f"P: {power:.2f} W")
        self.meas_pf_label.setText(f"PF: {pf:.3f}")


def main() -> None:
    app = QApplication(sys.argv)
    win = MainWindow()
    win.resize(800, 600)
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
