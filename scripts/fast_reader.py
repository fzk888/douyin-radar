"""Persistent accessibility snapshots for Android builds where dump waits for idle."""

import re
import subprocess
import xml.etree.ElementTree as ET
from contextlib import contextmanager


@contextmanager
def reader(device):
    device.foreground()
    sizes = re.findall(rb"(\d+)x(\d+)", device.run("shell", "wm", "size"))
    width, height = (x.decode() for x in sizes[-1])
    cp = "/system/framework/android.test.runner.jar:/system/framework/uiautomator.jar:/data/local/tmp/douyin-radar.jar"
    proc = subprocess.Popen(
        device.cmd
        + [
            "shell",
            "-T",
            "CLASSPATH=" + cp,
            "app_process",
            "/system/bin",
            "RadarReader",
            width,
            height,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        if proc.stdout.readline().strip() != b"READY":
            raise RuntimeError("读取器未启动，请核对 Android SDK 构建和推送步骤")

        def take():
            device.foreground()
            proc.stdin.write(b"read\n")
            proc.stdin.flush()
            head = proc.stdout.readline().strip()
            if not head.startswith(b"XML "):
                raise ValueError("商城页面不可读，请检查前台及验证状态")
            return ET.fromstring(proc.stdout.read(int(head[4:])))

        yield take
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()
