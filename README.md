# 51 烧录助手

适用于普中 51 实验板上 **STC89C52RC** 的 Windows 烧录工具。通过 CH340 串口检测芯片、校验 Intel HEX 文件、写入程序，并在每个写入块后检查芯片返回的校验结果。

本工具针对 STC89C52RC/LE52RC 的芯片 ID `F002`。在普中实验板、CH340、STC89C52RC（引导版本 6.6C）上，使用 9600 波特率实际完成了 `new project.hex` 的烧录，并用独立程序再次检测到该芯片。其他芯片型号和引导版本尚未实测。

## 使用

1. 将实验板接入 USB，并打开板上 POWER1 电源开关。P5 处的两枚跳线帽分别连接 UTX–P30 和 URX–P31。
2. 从 [v1.0.0 发布页](https://github.com/2007user/puzhong-51-flasher/releases/tag/v1.0.0)下载 `Puzhong-51-Flasher-Windows.exe` 并双击运行，也可以按下文自行构建。
3. 选择显示为 `USB-SERIAL CH340` 的串口，保持默认的“普中板自动冷启动”和 9600 波特率。
4. 先点“检测芯片”，确认日志显示 ID `F002`。
5. 选取 Keil 生成的 `.hex` 文件，点“烧录程序”。烧录前会再次确认，因为操作会覆盖芯片现有程序。

自动冷启动通过原理图中的 CH340 RTS/DTR 控制电路完成。若自动检测无法联机，可选“手动开关 POWER1”，启动检测后关掉 POWER1 一秒再打开。USB 保持连接。

程序会拒绝不属于 8 KiB 程序区、校验错误或记录冲突的 HEX 文件。当芯片设置了“随程序擦除 EEPROM”选项时，程序会在擦除前停止。

## 从源码运行

Windows 上需要 Python 3.10 或更新版本，且安装时包含 Tk。

```powershell
python -m pip install -r requirements.txt
python flash51.py
```

## 自行构建 EXE

```powershell
python -m pip install pyinstaller==6.22.3
python -m PyInstaller --onefile --windowed --name 51烧录助手 --add-data "licenses;licenses" flash51.py
```

## 协议与许可

本项目使用 [stcgal 1.6](https://github.com/grigorig/stcgal) 实现 STC ISP 协议，并使用 pySerial 操作串口。项目源码以 MIT 许可发布。打包程序所含组件的许可见 `licenses/`。

如果只需要更广泛的 STC 芯片支持，可参考 [stcgal](https://github.com/grigorig/stcgal) 项目。本工具将操作流程固定在已验证的 STC89C52RC 开发板配置上。
