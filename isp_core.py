"""Intel HEX validation and STC89C52RC serial programming."""
import time
from pathlib import Path

import serial
from stcgal.protocols import Stc89Protocol, StcFramingException


CODE_BYTES = 8192


def read_hex(path):
    image = bytearray(b"\xff" * CODE_BYTES)
    occupied = set()
    base = 0
    ended = False
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        error = f"HEX 第 {number} 行"
        if ended or not line.startswith(":"):
            raise ValueError(f"{error} 位于结束记录之后或缺少起始符。")
        try:
            record = bytes.fromhex(line[1:])
        except ValueError as exc:
            raise ValueError(f"{error} 含有非法字符。") from exc
        if len(record) < 5 or len(line) != 1 + 2 * len(record) or record[0] + 5 != len(record) or sum(record) % 256:
            raise ValueError(f"{error} 长度或校验和错误。")
        offset = int.from_bytes(record[1:3], "big")
        kind, data = record[3], record[4:-1]
        if kind == 0:
            start = base + offset
            if start + len(data) > CODE_BYTES:
                raise ValueError(f"{error} 超出 STC89C52RC 的 8 KiB 程序区。")
            for address, value in enumerate(data, start):
                if address in occupied and image[address] != value:
                    raise ValueError(f"{error} 在 0x{address:04X} 存在冲突数据。")
                image[address] = value
                occupied.add(address)
        elif kind == 1 and offset == 0 and not data:
            ended = True
        elif kind in (2, 4) and offset == 0 and len(data) == 2:
            base = int.from_bytes(data, "big") << (4 if kind == 2 else 16)
        elif kind in (3, 5) and offset == 0 and len(data) == 4:
            continue
        else:
            raise ValueError(f"{error} 记录类型或地址无效。")
    if not ended or not occupied:
        raise ValueError("HEX 缺少结束记录或程序数据。")
    return bytes(image[:max(occupied) + 1]), len(occupied)


def connect(link, rate, automatic, log, cancelled, wait_seconds):
    protocol = Stc89Protocol(link.port, 2400, rate)
    protocol.ser = link
    if automatic:
        log("自动冷启动：请保持 POWER1 打开。")
        link.rts = True
        link.dtr = False
        time.sleep(0.85)
        link.reset_input_buffer()
        link.dtr = True
    else:
        log("正在等待手动冷启动。请将 POWER1 关一秒再打开，保持 USB 连接。")
        link.reset_input_buffer()
    timeout = time.monotonic() + wait_seconds
    last_error = ""
    while time.monotonic() < timeout:
        if cancelled():
            raise InterruptedError("已取消等待。")
        link.write(b"\x7f")
        time.sleep(.03)
        if not link.in_waiting:
            continue
        try:
            packet = protocol.get_status_packet()
        except (StcFramingException, serial.SerialTimeoutException) as exc:
            last_error = str(exc)
            continue
        if len(packet) < 23:
            last_error = "芯片状态帧过短"
            continue
        if packet[20:22] != b"\xf0\x02":
            raise ValueError(f"检测到芯片 ID {packet[20:22].hex().upper()}，本工具仅支持 STC89C52RC/LE52RC（F002）。")
        protocol.status_packet = packet
        protocol.initialize_model()
        protocol.initialize()
        log(f"已识别 STC89C52RC/LE52RC，ID F002，引导版本 {protocol.mcu_bsl_version}，时钟 {protocol.mcu_clock_hz / 1e6:.3f} MHz。")
        link.timeout = 8
        return protocol
    if last_error:
        raise TimeoutError(f"串口有数据，但未收到有效芯片状态帧（{last_error}）。请检查 P5 接触并重试。")
    raise TimeoutError("串口已打开，但芯片没有回应。请尝试手动冷启动，并检查 P5 的 1–2、3–4 跳线。")


def operate(port, rate, automatic, data, log, progress, cancelled=lambda: False, wait_seconds=30):
    if data is not None and not 0 < len(data) <= CODE_BYTES:
        raise ValueError("程序大小必须在 1 至 8192 字节之间。")
    link = serial.Serial(port=None, baudrate=2400, timeout=.45, write_timeout=2)
    link.port = port
    link.dtr = link.rts = True
    try:
        link.open()
    except serial.SerialException as exc:
        raise OSError(f"无法打开 {port}，请检查 USB 连接并关闭占用串口的软件。{exc}") from exc
    with link:
        log(f"{port} 已打开，正在以 2400 波特率检测芯片。")
        protocol = connect(link, rate, automatic, log, cancelled, wait_seconds)
        if data is None:
            protocol.disconnect()
            return
        try:
            if protocol.options.get_ee_erase():
                raise ValueError("芯片已启用随程序擦除 EEPROM。本次写入已停止，以保留 EEPROM 数据。")
            padded = data + b"\xff" * (-len(data) % 512)
            protocol.progress_cb = lambda pos, block, total: progress(min(total, pos + block), total)
            log(f"正在协商写入速率 {rate}。")
            protocol.handshake()
            log(f"正在擦除本次写入所需的 {len(padded)} 字节程序区。")
            protocol.erase_flash(len(padded), protocol.model.code)
            log("正在写入程序并核对每一块的芯片应答校验和。")
            protocol.program_flash(padded)
            log("正在写回芯片原有选项。")
            protocol.program_options()
        except Exception:
            try:
                protocol.disconnect()
            except Exception:
                pass  # Keep the transfer error; the outer context closes the port.
            raise
        protocol.disconnect()
