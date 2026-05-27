#!/usr/bin/env python3

import ipaddress
import re
import socket
import subprocess
import xml.etree.ElementTree as ET


COMMON_RTSP_PATHS = ("/", "/live", "/stream1", "/ch01/1", "/h264", "/media")


def scan_rtsp_hosts(subnet=None, timeout=8):
    subnet = subnet or _guess_subnet()
    if not subnet:
        raise RuntimeError("Cannot infer subnet; provide subnet like 192.168.7.0/24")
    _validate_subnet(subnet)
    try:
        completed = subprocess.run(
            ["nmap", "-p", "554", "--open", "-oX", "-", subnet],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("nmap is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"nmap scan timed out after {timeout}s") from exc

    if completed.returncode not in (0, 1):
        raise RuntimeError((completed.stderr or completed.stdout or "nmap failed").strip())

    hosts = _parse_nmap_xml(completed.stdout)
    return {
        "subnet": subnet,
        "hosts": hosts,
        "candidates": [candidate for host in hosts for candidate in host["candidates"]],
        "stderr": completed.stderr.strip(),
    }


def _parse_nmap_xml(xml_text):
    hosts = []
    if not xml_text.strip():
        return hosts
    root = ET.fromstring(xml_text)
    for host in root.findall("host"):
        address = host.find("address")
        if address is None:
            continue
        ip = address.attrib.get("addr")
        if not ip:
            continue
        port = host.find("ports/port[@portid='554']")
        if port is None:
            continue
        state = port.find("state")
        if state is None or state.attrib.get("state") != "open":
            continue
        service = port.find("service")
        service_name = service.attrib.get("name") if service is not None else "rtsp"
        hosts.append(
            {
                "ip": ip,
                "port": 554,
                "service": service_name,
                "candidates": [f"rtsp://{ip}{path}" for path in COMMON_RTSP_PATHS],
            }
        )
    return hosts


def _guess_subnet():
    try:
        completed = subprocess.run(
            ["ip", "-o", "-4", "addr", "show"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except Exception:
        return None
    candidates = []
    for line in completed.stdout.splitlines():
        match = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", line)
        if not match:
            continue
        address = match.group(1)
        prefix = int(match.group(2))
        if address.startswith("127."):
            continue
        network = ipaddress.ip_network(f"{address}/{prefix}", strict=False)
        if network.version == 4 and network.num_addresses <= 4096:
            candidates.append(str(network))
    if candidates:
        return candidates[0]

    hostname = socket.gethostname()
    try:
        address = socket.gethostbyname(hostname)
    except socket.gaierror:
        return None
    if address.startswith("127."):
        return None
    parts = address.split(".")
    return ".".join(parts[:3]) + ".0/24"


def _validate_subnet(subnet):
    network = ipaddress.ip_network(subnet, strict=False)
    if network.version != 4:
        raise ValueError("only IPv4 subnet scanning is supported")
    if network.num_addresses > 4096:
        raise ValueError("subnet is too large; use /20 or smaller")
