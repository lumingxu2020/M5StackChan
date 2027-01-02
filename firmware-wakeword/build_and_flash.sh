#!/usr/bin/env bash
set -euo pipefail

# One-command macOS builder & flasher for custom on-device Chinese wake words
# on M5Stack StackChan (ESP32-S3 CoreS3).
#
# Usage:
#   ./build_and_flash.sh --pinyin "ni hao ji mi" --display "你好吉米"
#   ./build_and_flash.sh --pinyin "ni hao xiao ji" --display "你好小吉" --threshold 20 --build-only
#   ./build_and_flash.sh --flash-only --port /dev/cu.usbmodem212201

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PATCH_DIR="$SCRIPT_DIR/patches"

UPSTREAM_REPO="https://github.com/m5stack/StackChan.git"
UPSTREAM_COMMIT="0ba4c6ba3aa3d910c2240466132fadfcd0b8a7f5"
IDF_VERSION_TAG="v6.1.1"
IDF_DIR="${ESP_IDF_DIR:-$HOME/esp/esp-idf}"
IDF_TOOLS_DIR="${IDF_TOOLS_PATH:-$HOME/.espressif}"
WORK_DIR="$SCRIPT_DIR/work/StackChan"

PINYIN=""
DISPLAY_NAME=""
THRESHOLD="20"
PORT=""
BUILD_ONLY=0
FLASH_ONLY=0
CLEAN_BUILD=0

usage() {
  cat <<'EOF'
StackChan 自定义离线唤醒词固件一键编译与烧录工具 (macOS)

用法:
  ./build_and_flash.sh --pinyin "<空格分隔拼音>" [--display "<显示文本>"] [选项]

常用示例:
  # 编译并烧录自定义唤醒词「你好吉米」
  ./build_and_flash.sh --pinyin "ni hao ji mi" --display "你好吉米"

  # 仅编译（不连接设备）
  ./build_and_flash.sh --pinyin "ni hao ji mi" --display "你好吉米" --build-only

  # 仅烧录已编译好的镜像（保留设备原有 Wi-Fi/小智绑定，不擦除 nvs）
  ./build_and_flash.sh --flash-only

参数说明:
  --pinyin <str>       必填（除非 --flash-only）。空格分隔的中文拼音，建议 3~4 个音节，例如 "ni hao ji mi"
  --display <str>      唤醒后显示的文字（默认与 --pinyin 相同），例如 "你好吉米"
  --threshold <1-99>   唤醒灵敏度阈值，越小越灵敏，默认 20（建议范围 15~35）
  --port <device>      指定串口设备路径，如 /dev/cu.usbmodem212201（默认自动探测）
  --idf-dir <dir>      ESP-IDF v6.1 安装目录（默认 ~/esp/esp-idf，未安装将自动拉取）
  --work-dir <dir>     固件源码工作目录（默认 firmware-wakeword/work/StackChan）
  --build-only         仅编译，不执行烧录
  --flash-only         跳过编译，直接烧录已有构建产物
  --clean              强制重新生成 sdkconfig 后编译
  -h, --help           显示此帮助信息
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pinyin)     PINYIN="${2:-}"; shift 2 ;;
    --display)    DISPLAY_NAME="${2:-}"; shift 2 ;;
    --threshold)  THRESHOLD="${2:-}"; shift 2 ;;
    --port)       PORT="${2:-}"; shift 2 ;;
    --idf-dir)    IDF_DIR="${2:-}"; shift 2 ;;
    --work-dir)   WORK_DIR="${2:-}"; shift 2 ;;
    --build-only) BUILD_ONLY=1; shift ;;
    --flash-only) FLASH_ONLY=1; shift ;;
    --clean)      CLEAN_BUILD=1; shift ;;
    -h|--help)    usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

if [[ "$FLASH_ONLY" -eq 0 ]]; then
  if [[ -z "$PINYIN" ]]; then
    echo "错误: 请通过 --pinyin 指定唤醒词拼音，例如: --pinyin \"ni hao ji mi\" --display \"你好吉米\"" >&2
    exit 2
  fi
  if ! [[ "$PINYIN" =~ ^[a-z]+([[:space:]][a-z]+)+$ ]]; then
    echo "错误: --pinyin 需为至少 2 个小写字母拼音词并用空格分隔（建议 3~4 字，如 \"ni hao ji mi\"）。" >&2
    exit 2
  fi
  if ! [[ "$THRESHOLD" =~ ^[0-9]+$ ]] || (( THRESHOLD < 1 || THRESHOLD > 99 )); then
    echo "错误: --threshold 必须为 1 到 99 之间的整数。" >&2
    exit 2
  fi
  if [[ -z "$DISPLAY_NAME" ]]; then
    DISPLAY_NAME="$PINYIN"
  fi
  if [[ "$DISPLAY_NAME" == *\"* || "$DISPLAY_NAME" == *\\* || "$DISPLAY_NAME" == *$'\n'* ]]; then
    echo "错误: --display 不能包含引号、反斜杠或换行符。" >&2
    exit 2
  fi
fi

# ---------- 1. Check / Install ESP-IDF v6.1.1 ----------
ensure_idf() {
  if [[ ! -d "$IDF_DIR/tools" ]]; then
    echo "==> 未检测到 ESP-IDF，开始拉取 ESP-IDF $IDF_VERSION_TAG 到 $IDF_DIR ..."
    mkdir -p "$(dirname "$IDF_DIR")"
    git clone -b "$IDF_VERSION_TAG" --depth 1 --recursive --shallow-submodules \
      https://github.com/espressif/esp-idf.git "$IDF_DIR"
  fi

  local py_env
  py_env="$(find "$IDF_TOOLS_DIR/python_env" -maxdepth 1 -type d -name 'idf6.1_*' 2>/dev/null | head -n 1 || true)"
  local gcc_bin
  gcc_bin="$(find "$IDF_TOOLS_DIR/tools/xtensa-esp-elf" -type f -name 'xtensa-esp32s3-elf-gcc' 2>/dev/null | head -n 1 || true)"
  local cmake_bin
  cmake_bin="$(find "$IDF_TOOLS_DIR/tools/cmake" -type f -name 'cmake' 2>/dev/null | head -n 1 || true)"
  local ninja_bin
  ninja_bin="$(find "$IDF_TOOLS_DIR/tools/ninja" -type f -name 'ninja' 2>/dev/null | head -n 1 || true)"

  if [[ -z "$gcc_bin" || -z "$cmake_bin" || -z "$ninja_bin" || -z "$py_env" ]]; then
    echo "==> 安装 ESP-IDF esp32s3 所需编译工具链（跳过 macOS 上非必需的 esp-clangd）..."
    (
      cd "$IDF_DIR"
      python3 tools/idf_tools.py install xtensa-esp-elf riscv32-esp-elf esp32ulp-elf esp-rom-elfs cmake ninja
      python3 tools/idf_tools.py install-python-env
    )
    py_env="$(find "$IDF_TOOLS_DIR/python_env" -maxdepth 1 -type d -name 'idf6.1_*' 2>/dev/null | head -n 1 || true)"
    gcc_bin="$(find "$IDF_TOOLS_DIR/tools/xtensa-esp-elf" -type f -name 'xtensa-esp32s3-elf-gcc' 2>/dev/null | head -n 1 || true)"
    cmake_bin="$(find "$IDF_TOOLS_DIR/tools/cmake" -type f -name 'cmake' 2>/dev/null | head -n 1 || true)"
    ninja_bin="$(find "$IDF_TOOLS_DIR/tools/ninja" -type f -name 'ninja' 2>/dev/null | head -n 1 || true)"
  fi

  if [[ -z "$py_env" || -z "$gcc_bin" || -z "$cmake_bin" || -z "$ninja_bin" ]]; then
    echo "错误: ESP-IDF 工具链未安装完整，请检查网络或手动运行 $IDF_DIR/install.sh esp32s3" >&2
    exit 1
  fi

  local riscv_bin ulp_bin rom_dir
  riscv_bin="$(find "$IDF_TOOLS_DIR/tools/riscv32-esp-elf" -type d -name 'bin' 2>/dev/null | head -n 1 || true)"
  ulp_bin="$(find "$IDF_TOOLS_DIR/tools/esp32ulp-elf" -type d -name 'bin' 2>/dev/null | head -n 1 || true)"
  rom_dir="$(find "$IDF_TOOLS_DIR/tools/esp-rom-elfs" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | head -n 1 || true)"

  export IDF_PATH="$IDF_DIR"
  export IDF_TOOLS_PATH="$IDF_TOOLS_DIR"
  export IDF_PYTHON_ENV_PATH="$py_env"
  export ESP_IDF_VERSION="6.1"
  [[ -n "$rom_dir" ]] && export ESP_ROM_ELF_DIR="$rom_dir/"

  local extra_path="$py_env/bin:$IDF_DIR/tools:$IDF_DIR/components/espcoredump:$IDF_DIR/components/partition_table:$IDF_DIR/components/app_update"
  extra_path="$extra_path:$(dirname "$gcc_bin"):$(dirname "$cmake_bin"):$(dirname "$ninja_bin")"
  [[ -n "$riscv_bin" ]] && extra_path="$extra_path:$riscv_bin"
  [[ -n "$ulp_bin" ]] && extra_path="$extra_path:$ulp_bin"
  export PATH="$extra_path:$PATH"
}

# ---------- 2. Clone & Patch Official m5stack/StackChan ----------
prepare_firmware_repo() {
  if [[ ! -d "$WORK_DIR/firmware" ]]; then
    echo "==> 拉取官方 m5stack/StackChan 源码（锁定已验证提交 $UPSTREAM_COMMIT）..."
    mkdir -p "$(dirname "$WORK_DIR")"
    git clone "$UPSTREAM_REPO" "$WORK_DIR"
    git -C "$WORK_DIR" checkout "$UPSTREAM_COMMIT"
  fi

  if [[ ! -d "$WORK_DIR/firmware/xiaozhi-esp32/main" ]]; then
    echo "==> 拉取子仓库依赖（fetch_repos.py）..."
    (cd "$WORK_DIR/firmware" && python3 ./fetch_repos.py)
  fi

  echo "==> 检查并应用自定义唤醒词稳定性补丁..."
  if git -C "$WORK_DIR" apply --check "$PATCH_DIR/stackchan-firmware.patch" 2>/dev/null; then
    git -C "$WORK_DIR" apply "$PATCH_DIR/stackchan-firmware.patch"
    echo "    已应用 stackchan-firmware.patch（5M assets 分区 / BLE SRAM 释放 / Core 0 IMU）"
  elif git -C "$WORK_DIR" apply --reverse --check "$PATCH_DIR/stackchan-firmware.patch" 2>/dev/null; then
    echo "    stackchan-firmware.patch 已应用，跳过"
  else
    echo "错误: 无法应用 stackchan-firmware.patch，请清理 $WORK_DIR 后重试。" >&2
    exit 1
  fi

  local xz_dir="$WORK_DIR/firmware/xiaozhi-esp32"
  if git -C "$xz_dir" apply --check "$PATCH_DIR/xiaozhi-vad-multinet.patch" 2>/dev/null; then
    git -C "$xz_dir" apply "$PATCH_DIR/xiaozhi-vad-multinet.patch"
    echo "    已应用 xiaozhi-vad-multinet.patch（VAD_MODE_3 门控 / 384ms 预缓冲 / 内部 SRAM 任务栈）"
  elif git -C "$xz_dir" apply --reverse --check "$PATCH_DIR/xiaozhi-vad-multinet.patch" 2>/dev/null; then
    echo "    xiaozhi-vad-multinet.patch 已应用，跳过"
  else
    echo "错误: 无法应用 xiaozhi-vad-multinet.patch，请清理 $WORK_DIR 后重试。" >&2
    exit 1
  fi
}

# ---------- 3. Write sdkconfig.defaults.local & Build ----------
build_firmware() {
  local fw_dir="$WORK_DIR/firmware"
  local overlay="$fw_dir/sdkconfig.defaults.local"
  local new_cfg
  new_cfg=$(cat <<EOF
# Generated by M5StackChan/firmware-wakeword/build_and_flash.sh
# Custom wake word: ${DISPLAY_NAME} (${PINYIN})
CONFIG_USE_AFE_WAKE_WORD=n
CONFIG_USE_CUSTOM_WAKE_WORD=y
CONFIG_CUSTOM_WAKE_WORD="${PINYIN}"
CONFIG_CUSTOM_WAKE_WORD_DISPLAY="${DISPLAY_NAME}"
CONFIG_CUSTOM_WAKE_WORD_THRESHOLD=${THRESHOLD}
CONFIG_SR_WN_WN9L_HISTACKCHAN_TTS3=n
CONFIG_SR_MN_CN_MULTINET5_RECOGNITION_QUANT8=y

# Free up internal SRAM while keeping Wi-Fi dynamic TX buffers
CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=64
EOF
)

  if [[ "$CLEAN_BUILD" -eq 1 ]] || [[ ! -f "$overlay" ]] || [[ "$(cat "$overlay")" != "$new_cfg" ]]; then
    printf '%s\n' "$new_cfg" > "$overlay"
    rm -f "$fw_dir/sdkconfig"
  fi

  echo "==> 开始编译自定义唤醒词固件: ${DISPLAY_NAME} (${PINYIN}, threshold=${THRESHOLD}) ..."
  (cd "$fw_dir" && idf.py build)

  echo "==> 校验构建产物..."
  python3 - "$fw_dir/build/generated_assets.bin" "$PINYIN" <<'PY'
import sys
path, pinyin = sys.argv[1], sys.argv[2]
data = open(path, "rb").read()
assert b"mn5q8_cn" in data, "generated_assets.bin missing mn5q8_cn model"
assert pinyin.encode("utf-8") in data, f"generated_assets.bin missing wake word {pinyin!r}"
print(f"    OK: generated_assets.bin ({len(data)/1024:.1f} KB) 包含 mn5q8_cn 与唤醒词 {pinyin!r}")
PY
}

# ---------- 4. Detect USB Port & Flash (Preserving NVS) ----------
detect_port() {
  if [[ -n "$PORT" ]]; then
    echo "$PORT"
    return 0
  fi
  local matches=()
  while IFS= read -r item; do
    [[ -n "$item" ]] && matches+=("$item")
  done < <(ls /dev/cu.usbmodem* 2>/dev/null || true)

  if [[ "${#matches[@]}" -eq 0 ]]; then
    cat >&2 <<'EOF'
错误: 未检测到 StackChan USB 串口 (/dev/cu.usbmodem*)。
请检查:
  1. 使用带数据传输功能的 USB 线（若双头 USB-C 充电线无反应，强烈建议改用 USB-A 转 USB-C 数据线 + 转接头/扩展坞）；
  2. 长按底部 microSD 卡槽旁的 RST 键约 3 秒，待旁边绿灯亮起后松手进入下载模式；
  3. 确认 macOS「系统设置 → 隐私与安全性 → 允许配件连接」已放行。
检测完成后可单独运行烧录（无需重编译）:
  ./build_and_flash.sh --flash-only
EOF
    exit 1
  fi
  if [[ "${#matches[@]}" -gt 1 ]]; then
    echo "检测到多个 USB 串口，请用 --port 指定目标设备:" >&2
    printf '  %s\n' "${matches[@]}" >&2
    exit 1
  fi
  echo "${matches[0]}"
}

flash_firmware() {
  local build_dir="$WORK_DIR/firmware/build"
  for f in bootloader/bootloader.bin partition_table/partition-table.bin ota_data_initial.bin stack-chan.bin generated_assets.bin; do
    if [[ ! -f "$build_dir/$f" ]]; then
      echo "错误: 缺少镜像文件 $build_dir/$f，请先执行编译。" >&2
      exit 1
    fi
  done

  local target_port
  target_port="$(detect_port)"
  echo "==> 目标串口: $target_port（保留原有 nvs 分区，不清除 Wi-Fi 与小智绑定）"
  python -m esptool \
    --chip esp32s3 \
    -p "$target_port" \
    -b 460800 \
    --before default-reset \
    --after hard-reset \
    write-flash \
    --flash-mode dio \
    --flash-size 16MB \
    --flash-freq 80m \
    0x0 "$build_dir/bootloader/bootloader.bin" \
    0x8000 "$build_dir/partition_table/partition-table.bin" \
    0xd000 "$build_dir/ota_data_initial.bin" \
    0x20000 "$build_dir/stack-chan.bin" \
    0xa00000 "$build_dir/generated_assets.bin"

  echo ""
  echo "✅ 烧录完成并已自动重启！在机器人屏幕上点进 AI Agent，即可直接喊「${DISPLAY_NAME:-你的自定义唤醒词}」唤醒。"
}

ensure_idf
if [[ "$FLASH_ONLY" -eq 0 ]]; then
  prepare_firmware_repo
  build_firmware
fi
if [[ "$BUILD_ONLY" -eq 0 ]]; then
  flash_firmware
fi
