---
name: workstation-status
description: 查询本工作站(ai-server)的实时硬件状态——GPU 显存/占用/温度/功耗、内存、CPU 温度、硬盘温度。当用户问"工作站现在怎么样/GPU 温度多少/显存占用/机器状态"等时使用。
---

# 查工作站状态 (workstation-status)

本机运行着监控服务 ws-monitor，提供实时硬件状态。

## 怎么用

执行下面这条命令，把返回的文本面板原样回给用户即可：

```bash
curl -s --max-time 5 http://127.0.0.1:19900/dashboard
```

- 返回内容是一份纯文本面板，包含 NVIDIA GPU、内存、CPU 温度、NVMe 硬盘温度。
- 如果需要结构化数据(JSON)，用 `curl -s http://127.0.0.1:19900/metrics`。
- 若 curl 失败或超时，说明监控服务未运行，提示用户检查 `systemctl status ws-monitor`。

## 注意

- 只读查询，安全，无副作用。
- 不要尝试修改监控服务的配置或代码。
