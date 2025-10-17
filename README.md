# Matrix / GW Instek APS‑7000 Series Controller (PyQt)

A cross‑platform PyQt GUI to control **Matrix / GW Instek APS‑7000 series** programmable AC power sources (e.g., APS‑7105/7100/7200/7300/7500/7110) via their **RS‑232** interface using the device’s **ASCII protocol**.

> ⚠️ **Safety**: These instruments output mains‑level voltages and currents. Operate only if you understand the risks. Follow the device manual, lab safety and general safety rules. You're responsible for safe wiring, load ratings, and protective earth.

## Features
- Connect to APS‑7000 series over **serial RS‑232**.
- **Auto‑identify** model and capability limits (`?MODEL`, `?MAXVOL`, `?MAXCUR`, `?MAXPOW`, `?MINFRE`, `?MAXFRE`) and clamp UI ranges accordingly.
- Set **Voltage**, **Frequency**, **Current limit**; toggle **Output ON/OFF**.
- Switch **Low/High** voltage range.
- Live measurements: **Vrms**, **Fr**, **Irms**, **Power**, **PF** (polled periodically).
- **Log panel** for status and errors.
- **Persistent defaults**: last used **port/baud/address** are saved with `QSettings` and restored on startup.

## Requirements
- Python 3.9+
- One of:
  - `PyQt5` or `PyQt6` (adjust imports if you switch, code should support both)
- `pyserial`

## Installation
```bash
# create/activate a venv 
pip install pyqt5 pyserial  # or: pip install pyqt6 pyserial
```

## Usage
1. On the instrument front panel (**SYSTEM** menu):
   - **Protocol**: `ASCII`
   - **Baud**: one of `2400, 4800, 9600, 19200, 38400`
2. Connect the RS‑232.
3. Run the GUI:
   ```bash
   python matrix7100_gui.py
   ```
4. Choose the **Serial Port**, **Baud**, and **Address**. Click **Connect**. Your last selections will be remembered next time.
5. Set voltage/frequency/current, select low/high range, and enable output.

### Serial parameters
- **8 data bits, no parity, 1 stop bit (8N1)**.
- The app uses the device’s documented ASCII commands. 

## License
MIT — see [LICENSE](LICENSE).
