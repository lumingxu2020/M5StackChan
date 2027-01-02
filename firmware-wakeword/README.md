# 自定义本体离线唤醒词（macOS 一键编译与烧录）

默认出厂的 M5Stack StackChan 固件只支持英文唤醒词 **“Hi, StackChan”**，且手机端 StackChan World 的「AI 智能体名称」仅改变对话自称，不会修改离线唤醒词。

本目录提供一套在 **任意 macOS（Apple Silicon / Intel）** 上可复现的一键工具与补丁，基于官方开源仓库 [m5stack/StackChan](https://github.com/m5stack/StackChan)（MIT），将机器人本体的离线唤醒模型切换为轻量级中文 **MultiNet5 (`mn5q8_cn`)**，从而支持自定义任意中文拼音唤醒词（例如「你好吉米」「你好小智」「你好慕斯」）。

## 刷机前必读（影响范围与回退方式）

| 项目 | 刷入本固件后的表现 |
| --- | --- |
| 自定义离线唤醒词 | 支持任意中文拼音（推荐 3～4 个字，如 `ni hao ji mi`） |
| AI Agent 语音对话与小智 MCP | 正常，继续无缝对接本仓库的 Mac Gateway |
| 原有 Wi-Fi 与小智绑定 | 烧录跳过 `nvs` 分区，原有配置自动保留 |
| 机身屏幕表情、舵机、陀螺仪晃动 | 正常（且修复了音频满载抢占 IMU/I2C 的问题） |
| 手机 StackChan World 的 AI 智能体设置 | 正常（音色、模型、MCP 接入地址等） |
| 手机 StackChan World 的 AVATAR 远程遥控 | **不可用**（官方公开源码不含私有签名密钥，详见 [m5stack/StackChan#134](https://github.com/m5stack/StackChan/issues/134)） |
| 刷回官方出厂固件 | 随时可用官方 **M5Burner** 一键刷回出厂版本 |

> [!WARNING]
> 刷入自定义唤醒词固件后，请勿在手机 App 中触发官方固件 OTA 升级，否则会被覆盖回原厂的 `Hi, StackChan`。

## 环境要求

- macOS（已验证 Apple Silicon M 系列，Intel 同样适用）
- `git` 与 `python3`（macOS 命令行工具或 Homebrew）
- 约 **4～5 GB** 可用磁盘空间（用于首次自动安装 ESP-IDF v6.1.1 工具链与编译缓存）
- 一根**支持数据传输的 USB 线**（若双头 USB-C 充电线无反应，强烈建议改用 **USB-A 转 USB-C 数据线** + 转接头/扩展坞）

## 快速开始（一条命令）

```bash
cd firmware-wakeword
chmod +x build_and_flash.sh

# 将唤醒词改为「你好吉米」并自动检测串口烧录
./build_and_flash.sh --pinyin "ni hao ji mi" --display "你好吉米"
```

首次运行会自动完成：
1. 拉取并安装 **ESP-IDF v6.1.1 (`esp32s3`)** 工具链（已自动绕过 macOS Apple Silicon 上非必需的 `esp-clangd` 拦截问题）；
2. 拉取官方 `m5stack/StackChan` 锁定提交与子仓库依赖（`fetch_repos.py`）；
3. 自动应用 `patches/` 下的稳定性补丁；
4. 生成 `sdkconfig.defaults.local`、编译并校验 `generated_assets.bin`；
5. 自动识别 `/dev/cu.usbmodem*` 并烧录 5 个分区（不擦除 `nvs`）。

### 常用参数

```bash
# 只编译，稍后再插设备烧录
./build_and_flash.sh --pinyin "ni hao xiao ji" --display "你好小吉" --build-only

# 已编译好，直接烧录到指定串口
./build_and_flash.sh --flash-only --port /dev/cu.usbmodem212201

# 调整唤醒灵敏度（1~99，越小越灵敏，默认 20；容易误唤醒可调高到 25~35）
./build_and_flash.sh --pinyin "ni hao ji mi" --display "你好吉米" --threshold 25
```

## 进入 USB 下载模式（如果 Mac 检测不到串口）

1. 插好数据线（官方推荐插在**底座 USB-C 口**防舵机拉扯，也可以尝试核心主机侧面的 USB-C 口）。
2. 找到底部 microSD 卡槽旁的 **`RST` 按钮**，**长按约 3 秒**，看到旁边指示灯亮**绿灯**后松手；绿灯熄灭即进入下载模式。
3. 检查 macOS「系统设置 → 隐私与安全性 → 允许配件连接」，确保未拦截新 USB 设备。
4. 在终端执行 `ls /dev/cu.usbmodem*` 确认出现串口后，运行 `./build_and_flash.sh --flash-only`。

## 补丁技术说明

直接开启官方源码的 MultiNet 自定义唤醒词在 StackChan CoreS3 上会遇到分区超限、内部 SRAM 耗尽崩溃、CPU 1 过载及 I2C 超时等问题。本目录的 2 个补丁已针对真机逐项修复并实测稳定运行：

1. [stackchan-firmware.patch](patches/stackchan-firmware.patch)：
   - `firmware/partitions.csv`：利用 16 MB Flash 尾部未用空间，将 `assets` 分区从 `4M` 扩至 `5M`，同时保持 `nvs`、`ota_0`、`ota_1` 偏移完全不变；
   - `firmware/main/hal/hal.cpp`：进入 AI Agent 时释放闲置的 BLE 控制器内存；
   - `firmware/main/hal/hal_imu.cpp`：将 BMI270 陀螺仪/加速度计轮询任务迁至 Core 0，避免被 Core 1 音频推理抢占导致共享 I2C 总线超时，并增加异常计数告警。
2. [xiaozhi-vad-multinet.patch](patches/xiaozhi-vad-multinet.patch)：
   - `afe_audio_engine.h/.cc`：启用 AFE WebRTC **`VAD_MODE_3`** 抗底噪门控 + 384 ms 预缓冲，安静时不再空跑 MultiNet 推理；将 4 KB `audio_afe` 任务栈移入内部 SRAM 提速；播报回复期间暂停 MultiNet，避免抢占解码 CPU。
3. `sdkconfig.defaults.local`（脚本自动生成）：
   - 选用轻量低内存的中文 **`mn5q8_cn`（MultiNet5 量化版）**，配合 `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=64` 保持 30+ KB 内部 SRAM 余量，彻底杜绝进入 AI Agent 后 OOM 重启。
