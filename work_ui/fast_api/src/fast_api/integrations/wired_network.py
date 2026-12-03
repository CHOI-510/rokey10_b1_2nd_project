"""물리 유선 인터페이스의 링크와 IPv4 주소를 읽는다. Docker/무선/루프백은 제외한다."""
from dataclasses import dataclass
import ipaddress
import json
from pathlib import Path
import subprocess


@dataclass(frozen=True)
class WiredLink:
    interface: str
    address: str


def wired_link_from_addresses(addresses, interface='', sys_root=Path('/sys/class/net')):
    for item in sorted(addresses, key=lambda item: item.get('ifname', '')):
        name = item.get('ifname', '')
        if not name or (interface and name != interface):
            continue
        device = sys_root/name
        if (device/'wireless').exists() or (device/'phy80211').exists() or not (device/'device').exists():
            continue
        try:
            if (device/'carrier').read_text().strip() != '1':
                continue
        except OSError:
            continue
        for address in item.get('addr_info', []):
            if address.get('family') != 'inet' or address.get('scope') != 'global':
                continue
            value = ipaddress.ip_address(address['local'])
            if not value.is_loopback and not value.is_link_local:
                return WiredLink(name, str(value))
    return None


def detect_wired_link(interface=''):
    try:
        result = subprocess.run(['ip', '-j', '-4', 'address', 'show', 'up'],
                                capture_output=True, text=True, timeout=2, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f'유선 인터페이스 확인 실패: {exc}') from exc
    return wired_link_from_addresses(json.loads(result.stdout), interface)
