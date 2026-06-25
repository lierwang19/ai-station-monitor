#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工作站监控服务 (ws-monitor)
- 单文件、仅用 Python 标准库，零额外依赖。
- 采集: NVIDIA GPU / 内存 / CPU温度(k10temp/coretemp 等) / 硬盘温度(hwmon)。
- 接口: GET /metrics (JSON)  GET /dashboard (文本面板)  GET /healthz
- 告警: 超阈值发 Telegram(可选代理)，带去抖冷却 + 恢复通知。
- 鉴权: 可选 WS_MONITOR_TOKEN, 设置后 /metrics /dashboard 需带 token。
- 配置: 全部读环境变量(由 systemd EnvironmentFile=monitor.env 注入)。

设计原则: 任何采集子项失败都不崩溃，单项缺失记为 None，服务整体照常运行。
"""

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


# ---------------- 配置(环境变量) ----------------
def _env(name, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _env_int(name, default):
    try:
        return int(_env(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name, default):
    try:
        return float(_env(name, default))
    except (TypeError, ValueError):
        return default


HOST = _env("WS_MONITOR_HOST", "0.0.0.0")
PORT = _env_int("WS_MONITOR_PORT", 19900)
POLL_INTERVAL = _env_int("WS_POLL_INTERVAL", 4)        # 采集间隔(秒)
HOSTNAME_LABEL = _env("HOSTNAME_LABEL", socket.gethostname())
# 可选鉴权: 设置后, /metrics 与 /dashboard 需带 ?token=xxx 或 Authorization: Bearer xxx。
# 默认空=不鉴权(请仅在可信局域网/VPN 内使用)。
API_TOKEN = _env("WS_MONITOR_TOKEN", "")

TG_BOT_TOKEN = _env("TG_BOT_TOKEN")
TG_CHAT_ID = _env("TG_CHAT_ID")                         # 频道: @username 或 -100xxxx
TG_PROXY = _env("TG_PROXY", "")  # 可选: Telegram 走代理(如墙内需要), 例 http://127.0.0.1:7890
ALERT_ENABLED = _env("ALERT_ENABLED", "1") == "1"
ALERT_COOLDOWN_SEC = _env_int("ALERT_COOLDOWN_SEC", 600)
# 恢复需要连续 N 次"该指标可读且正常"才发恢复通知(防抖动刷屏)
RECOVER_OK_COUNT = _env_int("RECOVER_OK_COUNT", 2)

# 阈值(达到或超过即告警)
GPU_TEMP_WARN = _env_float("GPU_TEMP_WARN", 85)
CPU_TEMP_WARN = _env_float("CPU_TEMP_WARN", 90)
NVME_TEMP_WARN = _env_float("NVME_TEMP_WARN", 70)
VRAM_PCT_WARN = _env_float("VRAM_PCT_WARN", 95)
MEM_AVAIL_MIN_GB = _env_float("MEM_AVAIL_MIN_GB", 4)


# ---------------- 采集 ----------------
def collect_gpu():
    """返回 GPU 列表; 每项: name, mem_used/mem_total(MB), util(%), temp(C), power(W)。失败返回 []。"""
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8,
        )
        if out.returncode != 0:
            return []
        gpus = []
        for line in out.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 6:
                continue
            def num(x):
                try:
                    return float(x)
                except ValueError:
                    return None
            mem_used = num(parts[1])
            mem_total = num(parts[2])
            vram_pct = (round(mem_used / mem_total * 100, 1)
                        if mem_used is not None and mem_total not in (None, 0) else None)
            gpus.append({
                "name": parts[0],
                "mem_used_mb": mem_used,
                "mem_total_mb": mem_total,
                "vram_pct": vram_pct,
                "util_pct": num(parts[3]),
                "temp_c": num(parts[4]),
                "power_w": num(parts[5]),
            })
        return gpus
    except Exception:
        return []


def collect_mem():
    """读 /proc/meminfo, 返回 total/used/avail (GB)。失败返回 {}。"""
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, rest = line.partition(":")
                info[k.strip()] = float(rest.strip().split()[0])  # kB
        total = info.get("MemTotal", 0) / 1024 / 1024
        avail = info.get("MemAvailable", 0) / 1024 / 1024
        used = total - avail
        return {
            "total_gb": round(total, 1),
            "used_gb": round(used, 1),
            "avail_gb": round(avail, 1),
        }
    except Exception:
        return {}


def _read_hwmon():
    """遍历 /sys/class/hwmon, 返回 [(name, device_realpath, {label_or_idx: milli_c})]。"""
    result = []
    base = "/sys/class/hwmon"
    try:
        names = os.listdir(base)
    except Exception:
        return result
    for hw in names:
        d = os.path.join(base, hw)
        try:
            with open(os.path.join(d, "name")) as f:
                name = f.read().strip()
        except Exception:
            continue
        device_path = ""
        try:
            device_path = os.path.realpath(os.path.join(d, "device"))
        except Exception:
            pass
        temps = {}
        try:
            for fn in os.listdir(d):
                m = re.match(r"temp(\d+)_input$", fn)
                if not m:
                    continue
                idx = m.group(1)
                try:
                    with open(os.path.join(d, fn)) as f:
                        milli = int(f.read().strip())
                except Exception:
                    continue
                label = idx
                lf = os.path.join(d, f"temp{idx}_label")
                if os.path.exists(lf):
                    try:
                        with open(lf) as f:
                            label = f.read().strip()
                    except Exception:
                        pass
                temps[label] = milli
        except Exception:
            pass
        result.append((name, device_path, temps))
    return result


# 常见 CPU 温度驱动: AMD(k10temp/zenpower), Intel(coretemp), ARM(cpu_thermal)
CPU_HWMON_NAMES = ("k10temp", "zenpower", "coretemp", "cpu_thermal")


def collect_cpu_temp():
    """取 CPU 温度: AMD 优先 Tctl/Tdie, Intel 优先 Package, 否则取最高温。失败返回 None。"""
    for name, _dev, temps in _read_hwmon():
        if name not in CPU_HWMON_NAMES or not temps:
            continue
        for key in ("Tctl", "Tdie", "Package id 0"):
            if key in temps:
                return round(temps[key] / 1000.0, 1)
        return round(max(temps.values()) / 1000.0, 1)
    return None


def _mount_nvme(mount):
    """返回挂载点所在的 nvme 物理盘名(如 'nvme1')。失败返回 ''。
    用 st_dev 反查 /sys/dev/block; 若是 LVM/dm 设备(根分区常见),
    再读 /sys/block/dm-X/slaves 找底层 nvme。"""
    try:
        st = os.stat(mount)
        dev = f"{os.major(st.st_dev)}:{os.minor(st.st_dev)}"
        real = os.path.realpath(f"/sys/dev/block/{dev}")
        m = re.search(r"nvme\d+", real)
        if m:
            return m.group(0)
        # LVM/dm: 从 slaves 找底层物理盘
        slaves = f"/sys/block/{os.path.basename(real)}/slaves"
        if os.path.isdir(slaves):
            for s in os.listdir(slaves):
                mm = re.search(r"nvme\d+", s)
                if mm:
                    return mm.group(0)
    except Exception:
        pass
    return ""


def _parse_disk_targets(raw):
    """解析 'label:mount,label:mount' 为 [(label, mount), ...]。空则回退到根分区。"""
    targets = []
    for part in (raw or "").split(","):
        part = part.strip()
        if ":" in part:
            label, mount = part.split(":", 1)
            label, mount = label.strip(), mount.strip()
            if label and mount:
                targets.append((label, mount))
    return targets or [("System", "/")]


# 关心的盘: 可用 WS_DISK_TARGETS 配置(如 "System:/,Data:/data,Home:/home")。
# 挂载点不存在的项会自动跳过。
DISK_TARGETS = _parse_disk_targets(_env("WS_DISK_TARGETS", "系统盘:/,数据盘:/data"))


def collect_disks():
    """按 DISK_TARGETS: 各挂载点的已用比例 + 所在物理盘温度。读不到的盘跳过。"""
    # 先建 nvme 物理盘 -> 温度(°C) 映射
    temp_by_dev = {}
    for name, dev, temps in _read_hwmon():
        if name == "nvme" and temps:
            m = re.search(r"(nvme\d+)", dev or "")
            if m:
                temp_by_dev[m.group(1)] = round(max(temps.values()) / 1000.0, 1)
    disks = []
    for label, mount in DISK_TARGETS:
        try:
            u = shutil.disk_usage(mount)
        except Exception:
            continue  # 挂载点不存在
        used_pct = round(u.used / u.total * 100, 1) if u.total else None
        dev = _mount_nvme(mount)
        temp = temp_by_dev.get(dev) if dev else None
        disks.append({
            "label": label,
            "mount": mount,
            "used_pct": used_pct,
            "total_gb": round(u.total / (1024 ** 3), 1),
            "temp_c": temp,
        })
    return disks


def collect_all():
    return {
        "host": HOSTNAME_LABEL,
        "ts": time.time(),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "gpus": collect_gpu(),
        "mem": collect_mem(),
        "cpu_temp_c": collect_cpu_temp(),
        "disks": collect_disks(),
    }


# ---------------- 共享状态 ----------------
_state = {"data": collect_all(), "updated": time.time()}
_state_lock = threading.Lock()


def poller():
    while True:
        try:
            data = collect_all()
            with _state_lock:
                _state["data"] = data
                _state["updated"] = time.time()
        except Exception:
            pass
        time.sleep(POLL_INTERVAL)


def get_data():
    with _state_lock:
        return dict(_state["data"]), _state["updated"]


# ---------------- 文本面板(仿截图) ----------------
def render_dashboard(data):
    L = []
    L.append(f"===== AI-Server 监控 =====")
    L.append("")
    L.append("[NVIDIA GPU]")
    gpus = data.get("gpus") or []
    if gpus:
        for g in gpus:
            L.append(
                f"  {g['name']} | 显存 {fmt(g['mem_used_mb'])}/{fmt(g['mem_total_mb'])} MB"
                f" ({fmt(g['vram_pct'])}%) | 占用 {fmt(g['util_pct'])}%"
                f" | 温度 {fmt(g['temp_c'])}°C | 功耗 {fmt(g['power_w'])}W"
            )
    else:
        L.append("  (读不到 nvidia-smi)")
    L.append("")
    L.append("[内存]")
    mem = data.get("mem") or {}
    if mem:
        L.append(f"  {fmt(mem.get('used_gb'))} / {fmt(mem.get('total_gb'))} GB"
                 f" (可用 {fmt(mem.get('avail_gb'))} GB)")
    else:
        L.append("  (读不到)")
    L.append("")
    L.append("[CPU 温度]")
    L.append(f"  {fmt(data.get('cpu_temp_c'))}°C")
    L.append("")
    L.append("[硬盘]")
    disks = data.get("disks") or []
    if disks:
        for d in disks:
            L.append(f"  {d['label']} : {fmt(d['temp_c'])}°C | 已用 {fmt(d['used_pct'])}%")
    else:
        L.append("  (读不到)")
    L.append("")
    L.append(f"更新时间: {data.get('time','')}")
    return "\n".join(L)


def fmt(v):
    if v is None:
        return "N/A"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# ---------------- Telegram 告警 ----------------
_alert_state = {}  # key -> {"active": bool, "last_sent": ts, "ok_count": int}
_alert_lock = threading.Lock()


def tg_send(text):
    if not (TG_BOT_TOKEN and TG_CHAT_ID):
        return False
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": TG_CHAT_ID,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode()
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": TG_PROXY, "https": TG_PROXY}) if TG_PROXY
            else urllib.request.ProxyHandler({})
        )
        req = urllib.request.Request(url, data=payload)
        with opener.open(req, timeout=15) as resp:
            return resp.status == 200
    except Exception as e:
        log(f"TG 发送失败: {e}")
        return False


def _eval_alerts(data):
    """返回 (issues, measured)。
    issues: key -> 告警描述(当前超阈值的项)。
    measured: 当前成功读到、可判定的 key 集合。用于区分'恢复'与'采集失败':
              指标读不到(不在 measured)时不发恢复, 避免把 nvidia-smi 超时误判成恢复。"""
    issues, measured = {}, set()
    for i, g in enumerate(data.get("gpus") or []):
        tag = f"GPU{i}"
        if g.get("temp_c") is not None:
            measured.add(f"{tag}_temp")
            if g["temp_c"] >= GPU_TEMP_WARN:
                issues[f"{tag}_temp"] = f"{tag} 温度 {g['temp_c']}°C ≥ {GPU_TEMP_WARN}°C"
        if g.get("vram_pct") is not None:
            measured.add(f"{tag}_vram")
            if g["vram_pct"] >= VRAM_PCT_WARN:
                issues[f"{tag}_vram"] = f"{tag} 显存 {g['vram_pct']}% ≥ {VRAM_PCT_WARN}%"
    ct = data.get("cpu_temp_c")
    if ct is not None:
        measured.add("cpu_temp")
        if ct >= CPU_TEMP_WARN:
            issues["cpu_temp"] = f"CPU 温度 {ct}°C ≥ {CPU_TEMP_WARN}°C"
    for d in data.get("disks") or []:
        if d.get("temp_c") is not None:
            key = f"disk_{d['label']}_temp"
            measured.add(key)
            if d["temp_c"] >= NVME_TEMP_WARN:
                issues[key] = f"{d['label']} 温度 {d['temp_c']}°C ≥ {NVME_TEMP_WARN}°C"
    mem = data.get("mem") or {}
    if mem.get("avail_gb") is not None:
        measured.add("mem_low")
        if mem["avail_gb"] < MEM_AVAIL_MIN_GB:
            issues["mem_low"] = f"内存可用 {mem['avail_gb']}GB < {MEM_AVAIL_MIN_GB}GB"
    return issues, measured


def alerter():
    if not ALERT_ENABLED:
        log("告警未启用 (ALERT_ENABLED!=1)")
        return
    if not (TG_BOT_TOKEN and TG_CHAT_ID):
        log("告警跳过: 未配置 TG_BOT_TOKEN / TG_CHAT_ID")
        return
    while True:
        try:
            data, _ = get_data()
            issues, measured = _eval_alerts(data)
            now = time.time()
            with _alert_lock:
                # 新触发 / 冷却到期 -> 发告警; 触发时清零 ok_count
                for key, msg in issues.items():
                    st = _alert_state.get(key, {"active": False, "last_sent": 0, "ok_count": 0})
                    st["ok_count"] = 0
                    if (not st["active"]) or (now - st["last_sent"] >= ALERT_COOLDOWN_SEC):
                        if tg_send(f"⚠️ [{data.get('host','')}] {msg}"):
                            st["last_sent"] = now
                        st["active"] = True
                    _alert_state[key] = st
                # 恢复: 仅当该指标"当前可读且正常"(在 measured 且不在 issues),
                # 连续 RECOVER_OK_COUNT 次才发恢复; 指标缺失(不在 measured)保持现状不动,
                # 避免把 nvidia-smi/hwmon 瞬断误判成恢复。发送成功才清 active, 否则下轮重试。
                for key, st in list(_alert_state.items()):
                    if not st.get("active"):
                        continue
                    if key in issues:
                        st["ok_count"] = 0
                    elif key in measured:
                        st["ok_count"] = st.get("ok_count", 0) + 1
                        if st["ok_count"] >= RECOVER_OK_COUNT:
                            if tg_send(f"✅ [{data.get('host','')}] 已恢复: {key}"):
                                st["active"] = False
                                st["ok_count"] = 0
                    _alert_state[key] = st
        except Exception as e:
            log(f"告警循环异常: {e}")
        time.sleep(max(POLL_INTERVAL, 5))


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _authorized(self):
        if not API_TOKEN:
            return True
        q = urllib.parse.urlparse(self.path).query
        if urllib.parse.parse_qs(q).get("token", [""])[0] == API_TOKEN:
            return True
        if self.headers.get("Authorization", "") == f"Bearer {API_TOKEN}":
            return True
        return False

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        data, updated = get_data()
        if path == "/healthz":
            # 健康检查不需要 token(给探活/反代用)
            age = time.time() - updated
            stale = max(POLL_INTERVAL * 3, 30)
            if age > stale:
                self._send(503, f"stale: 数据 {int(age)}s 未更新\n")
            else:
                self._send(200, "ok\n")
        elif not self._authorized():
            self._send(401, "unauthorized\n")
        elif path == "/metrics":
            issues, _ = _eval_alerts(data)
            out = dict(data)
            out["alerts"] = sorted(issues.keys())  # 当前触发的告警 key, 供前端标红
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
        elif path in ("/", "/dashboard"):
            self._send(200, render_dashboard(data) + "\n")
        else:
            self._send(404, "not found\n")

    def log_message(self, *args):
        pass  # 静音默认访问日志


def log(msg):
    print(f"[ws-monitor] {datetime.now().strftime('%H:%M:%S')} {msg}", flush=True)


def main():
    threading.Thread(target=poller, daemon=True).start()
    threading.Thread(target=alerter, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log(f"监听 http://{HOST}:{PORT}  (/metrics /dashboard /healthz)"
        f"  鉴权: {'开' if API_TOKEN else '关'}")
    log(f"告警: {'开' if ALERT_ENABLED and TG_BOT_TOKEN and TG_CHAT_ID else '关'}"
        f"  代理: {'已配置' if TG_PROXY else '无'}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
